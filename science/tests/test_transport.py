"""The midpoint solver against closed-form references and code-built hazards."""

import math
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest
from conftest import WHEN, field_of
from pyproj import Geod, Transformer
from shapely.geometry import box

from atlas_science.config import ScientificConfig
from atlas_science.coordinates import displace
from atlas_science.interfaces import MemberEnsemble, Particles
from atlas_science.preflight import PreflightFailed, clear
from atlas_science.transport import Cancelled, LossReason, MidpointDriftModel, simulate
from atlas_science.uncertainty import noise_generator, sample_members

GEOD = Geod(ellps="WGS84")
ECEF = Transformer.from_crs("EPSG:4979", "EPSG:4978", always_xy=True)
E = math.sqrt(GEOD.es)
T12 = 12 * 3600
LON0 = 72.0


def constant(u, v, wind=(0.0, 0.0)):
    values = {"u_current": u, "v_current": v, "u_wind": wind[0], "v_wind": wind[1]}
    return lambda name, t, lat, lon: np.full(t.shape, values[name])


@pytest.fixture
def make(config_data):
    """A clearance for a code-built field around (72, latitude)."""

    def build(values=None, latitude=15.0, half_lat=2.0, half_lon=2.0, step=600, **field):
        config_data["transport"]["integration_step_s"] = step
        config = ScientificConfig.model_validate(config_data)
        lats = np.round(latitude + np.arange(-half_lat, half_lat + 0.01, 0.1), 4)
        lons = np.round(LON0 + np.arange(-half_lon, half_lon + 0.01, 0.1), 4)
        forcing = field_of(lats=lats, lons=lons, values=values or constant(0.0, 0.0), **field)
        slick = box(LON0 - 0.01, latitude - 0.01, LON0 + 0.01, latitude + 0.01)
        return clear(forcing, slick, WHEN, config)

    return build


def members(count=1, windage=0.0, bias_u=0.0, bias_v=0.0, k=0.0) -> MemberEnsemble:
    return MemberEnsemble(*(np.full(count, float(v)) for v in (windage, bias_u, bias_v, k)))


def particles(lon=(LON0,), lat=(15.0,), member=None, weight=None) -> Particles:
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    return Particles(
        lon, lat,
        np.zeros(lon.size, int) if member is None else np.asarray(member),
        np.ones(lon.size) / lon.size if weight is None else np.asarray(weight, float),
    )


def run(clearance, start_particles=None, ensemble=None, hours=12.0, backward=False, seed=1,
        **options):
    """Forward runs end at the observation; backward runs start there."""
    early = WHEN - timedelta(hours=hours)
    start, end = (WHEN, early) if backward else (early, WHEN)
    return simulate(
        clearance, start_particles or particles(), ensemble or members(), start, end,
        seed=seed, **options,
    )


def rhumb(lon0, lat0, u, v, seconds):
    """Constant east/north velocity on WGS84, in closed form."""
    lat1 = GEOD.fwd(lon0, lat0, 0.0, v * seconds)[1]
    if v == 0:
        x, y, _ = ECEF.transform(lon0, lat0, 0.0)
        return lon0 + math.degrees(u * seconds / math.hypot(x, y)), lat0

    def isometric(lat):
        s = math.sin(math.radians(lat))
        return math.atanh(s) - E * math.atanh(E * s)

    return lon0 + math.degrees(u / v * (isometric(lat1) - isometric(lat0))), lat1


def error_m(result, lon, lat, particle=0) -> float:
    return GEOD.inv(result.last_lon[particle], result.last_lat[particle], lon, lat)[2]


# Stationary and analytical accuracy (AC03)


def test_zero_velocity_and_zero_diffusivity_stay_exactly_put(make):
    for backward in (False, True):
        result = run(make(), backward=backward)
        assert np.all(result.lon == LON0) and np.all(result.lat == 15.0)
        assert np.all(result.survival == 1)


@pytest.mark.parametrize("latitude", [0.0, 15.0, -45.0, 60.0])
@pytest.mark.parametrize(("u", "v"), [(1.5, 0.0), (0.0, 1.0), (1.2, 0.9), (-1.0, -1.0)])
@pytest.mark.parametrize("backward", [False, True])
def test_ac03_constant_velocity_over_12_hours(make, latitude, u, v, backward):
    clearance = make(constant(u, v), latitude=latitude, half_lon=4.0)
    result = run(clearance, particles(lat=[latitude]), backward=backward)
    sign = -1 if backward else 1
    expected = rhumb(LON0, latitude, u, v, sign * T12)
    assert result.alive.all()
    assert error_m(result, *expected) <= 10.0


