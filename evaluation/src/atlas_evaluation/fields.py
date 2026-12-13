"""Analytic surface current and 10 m wind, plus the perturbed copy that inference is given.

Velocities are m/s toward east (u) and north (v). Time t is in seconds relative to the observation.
Current = uniform flow + Gaussian stream-function eddies (divergence-free) + a rotating oscillation.
Wind = slowly veering flow with a linear spatial gradient and an optional low-wind patch.
"""

from dataclasses import dataclass, replace

import numpy as np

TIDAL_PERIOD_S = 12.42 * 3600.0
M_PER_DEG_LAT = 110574.0
M_PER_DEG_LON = 111320.0


@dataclass(frozen=True)
class Eddy:
    x_m: float
    y_m: float
    radius_m: float
    peak_ms: float  # signed; positive is anticlockwise


@dataclass(frozen=True)
class Fields:
    lon0: float
    lat0: float
    current_u: float = 0.0
    current_v: float = 0.0
    eddies: tuple[Eddy, ...] = ()
    tide_amplitude: float = 0.0
    tide_phase: float = 0.0
    wind_speed: float = 0.0
    wind_direction: float = 0.0  # radians anticlockwise from east, direction of motion
    wind_veer: float = 0.0  # radians per second
    wind_gradient: tuple[float, float] = (0.0, 0.0)  # fractional change per 100 km
    wind_error: tuple[float, float] = (0.0, 0.0)
    calm: tuple[float, float, float] | None = None  # x_m, y_m, radius_m

    def xy(self, lon, lat):
        x = (lon - self.lon0) * M_PER_DEG_LON * np.cos(np.radians(self.lat0))
        return x, (lat - self.lat0) * M_PER_DEG_LAT

    def current(self, lon, lat, t):
        x, y = self.xy(np.asarray(lon, float), np.asarray(lat, float))
        angle = 2 * np.pi * t / TIDAL_PERIOD_S + self.tide_phase
        u = self.current_u + self.tide_amplitude * np.cos(angle) + np.zeros_like(x)
        v = self.current_v + self.tide_amplitude * np.sin(angle) + np.zeros_like(y)
        for eddy in self.eddies:
            dx, dy = x - eddy.x_m, y - eddy.y_m
            shape = np.exp(0.5 - (dx * dx + dy * dy) / (2 * eddy.radius_m**2))
            u = u - eddy.peak_ms * dy / eddy.radius_m * shape
            v = v + eddy.peak_ms * dx / eddy.radius_m * shape
        return u, v

    def wind(self, lon, lat, t):
        x, y = self.xy(np.asarray(lon, float), np.asarray(lat, float))
        gx, gy = self.wind_gradient
        speed = self.wind_speed * np.clip(1 + gx * x / 1e5 + gy * y / 1e5, 0.0, None)
        if self.calm is not None:
            cx, cy, radius = self.calm
            speed = speed * (1 - 0.8 * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * radius**2)))
        direction = self.wind_direction + self.wind_veer * t
        u = speed * np.cos(direction) + self.wind_error[0]
        v = speed * np.sin(direction) + self.wind_error[1]
        return u, v

    def velocity(self, windage: float, bias_u: float = 0.0, bias_v: float = 0.0):
        """Surface drift used by the truth solver."""

        def drift(lon, lat, t):
            cu, cv = self.current(lon, lat, t)
            wu, wv = self.wind(lon, lat, t)
            return cu + windage * wu + bias_u, cv + windage * wv + bias_v

        return drift


def random_fields(rng: np.random.Generator, lon0: float, lat0: float) -> Fields:
    heading = rng.uniform(0, 2 * np.pi)
    speed = rng.uniform(0.1, 0.3)
    eddies = tuple(
        Eddy(
            x_m=rng.uniform(-60e3, 60e3),
            y_m=rng.uniform(-60e3, 60e3),
            radius_m=rng.uniform(15e3, 30e3),
            peak_ms=rng.choice([-1.0, 1.0]) * rng.uniform(0.05, 0.2),
        )
        for _ in range(3)
    )
    return Fields(
        lon0=lon0,
        lat0=lat0,
        current_u=speed * np.cos(heading),
        current_v=speed * np.sin(heading),
        eddies=eddies,
        tide_amplitude=rng.uniform(0.02, 0.1),
        tide_phase=rng.uniform(0, 2 * np.pi),
        wind_speed=rng.uniform(3.0, 8.0),
        wind_direction=rng.uniform(0, 2 * np.pi),
        wind_veer=np.radians(rng.uniform(-4.0, 4.0)) / 3600.0,
        wind_gradient=(rng.uniform(-0.15, 0.15), rng.uniform(-0.15, 0.15)),
    )


def perturbed_for_inference(true: Fields, rng: np.random.Generator) -> Fields:
    """Controlled mismatch: displaced, rescaled eddies and a wind error."""
    eddies = tuple(
        replace(
            eddy,
            x_m=eddy.x_m + rng.normal(0, 3500.0),
            y_m=eddy.y_m + rng.normal(0, 3500.0),
            peak_ms=eddy.peak_ms * rng.uniform(0.85, 1.15),
        )
        for eddy in true.eddies
    )
    return replace(true, eddies=eddies, wind_error=(rng.normal(0, 0.5), rng.normal(0, 0.5)))
