"""AIS CSV parsing and reconciliation (V3 p5, p10).

Contract: vessel_id, timestamp (with timezone), lon, lat, source_id, and optional sog_knots and
cog_degrees. Nothing is overwritten: every usable row gets a status. Exact duplicates are labelled;
rows that disagree about one vessel at one instant are all quarantined; impossible positions are
quarantined with the raw row. Rows without a usable vessel ID, time or source are reported.
"""

import csv
import io
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime

REQUIRED = ("vessel_id", "timestamp", "lon", "lat", "source_id")
OPTIONAL = ("sog_knots", "cog_degrees")
MAX_ROWS = 200_000
SOG_UNAVAILABLE = 102.3  # AIS "not available"
COG_UNAVAILABLE = 360.0
ACCEPTED, QUARANTINED, DUPLICATE = "accepted", "quarantined", "duplicate"
CONFLICT, INVALID_POSITION = "conflicting_position", "invalid_position"


class AisFileError(ValueError):
    """The file as a whole cannot be used."""


@dataclass(frozen=True)
class AisRow:
    line: int
    vessel_id: str
    observed_at: datetime
    lon: float | None
    lat: float | None
    sog_knots: float | None
    cog_degrees: float | None
    source_id: str
    status: str = ACCEPTED
    reason: str | None = None
    raw: Mapping[str, str] | None = None  # kept when a value could not be used as written

    @property
    def key(self) -> tuple[str, datetime]:
        return self.vessel_id, self.observed_at


@dataclass(frozen=True)
class ParsedAis:
    rows: tuple[AisRow, ...]
    rejected: tuple[tuple[int, str], ...]  # (line, reason): not representable as observations


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _optional(text: str, unavailable: float, upper: float) -> tuple[float | None, bool]:
    """(value, was unusable). Blank and the AIS sentinel mean unavailable, not invalid."""
    if not text:
        return None, False
    value = _number(text)
    if value == unavailable:
        return None, False
    if value is None or not 0 <= value < upper:
        return None, True
    return value, False


def _row(line: int, record: dict[str, str]) -> AisRow | str:
    vessel_id, source_id = record["vessel_id"].strip(), record["source_id"].strip()
    if not vessel_id or len(vessel_id) > 64 or "\x00" in vessel_id:
        return "missing or invalid vessel_id"
    if not source_id or len(source_id) > 200 or "\x00" in source_id:
        return "missing or invalid source_id"
    try:
        observed = datetime.fromisoformat(record["timestamp"].strip())
    except ValueError:
        return "invalid timestamp"
    if observed.tzinfo is None:
        return "timestamp has no timezone"

    lon, lat = _number(record["lon"]), _number(record["lat"])
    sog, bad_sog = _optional(record.get("sog_knots", "").strip(), SOG_UNAVAILABLE, SOG_UNAVAILABLE)
    cog, bad_cog = _optional(record.get("cog_degrees", "").strip(), COG_UNAVAILABLE, 360.0)
    row = AisRow(line, vessel_id, observed.astimezone(UTC), lon, lat, sog, cog, source_id)
    raw = {k: v.replace("\x00", "") for k, v in record.items() if k in REQUIRED + OPTIONAL}
    if lon is None or lat is None or not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return replace(row, lon=None, lat=None, status=QUARANTINED, reason=INVALID_POSITION,
                       raw=raw)
    return replace(row, raw=raw) if bad_sog or bad_cog else row


def parse_ais_csv(content: bytes, max_rows: int = MAX_ROWS) -> ParsedAis:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise AisFileError("the file is not UTF-8 text") from None
    rows: list[AisRow] = []
    rejected: list[tuple[int, str]] = []
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = [name.strip() for name in next(reader, [])]
        missing = sorted(set(REQUIRED) - set(header))
        if missing:
            raise AisFileError("missing columns: " + ", ".join(missing))
        if len(set(header)) != len(header):
            raise AisFileError("duplicate column names")
        for count, values in enumerate(reader, start=1):
            if count > max_rows:
                raise AisFileError(f"more than {max_rows} rows")
            if not values:
                continue
            if len(values) != len(header):
                rejected.append((reader.line_num, "wrong number of fields"))
                continue
            row = _row(reader.line_num, dict(zip(header, values, strict=True)))
            if isinstance(row, str):
                rejected.append((reader.line_num, row))
            else:
                rows.append(row)
    except csv.Error:
        raise AisFileError("malformed CSV") from None
    if not rows and not rejected:
        raise AisFileError("the file has no rows")
    return ParsedAis(tuple(rows), tuple(rejected))


@dataclass(frozen=True)
class Existing:
    """A stored observation that new rows may collide with."""

    point_id: str
    vessel_id: str
    observed_at: datetime
    lon: float | None
    lat: float | None
    status: str
    reason: str | None


def reconcile(
    rows: Iterable[AisRow], existing: Iterable[Existing] = ()
) -> tuple[list[AisRow], list[str]]:
    """Label rows against each other and stored ones.

    Returns the rows with their status, and the IDs of stored accepted observations that a new
    row contradicts and that must be relabelled as quarantined.
    """
    rows = list(rows)
    accepted: dict[tuple, Existing] = {}
    disputed: set[tuple] = set()
    for item in existing:
        key = item.vessel_id, item.observed_at
        if item.status == ACCEPTED:
            accepted[key] = item
        elif item.reason == CONFLICT:
            disputed.add(key)

    positions: dict[tuple, set] = {}
    for row in rows:
        if row.status == ACCEPTED:
            positions.setdefault(row.key, set()).add((row.lon, row.lat))
    relabel: list[str] = []
    for key, found in positions.items():
        stored = accepted.get(key)
        if stored is not None and found != {(stored.lon, stored.lat)}:
            relabel.append(stored.point_id)
            disputed.add(key)
        if len(found) > 1:
            disputed.add(key)

    seen: set[tuple] = set(accepted)
    result = []
    for row in rows:
        if row.status == ACCEPTED:
            if row.key in disputed:
                row = replace(row, status=QUARANTINED, reason=CONFLICT)
            elif row.key in seen:
                row = replace(row, status=DUPLICATE)
            else:
                seen.add(row.key)
        result.append(row)
    return result, relabel
