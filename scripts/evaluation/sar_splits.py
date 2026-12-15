"""Register and fetch fresh NGA-Spill splits for the experimental SAR detectors (final sprint, D118).

Registered BEFORE any experimental detector was run on them:
- Population: the 1058 image/mask pairs of NGA-Spill, minus the 60 tiles evaluated in D103
  (those are now seen data and are excluded from both splits).
- From the remaining pairs, numpy default_rng(20261215) draws 100 without replacement; the first
  40 drawn are DEVELOPMENT (engineering choices), the last 60 are HELD-OUT (scored once, after the
  experimental configuration is frozen).
- Same region and sensor as the seen sample: this is fresh but not independent of the D103 domain.

Run from backend/:  uv run python ../scripts/evaluation/sar_splits.py CACHE_DIR OUT_JSON
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import sar_nga_spill as nga  # noqa: E402

SPLIT_SEED, DEV, HELD = 20261215, 40, 60


def splits(names: set[str]) -> dict:
    seen, _ = nga.sample(names)
    seen = set(seen)
    pairs = []
    for name in sorted(names):
        if "/images/" in name and name.endswith(".tif"):
            mask = name.replace("/images/", "/masks/")
            if mask in names and (name, mask) not in seen:
                pairs.append((name, mask))
    order = np.random.default_rng(SPLIT_SEED).choice(len(pairs), size=DEV + HELD, replace=False)
    chosen = [pairs[i] for i in order]
    return {"seed": SPLIT_SEED, "population_unseen": len(pairs), "excluded_seen": len(seen),
            "development": chosen[:DEV], "heldout": chosen[DEV:],
            "protocol": __doc__.split("Registered")[1].split("Run from")[0].strip()}


def member(info) -> bytes:
    """Read one archive member with a single HTTP range request, checking its CRC."""
    import struct
    import urllib.request
    import zlib

    start = info.header_offset
    end = start + 30 + len(info.filename.encode()) + 4096 + info.compress_size
    for attempt in range(6):
        try:
            request = urllib.request.Request(nga.URL, headers={"Range": f"bytes={start}-{end}"})
            blob = urllib.request.urlopen(request, timeout=600).read()
            name_len, extra_len = struct.unpack("<HH", blob[26:30])
            raw = blob[30 + name_len + extra_len: 30 + name_len + extra_len + info.compress_size]
            data = raw if info.compress_type == 0 else zlib.decompress(raw, -15)
            if zlib.crc32(data) != info.CRC or len(data) != info.file_size:
                raise ValueError("crc")
            return data
        except Exception:
            if attempt == 5:
                raise
            nga.time.sleep(20 * (attempt + 1))


def main(cache: Path, out: Path) -> None:
    names = set(json.loads((cache / "archive_listing.json").read_text()))
    record = splits(names)
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(record, indent=1) + "\n")
    elif json.loads(out.read_text())["development"] != [list(p) for p in record["development"]]:
        raise SystemExit("registered splits differ from a fresh draw")
    infos = None
    for split in ("development", "heldout"):
        for image, mask in record[split]:
            for name in (image, mask):
                path = cache / name
                if path.is_file():
                    continue
                if infos is None:  # central directory once; then one range request per member
                    remote = nga.Remote(nga.URL)
                    reader = nga.io.BufferedReader(remote, 1 << 22)
                    infos = {i.filename: i for i in nga.zipfile.ZipFile(reader).infolist()}
                data = member(infos[name])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                print(split, name, len(data), flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
