"""Truth transport: classical RK4 with an Ornstein-Uhlenbeck velocity fluctuation.

    dlat/dt = v / M(lat)          dlon/dt = u / (N(lat) cos lat)
    (u, v)  = V(lon, lat, t) + (u', v')
    u'[n+1] = a u'[n] + s sqrt(1 - a^2) xi,   a = exp(-dt / T)

V is current + windage * wind + bias, all in m/s. The fluctuation is held constant across the four
RK4 stages of a step. This module is evaluator-only and shares nothing with the inference engine.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from atlas_evaluation.geo import degrees_per_second

DT_S = 60.0

Velocity = Callable[[np.ndarray, np.ndarray, float], tuple[np.ndarray, np.ndarray]]


@dataclass(frozen=True)
class Fluctuation:
    sigma_ms: float
    timescale_s: float


def rk4_step(velocity: Velocity, lon, lat, t: float, dt: float, du=0.0, dv=0.0):
    def rate(x, y, time):
        u, v = velocity(x, y, time)
        return degrees_per_second(y, u + du, v + dv)

    k1x, k1y = rate(lon, lat, t)
    k2x, k2y = rate(lon + dt / 2 * k1x, lat + dt / 2 * k1y, t + dt / 2)
    k3x, k3y = rate(lon + dt / 2 * k2x, lat + dt / 2 * k2y, t + dt / 2)
    k4x, k4y = rate(lon + dt * k3x, lat + dt * k3y, t + dt)
    return (
        lon + dt / 6 * (k1x + 2 * k2x + 2 * k3x + k4x),
        lat + dt / 6 * (k1y + 2 * k2y + 2 * k3y + k4y),
    )


def integrate(
    velocity: Velocity,
    lon: np.ndarray,
    lat: np.ndarray,
    release_times: np.ndarray,
    end: float,
    *,
    dt: float = DT_S,
    fluctuation: Fluctuation | None = None,
    rng: np.random.Generator | None = None,
    record_every_s: float = 600.0,
):
    """Advance all particles together from their release times to `end` (seconds).

    Returns final (lon, lat) and a history of (time, centroid lon, centroid lat, count) for the
    particles released by then. Particles not yet released stay where they were placed.
    """
    lon, lat = np.array(lon, dtype=float), np.array(lat, dtype=float)
    release_times = np.broadcast_to(np.asarray(release_times, dtype=float), lon.shape)
    start = float(release_times.min())
    noise = fluctuation is not None and fluctuation.sigma_ms > 0
    if noise:
        a = np.exp(-dt / fluctuation.timescale_s)
        du = rng.standard_normal(lon.shape) * fluctuation.sigma_ms
        dv = rng.standard_normal(lon.shape) * fluctuation.sigma_ms
    history, next_record, t = [], start, start
    while t < end - 1e-9:
        step = min(dt, end - t)
        active = release_times <= t + 1e-9
        if t >= next_record - 1e-9:
            history.append((t, lon[active].mean(), lat[active].mean(), int(active.sum())))
            next_record += record_every_s
        new_lon, new_lat = rk4_step(
            velocity, lon[active], lat[active], t, step,
            du[active] if noise else 0.0, dv[active] if noise else 0.0,
        )
        lon[active], lat[active] = new_lon, new_lat
        if noise:
            b = fluctuation.sigma_ms * np.sqrt(1 - a * a)
            du = a * du + b * rng.standard_normal(du.shape)
            dv = a * dv + b * rng.standard_normal(dv.shape)
        t += step
    history.append((end, lon.mean(), lat.mean(), lon.size))
    return lon, lat, history
