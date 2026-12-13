"""Check committed fixtures against their manifests and the frozen registry.

    uv run python -m atlas_evaluation.verify
"""

import sys

from atlas_evaluation.generate import SPLITS, Layout
from atlas_evaluation.manifest import check_directory, sha256


def verify(layout: Layout) -> list[str]:
    registry, problems = layout.registry(), []
    for split in SPLITS:
        frozen = registry.get(split, {})
        root = layout.fixtures / split
        folders = {p.name for p in root.iterdir() if p.is_dir()} if root.is_dir() else set()
        if folders != set(frozen):
            problems.append(f"{split}: case folders differ from the frozen registry")
        for name in sorted(folders & set(frozen)):
            problems += check_directory(root / name)
            manifest = root / name / "manifest.json"
            truth = layout.truth / split / name / "truth.json"
            for path, key in ((manifest, "manifest_sha256"), (truth, "truth_sha256")):
                if not path.is_file() or sha256(path.read_bytes()) != frozen[name][key]:
                    problems.append(f"{split}/{name}: {path.name} differs from the frozen registry")
    return problems


def main() -> int:
    problems = verify(Layout())
    for problem in problems:
        print(problem, file=sys.stderr)
    print("fixtures intact" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
