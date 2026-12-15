import uuid
from typing import Literal

from atlas_science.sar import Detection, Polarizations, Scene, Units, Water

from atlas_api.models import DataMode
from atlas_api.schemas.common import Contract, Sha256, UtcDatetime


class SarAssetDetail(Contract):
    id: uuid.UUID
    case_id: uuid.UUID
    kind: str
    data_mode: DataMode
    sha256: Sha256
    size_bytes: int
    media_type: str
    provider: str | None
    product_id: str | None
    license: str | None
    coverage: Scene
    created_at: UtcDatetime


Detector = Literal["classical", "pretrained", "classical_x1", "physics"]


class DetectionCreate(Contract):
    sar_asset_id: uuid.UUID
    units: Units
    water: Water
    acquired_at: UtcDatetime
    detector: Detector = "classical"
    polarizations: Polarizations | None = None  # band numbers; None: legacy single band 1


class DetectionResponse(Contract):
    detection_id: str
    state: str  # RUNNING, SUCCEEDED or FAILED
    error_code: str | None = None
    error_message: str | None = None
    sar_asset_id: uuid.UUID | None = None
    sar_sha256: Sha256 | None = None
    data_mode: DataMode | None = None
    provider: str | None = None
    product_id: str | None = None
    license: str | None = None
    acquired_at: UtcDatetime | None = None
    detector: Detector | None = None  # requested; result.detector says what actually ran
    polarizations: Polarizations | None = None
    overlay_bounds: list[list[float]] | None = None  # lon/lat corners of overlay.png
    result: Detection | None = None


class CoverageRequest(Contract):
    geometry: dict
    polarizations: Polarizations | None = None


class DetectorStatus(Contract):
    kind: Detector
    method_id: str
    default: bool  # what a request without `detector` runs
    experimental: bool
    available: bool
    reason: str | None = None
    inputs: str
    classes: list[str]
    evaluation_status: str
    limitations: list[str]
    model: dict | None = None
    device: str | None = None
