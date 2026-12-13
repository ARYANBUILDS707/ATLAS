"""CSV parsing and reconciliation."""

from datetime import UTC, datetime

import pytest

from atlas_science.ais import (
    ACCEPTED,
    DUPLICATE,
    QUARANTINED,
    AisFileError,
    Existing,
    parse_ais_csv,
    reconcile,
)

HEADER = "vessel_id,timestamp,lon,lat,sog_knots,cog_degrees,source_id\n"
GOOD = "0001234,2026-01-01T17:30:00+05:30,72.5,15.25,10.5,90,feed-a\n"
WHEN = datetime(2026, 1, 1, 12, tzinfo=UTC)


def parse(*lines, header=HEADER):
    return parse_ais_csv((header + "".join(lines)).encode())


def line(vessel="v", time="2026-01-01T12:00:00Z", lon="72", lat="15", sog="", cog="",
         source="s") -> str:
    return f"{vessel},{time},{lon},{lat},{sog},{cog},{source}\n"


def test_ids_stay_strings_and_times_become_utc():
    (row,) = parse(GOOD).rows
    assert row.vessel_id == "0001234" and row.observed_at == WHEN
    assert row.observed_at.utcoffset().total_seconds() == 0
    assert (row.lon, row.lat, row.sog_knots, row.cog_degrees) == (72.5, 15.25, 10.5, 90.0)
    assert row.status == ACCEPTED and row.raw is None


def test_optional_columns_and_unavailable_sentinels():
    (row,) = parse_ais_csv(
        b"\xef\xbb\xbfsource_id,vessel_id,timestamp,lon,lat,extra\ns,v,2026-01-01T12:00:00Z,1,2,x\n"
    ).rows
    assert row.sog_knots is None and row.cog_degrees is None
    (row,) = parse(line(sog="102.3", cog="360")).rows
    assert (row.sog_knots, row.cog_degrees, row.raw) == (None, None, None)
    (row,) = parse(line(sog="-4", cog="east")).rows  # unusable values are dropped but kept raw
    assert row.status == ACCEPTED and row.sog_knots is None and row.raw["sog_knots"] == "-4"


@pytest.mark.parametrize(("lon", "lat"), [("181", "15"), ("72", "-91"), ("nan", "15"),
                                          ("72", "inf"), ("", "15"), ("x", "15")])
def test_impossible_coordinates_are_quarantined_with_the_raw_row(lon, lat):
    (row,) = parse(line(lon=lon, lat=lat)).rows
    assert row.status == QUARANTINED and row.reason == "invalid_position"
    assert row.lon is None and row.lat is None and row.raw["lon"] == lon


@pytest.mark.parametrize(
    ("text", "reason"),
    [(line(vessel=" "), "vessel_id"), (line(vessel="v" * 65), "vessel_id"),
     (line(time="2026-01-01T12:00:00"), "timezone"), (line(time="noon"), "timestamp"),
     (line(source=""), "source_id"), ("a,b\n", "number of fields")],
)
def test_unrepresentable_rows_are_reported_with_their_line(text, reason):
    parsed = parse(line(), text)
    assert len(parsed.rows) == 1
    ((number, message),) = parsed.rejected
    assert number == 3 and reason in message


@pytest.mark.parametrize(
    "content",
    [b"", b"\xff\xfe", b"vessel_id,timestamp,lon,lat\n", HEADER.encode(),
     b"vessel_id,vessel_id,timestamp,lon,lat,source_id\n", HEADER.encode() + b'"unclosed\n'],
)
def test_unusable_files(content):
    with pytest.raises(AisFileError):
        parse_ais_csv(content)


def test_row_limit():
    with pytest.raises(AisFileError, match="more than 2 rows"):
        parse_ais_csv((HEADER + line() * 3).encode(), max_rows=2)


def statuses(rows):
    return [(r.status, r.reason) for r in rows]


def test_exact_duplicates_are_kept_and_labelled():
    rows, relabel = reconcile(parse(line(), line(), line(source="other", sog="3")).rows)
    assert [r.status for r in rows] == [ACCEPTED, DUPLICATE, DUPLICATE] and relabel == []


def test_conflicting_positions_are_all_quarantined():
    rows, _ = reconcile(parse(line(), line(lon="73"), line(), line(vessel="w", lon="73")).rows)
    assert statuses(rows) == [(QUARANTINED, "conflicting_position")] * 3 + [(ACCEPTED, None)]


def stored(status=ACCEPTED, lon=72.0, reason=None):
    return Existing("id-1", "v", WHEN, lon, 15.0, status, reason)


def test_conflicts_with_stored_observations():
    rows, relabel = reconcile(parse(line()).rows, [stored()])
    assert statuses(rows) == [(DUPLICATE, None)] and relabel == []
    rows, relabel = reconcile(parse(line(lon="73")).rows, [stored()])
    assert statuses(rows) == [(QUARANTINED, "conflicting_position")] and relabel == ["id-1"]
    # A disputed instant stays disputed: a later file cannot reinstate one side.
    rows, relabel = reconcile(parse(line()).rows,
                              [stored(QUARANTINED, reason="conflicting_position")])
    assert statuses(rows) == [(QUARANTINED, "conflicting_position")] and relabel == []