def test_ac03_error_is_far_below_the_limit_at_the_hardest_case(make, record_property):
    clearance = make(constant(2.0, 0.0), latitude=60.0, half_lon=5.0)
    error = error_m(run(clearance, particles(lat=[60.0])), *rhumb(LON0, 60.0, 2.0, 0.0, T12))
    record_property("error_m", error)
    assert error < 0.5


def test_without_the_heading_correction_ac03_would_fail():
    lon, lat = np.array([LON0]), np.array([60.0])
    for _ in range(72):  # a plain geodesic step due east
        lon, lat, _ = GEOD.fwd(lon, lat, np.array([90.0]), np.array([1200.0]))
    expected = rhumb(LON0, 60.0, 2.0, 0.0, T12)
    assert GEOD.inv(lon[0], lat[0], *expected)[2] > 10


def test_east_and_north_keep_their_directions(make):
    east = run(make(constant(0.5, 0.0)))
    north = run(make(constant(0.0, 0.5)))
    assert east.last_lon[0] > LON0 and east.last_lat[0] == pytest.approx(15.0, abs=1e-9)
    assert north.last_lat[0] > 15.0 and north.last_lon[0] == pytest.approx(LON0, abs=1e-9)
    back = run(make(constant(0.5, 0.0)), backward=True)
    assert back.last_lon[0] < LON0


def test_current_windage_and_bias_add(make):
    clearance = make(constant(0.2, 0.1, wind=(6.0, -3.0)))
    result = run(clearance, ensemble=members(windage=0.03, bias_u=0.05, bias_v=-0.02))
    u, v = 0.2 + 0.03 * 6.0 + 0.05, 0.1 + 0.03 * -3.0 - 0.02
    assert error_m(result, *rhumb(LON0, 15.0, u, v, T12)) < 0.1


@pytest.mark.parametrize("backward", [False, True])
def test_velocity_changing_in_time_is_integrated_exactly(make, backward):
    start_hours = -14.0

    def accelerating(name, t, lat, lon):
        hours = (t - WHEN.timestamp()) / 3600 - start_hours
        return 0.1 + 0.05 * hours if name == "v_current" else np.zeros(t.shape)

    result = run(make(accelerating), backward=backward)
    # v(h) = 0.1 + 0.05 * (h + 14), h hours from the observation: integral over [-12, 0].
    distance = (0.1 + 0.05 * 14) * T12 - 0.05 * T12**2 / (2 * 3600)
    expected = GEOD.fwd(LON0, 15.0, 0.0, -distance if backward else distance)[1]
    assert error_m(result, LON0, expected) < 0.01


def rotating(name, t, lat, lon):
    """Solid-body rotation, capped well outside the test orbit so that preflight can pass."""
    omega = 2 * math.pi / (24 * 3600)
    if name == "u_current":
        return -omega * np.clip(lat - 15.0, -0.4, 0.4) * 110_700
    if name == "v_current":
        return omega * np.clip(lon - LON0, -0.4, 0.4) * 107_550
    return np.zeros(t.shape)


def rotating_end(make, step):
    result = run(make(rotating, step=step, half_lat=2.5, half_lon=2.5),
                 particles(lon=[LON0 + 0.25]))
    return result.last_lon[0], result.last_lat[0]


def test_midpoint_is_second_order_in_a_spatially_varying_field(make):
    reference = rotating_end(make, 37.5)
    errors = [GEOD.inv(*rotating_end(make, step), *reference)[2] for step in (1200, 600, 300)]
    assert 3.3 < errors[0] / errors[1] < 4.7 and 3.3 < errors[1] / errors[2] < 4.7


def test_600_and_300_second_runs_agree(make):
    coarse, fine = rotating_end(make, 600), rotating_end(make, 300)
    assert 0 < GEOD.inv(*coarse, *fine)[2] < 200


