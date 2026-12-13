"""Artifact key conventions and the storage interface. No store is implemented yet.

Keys are built by the server from IDs and fixed names. Client file names and paths are never used.
"""

import re
import uuid
from typing import Protocol

from atlas_api.models import AssetKind

ASSET_FILENAMES = {
    AssetKind.CASE: "case.json",
    AssetKind.SLICK: "slick.geojson",
    AssetKind.FORCING: "forcing.nc",
    AssetKind.AIS: "ais.csv",
    AssetKind.INSTALLATIONS: "installations.geojson",
    AssetKind.MANIFEST: "manifest.json",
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
