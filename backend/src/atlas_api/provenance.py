"""Which code and dependencies produced a run."""

import platform
import subprocess
from functools import lru_cache

from atlas_science.artifacts import dependency_versions

from atlas_api.config import REPO_ROOT


def _git(*arguments: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(REPO_ROOT), *arguments], capture_output=True,
                              text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


@lru_cache
def code_commit() -> str | None:
    """HEAD, marked `-dirty` when the tree differs from it. Read once, when the code was loaded."""
    head = _git("rev-parse", "HEAD")
    if not head:
        return None
    status = _git("status", "--porcelain")
    return head if status == "" else f"{head}-dirty"


def runtime_versions() -> dict[str, str]:
    return {**dependency_versions(), "python": platform.python_version()}
