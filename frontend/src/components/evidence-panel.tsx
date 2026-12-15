import { useState } from "react";

import { Badge, Button, Card, EmptyState, Facts, Problem, Section } from "@/components/ui";
import { api, type ApiError, type Asset, type Integrity, type Run } from "@/lib/api";
import { shortHash, utc } from "@/lib/format";

function Export({ run }: { run: Run }) {
  const [checked, setChecked] = useState<{ run: string; result: Integrity } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const result = checked?.run === run.id ? checked.result : null;
  const link = "flex flex-col rounded-md border border-line bg-panel-2/70 px-2.5 py-2 text-xs hover:border-cyan-700 hover:bg-cyan-950/30";

  if (!run.artifacts.some((a) => a.name === "evidence_package.zip")) {
    return <p className="text-xs text-muted">This run has no evidence package.</p>;
  }
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-3 gap-2">
        <a className={link} href={api.evidenceUrl(run.id, "report")} aria-label="Report (PDF)">
          <span className="font-medium text-slate-100">Report (PDF)</span>
          <span className="text-[11px] text-muted">Findings, limitations, provenance</span>
        </a>
        <a className={link} href={api.evidenceUrl(run.id, "package")} aria-label="Evidence package">
          <span className="font-medium text-slate-100">Evidence package</span>
          <span className="text-[11px] text-muted">ZIP of every input and artifact</span>
        </a>
        <a className={link} href={api.evidenceUrl(run.id, "manifest")} aria-label="Manifest">
          <span className="font-medium text-slate-100">Manifest</span>
          <span className="text-[11px] text-muted">SHA-256 of each file</span>
        </a>
      </div>
      <div>
        <Button primary onClick={() => {
          setError(null);
          api.integrity(run.id).then((r) => setChecked({ run: run.id, result: r })).catch(setError);
        }}>
          Check integrity
        </Button>
      </div>
      {result && (
        <div role="status" data-testid="integrity" className="text-xs">
          <Badge tone={result.status === "VERIFIED" ? "good" : result.status === "FAILED" ? "bad" : "neutral"}>
            {result.status}
          </Badge>{" "}
          {result.files_checked} stored files re-hashed
          {result.problems.map((p) => <p key={p} className="text-red-300">{p}</p>)}
          <p className="mt-0.5 text-[11px] text-muted">
            Integrity shows files are unchanged since publication, not that the result is right.
          </p>
        </div>
      )}
      {error && <Problem error={error} />}
    </div>
  );
}

export function EvidencePanel({ assets, run }: { assets: Asset[]; run: Run | null }) {
  return (
    <>
      {run ? (
        <Section title="Investigation report and evidence" step={9} testid="export">
          <Export run={run} />
        </Section>
      ) : (
        <Section title="Investigation report and evidence" step={9}>
          <EmptyState title="No completed investigation selected">
            Reports and evidence packages are produced for each completed run.
          </EmptyState>
        </Section>
      )}
      <Section title="Input provenance" testid="provenance">
        {!assets.length && <p className="text-xs text-muted">No inputs attached.</p>}
        <ul className="space-y-2">
          {assets.map((a) => (
            <li key={a.id}><Card>
              <Facts rows={[
                [a.kind.replace("_", " "), a.data_mode],
                ["provider", a.provider ?? "not stated"],
                ["product", a.product_id ?? "not stated"],
                ["license", a.license ?? "not stated"],
                ["SHA-256", <span key="h" className="font-mono" title={a.sha256}>{shortHash(a.sha256)}…</span>],
                ["size", `${(a.size_bytes / 1024).toFixed(1)} KiB`],
              ]} />
            </Card></li>
          ))}
        </ul>
      </Section>
      {run && (
        <Section title="Run record" testid="run-record">
          <Facts rows={[
            ["Run", <span key="r" className="font-mono">{run.id}</span>],
            ["Created", utc(run.created_at)],
            ["Methodology", run.methodology_id ?? "not recorded (no forward stage)"],
            ["Seed", run.seed],
            ["Config hash", <span key="c" className="font-mono" title={run.config_hash}>{shortHash(run.config_hash)}…</span>],
            ["Input hash", <span key="i" className="font-mono" title={run.input_hash}>{shortHash(run.input_hash)}…</span>],
            ["Code commit", <span key="g" className="font-mono">{run.code_commit ? `${run.code_commit.slice(0, 12)}${run.code_commit.endsWith("-dirty") ? " (uncommitted changes)" : ""}` : "unknown"}</span>],
            ["Python", run.dependency_versions?.python ?? "—"],
          ]} />
        </Section>
      )}
      {run && !!run.artifacts.length && (
        <Section title={`Run artifacts (${run.artifacts.length})`} testid="artifacts">
          <ul className="space-y-0.5 text-xs">
            {run.artifacts.map((a) => (
              <li key={a.name} className="flex justify-between gap-2">
                <a className="font-mono text-sky-300 hover:underline" href={api.artifactUrl(run.id, a.name)}>
                  {a.name}
                </a>
                <span className="text-muted tabular-nums">{(a.bytes / 1024).toFixed(0)} KiB</span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}
