"""Generate or check fixtures; copy of `generate` that also knows the x1 splits (D120).

    uv run python -m atlas_evaluation.generate_x1 --split x1all [--check]


    uv run python -m atlas_evaluation.generate --split dev|heldout|all
    uv run python -m atlas_evaluation.generate --check          # regenerate in memory and compare

Held-out cases are frozen on first generation; rewriting them needs --refreeze and a logged reason.
"""

import argparse
import json
import shutil
import sys
import time
import tomllib
from pathlib import Path

from atlas_evaluation.families_x1 import Case, build, json_bytes
from atlas_evaluation.manifest import manifest_bytes, sha256

REPO = Path(__file__).resolve().parents[3]
SPLITS = ("dev", "heldout")
# Fresh sets for the experimental methodology study (final sprint, D120): own seeds, own registry.
X1_SPLITS = ("x1dev", "x1heldout")
FROZEN_SPLITS = ("heldout", "x1heldout")


class Layout:
    def __init__(self, repo: Path = REPO, x1: bool = False) -> None:
        self.seeds = REPO / "evaluation" / ("seeds_x1.toml" if x1 else "seeds.toml")
        self.frozen = repo / "evaluation" / ("frozen_x1.json" if x1 else "frozen.json")
        self.fixtures = repo / "data" / "fixtures"
        self.truth = repo / "evaluation" / "truth"

    def entries(self, split: str) -> list[dict]:
        return tomllib.loads(self.seeds.read_text())[split]

    def registry(self) -> dict:
        return json.loads(self.frozen.read_text()) if self.frozen.is_file() else {}


def outputs(layout: Layout, case: Case) -> dict[Path, bytes]:
    folder = layout.fixtures / case.split / case.folder
    truth = {**case.truth, "input_sha256": {n: sha256(d) for n, d in sorted(case.files.items())}}
    files = {folder / name: data for name, data in case.files.items()}
    files[folder / "manifest.json"] = manifest_bytes(case)
    files[layout.truth / case.split / case.folder / "truth.json"] = json_bytes(truth)
    return files


def digests(layout: Layout, case: Case) -> dict:
    files = outputs(layout, case)
    return {
        "manifest_sha256": sha256(files[layout.fixtures / case.split / case.folder / "manifest.json"]),
        "truth_sha256": sha256(files[layout.truth / case.split / case.folder / "truth.json"]),
    }


def generate(layout: Layout, split: str, refreeze: bool = False) -> None:
    registry = layout.registry()
    if split in FROZEN_SPLITS and registry.get(split) and not refreeze:
        raise SystemExit("held-out fixtures are frozen; use --check, or --refreeze with a reason")
    cases = [build(split, entry) for entry in layout.entries(split)]
    for root in (layout.fixtures / split, layout.truth / split):
        if root.exists():
            shutil.rmtree(root)
    for case in cases:
        for path, data in outputs(layout, case).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    registry[split] = {case.folder: digests(layout, case) for case in cases}
    layout.frozen.write_bytes(json_bytes(registry))


def check(layout: Layout, split: str) -> list[str]:
    """Regenerate and compare byte for byte with what is on disk."""
    problems = []
    for entry in layout.entries(split):
        case = build(split, entry)
        for path, data in outputs(layout, case).items():
            if not path.is_file() or path.read_bytes() != data:
                problems.append(f"{split}/{case.folder}/{path.name} differs")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=(*X1_SPLITS, "x1all"), default="x1all")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--refreeze", action="store_true")
    args = parser.parse_args()
    x1 = True  # the original splits belong to `generate`, whose hash is frozen
    layout, problems = Layout(x1=x1), []
    chosen = {"all": SPLITS, "x1all": X1_SPLITS}.get(args.split, (args.split,))
    for split in chosen:
        started = time.perf_counter()
        if args.check:
            problems += check(layout, split)
        else:
            generate(layout, split, args.refreeze)
        print(f"{split}: {len(layout.entries(split))} cases, {time.perf_counter() - started:.1f} s")
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
