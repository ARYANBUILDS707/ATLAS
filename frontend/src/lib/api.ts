import type { Feature, FeatureCollection, Geometry } from "geojson";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8001/api/v1";

export type CheckState = "loading" | "ok" | "error" | "unknown";

export interface SystemStatus {
  backend: CheckState;
  database: CheckState;
  checkedAt: Date | null;
}

export type DataMode = "real" | "synthetic" | "mixed";

export interface Box {
  min_lon: number;
  min_lat: number;
  max_lon: number;
  max_lat: number;
}

export interface Case {
  id: string;
  title: string;
  data_mode: DataMode;
  observation_time: string;
  horizon_hours: number;
  bounding_box: Box | null;
  created_at: string;
}

export interface Slick {
  id: string;
  version: number;
  geometry: Geometry;
  observed_at: string;
  source: string;
  review_status: "pending" | "accepted" | "rejected";
  review_notes: string | null;
  reviewed_at: string | null;
  data_mode: DataMode;
  sha256: string;
  provider: string | null;
  license: string | null;
  metrics: {
    area_m2: number;
    perimeter_m: number;
    centroid_lon: number;
    centroid_lat: number;
    compactness: number;
    axis_ratio: number;
    orientation_deg: number | null;
    part_count: number;
  } | null;
}

export interface Asset {
  id: string;
  kind: string;
  data_mode: DataMode;
  sha256: string;
  size_bytes: number;
  provider: string | null;
  product_id: string | null;
  license: string | null;
  coverage: Record<string, unknown> | null;
  transforms: unknown[] | null;
  created_at: string;
}

export type JobState = "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";

