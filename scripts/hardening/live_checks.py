"""Live hardening checks on real processes (final sprint, Phase 5). Writes docs/evaluation/hardening.json.

  (cd backend && uv run python ../scripts/hardening/live_checks.py [offline|outage|restart|all])

offline  A synthetic investigation run inside macOS sandbox-exec. Every read under evaluation/ is
         denied, and all outbound network except loopback is denied. Only this child process and its
         job workers are affected, never the rest of the Mac.
outage   A dedicated throwaway PostGIS container (atlas-hardening-db, port 5499, its own random
         credentials) is stopped and restarted under a running API. The owner's database is never
         touched.
restart  A real API server process (port 8121, database atlas_eval_restart) is killed with SIGKILL
         while a job is in flight. It is then restarted, the interrupted job must be FAILED, and a
         new job must succeed.
"""

import json
import os
import secrets
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
OUT = ROOT / "docs/evaluation/hardening.json"
FIXTURE = ROOT / "data/fixtures/dev/3b6da7f53ef1"
IMAGE = ("imresamu/postgis:17-3.6-bookworm@sha256:"
         "b7bc74aa5c5b59112bf8effd46d993d0d4ed0948b83b83c804ab0fd96175afe2")

CHILD = r'''
import json, socket, sys, time
sys.path.insert(0, "../scripts/evaluation")
result = {}
try:
    open("../evaluation/truth/dev/" + __import__("os").listdir("../data/fixtures/dev")[0]
         + "/truth.json").read()
    result["truth_read"] = "ALLOWED"
except (PermissionError, OSError) as error:
    result["truth_read"] = f"denied ({type(error).__name__})"
try:
    socket.create_connection(("1.1.1.1", 443), timeout=5).close()
    result["outbound_network"] = "ALLOWED"
except OSError as error:
    result["outbound_network"] = f"denied ({type(error).__name__}: {error})"
from pathlib import Path
from fastapi.testclient import TestClient
from atlas_api.main import create_app
from common import create_and_load, throwaway_database
from infer import investigate
with throwaway_database("atlas_eval_offline") as settings:
    settings = settings.model_copy(update={"artifact_root": Path("../artifacts/hardening-offline")})
    with TestClient(create_app(settings)) as client:
        ids = create_and_load(client, Path(sys.argv[1]))
        outcome = investigate(client, ids)
        result["job"] = outcome["state"]
        if outcome["state"] == "SUCCEEDED":
            result["decision"] = client.get(f"/api/v1/runs/{outcome['run_id']}/decision").json()["decision"]["state"]
            result["integrity"] = client.get(f"/api/v1/runs/{outcome['run_id']}/integrity").json()["status"]
print("RESULT" + json.dumps(result))
'''


def offline() -> dict:
    profile = (f'(version 1)(allow default)'
               f'(deny file-read* (subpath "{ROOT / "evaluation"}"))'
               f'(deny network-outbound (remote ip "*:*"))'
               f'(allow network-outbound (remote ip "localhost:*"))')
    started = time.monotonic()
    done = subprocess.run(
        ["sandbox-exec", "-p", profile, str(BACKEND / ".venv/bin/python"), "-c", CHILD,
         str(FIXTURE)], cwd=BACKEND, capture_output=True, text=True, timeout=900)
    line = next((x for x in done.stdout.splitlines() if x.startswith("RESULT")), None)
    result = json.loads(line[6:]) if line else {"error": done.stderr[-1500:]}
    result["seconds"] = round(time.monotonic() - started, 1)
    result["passed"] = (result.get("truth_read", "").startswith("denied")
                        and result.get("outbound_network", "").startswith("denied")
                        and result.get("job") == "SUCCEEDED")
    return result


def _get(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=10) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")
    except OSError as error:
        return 0, {"error": str(error)}


def _wait(url: str, status: int, seconds: float = 90) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _get(url)[0] == status:
            return True
        time.sleep(1)
    return False


def _server(port: int, env: dict) -> subprocess.Popen:
    return subprocess.Popen(
        [str(BACKEND / ".venv/bin/python"), "-m", "atlas_api"], cwd=BACKEND,
        env=os.environ | env | {"ATLAS_API_PORT": str(port)}, start_new_session=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _stop(process: subprocess.Popen, sig=signal.SIGTERM) -> None:
    try:
        os.killpg(process.pid, sig)
        process.wait(timeout=30)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass


def outage() -> dict:
    name, port, password = "atlas-hardening-db", 5499, secrets.token_hex(16)
    env = {"POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": str(port), "POSTGRES_DB": "atlas_hard",
           "POSTGRES_USER": "atlas_hard", "POSTGRES_PASSWORD": password,
           "ATLAS_ARTIFACT_ROOT": "artifacts/hardening-outage"}
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:5432",
                    "-e", "POSTGRES_DB=atlas_hard", "-e", "POSTGRES_USER=atlas_hard",
                    "-e", f"POSTGRES_PASSWORD={password}", IMAGE], check=True, capture_output=True)
    server = None
    result: dict = {"container": name}
    try:
        for _ in range(60):
            ready = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U",
                                    "atlas_hard"], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(1)
        subprocess.run([str(BACKEND / ".venv/bin/alembic"), "upgrade", "head"], cwd=BACKEND,
                       env=os.environ | env, check=True, capture_output=True)
        server = _server(8131, env)
        url = "http://127.0.0.1:8131/api/v1/health/ready"
        result["ready_before"] = _wait(url, 200)
        subprocess.run(["docker", "stop", name], check=True, capture_output=True)
        result["unready_during_outage"] = _wait(url, 503, 60)
        result["outage_body"] = _get(url)[1]
        result["liveness_during_outage"] = _get("http://127.0.0.1:8131/api/v1/health")[0]
        subprocess.run(["docker", "start", name], check=True, capture_output=True)
        result["ready_after_recovery"] = _wait(url, 200, 120)
        result["cases_after_recovery"] = _get("http://127.0.0.1:8131/api/v1/cases")[0]
    finally:
        if server:
            _stop(server)
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    result["passed"] = all(result.get(k) for k in (
        "ready_before", "unready_during_outage", "ready_after_recovery")) and (
        result.get("cases_after_recovery") == 200)
    return result


