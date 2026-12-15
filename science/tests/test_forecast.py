"""Forward drift (M3.3) on forcing built here: uniform current, so the drift is known."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from pyproj import Geod
from shapely.geometry import Polygon

from atlas_science.artifacts import build_forecast_artifacts
from atlas_science.forecast import forecast
from atlas_science.interfaces import ForcingField
from atlas_science.methodology import approved_config
from atlas_science.preflight import Failure
from atlas_science.transport import Cancelled

OBSERVED = datetime(2026, 1, 1, 12, tzinfo=UTC)
SLICK = Polygon([(70.00, 15.00), (70.04, 15.00), (70.04, 15.02), (70.00, 15.02)])
EAST_MS = 0.3


def field(hours_before=13, hours_after=13, half_deg=2.0, land_east=None) -> ForcingField:
    times = [OBSERVED + timedelta(hours=h) for h in range(-hours_before, hours_after + 1)]
    lats = np.arange(15 - half_deg, 15 + half_deg + 0.05, 0.1)
    lons = np.arange(70 - half_deg, 70 + half_deg + 0.05, 0.1)
    shape = (len(times), len(lats), len(lons))
    water = np.ones(shape[1:], bool)
    if land_east is not None:
        water[:, lons >= land_east] = False
    u = np.where(water[None], EAST_MS, np.nan) * np.ones(shape)
    zero = np.where(water[None], 0.0, np.nan) * np.ones(shape)
    return ForcingField(times=times, lats=lats, lons=lons, u_current=u, v_current=zero,
                        u_wind=zero, v_wind=zero, water_mask=water,
                        valid_mask=np.broadcast_to(water, shape).copy(), provenance={})


def test_drifts_forward_twelve_hours_with_the_current():
    result = forecast(field(), SLICK, OBSERVED, approved_config(), 7)

    assert result.hours == 12
    assert [t - OBSERVED for t in result.times] == [timedelta(hours=h) for h in range(13)]
    assert all(t2 > t1 for t1, t2 in zip(result.transport.times, result.transport.times[1:]))
    assert result.transport.survival[-1] == pytest.approx(1.0)
    start, end = (np.nanmean(result.transport.lon[i]) for i in (0, -1))
    east_m = Geod(ellps="WGS84").inv(start, 15.01, end, 15.01)[2]
    # 0.3 m/s for 12 h is 12.96 km; member current bias averages near zero.
    assert east_m == pytest.approx(12_960, abs=2_500)
    ninety = [next(r for r in step if r.level == 0.9) for step in result.regions]
    assert ninety[-1].area_m2 > ninety[0].area_m2  # spreading grows
    assert ninety[-1].geometry.centroid.x > ninety[0].geometry.centroid.x


def test_falls_back_to_six_hours_and_says_why():
    result = forecast(field(hours_after=8), SLICK, OBSERVED, approved_config(), 7)
    assert result.hours == 6 and len(result.times) == 7
    longer, used = result.preflights
    assert longer.horizon_hours == 12 and not longer.passed
    assert [f.code for f in longer.failures] == [Failure.TIME_COVERAGE]
    assert used.passed


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [({"hours_after": 2}, Failure.TIME_COVERAGE), ({"half_deg": 0.2}, Failure.SPATIAL_COVERAGE)],
)
def test_insufficient_forcing_is_unavailable_never_extrapolated(kwargs, code):
    result = forecast(field(**kwargs), SLICK, OBSERVED, approved_config(), 7)
    assert not result.available and result.transport is None
    assert all(code in {f.code for f in r.failures} for r in result.preflights)

    files = build_forecast_artifacts(result, {"run_id": "test"})
    assert set(files) == {"forecast.json"}
    document = json.loads(files["forecast.json"])
    assert document["status"] == "UNAVAILABLE" and document["slices"] == []
    assert document["attempts"][0]["failures"][0]["message"]


def test_particles_reaching_land_are_lost_and_reported():
    result = forecast(field(land_east=70.1), SLICK, OBSERVED, approved_config(), 7)
    assert result.available
    assert result.transport.survival[-1] < 0.5
    document = json.loads(build_forecast_artifacts(result, {})["forecast.json"])
    assert document["slices"][-1]["quality"] in ("degraded", "invalid")


def test_repeats_exactly_and_honours_cancellation():
    one = build_forecast_artifacts(forecast(field(), SLICK, OBSERVED, approved_config(), 7), {})
    two = build_forecast_artifacts(forecast(field(), SLICK, OBSERVED, approved_config(), 7), {})
    assert one == two
    assert json.loads(one["forecast.json"])["kind"] == "retrospective_simulation"
    with pytest.raises(Cancelled):
        forecast(field(), SLICK, OBSERVED, approved_config(), 7, should_cancel=lambda: True)
