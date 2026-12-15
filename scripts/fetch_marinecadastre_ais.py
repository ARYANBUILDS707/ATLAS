"""Download NOAA MarineCadastre daily AIS archives and cut a space-time subset. REAL data.

Source: NOAA Office for Coastal Management / BOEM, MarineCadastre.gov AIS, US Government work
(public domain): https://coast.noaa.gov/htdata/CMSP/AISDataHandler/<year>/AIS_<y>_<m>_<d>.zip

For each daily archive: the size is read first (HEAD); the file is streamed to disk in 8 MB chunks
while hashing; the CSV inside is read row by row, never whole. Rows are kept unchanged (original
columns, MMSI as text, BaseDateTime as written) when inside the box and window. Nothing is
interpolated or invented. Writes subset.csv (MarineCadastre columns) and manifest.json.

Run from science/:
  uv run python ../scripts/fetch_marinecadastre_ais.py OUT_DIR MIN_LON MIN_LAT MAX_LON MAX_LAT \\
      START_UTC END_UTC DATE [DATE ...]
  e.g. ... ../data/raw/ais_mc20 -90.75 27.38 -87.19 30.50 2023-09-23T11:00:00 \\
      2023-09-24T01:00:00 2023-09-23 2023-09-24
"""

import csv
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

BASE = "https://coast.noaa.gov/htdata/CMSP/AISDataHandler"
LICENCE = ("MarineCadastre.gov AIS (BOEM and NOAA Office for Coastal Management); US Government "
           "work, public domain")
CHUNK = 8 << 20


def download(url: str, target: Path) -> dict:
    head = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60)
    size = int(head.headers["Content-Length"])
    digest = hashlib.sha256()
    if target.is_file() and target.stat().st_size == size:
        with target.open("rb") as stored:
            for block in iter(lambda: stored.read(CHUNK), b""):
                digest.update(block)
    else:
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as reply, partial.open("wb") as out:
            while block := reply.read(CHUNK):
                digest.update(block)
                out.write(block)
        if partial.stat().st_size != size:
            raise SystemExit(f"{url}: incomplete download")
        partial.rename(target)
    return {"url": url, "bytes": size, "sha256": digest.hexdigest(),
            "last_modified": head.headers.get("Last-Modified")}


def main(out: Path, box: tuple[float, float, float, float], start: datetime, end: datetime,
         dates: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    min_lon, min_lat, max_lon, max_lat = box
    sources, kept, scanned, columns = [], 0, 0, None
    vessels, earliest, latest = Counter(), None, None
    with (out / "subset.csv").open("w", newline="") as stream:
        writer = None
        for date in dates:
            y, m, d = date.split("-")
            name = f"AIS_{y}_{m}_{d}.zip"
            record = download(f"{BASE}/{y}/{name}", out / name)
            with zipfile.ZipFile(out / name) as archive:
                [member] = [n for n in archive.namelist() if n.endswith(".csv")]
                record |= {"member": member, "member_bytes": archive.getinfo(member).file_size}
                with archive.open(member) as raw:
                    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                    if writer is None:
                        columns = reader.fieldnames
                        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
                        writer.writeheader()
                    elif reader.fieldnames != columns:
                        raise SystemExit(f"{name}: columns differ from the first file")
                    rows = 0
                    for row in reader:
                        rows += 1
                        try:
                            lon, lat = float(row["LON"]), float(row["LAT"])
                            when = datetime.fromisoformat(row["BaseDateTime"]).replace(tzinfo=UTC)
                        except (ValueError, TypeError):
                            continue  # unparseable rows are left to ATLAS intake, not kept here
                        if not (min_lon <= lon <= max_lon and min_lat <= lat <= max_lat
                                and start <= when <= end):
                            continue
                        writer.writerow(row)
                        kept += 1
                        vessels[row["MMSI"]] += 1
                        earliest = when if earliest is None or when < earliest else earliest
                        latest = when if latest is None or when > latest else latest
                    scanned += rows
                    record["rows"] = rows
            sources.append(record)
    subset = (out / "subset.csv").read_bytes()
    manifest = {
        "data_mode": "real", "provider": "NOAA MarineCadastre.gov AIS", "licence": LICENCE,
        "time_zone": "UTC (BaseDateTime as published)", "sources": sources,
        "box": {"min_lon": min_lon, "min_lat": min_lat, "max_lon": max_lon, "max_lat": max_lat},
        "window": [start.isoformat(), end.isoformat()], "columns": columns,
        "rows_scanned": scanned, "rows_kept": kept, "vessels": len(vessels),
        "first_report": earliest and earliest.isoformat(),
        "last_report": latest and latest.isoformat(),
        "reports_per_vessel": {"min": min(vessels.values(), default=0),
                               "max": max(vessels.values(), default=0)},
        "subset_sha256": hashlib.sha256(subset).hexdigest(), "subset_bytes": len(subset),
        "created_at": datetime.now(UTC).isoformat(),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps({k: manifest[k] for k in ("rows_scanned", "rows_kept", "vessels",
                                               "first_report", "last_report", "subset_bytes")}))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(Path(a[0]), tuple(float(x) for x in a[1:5]),
         datetime.fromisoformat(a[5]).replace(tzinfo=UTC),
         datetime.fromisoformat(a[6]).replace(tzinfo=UTC), a[7:])