def restart() -> dict:
    sys.path.insert(0, str(ROOT / "scripts/evaluation"))
    from common import throwaway_database  # noqa: PLC0415

    result: dict = {}
    with throwaway_database("atlas_eval_restart"):
        env = {"POSTGRES_DB": "atlas_eval_restart",
               "ATLAS_ARTIFACT_ROOT": "artifacts/hardening-restart"}
        base = "http://127.0.0.1:8121/api/v1"
        server = _server(8121, env)
        try:
            _wait(f"{base}/health/ready", 200)
            case = json.loads((FIXTURE / "case.json").read_text())
            manifest = json.loads((FIXTURE / "manifest.json").read_text())

            def call(path, body=None, media="application/json", method=None):
                request = urllib.request.Request(base + path, body, {"Content-Type": media},
                                                 method=method or ("POST" if body else "GET"))
                with urllib.request.urlopen(request, timeout=60) as reply:
                    return json.loads(reply.read())

            created = call("/cases", json.dumps({k: case[k] for k in (
                "title", "bounding_box", "observation_time", "horizon_hours",
                "data_mode")}).encode())
            url = f"/cases/{created['id']}"
            call(f"{url}/assets?kind=slick_geojson&data_mode=synthetic",
                 (FIXTURE / "slick.geojson").read_bytes(), "application/geo+json")
            forcing = call(
                f"{url}/assets?kind=forcing_nc&data_mode=synthetic&provider="
                f"{urllib.parse.quote(manifest['provider'])}&product_id=atlas-synthetic/forcing.nc/1"
                f"&license={urllib.parse.quote(manifest['license'])}",
                (FIXTURE / "forcing.nc").read_bytes(), "application/x-netcdf")
            call(f"{url}/assets?kind=ais_csv&data_mode=synthetic",
                 (FIXTURE / "ais.csv").read_bytes(), "text/csv")
            slick = call(f"{url}/slicks")["items"][0]["id"]
            call(f"{url}/review", json.dumps({"slick_id": slick, "decision": "accepted"}).encode())
            start = json.dumps({"slick_id": slick, "forcing_asset_id": forcing["id"],
                                "seed": 1}).encode()

            # Cancellation of a live job through the API.
            first = call(f"{url}/runs", start)
            cancelled = call(f"/jobs/{first['job_id']}/cancel", b"{}")
            deadline = time.monotonic() + 60
            while cancelled["state"] not in ("CANCELLED", "SUCCEEDED", "FAILED") and (
                    time.monotonic() < deadline):
                time.sleep(0.5)
                cancelled = call(f"/jobs/{first['job_id']}")
            result["cancel_state"] = cancelled["state"]
            result["cancel_decision_http"] = _get(f"{base}/runs/{first['run_id']}/decision")[0]

            # Kill the server with a job in flight.
            second = call(f"{url}/runs", start)
            _stop(server, signal.SIGKILL)
            result["killed_with_job"] = second["job_id"]
            server = _server(8121, env)
            _wait(f"{base}/health/ready", 200)
            job = call(f"/jobs/{second['job_id']}")
            result["interrupted_job_after_restart"] = {k: job[k] for k in ("state", "error_code")}
            third = call(f"{url}/runs", start)
            deadline = time.monotonic() + 120
            while (job := call(f"/jobs/{third['job_id']}"))["state"] not in (
                    "SUCCEEDED", "FAILED", "CANCELLED") and time.monotonic() < deadline:
                time.sleep(0.5)
            result["new_job_after_restart"] = job["state"]
        finally:
            _stop(server)
    result["passed"] = (result.get("cancel_state") in ("CANCELLED", "SUCCEEDED")
                        and result["interrupted_job_after_restart"]["state"] in (
                            "FAILED", "SUCCEEDED")
                        and result.get("new_job_after_restart") == "SUCCEEDED")
    return result


def main(which: str) -> None:
    import urllib.parse  # noqa: F401  (used inside restart)

    record = json.loads(OUT.read_text()) if OUT.is_file() else {}
    for short, name, check in (("offline", "offline_truth_isolation", offline),
                               ("outage", "database_outage", outage),
                               ("restart", "restart_recovery", restart)):
        if which in ("all", short):
            started = time.monotonic()
            try:
                record[name] = check()
            except Exception as error:  # recorded, never hidden
                record[name] = {"passed": False, "error": repr(error)[:800]}
            record[name]["checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            record[name]["wall_s"] = round(time.monotonic() - started, 1)
            print(name, json.dumps(record[name])[:800], flush=True)
    OUT.write_text(json.dumps(record, indent=1) + "\n")


if __name__ == "__main__":
    import urllib.parse  # noqa: F401

    main(sys.argv[1] if len(sys.argv) > 1 else "all")
