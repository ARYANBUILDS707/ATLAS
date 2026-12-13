"""Synthetic vessel tracks and their reports. Every vessel, source or not, uses the same code."""

from dataclasses import dataclass

import numpy as np

from atlas_evaluation.geo import KNOT_MS, degrees_per_second, offset

TRACK_STEP_S = 60.0
THROUGH_GUARD_S = 1800.0  # random gaps never cover the moment a vessel is built around
AIS_COLUMNS = ["vessel_id", "timestamp", "lon", "lat", "sog_knots", "cog_degrees", "source_id"]
SOURCE_ID = "synthetic-ais/1"


@dataclass(frozen=True)
class Track:
    """True motion sampled every minute; times in seconds relative to the observation."""

    times: np.ndarray
    lon: np.ndarray
    lat: np.ndarray
    through_time: float

    def at(self, t):
        return np.interp(t, self.times, self.lon), np.interp(t, self.times, self.lat)

    def velocity(self, t):
        """(speed m/s, course degrees clockwise from north) from neighbouring samples."""
        index = np.clip(np.searchsorted(self.times, t), 1, len(self.times) - 1)
        dt = self.times[index] - self.times[index - 1]
        dlon = (self.lon[index] - self.lon[index - 1]) / dt
        dlat = (self.lat[index] - self.lat[index - 1]) / dt
        unit_x, unit_y = degrees_per_second(self.lat[index], 1.0, 1.0)
        east, north = dlon / unit_x, dlat / unit_y
        return np.hypot(east, north), np.degrees(np.arctan2(east, north)) % 360

    def shifted(self, starboard_m: float) -> "Track":
        """A parallel track keeping station abeam of this one."""
        _, course = self.velocity(self.times)
        bearing = np.radians(course + 90)
        lon, lat = offset(
            self.lon, self.lat, starboard_m * np.sin(bearing), starboard_m * np.cos(bearing)
        )
        return Track(self.times, lon, lat, self.through_time)


def cruise(rng: np.random.Generator, start: float, lon: float, lat: float, t: float) -> Track:
    """A gently turning track from `start` to the observation that passes (lon, lat) at time t."""
    times = np.arange(start, TRACK_STEP_S, TRACK_STEP_S)
    speed = rng.uniform(6.0, 16.0) * KNOT_MS
    turn = np.radians(rng.uniform(-3.0, 3.0)) / 3600.0
    heading = rng.uniform(0, 2 * np.pi) + turn * (times - t)
    east, north = speed * np.sin(heading), speed * np.cos(heading)
    rate_x, rate_y = degrees_per_second(lat, east, north)
    path_x = np.concatenate(([0.0], np.cumsum(rate_x[:-1]) * TRACK_STEP_S))
    path_y = np.concatenate(([0.0], np.cumsum(rate_y[:-1]) * TRACK_STEP_S))
    return Track(
        times,
        lon + path_x - np.interp(t, times, path_x),
        lat + path_y - np.interp(t, times, path_y),
        t,
    )


def report(
    rng: np.random.Generator, track: Track, silent: tuple[float, float] | None = None
) -> list[tuple]:
    """Irregular, noisy reports: dropouts, sometimes a gap, sometimes a forced silent interval."""
    times = [track.times[0] + rng.uniform(0, 300)]
    while times[-1] + 360 < track.times[-1]:
        times.append(times[-1] + rng.uniform(120, 360))
    times = np.round(np.array(times))
    keep = rng.random(times.size) > 0.05
    if rng.random() < 0.3:
        length = rng.uniform(35, 90) * 60
        for _ in range(20):
            begin = rng.uniform(track.times[0], track.times[-1] - length)
            guard_low, guard_high = (
                track.through_time - THROUGH_GUARD_S,
                track.through_time + THROUGH_GUARD_S,
            )
            if begin + length < guard_low or begin > guard_high:
                keep &= (times < begin) | (times > begin + length)
                break
    if silent is not None:
        keep &= (times < silent[0]) | (times > silent[1])
    times = times[keep]

    lon, lat = track.at(times)
    lon, lat = offset(lon, lat, rng.normal(0, 15, times.size), rng.normal(0, 15, times.size))
    speed, course = track.velocity(times)
    sog = np.clip(speed / KNOT_MS + rng.normal(0, 0.1, times.size), 0, None)
    cog = (course + rng.normal(0, 1.0, times.size)) % 360
    missing = rng.random(times.size) < 0.03
    return [
        (
            float(time),
            float(x),
            float(y),
            None if blank else round(float(s), 1),
            None if blank else round(float(c), 1) % 360,
        )
        for time, x, y, s, c, blank in zip(times, lon, lat, sog, cog, missing, strict=True)
    ]


def vessel_ids(rng: np.random.Generator, count: int) -> list[str]:
    return [f"SYN{number:07d}" for number in rng.choice(10_000_000, count, replace=False)]
