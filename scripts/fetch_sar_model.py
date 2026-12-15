"""Download the pinned pretrained SAR model into models/ (ignored by Git) and verify it.

Third-party weights: TideTrace U-Net++ oil segmenter, MIT licence,
Copyright (c) 2026 TideTrace contributors. Only the checkpoint file is fetched; no code from the
model repository is downloaded or run. The file is accepted only if its size and SHA-256 match the
pin in `atlas_science.sar_model.CARD`.

Run from science/: uv run python ../scripts/fetch_sar_model.py [TARGET_DIR]
"""

import json
import sys
import urllib.request
from pathlib import Path

from atlas_science.sar_model import CARD, sha256_file

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "models" / "tidetrace-oil-unet" / CARD.revision


def main(target: Path) -> None:
    path = target / CARD.file
    if not (path.is_file() and sha256_file(path) == CARD.sha256):
        target.mkdir(parents=True, exist_ok=True)
        url = f"https://{CARD.repository}/resolve/{CARD.revision}/{CARD.file}"
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as reply, partial.open("wb") as out:
            while block := reply.read(1 << 20):
                out.write(block)
        if partial.stat().st_size != CARD.size_bytes or sha256_file(partial) != CARD.sha256:
            partial.unlink()
            raise SystemExit("downloaded file does not match the pinned SHA-256; discarded")
        partial.rename(path)
    (target / "NOTICE.json").write_text(json.dumps({
        "model": CARD.name, "repository": CARD.repository, "revision": CARD.revision,
        "file": CARD.file, "sha256": CARD.sha256, "licence": CARD.licence,
        "copyright": CARD.copyright, "source_code": CARD.source_code,
        "training_data": CARD.training_data,
    }, indent=1) + "\n")
    print(path, CARD.sha256)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT)
