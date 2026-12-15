"""Write a SYNTHETIC forcing file that reaches 12 h past the observation, to exercise forward drift.

The development forcing ends under 2 h after the observation, so forward drift is unavailable on it.
This repeats its last field for further hours. That is an invented test field, not a forecast and
not a measurement; the file says so. Run from `science/`:

    uv run python ../scripts/make_forecast_fixture.py
"""

from pathlib import Path

import numpy as np
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
CASE = "3b6da7f53ef1"
EXTRA_HOURS = 12
TARGET = ROOT / "frontend/e2e/fixtures" / f"{CASE}_synthetic_forcing_extended.nc"
NOTE = (f"SYNTHETIC TEST INPUT: the last field was repeated for {EXTRA_HOURS} h. Not a forecast "
        "and not a measurement.")


def main() -> None:
    with xr.open_dataset(ROOT / "data/fixtures/dev" / CASE / "forcing.nc") as source:
        data = source.load()
    last = data.time.values[-1]
    moving = [name for name, v in data.data_vars.items() if "time" in v.dims]
    steps = [data] + [
        data.isel(time=[-1]).assign_coords(time=[last + np.timedelta64(hour, "h")])[moving]
        for hour in range(1, EXTRA_HOURS + 1)
    ]
    extended = xr.concat(steps, dim="time", data_vars="minimal", coords="minimal",
                         compat="override", combine_attrs="override")
    extended.attrs["note"] = NOTE
    extended.to_netcdf(TARGET, engine="scipy", format="NETCDF3_64BIT")  # intake takes NetCDF3
    print(TARGET, TARGET.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
