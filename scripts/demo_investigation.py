"""Run one synthetic fixture through a live ATLAS API: intake, review, job, decision.

    python3 scripts/demo_investigation.py data/fixtures/dev/3b6da7f53ef1

Uses only the standard library. The API must be running. Creates a new case every time.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def call(base: str, path: str, data=None, content_type="application/json"):
    if isinstance(data, dict):
        data = json.dumps(data).encode()
    request = urllib.request.Request(
        base + path, data=data, headers={} if data is None else {"Content-Type": content_type})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"{path}: {error.code} {error.read().decode()}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--api", default="http://127.0.0.1:8001/api/v1")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--title")
    args = parser.parse_args()
    case = json.loads((args.fixture / "case.json").read_text())
    base = args.api

    created = call(base, "/cases", {
        "title": args.title or f"Synthetic demo {args.fixture.name}",
        "data_mode": case["data_mode"], "observation_time": case["observation_time"],
        "horizon_hours": case["horizon_hours"], "bounding_box": case["bounding_box"],
    })
    path = f"/cases/{created['id']}"
    provenance = "data_mode=synthetic&provider=atlas-synthetic&license=synthetic"
    slick = call(base, f"{path}/assets?kind=slick_geojson&{provenance}",
                 (args.fixture / "slick.geojson").read_bytes(), "application/geo+json")
    forcing = call(base, f"{path}/assets?kind=forcing_nc&{provenance}&product_id=forcing",
                   (args.fixture / "forcing.nc").read_bytes(), "application/x-netcdf")
    call(base, f"{path}/assets?kind=ais_csv&{provenance}", (args.fixture / "ais.csv").read_bytes(),
         "text/csv")
    call(base, f"{path}/review", {"slick_id": slick["id"], "decision": "accepted",
                                  "notes": "demo script review of synthetic data"})
    accepted = call(base, f"{path}/runs", {
        "slick_id": slick["id"], "forcing_asset_id": forcing["id"], "seed": args.seed})

    started = time.monotonic()
    while True:
        job = call(base, f"/jobs/{accepted['job_id']}")
        if job["state"] not in ("QUEUED", "RUNNING"):
            break
        time.sleep(0.5)
    run = call(base, f"/runs/{accepted['run_id']}")
    print(json.dumps({
        "case_id": created["id"], "run_id": run["id"], "job_state": job["state"],
        "error_code": job["error_code"], "seconds_waited": round(time.monotonic() - started, 1),
        "counters": job["counters"], "decision": run["decision"],
        "scientific_validation": run["validation"]["scientific_validation"],
        "mvp_acceptance": run["validation"]["mvp_acceptance"],
        "artifacts": [a["name"] for a in run["artifacts"]],
    }, indent=1))
    return 0 if job["state"] == "SUCCEEDED" else 1


if __name__ == "__main__":
    sys.exit(main())
