"""Record the methodology, code and fixtures before held-out inference. Written once.

    (cd backend && uv run python ../scripts/evaluation/freeze.py)
"""

import subprocess
import sys
from datetime import UTC, datetime

from atlas_api.config import REPO_ROOT
from atlas_science.methodology import approved_config
from atlas_science.validation import METHODOLOGY_ID
from common import CODE, FIXTURES, FREEZE, SCORER, cases, sha256, write_json


def hashes(folders) -> dict[str, str]:
    return {
        str(path.relative_to(REPO_ROOT)): sha256(path)
        for folder in folders for path in sorted((REPO_ROOT / folder).rglob("*.py"))
    }


def snapshot() -> dict:
    config = approved_config()
    return {
        "methodology_id": METHODOLOGY_ID,
        "config": config.model_dump(mode="json"),
        "config_sha256": config.sha256(),
        "code_sha256": hashes(CODE),
        "fixture_manifest_sha256": {
            split: {f.name: sha256(f / "manifest.json") for f in cases(split)}
            for split in ("dev", "heldout")
        },
        "seed": 1,
    }


def require_frozen() -> dict:
    """The current state must equal the frozen one."""
    import json

    if not FREEZE.exists():
        raise SystemExit("freeze the methodology first: scripts/evaluation/freeze.py")
    frozen, now = json.loads(FREEZE.read_text()), snapshot()
    changed = [key for key in now if frozen[key] != now[key]]
    if changed:
        raise SystemExit(f"state differs from the freeze record in: {', '.join(changed)}")
    return frozen


def main() -> None:
    if FREEZE.exists():
        raise SystemExit(f"{FREEZE} already exists and is not overwritten")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                          text=True, check=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT,
                                capture_output=True, text=True, check=True).stdout.strip())
    write_json(FREEZE, snapshot() | {
        "scorer_sha256": hashes([SCORER]),
        "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_head": head, "uncommitted_changes": dirty,
        "fixtures_dir": str(FIXTURES.relative_to(REPO_ROOT)),
    })
    print(f"frozen: {FREEZE}")


if __name__ == "__main__":
    sys.exit(main())
