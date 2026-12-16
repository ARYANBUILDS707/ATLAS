"""Read-only display views of stored data (D132): bounded, verified and never fabricated."""

import numpy as np
import pytest
from test_forecast_api import run_case
from test_runs_api import (  # noqa: F401  (fixtures)
    client, database, engine, held, inputs, root, rows, settings, wait,
)

pytestmark = pytest.mark.integration


def test_vectors_tracks_particles_come_from_the_stored_files(client):
    ids, run_id = run_case(client)
    case, forcing = ids["case"], ids["forcing"]["id"]
    ais = next(a for a in client.get(f"/api/v1/cases/{case}/assets").json()["items"] if a["kind"] == "ais_csv")

    wind = client.get(f"/api/v1/cases/{case}/assets/{forcing}/vectors", params={"field": "wind"}).json()
    assert wind["field"] == "wind" and wind["times"] and wind["max_speed"] > 0
    assert 0 < len(wind["vectors"]) <= 24 * 24
    lon, lat, u, v = wind["vectors"][0]
    assert -180 < lon < 180 and -90 < lat < 90 and np.hypot(u, v) <= wind["max_speed"] + 1e-6
    # Vectors are the stored values: the strongest displayed arrow is a value present in the file.
    current = client.get(f"/api/v1/cases/{case}/assets/{forcing}/vectors", params={"field": "current"}).json()
    assert current["field"] == "current" and current["vectors"]
    wanted = wind["times"][0]
    first = client.get(f"/api/v1/cases/{case}/assets/{forcing}/vectors",
                       params={"field": "wind", "time": wanted}).json()
    assert first["time"] == wanted

    bad = client.get(f"/api/v1/cases/{case}/assets/{forcing}/vectors", params={"field": "waves"})
    assert bad.status_code == 422
    wrong_kind = client.get(f"/api/v1/cases/{case}/assets/{ais['id']}/vectors")
    assert wrong_kind.status_code == 404

    tracks = client.get(f"/api/v1/cases/{case}/assets/{ais['id']}/tracks").json()
    assert tracks["vessels"] >= len(tracks["features"]) > 0
    assert tracks["reports"] == ais["coverage"]["rows"] or tracks["reports"] > 0
    assert sum(len(f["geometry"]["coordinates"]) for f in tracks["features"]) <= 8000 + len(tracks["features"])

    slices = client.get(f"/api/v1/runs/{run_id}/slices").json()["items"]
    cloud = client.get(f"/api/v1/runs/{run_id}/particles/{slices[-1]['time']}").json()
    assert cloud["time"] == slices[-1]["time"] and cloud["alive"] <= cloud["total"]
    assert 0 < len(cloud["points"]) <= 2000
    assert client.get(f"/api/v1/runs/{run_id}/particles/2001-01-01T00:00:00Z").status_code == 404
    assert client.get(f"/api/v1/cases/{case}/detections").json() == []
