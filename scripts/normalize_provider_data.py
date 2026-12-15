"""Convert downloaded provider files to ATLAS inputs. Local files only; nothing is fetched.

Run from science/:
  uv run python ../scripts/normalize_provider_data.py forcing ERA5.nc CMEMS.nc OUT.nc
  uv run python ../scripts/normalize_provider_data.py ais MARINECADASTRE.csv OUT.csv SOURCE_ID
"""

import sys
from pathlib import Path

from atlas_science.providers import ais_from_marine_cadastre, forcing_from_era5_cmems


def main(argv: list[str]) -> None:
    match argv:
        case ["forcing", era5, cmems, out]:
            result = forcing_from_era5_cmems(Path(era5).read_bytes(), Path(cmems).read_bytes())
        case ["ais", source, out, source_id]:
            result = ais_from_marine_cadastre(Path(source).read_bytes(), source_id)
        case _:
            sys.exit(__doc__)
    with open(out, "xb") as stream:  # never overwrite
        stream.write(result.content)
    for note in result.transforms:
        print("transform:", note)


if __name__ == "__main__":
    main(sys.argv[1:])
