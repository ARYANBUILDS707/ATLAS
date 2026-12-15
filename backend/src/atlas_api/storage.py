"""Artifact key conventions, the storage interface and the local filesystem store.

Keys are built by the server from IDs and fixed names. Client file names and paths are never used.
"""

import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Protocol

from atlas_api.models import AssetKind

ASSET_FILENAMES = {
    AssetKind.CASE: "case.json",
    AssetKind.SLICK: "slick.geojson",
    AssetKind.FORCING: "forcing.nc",
    AssetKind.AIS: "ais.csv",
    AssetKind.INSTALLATIONS: "installations.geojson",
    AssetKind.MANIFEST: "manifest.json",
    AssetKind.SAR: "sar.tif",
}

_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def validate_key(key: str) -> str:
    """Accept only relative keys made of safe segments (no '..', hidden names or backslashes)."""
    segments = key.split("/")
    if len(key) > 512 or not all(_SEGMENT.fullmatch(s) and ".." not in s for s in segments):
        raise ValueError("unsafe artifact key")
    return key


def asset_key(case_id: uuid.UUID, asset_id: uuid.UUID, kind: AssetKind) -> str:
    return validate_key(f"cases/{case_id}/assets/{asset_id}/{ASSET_FILENAMES[kind]}")


def run_artifact_key(case_id: uuid.UUID, run_id: uuid.UUID, name: str) -> str:
    if "/" in name:
        raise ValueError("unsafe artifact key")
    return validate_key(f"cases/{case_id}/runs/{run_id}/{name}")


class ArtifactStore(Protocol):
    def publish(self, key: str, data: bytes) -> None:
        """Write atomically. An existing key is never overwritten."""
        ...

    def read(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...


class LocalArtifactStore:
    """Files under one root directory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = self.root / validate_key(key)
        if not path.resolve().is_relative_to(self.root.resolve()):  # a symlink inside the root
            raise ValueError("unsafe artifact key")
        return path

    def publish(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, path)  # atomic, and fails if the key already exists
        finally:
            os.unlink(temporary)

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def discard(self, key: str) -> None:
        """Remove a file published by a write whose database transaction then failed."""
        self._path(key).unlink(missing_ok=True)