export interface Job {
  id: string;
  run_id: string;
  state: JobState;
  stage: string | null;
  counters: Record<string, number> | null;
  error_code: string | null;
  error_message: string | null;
  cancel_requested: boolean;
  attempt: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export type DecisionState = "BLOCKED" | "UNKNOWN_SOURCE" | "AMBIGUOUS" | "SUPPORTED_LEADS";

// SUPPORTED_LEADS is always presented as an UNVERIFIED CANDIDATE LEAD (D110).
export interface Presentation {
  decision_label: string | null;
  lead_label: string;
  notice: string | null;
  unverified_candidate_leads: string[];
}

export interface Decision {
  state: DecisionState;
  reason_codes: string[];
  degraded: boolean;
}

export interface Validation {
  methodology_id: string | null;
  scientific_validation: string;
  mvp_acceptance: string;
  failed_criteria: string[];
  limitations: { code: string; statement: string }[];
  supported_leads_label: string;
}

export interface Methodology {
  methodology_id: string;
  config: { transport: { horizon_hours: number } } & Record<string, unknown>;
  config_sha256: string;
  validation: Validation;
}

export interface Run {
  id: string;
  case_id: string;
  slick_id: string;
  created_at: string;
  job: Job;
  config?: { transport?: { horizon_hours?: number } } & Record<string, unknown>;
  config_hash: string;
  input_hash: string;
  input_snapshot: Record<string, unknown>;
  seed: number;
  code_commit: string | null;
  dependency_versions: Record<string, string> | null;
  methodology_id: string | null;
  decision: Decision | null;
  decided_at: string | null;
  quality: Record<string, unknown> | null;
  supported: string[];
  presentation: Presentation;
  artifacts: { name: string; sha256: string; bytes: number }[];
  validation: Validation;
}

export interface RunItem {
  run_id: string;
  created_at: string;
  seed: number;
  horizon_hours: number;
  job: Job;
  decision: Decision | null;
}

export interface SliceInfo {
  time: string;
  surviving_fraction: number;
  grid_fraction: number;
  quality: "normal" | "degraded" | "invalid";
}

export interface VesselPosition {
  vessel_id: string;
  status: "OBSERVED" | "INTERPOLATED" | "UNAVAILABLE";
  unavailable: string | null;
  lon: number | null;
  lat: number | null;
  fit: number | null;
  fit_state: string;
}

export interface Slice extends SliceInfo {
  density: FeatureCollection;
  regions: FeatureCollection;
  vessels: VesselPosition[];
  semantics: string;
}

export interface Anomaly {
  type: string;
  start: string;
  end: string;
  value: number;
}

export interface Candidate {
  id: string;
  vessel_id: string;
  peak_fit: number | null;
  support_fit: number | null;
  preliminary_score: number | null;
  forward_median_iou: number | null;
  final_score: number | null;
  peak_time: string | null;
  local_coverage: number | null;
  global_coverage: number | null;
  eligible_bins: number | null;
  total_bins: number | null;
  selection: string | null;
  exclusions: string[];
  preliminary_rank: number | null;
  isolated: boolean | null;
  support_bins: number | null;
  min_support_survival: number | null;
  variant_scores: Record<string, number | null>;
  anomalies: Anomaly[];
  forward_summary: {
    scheduled: number;
    valid: number;
    invalid: number;
    unavailable: number;
    median_iou: number | null;
    best_iou: number | null;
    min_iou: number | null;
  } | null;
}

export interface VesselBehaviour {
  vessel_id: string;
  method_id: string;
  reports: number;
  first_report: string | null;
  last_report: string | null;
  max_report_gap_minutes: number | null;
  gaps_over_30_minutes: number;
  interpolated_sample_fraction: number | null;
  derived_speed_knots: { median: number; max: number } | null;
  stationary_fraction: number | null;
  speed_changes_over_3_knots: number;
  course_changes_over_30_degrees: number;
  closest_approach_to_origin_area: { time: string; distance_m: number; status: string } | null;
  hours_before_observation_at_closest_approach: number | null;
  samples_inside_origin_area: number;
  vessel_type: string;
  semantics: string;
}

export interface CandidateDetail extends Candidate {
  fit_series: [string, number | null][];
  samples: { time: string; status: string; fit: number | null }[];
}

export interface Hypothesis {
  hypothesis: {
    vessel_id: string;
    bin_order: number;
    shape: "point" | "moving";
    bin_time: string;
    bin_fit: number;
    best: boolean;
  };
  status: "VALID" | "INVALID" | "UNAVAILABLE";
  reason: string | null;
  survival: number | null;
  iou: number | null;
  centroid_error_m: number | null;
  observed_coverage: number | null;
  degraded: boolean;
  footprint: Feature | null;
}

export interface Forward {
  available: boolean;
  reason?: string;
  semantics?: string;
  observed_footprint: Feature | null;
  candidates: { vessel_id: string; hypotheses: Hypothesis[] }[];
}

export interface DecisionDetail {
  decision: Decision | null;
  decided_at: string | null;
  supported: string[];
  presentation: Presentation;
  rank_flip: boolean | null;
  eligibility_instability: boolean | null;
  plausible_untested: string[];
  validation: Validation;
}

export interface Sensitivity {
  rank_flip: boolean | null;
  eligibility_instability: boolean | null;
  final: {
    sensitivity: {
      tolerance: string;
      weight_r0: number;
      weight_f: number;
      order: string[];
    }[];
  } | null;
}

export interface PreflightResult {
  report: {
    passed: boolean;
    failures: { code: string; message: string }[];
    buffer_m: number;
    window_start: string;
    window_end: string;
    native_cadence_s: number;
  };
}

export interface SarCandidate {
  rank: number;
  geometry: Geometry;
  area_m2: number;
  mean_contrast_db: number;
  touches_invalid_edge: boolean;
  mean_probability?: number | null;
}

export type DetectorKind = "classical" | "pretrained" | "classical_x1" | "physics";

export interface DetectorInfo {
  kind: DetectorKind;
  method_id: string;
  model: (Record<string, unknown> & {
    name: string; revision: string; sha256: string; licence: string; copyright: string;
    classes_declared: string[]; classes_output: string[]; limitations: string[];
    oil_pixels: number; look_alike_pixels_diagnostic: number; load_s: number;
  }) | null;
  device: string | null;
  tiles: number | null;
  runtime_s: number | null;
  peak_memory_mb: number | null;
  evaluation_status: string;
  experimental: boolean;
  inference: Record<string, unknown> | null;
}

export interface DetectorStatus {
  kind: DetectorKind;
  method_id: string;
  default: boolean;
  experimental: boolean;
  available: boolean;
  reason: string | null;
  inputs: string;
  classes: string[];
  evaluation_status: string;
  limitations: string[];
  model: { name: string; revision: string; sha256: string; licence: string; copyright: string;
    classes_declared: string[]; training_data: string; repository: string } | null;
  device: string | null;
}

export interface Detection {
  detection_id: string;
  state: "RUNNING" | "SUCCEEDED" | "FAILED";
  error_code: string | null;
  error_message: string | null;
  data_mode: DataMode | null;
  provider: string | null;
  product_id: string | null;
  license: string | null;
  detector: DetectorKind | null;
  polarizations: { vv: number | null; vh: number | null } | null;
  overlay_bounds: [number, number][] | null;
  result: {
    method_id: string;
    semantics: string;
    valid_fraction: number;
    band_descriptions: string[];
    median_db: Record<string, number> | null;
    warnings: string[];
    candidates: SarCandidate[];
    detector: DetectorInfo;
  } | null;
}

export interface SarDisplay {
  asset_id: string;
  sha256: string;
  product_id: string | null;
  provider: string | null;
  license: string | null;
  data_mode: DataMode;
  width: number;
  height: number;
  crs: string;
  corners: [number, number][];
  bands: { index: number; description: string; p2: number | null; p98: number | null }[];
  despeckle_px: number[];
  semantics: string;
}

export interface SarCoverage {
  inside_raster: boolean;
  pixels: number;
  valid_pixels: number;
  valid_fraction: number;
  passed: boolean;
  bands: number[];
}

export interface Forecast {
  status: "AVAILABLE" | "UNAVAILABLE" | "NOT_RUN";
  hours: number | null;
  kind: string | null;
  semantics: string;
  attempts: { hours: number; passed: boolean; failures: { code: string; message: string }[] }[];
  slices: { time: string; hours_after: number; quality: string; surviving_fraction: number;
    grid_fraction?: number; area_m2?: Record<string, number> }[];
  contours: FeatureCollection;
  observation_time?: string;
}

export interface Rate { count: number; of: number; rate: number | null }

export interface DetectionEvaluation {
  dataset: string;
  licence: string;
  samples: number | null;
  protocol: string;
  scored_support: string | null;
  lookalike_pixels: number | null;
  labelled_oil_pixels: number | null; // 0: no oil to find, so overlap scores are undefined
  rows: { detector: string; iou: number | null; precision: number | null; recall: number | null;
    dice: number | null; lookalike_false_positive_fraction: number | null }[];
  source: string;
}

export interface AttributionEvaluation {
  name: string;
  protocol: string;
  cases: number | null;
  decisions: Record<string, number> | null;
  false_supported_lead: Rate | null;
  correct_supported_lead: Rate | null;
  abstention_rate: Rate | null;
  expected_state_met: Rate | null;
  source_present_eligible: number | null;
  origin_error_km: { median: number; max: number; n: number } | null;
  region_50_inclusion: Rate | null;
  region_90_inclusion: Rate | null;
  ranking: Record<string, { recall_at_1: Rate; recall_at_3: Rate; mrr: { value: number; of: number } } | null>;
  failures: { case: string; family: string; state: string; expected: string[] | null;
    source_present: boolean | null; false_leads: string[] }[];
  source: string;
}

export interface VectorField {
  field: "wind" | "current";
  time: string;
  times: string[];
  vectors: [number, number, number, number][]; // lon, lat, u east m/s, v north m/s
  max_speed: number | null;
  grid_step_deg: number | null;
  semantics: string;
}

export interface AisTracks extends FeatureCollection {
  vessels: number;
  reports: number;
  time_start: string | null;
  time_end: string | null;
  semantics: string;
}

export interface Particles {
  time: string;
  total: number;
  alive: number;
  points: [number, number, number][]; // lon, lat, member
  semantics: string;
}

export interface CapabilityRecord {
  version: string;
  recorded_at: string;
  note: string;
  capabilities: { id: string; name: string; summary: string; built: string[]; tests: string[]; suites: string[];
    validation: { source: "detection" | "attribution" | null; label: string; reason: string } }[];
}

export interface EvaluationSummary {
  detection_status: string;
  detection: DetectionEvaluation[];
  attribution: AttributionEvaluation[];
  sensitivity: { split: string; note: string; source: string;
    totals: Record<string, { cases: number; decision_changed: number; leader_changed: number;
      order_changed: number; eligibility_changed: number; min_region_90_iou: number }> } | null;
  engineering_tests: { recorded_at: string; note: string;
    suites: { name: string; command: string; passed: number; failed: number; skipped: number }[] } | null;
  capabilities: CapabilityRecord | null;
  semantics: string;
}

export interface Integrity {
  status: "VERIFIED" | "FAILED" | "UNAVAILABLE";
  problems: string[];
  manifest_sha256: string | null;
  files_checked: number;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: { field: string; message: string }[] = [],
  ) {
    super(message);
  }
}