def test_every_step_is_saved_and_the_last_partial_step_does_not_overshoot(make):
    result = run(make(constant(0.5, 0.0)), hours=65 / 60)
    offsets = [(t - result.times[0]).total_seconds() for t in result.times]
    assert offsets == [0, 600, 1200, 1800, 2400, 3000, 3600, 3900]
    assert result.times[-1] == WHEN and result.lon.shape == (8, 1)
    assert error_m(result, *rhumb(LON0, 15.0, 0.5, 0.0, 3900)) < 0.01
    back = run(make(constant(0.5, 0.0)), hours=65 / 60, backward=True)
    assert back.times[0] == WHEN and back.times[-1] == WHEN - timedelta(minutes=65)
    assert back.dt_s == -600


# Randomness


def test_same_seed_repeats_exactly_and_other_seeds_differ(make):
    clearance, ensemble = make(constant(0.1, 0.1)), members(2, k=5)
    swarm = particles(lon=[LON0] * 50, lat=[15.0] * 50, member=np.arange(50) % 2)
    first = run(clearance, swarm, ensemble, seed=7)
    again = run(clearance, swarm, ensemble, seed=7)
    assert np.array_equal(first.lon, again.lon) and np.array_equal(first.lat, again.lat)
    assert not np.array_equal(first.lon, run(clearance, swarm, ensemble, seed=8).lon)


def test_adding_members_or_losing_particles_leaves_other_draws_unchanged(make):
    clearance = make(constant(0, 0, wind=(80.0, 0.0)), land=lambda la, lo: lo > 73.55)
    two = particles(lon=[LON0] * 6, lat=[15.0] * 6, member=[0, 1] * 3)
    reference = run(clearance, two, members(2, k=5))
    three = particles(lon=[LON0] * 9, lat=[15.0] * 9, member=[0, 1] * 3 + [2] * 3)
    assert np.array_equal(run(clearance, three, members(3, k=5)).lon[:, :6], reference.lon)

    on_land = particles(lon=[LON0, 73.54, LON0, LON0, LON0, LON0], lat=[15.0] * 6,
                        member=[0, 1] * 3)
    with_loss = run(clearance, on_land, members(2, k=5))
    others = [0, 2, 3, 4, 5]
    np.testing.assert_array_equal(with_loss.lon[:, others], reference.lon[:, others])


@pytest.mark.parametrize("step", [600, 300])
def test_spreading_variance_is_two_k_t(make, step):
    count = 20_000
    swarm = particles(lon=[LON0] * count, lat=[15.0] * count)
    result = run(make(step=step), swarm, members(k=5.0), seed=3)
    azimuth, _, distance = GEOD.inv(np.full(count, LON0), np.full(count, 15.0),
                                    result.last_lon, result.last_lat)
    east = distance * np.sin(np.radians(azimuth))
    north = distance * np.cos(np.radians(azimuth))
    expected = 2 * 5.0 * T12
    for component in (east, north):
        assert component.var() == pytest.approx(expected, rel=0.03)
        assert abs(component.mean()) < 4 * math.sqrt(expected / count)
    assert abs(np.corrcoef(east, north)[0, 1]) < 0.03


def test_backward_spreading_still_spreads(make):
    swarm = particles(lon=[LON0] * 500, lat=[15.0] * 500)
    result = run(make(), swarm, members(k=5.0), backward=True)
    assert np.std(result.last_lon) > 0.005


def test_member_parameters_follow_the_configured_distributions(config_data):
    config = ScientificConfig.model_validate(config_data)
    ensemble = sample_members(config, seed=5, count=4000)
    assert 0.01 <= ensemble.windage.min() and ensemble.windage.max() <= 0.04
    assert ensemble.windage.mean() == pytest.approx(0.025, abs=0.0005)
    assert 1 <= ensemble.diffusivity_m2_s.min() and ensemble.diffusivity_m2_s.max() <= 10
    assert ensemble.diffusivity_m2_s.mean() == pytest.approx(5.5, abs=0.15)
    for bias in (ensemble.bias_u, ensemble.bias_v):
        assert np.abs(bias).max() <= 0.30
        # Standard deviation of normal(0, 0.1) truncated at three sigma.
        assert bias.std() == pytest.approx(0.0986, abs=0.003)
        assert bias.mean() == pytest.approx(0, abs=0.005)
    assert abs(np.corrcoef(ensemble.bias_u, ensemble.bias_v)[0, 1]) < 0.05
    few = sample_members(config, seed=5, count=10)
    assert np.array_equal(few.windage, ensemble.windage[:10])  # depends only on (seed, member)
    assert not np.array_equal(sample_members(config, 6, 10).windage, few.windage)


