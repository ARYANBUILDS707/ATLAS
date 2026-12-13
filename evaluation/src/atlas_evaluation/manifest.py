"""Public manifest for the investigation inputs, and integrity checks.

The manifest holds no seed, family or release information: a seed plus this code would rebuild the
truth. A SHA-256 match shows integrity against a trusted manifest, not authenticity.
"""

import hashlib
import json
from pathlib import Path

from atlas_evaluation import forcing
from atlas_evaluation.families import GENERATOR_VERSION, Case, json_bytes

MEDIA_TYPES = {
    "case.json": "application/json",
    "slick.geojson": "application/geo+json",
    "forcing.nc": "application/x-netcdf",
    "ais.csv": "text/csv",
}
UNITS = {
    "forcing.nc": {"velocity": "m/s", "coordinates": "degrees (WGS84)", "time": "UTC"},
    "ais.csv": {"sog_knots": "knots", "cog_degrees": "degrees clockwise from north",
                "coordinates": "degrees (WGS84)", "timestamp": "UTC"},
    "slick.geojson": {"coordinates": "degrees (WGS84), lon then lat"},
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_bytes(case: Case) -> bytes:
    meta = json.loads(case.files["case.json"])
    return json_bytes({
        "case_id": str(case.case_id),
        "data_mode": "synthetic",
        "provider": "atlas-synthetic",
        "generator": {"name": "atlas-evaluation", "version": GENERATOR_VERSION},
        "license": "synthetic data; no third-party rights",
        "coverage": {"observation_time": meta["observation_time"],
                     "bounding_box": meta["bounding_box"]},
        "units": UNITS,
        "generation_parameters": {
            "forcing_grid_spacing_degrees": forcing.SPACING_DEG,
            "forcing_cadence_seconds": forcing.CADENCE_S,
            "ais_report_interval_seconds": [120, 360],
            "crs": "EPSG:4326",
        },
        "files": [
            {"name": name, "sha256": sha256(data), "bytes": len(data),
             "media_type": MEDIA_TYPES[name], "product_id": f"atlas-synthetic/{name}/1",
             "transforms": []}
            for name, data in sorted(case.files.items())
        ],
    })


def check_directory(folder: Path) -> list[str]:
    """Problems found comparing a case folder with its manifest. Empty means intact."""
    manifest = folder / "manifest.json"
    if not manifest.is_file():
        return [f"{folder.name}: manifest.json is missing"]
    listed = {item["name"]: item for item in json.loads(manifest.read_bytes())["files"]}
    problems = []
    present = {path.name for path in folder.iterdir()} - {"manifest.json"}
    for name in sorted(present - set(listed)):
        problems.append(f"{folder.name}: {name} is not listed")
    for name, item in sorted(listed.items()):
        path = folder / name
        if not path.is_file():
            problems.append(f"{folder.name}: {name} is missing")
        elif sha256(path.read_bytes()) != item["sha256"] or path.stat().st_size != item["bytes"]:
            problems.append(f"{folder.name}: {name} does not match the manifest")
    return problems