const TIMEOUT_MS = 5000;
const DATA_TIMEOUT_MS = 60_000;

async function send<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(DATA_TIMEOUT_MS),
      ...init,
    });
  } catch {
    throw new ApiError(0, "unreachable", "The API could not be reached.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      body?.error?.code ?? "error",
      body?.error?.message ?? response.statusText,
      body?.error?.details ?? [],
    );
  }
  return (await response.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const UPLOAD_TYPES = {
  slick_geojson: "application/geo+json",
  forcing_nc: "application/x-netcdf",
  ais_csv: "text/csv",
  sar_geotiff: "image/tiff",
} as const;

export type UploadKind = keyof typeof UPLOAD_TYPES;

export const api = {
  methodology: () => send<Methodology>("/methodology"),
  evaluation: () => send<EvaluationSummary>("/evaluation/summary"),
  vectors: (caseId: string, assetId: string, field: "wind" | "current", time?: string | null, grid = 16) =>
    send<VectorField>(`/cases/${caseId}/assets/${assetId}/vectors?${new URLSearchParams({ field, grid: String(grid), ...(time ? { time } : {}) })}`),
  aisTracks: (caseId: string, assetId: string) =>
    send<AisTracks>(`/cases/${caseId}/assets/${assetId}/tracks?max_points=4000`),
  detections: (caseId: string) => send<(Detection & { stored_at: string })[]>(`/cases/${caseId}/detections`),
  particles: (runId: string, time: string) =>
    send<Particles>(`/runs/${runId}/particles/${encodeURIComponent(time)}`),
  cases: () => send<{ items: Case[]; total: number }>("/cases?limit=100"),
  createCase: (body: unknown) => send<Case>("/cases", json(body)),
  assets: (caseId: string) => send<{ items: Asset[] }>(`/cases/${caseId}/assets`),
  slicks: (caseId: string) => send<{ items: Slick[] }>(`/cases/${caseId}/slicks?limit=100`),
  upload: (caseId: string, kind: UploadKind, file: Blob, query: Record<string, string>) =>
    send<unknown>(`/cases/${caseId}/assets?${new URLSearchParams({ kind, ...query })}`, {
      method: "POST",
      headers: { "Content-Type": UPLOAD_TYPES[kind] },
      body: file,
    }),
  review: (caseId: string, slickId: string, decision: string, notes: string) =>
    send<Slick>(
      `/cases/${caseId}/review`,
      json({ slick_id: slickId, decision, notes: notes || null }),
    ),
  detect: (caseId: string, body: unknown) =>
    send<Detection>(`/cases/${caseId}/detections`, json(body)),
  detection: (caseId: string, id: string) => send<Detection>(`/cases/${caseId}/detections/${id}`),
  detectors: () => send<DetectorStatus[]>("/detectors"),
  sarDisplay: (caseId: string, assetId: string) =>
    send<SarDisplay>(`/cases/${caseId}/sar/${assetId}/display`),
  sarImageUrl: (caseId: string, assetId: string, band: number, despeckle: number) =>
    `${API_BASE_URL}/cases/${caseId}/sar/${assetId}/image.png?band=${band}&despeckle=${despeckle}`,
  sarCoverage: (caseId: string, assetId: string, body: unknown) =>
    send<SarCoverage>(`/cases/${caseId}/sar/${assetId}/coverage`, json(body)),
  overlayUrl: (caseId: string, id: string) =>
    `${API_BASE_URL}/cases/${caseId}/detections/${id}/overlay.png`,
  preflight: (caseId: string, body: unknown) =>
    send<PreflightResult>(`/cases/${caseId}/preflight`, json(body)),
  startRun: (caseId: string, body: unknown) =>
    send<{ run_id: string; job_id: string }>(`/cases/${caseId}/runs`, json(body)),
  runs: (caseId: string) => send<{ items: RunItem[] }>(`/cases/${caseId}/runs`),
  job: (jobId: string) => send<Job>(`/jobs/${jobId}`),
  cancel: (jobId: string) => send<Job>(`/jobs/${jobId}/cancel`, json({})),
  run: (runId: string) => send<Run>(`/runs/${runId}`),
  slices: (runId: string) => send<{ items: SliceInfo[] }>(`/runs/${runId}/slices`),
  slice: (runId: string, time: string) =>
    send<Slice>(`/runs/${runId}/slices/${encodeURIComponent(time)}`),
  tracks: (runId: string) => send<FeatureCollection>(`/runs/${runId}/tracks?limit=500`),
  candidates: (runId: string) =>
    send<{ items: Candidate[]; total: number }>(`/runs/${runId}/candidates?limit=200`),
  candidate: (runId: string, id: string) =>
    send<CandidateDetail>(`/runs/${runId}/candidates/${id}`),
  behaviour: (runId: string, id: string) =>
    send<VesselBehaviour>(`/runs/${runId}/candidates/${id}/behaviour`),
  forward: (runId: string) => send<Forward>(`/runs/${runId}/forward`),
  decision: (runId: string) => send<DecisionDetail>(`/runs/${runId}/decision`),
  sensitivity: (runId: string) => send<Sensitivity>(`/runs/${runId}/sensitivity`),
  forecast: (runId: string) => send<Forecast>(`/runs/${runId}/forecast`),
  integrity: (runId: string) => send<Integrity>(`/runs/${runId}/integrity`),
  presentationInfo: (runId: string) =>
    send<{ available: boolean; sha256?: string; generated_at?: string; label?: string; bytes?: number }>(`/runs/${runId}/presentation-report/info`),
  presentationUrl: (runId: string) => `${API_BASE_URL}/runs/${runId}/presentation-report`,
  evidenceUrl: (runId: string, what: "report" | "package" | "manifest") =>
    `${API_BASE_URL}/runs/${runId}/${what}`,
  artifactUrl: (runId: string, name: string) =>
    `${API_BASE_URL}/runs/${runId}/artifacts/${encodeURIComponent(name)}`,
};

function request(path: string): Promise<Response> {
  return fetch(`${API_BASE_URL}${path}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}

async function backendState(): Promise<CheckState> {
  try {
    const response = await request("/health");
    return response.ok && (await response.json()).status === "ok" ? "ok" : "error";
  } catch {
    return "error";
  }
}

async function databaseState(): Promise<CheckState> {
  try {
    const response = await request("/health/ready");
    return response.ok && (await response.json()).status === "ready" ? "ok" : "error";
  } catch {
    return "unknown";
  }
}

export async function fetchSystemStatus(): Promise<SystemStatus> {
  const [backend, database] = await Promise.all([backendState(), databaseState()]);
  // Readiness is meaningless if the backend itself cannot be reached.
  return { backend, database: backend === "ok" ? database : "unknown", checkedAt: new Date() };
}