def test_truncation_bound_is_respected_when_it_is_tight(config_data):
    config_data["transport"].update(current_bias_sigma_ms=1.0, current_bias_bound_ms=0.1)
    ensemble = sample_members(ScientificConfig.model_validate(config_data), 1, 2000)
    assert np.abs(ensemble.bias_u).max() <= 0.1
    assert np.abs(ensemble.bias_u).std() > 0.02  # not piled up on the bound
    assert np.mean(np.abs(ensemble.bias_u) > 0.0999) < 0.01


def test_disabled_uncertainty_gives_fixed_members(config_data):
    config_data["transport"].update(windage_min=0.02, windage_max=0.02, current_bias_sigma_ms=0,
                                    diffusivity_min_m2_s=0, diffusivity_max_m2_s=0)
    ensemble = sample_members(ScientificConfig.model_validate(config_data), 1, 3)
    assert list(ensemble.windage) == [0.02] * 3
    assert not ensemble.bias_u.any() and not ensemble.diffusivity_m2_s.any()


def test_member_bias_persists_for_the_whole_run(make):
    ensemble = MemberEnsemble(np.zeros(2), np.array([0.2, -0.1]), np.zeros(2), np.zeros(2))
    result = run(make(), particles(lon=[LON0] * 2, lat=[15.0] * 2, member=[0, 1]), ensemble)
    for particle, bias in enumerate((0.2, -0.1)):
        steps = np.diff(result.lon[:, particle])
        np.testing.assert_allclose(steps, steps[0], rtol=1e-6)
        assert error_m(result, *rhumb(LON0, 15.0, bias, 0.0, T12), particle) < 0.1


# Losses


def test_land_crossing_is_lost_frozen_and_never_revived(make):
    # East for six hours, then west again: a resurrected particle would come back.
    def reversing(name, t, lat, lon):
        hours = (t - WHEN.timestamp()) / 3600
        return np.where(hours < -6, 1.0, -1.0) if name == "u_current" else np.zeros(t.shape)

    clearance = make(reversing, land=lambda la, lo: lo > 72.15)
    result = run(clearance)
    assert result.reason[0] == LossReason.LAND_CROSSING
    lost_index = int(np.argmin(result.alive[:, 0]))
    assert lost_index > 0 and not result.alive[lost_index:, 0].any()
    assert np.isnan(result.lon[lost_index:, 0]).all()
    assert result.last_lon[0] == result.lon[lost_index - 1, 0] <= 72.1 + 1e-9
    assert result.lost_at_s[0] == result.times[lost_index].timestamp()


def test_a_particle_starting_on_land_is_lost_at_the_start(make):
    # Missing data at a start position cannot occur here: preflight blocks it inside the domain.
    clearance = make(constant(0, 0, wind=(40.0, 0.0)), land=lambda la, lo: lo > 72.75)
    result = run(clearance, particles(lon=[LON0, 72.82], lat=[15.0] * 2))
    assert list(result.reason) == [LossReason.NONE, LossReason.LAND]
    assert not result.alive[:, 1].any() and result.lost_at_s[1] == result.times[0].timestamp()
    assert np.isnan(result.lost_at_s[0])


def test_drifting_into_missing_data_beyond_the_domain(make):
    clearance = make(constant(1.0, 0.0), missing=lambda t, la, lo: lo > 72.95)
    result = run(clearance, particles(lon=[72.6]))
    assert result.reason[0] == LossReason.MISSING and result.last_lon[0] <= 72.9 + 1e-9


def test_drifting_out_of_the_grid(make):
    edge = make(constant(1.0, 0.0, wind=(10.0, 0.0)), half_lon=1.0)
    result = run(edge, particles(lon=[72.85]))
    assert result.reason[0] == LossReason.OUTSIDE_SPACE and result.last_lon[0] <= 73.0
    assert result.survival[-1] == 0


def test_stochastic_displacement_can_cause_a_loss(make):
    clearance = make(constant(0, 0, wind=(40.0, 0.0)), land=lambda la, lo: lo > 72.75)
    swarm = particles(lon=[72.699] * 400, lat=[15.0] * 400)
    result = run(clearance, swarm, members(k=10.0))
    assert (result.reason == LossReason.LAND_CROSSING).sum() > 50


