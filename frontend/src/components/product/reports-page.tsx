"use client";

import { useEffect, useState } from "react";

import { ErrorNote, LinkButton, Page, Panel, Secondary, Status, TypeTag } from "@/components/product/kit";
import { api, type Case, type Integrity, type Run, type RunItem } from "@/lib/api";
import { shortTitle } from "@/lib/cases";
import { DECISION_PLAIN, friendly, utcText } from "@/lib/product";

type Row = { c: Case; r: RunItem };
const BTN = "rounded-lg px-3.5 py-2 text-sm font-semibold transition";

export function ReportsPage() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<{ text: string; detail: string } | null>(null);
  useEffect(() => {
    api.cases().then(async ({ items }) => {
      const all = await Promise.all(items.map((c) =>
        api.runs(c.id).then((x) => x.items.map((r) => ({ c, r }))).catch(() => [] as Row[])));
      setRows(all.flat().filter(({ r }) => r.job.state === "SUCCEEDED")
        .sort((a, b) => b.r.created_at.localeCompare(a.r.created_at)));
    }).catch((e) => setError(friendly(e)));
  }, []);
  return (
    <Page testid="reports" title="Reports"
      intro="Each completed investigation has a PDF report and an evidence package. Checking integrity confirms the files are unchanged; it does not establish responsibility or legal admissibility.">
      {error && <ErrorNote error={error} />}
      {rows && rows.length === 0 && <Panel><p className="text-sm text-slate-600">No completed investigations yet. Run one from the Investigation page.</p></Panel>}
      {!rows && !error && <p className="text-sm text-slate-500">Loading reports…</p>}
      <div className="space-y-3" data-testid="reports-table">
        {(rows ?? []).map(({ c, r }) => <ReportRow key={r.run_id} c={c} r={r} />)}
      </div>
    </Page>
  );
}

function ReportRow({ c, r }: Row) {
  const [run, setRun] = useState<Run | null>(null);
  const [integrity, setIntegrity] = useState<Integrity | null>(null);
  const [checking, setChecking] = useState(false);
  const [presentation, setPresentation] = useState<{ available: boolean; generated_at?: string; label?: string } | null>(null);
  useEffect(() => {
    let live = true;
    api.presentationInfo(r.run_id).then((v) => live && setPresentation(v)).catch(() => live && setPresentation(null));
    return () => { live = false; };
  }, [r.run_id]);
  const plain = r.decision ? DECISION_PLAIN[r.decision.state] : null;
  return (
    <Panel testid="report-row">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <p className="font-display text-base font-semibold text-slate-900" title={c.title}>{shortTitle(c.title)}</p>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600">
            <TypeTag c={c} /><span>Observed {utcText(c.observation_time)}</span><span>Completed {utcText(r.job.finished_at ?? r.created_at)}</span>
          </div>
          <p className="mt-2 text-sm font-medium text-slate-900">{plain?.title ?? "No decision recorded."}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <LinkButton href={`/investigation?case=${c.id}`}>View investigation</LinkButton>
          <a className={`${BTN} bg-[#0b2a4a] text-white hover:bg-[#123a63]`} href={api.evidenceUrl(r.run_id, "report")} download data-testid="download-report">Download PDF</a>
          <a className={`${BTN} border border-slate-300 bg-white text-slate-700 hover:bg-slate-50`} href={api.evidenceUrl(r.run_id, "package")} download data-testid="download-evidence">Download evidence</a>
        </div>
      </div>
      {presentation?.available && (
        <p className="mt-3 text-sm text-slate-600" data-testid="presentation-report">
          A presentation version with the newer layout is also available:{" "}
          <a className="font-medium text-sky-700 underline" href={api.presentationUrl(r.run_id)} download>Download presentation report</a>
          <span className="block text-xs text-slate-500">{presentation.label} Generated {utcText(presentation.generated_at)}.</span>
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Secondary disabled={checking} data-testid="check-integrity" onClick={() => {
          setChecking(true);
          api.integrity(r.run_id).then(setIntegrity).catch(() => setIntegrity({ status: "UNAVAILABLE", problems: ["The check could not run."], manifest_sha256: null, files_checked: 0 })).finally(() => setChecking(false));
        }}>{checking ? "Checking…" : "Check integrity"}</Secondary>
        {integrity && (
          <Status testid="integrity-result" tone={integrity.status === "VERIFIED" ? "ok" : "bad"}>
            {integrity.status === "VERIFIED" ? `Verified: ${integrity.files_checked} files unchanged` : `${integrity.status}: ${integrity.problems.join("; ")}`}
          </Status>
        )}
      </div>
      <details className="mt-3 text-sm" onToggle={() => { if (!run) api.run(r.run_id).then(setRun).catch(() => {}); }} data-testid="provenance">
        <summary className="cursor-pointer text-slate-600">Data provenance and technical details</summary>
        {!run ? <p className="mt-2 text-slate-500">Loading…</p> : (
          <div className="mt-2 grid gap-3 text-xs text-slate-600 md:grid-cols-2">
            <div>
              <p className="font-semibold text-slate-800">Inputs</p>
              <p className="break-all">Input hash {run.input_hash}</p>
              <p className="break-all">Configuration hash {run.config_hash}</p>
            </div>
            <div>
              <p className="font-semibold text-slate-800">Method and software</p>
              <p className="break-all">Method {run.methodology_id}</p>
              <p className="break-all">Code {run.code_commit}{run.code_commit?.endsWith("-dirty") ? " (uncommitted changes when it ran)" : ""}</p>
              <p>Attribution validation: {run.validation.scientific_validation}; MVP acceptance {run.validation.mvp_acceptance.replaceAll("_", " ").toLowerCase()}</p>
              <p>{run.artifacts.length} stored result files</p>
            </div>
          </div>
        )}
      </details>
    </Panel>
  );
}
