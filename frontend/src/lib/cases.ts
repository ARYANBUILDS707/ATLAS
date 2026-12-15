import type { Case } from "@/lib/api";

export type CaseType = "real_incident" | "real_benchmark" | "synthetic";

/** The three case types the interface keeps apart. Derived from the stored data mode and title. */
export function caseType(c: Pick<Case, "data_mode" | "title">): CaseType {
  if (c.data_mode !== "real") return "synthetic";
  return /benchmark/i.test(c.title) ? "real_benchmark" : "real_incident";
}

export const CASE_TYPE_LABEL: Record<CaseType, string> = {
  real_incident: "Real incident investigation",
  real_benchmark: "Real satellite detection benchmark",
  synthetic: "Controlled synthetic investigation",
};

export const CASE_TYPE_HINT: Record<CaseType, string> = {
  real_incident: "Real satellite, vessel and ocean data. Any result is a lead for review, never proof.",
  real_benchmark: "A real labelled satellite tile for checking detection only; no vessels involved.",
  synthetic: "Simulated vessels and slick for testing the full workflow. Not real vessel evidence.",
};

export const DECISION_TEXT: Record<string, string> = {
  SUPPORTED_LEADS: "A vessel stands out, as an UNVERIFIED lead for expert review",
  AMBIGUOUS: "Multiple vessels have similar evidence",
  UNKNOWN_SOURCE: "No vessel can be reliably distinguished",
  BLOCKED: "Supporting data is incomplete, so no vessel was tested",
};

export function decisionText(state: string | null | undefined): string {
  if (!state) return "No decision yet";
  return DECISION_TEXT[state] ?? state.replaceAll("_", " ").toLowerCase();
}

/** A readable name: drops the parenthetical notes that case titles carry. Full title stays a tooltip. */
export function shortTitle(title: string): string {
  return title.replace(/^REAL\s+/i, "").replace(/^BENCHMARK DEMO,\s*/i, "Benchmark: ").split(" (")[0].trim();
}

export const GROUPS: { id: CaseType; label: string; hint: string }[] = [
  { id: "real_incident", label: "Real observations", hint: "Real satellite images of possible spills" },
  { id: "real_benchmark", label: "Benchmarks", hint: "Real labelled images for checking detection only" },
  { id: "synthetic", label: "Synthetic demos", hint: "Simulated vessels and slicks for testing" },
];