def step_once(field, lon, dt_s, time=WHEN - timedelta(hours=6), lat=15.0):
    """One midpoint step of a single particle, bypassing preflight (which would block these)."""
    one = np.ones(1)
    velocity = np.array([[1.0], [0.0], [0.0], [0.0]])
    return MidpointDriftModel().step(
        field, one * lon, one * lat, velocity, time.timestamp(), dt_s, one * 0, one * 0, one * 0,
        one * 0, np.zeros((2, 1)),
    )


def test_an_invalid_midpoint_is_rejected_even_when_the_endpoint_is_valid():
    hole = field_of(values=constant(1.0, 0.0),
                    missing=lambda t, la, lo: np.isclose(lo, 72.2) | np.isclose(lo, 72.3))
    result = step_once(hole, 72.05, 10 * 3600)  # midpoint inside the hole, endpoint beyond it
    assert result.reason[0] == LossReason.MISSING


@pytest.mark.parametrize(
    ("hours", "dt", "expected"),
    [([-14, -13, -4, -3, -2, -1, 0, 1], 600, LossReason.TIME_GAP),
     (list(range(-6, 2)), 600, LossReason.OUTSIDE_TIME)],
)
def test_unsupported_times_are_losses(hours, dt, expected):
    result = step_once(field_of(hours=hours), 72.0, dt, time=WHEN - timedelta(hours=8))
    assert result.reason[0] == expected


def test_weights_and_loss_accounting(make):
    clearance = make(constant(1.0, 0.0, wind=(10.0, 0.0)), half_lon=1.0)
    swarm = particles(lon=[72.85, 71.2, 72.85, 71.2], lat=[15.0] * 4, member=[0, 0, 1, 1],
                      weight=[0.1, 0.2, 0.3, 0.4])
    result = run(clearance, swarm, members(2))
    assert result.weight.tolist() == [0.1, 0.2, 0.3, 0.4]  # never renormalized
    assert result.survival[0] == 1 and result.survival[-1] == pytest.approx(0.6)
    np.testing.assert_allclose(result.member_survival[-1], [0.2 / 0.3, 0.4 / 0.7])
    lost = result.lost_weight
    assert list(lost) == [LossReason.OUTSIDE_SPACE]
    np.testing.assert_allclose(lost[LossReason.OUTSIDE_SPACE], [0.1, 0.3])
    assert np.all(np.isfinite(result.last_lon)) and np.all(np.diff(result.survival) <= 0)


# Contract


def test_cancellation_between_steps(make):
    calls = []
    with pytest.raises(Cancelled):
        run(make(), should_cancel=lambda: calls.append(1) or len(calls) > 3)
    assert len(calls) == 4


def test_transport_needs_a_passing_preflight(make):
    with pytest.raises(PreflightFailed):
        make(hours=np.arange(-4.0, 1.01))
    clearance = make()
    changed = clearance.config.model_copy(
        update={"transport": clearance.config.transport.model_copy(
            update={"horizon_hours": 24.0})})
    with pytest.raises(ValueError, match="preflight of this configuration"):
        run(replace(clearance, config=changed))


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"hours": 13}, "time window"),
        ({"hours": 0}, "differ"),
        ({"start_particles": particles(lon=[73.9])}, "preflighted domain"),
        ({"start_particles": particles(lon=[np.nan])}, "preflighted domain"),
        ({"start_particles": particles(member=[1])}, "member index"),
        ({"start_particles": particles(weight=[-1.0])}, "weights"),
        ({"ensemble": members(windage=0.05)}, "exceed"),
        ({"ensemble": members(bias_u=0.31)}, "exceed"),
        ({"ensemble": members(k=11)}, "exceed"),
        ({"ensemble": members(k=np.nan)}, "finite"),
    ],
)
def test_inputs_beyond_the_preflight_assumptions_are_refused(make, kwargs, message):
    with pytest.raises(ValueError, match=message):
        run(make(), **kwargs)


def test_noise_streams_are_per_member():
    first = noise_generator(1, 0).standard_normal(5)
    assert np.array_equal(first, noise_generator(1, 0).standard_normal(5))
    assert not np.array_equal(first, noise_generator(1, 1).standard_normal(5))


def test_displacement_reverses():
    lon, lat = displace(*displace(72.0, 45.0, 800.0, 600.0), -800.0, -600.0)
    assert GEOD.inv(float(lon), float(lat), 72.0, 45.0)[2] < 0.01
