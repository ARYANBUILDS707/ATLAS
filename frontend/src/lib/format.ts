export const DASH = "—";

/** Missing evidence is shown as unavailable, never as zero. */
export const score = (value: number | null | undefined, digits = 2) =>
  value === null || value === undefined ? DASH : value.toFixed(digits);

export const percent = (value: number | null | undefined) =>
  value === null || value === undefined ? DASH : `${Math.round(value * 100)}%`;

export const utc = (value: string | null | undefined) =>
  value ? `${value.slice(0, 10)} ${value.slice(11, 16)} UTC` : DASH;

export const clock = (value: string | null | undefined) =>
  value ? `${value.slice(11, 16)}Z` : DASH;

export const shortHash = (value: string) => value.slice(0, 12);

export const words = (code: string) => code.toLowerCase().replaceAll("_", " ");

export const REASONS: Record<string, string> = {
  INVALID_INPUT: "The case inputs are invalid.",
  INVALID_FORCING: "The environmental data cannot support the investigation.",
  NO_USABLE_CANDIDATE: "No recorded vessel had usable compatibility with the origin surfaces.",
  INSUFFICIENT_EVIDENCE: "No candidate passed the evidence gates.",
  INSUFFICIENT_TEMPORAL_COVERAGE: "Too few origin time slices are usable.",
  NO_VALID_SLICE: "No origin time slice is valid.",
  DEGRADED_EVIDENCE: "The only support is degraded by particle loss.",
  TOP_SCORES_WITHIN_MARGIN: "Leading candidates are within the ambiguity margin.",
  RANK_FLIP: "The leading candidate changes across the sensitivity settings.",
  ELIGIBILITY_INSTABILITY: "Whether any vessel is eligible depends on the sensitivity settings.",
  PLAUSIBLE_UNTESTED_ALTERNATIVE: "A plausible vessel was not forward tested.",
};

export const DECISION_TITLES: Record<string, string> = {
  BLOCKED: "Blocked",
  UNKNOWN_SOURCE: "Unknown source",
  AMBIGUOUS: "Ambiguous",
  SUPPORTED_LEADS: "UNVERIFIED CANDIDATE LEAD",
};
