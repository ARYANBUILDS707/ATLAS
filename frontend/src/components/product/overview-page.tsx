"use client";

import { useEffect, useMemo, useState } from "react";

import { Dialog, LinkButton, Primary, Status, TypeTag } from "@/components/product/kit";
import { type Site, SitesMap } from "@/components/product/sites-map";
import { api, type RunItem, type Slick } from "@/lib/api";
import { caseType, type CaseType, GROUPS, shortTitle } from "@/lib/cases";
import { DECISION_PLAIN, footprint, useCases, useSelectedCase, utcText } from "@/lib/product";

type Extra = { runs: RunItem[]; slick: Slick | null };

export function OverviewPage() {
  const { cases, assets, error } = useCases();
  const [selected, setSelected] = useSelectedCase();
  const [extra, setExtra] = useState<Record<string, Extra>>({});
  const [picked, setGroup] = useState<CaseType | null>(null);
  const [dialog, setDialog] = useState(false);

  useEffect(() => {
    if (!cases) return;
    Promise.all(cases.map((c) => Promise.all([
      api.runs(c.id).then((r) => r.items).catch(() => [] as RunItem[]),
      api.slicks(c.id).then((r) => r.items.at(-1) ?? null).catch(() => null),
    ]))).then((all) => setExtra(Object.fromEntries(cases.map((c, i) => [c.id, { runs: all[i][0], slick: all[i][1] }]))));
  }, [cases]);

  const completed = (id: string) => extra[id]?.runs.find((r) => r.job.state === "SUCCEEDED");
  const rank = (a: { id: string; created_at: string }, b: { id: string; created_at: string }) =>
    Number(!!completed(b.id)) - Number(!!completed(a.id)) || b.created_at.localeCompare(a.created_at);

  // What is shown: the URL/last-used case, else the most relevant real investigation (completed first).
  // Derived while rendering; nothing here changes stored data.
  // The category, map markers and summary all derive from this one case. A category with nothing stored
  // (picked but empty) shows no investigation rather than one from another category.
  const chosen = useMemo(() => {
    const list = cases ?? [];
    const base = list.find((c) => c.id === selected)
      ?? [...list].filter((c) => caseType(c) === "real_incident").sort(rank)[0] ?? null;
    return picked && base && caseType(base) !== picked ? null : base;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cases, selected, extra, picked]);
  const group: CaseType = picked ?? (chosen ? caseType(chosen) : "real_incident");
  const chooseGroup = (g: CaseType) => {
    const first = (cases ?? []).filter((c) => caseType(c) === g).sort(rank)[0];
    if (first) { setSelected(first.id); setGroup(null); } else setGroup(g);
  };
  const inGroup = useMemo(() => (cases ?? []).filter((c) => caseType(c) === group).sort(rank),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [cases, group, extra]);

  const sites = useMemo<Site[]>(() => inGroup.flatMap((c) => {
    const box = footprint(c, assets[c.id], extra[c.id]?.slick);
    return box ? [{ id: c.id, title: shortTitle(c.title), kind: group === "synthetic" ? "synthetic" as const : "real" as const, box }] : [];
  }), [inGroup, assets, extra, group]);

  const status = (id: string) => {
    const e = extra[id];
    if (!e) return <Status tone="info">Loading…</Status>;
    if (e.runs.some((r) => ["QUEUED", "RUNNING"].includes(r.job.state))) return <Status tone="wait">Running</Status>;
    if (completed(id)?.decision) return <Status tone="ok">Investigated</Status>;
    const c = cases?.find((x) => x.id === id);
    const hasAis = assets[id]?.some((a) => a.kind === "ais_csv");
    const hasForcing = assets[id]?.some((a) => a.kind === "forcing_nc");
    if (e.slick?.review_status === "accepted") {
      if (c && caseType(c) === "real_benchmark") return <Status tone="info">Detection accepted</Status>;
      return hasAis && hasForcing ? <Status tone="wait">Ready to investigate</Status> : <Status tone="info">Needs vessel and ocean data</Status>;
    }
    if (e.slick?.review_status === "pending") return <Status tone="wait">Awaiting review</Status>;
    if (assets[id]?.some((a) => a.kind === "sar_geotiff")) return <Status tone="info">Image loaded</Status>;
    return <Status tone="info">No image yet</Status>;
  };

  const run = chosen ? completed(chosen.id) : undefined;
  const counts = Object.fromEntries(GROUPS.map((g) => [g.id, (cases ?? []).filter((c) => caseType(c) === g.id).length]));

  return (
    <div data-testid="overview" className="product flex min-h-0 flex-1 flex-col overflow-y-auto bg-slate-100 text-slate-800 lg:overflow-hidden">
      <div className="border-b border-slate-200 bg-white px-8 py-4">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900">Overview</h2>
            <p className="mt-0.5 max-w-3xl text-sm leading-snug text-slate-600">
              ATLAS looks for possible oil spills in satellite radar images, traces where a slick may have come from,
              and checks which recorded vessels passed nearby.
            </p>
          </div>
          <Primary onClick={() => setDialog(true)} data-testid="new-investigation-button">New investigation</Primary>
        </div>
      </div>
      <div className="mx-auto grid min-h-0 w-full max-w-[1600px] flex-1 grid-cols-[minmax(0,1fr)] gap-5 px-4 py-4 sm:px-8 sm:py-5 lg:grid-cols-[minmax(0,1fr)_400px]">
        <div className="h-[420px] min-h-0 lg:h-auto"><SitesMap sites={sites} selected={chosen?.id ?? null} onSelect={(id) => { setSelected(id); setGroup(null); }} /></div>
        <div className="flex min-h-0 flex-col gap-4">
          {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-800">Could not load investigations. Check that the ATLAS service is running, then reload.</p>}
          {chosen ? (
            <section aria-label="Selected investigation" data-testid="overview-selected" className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="font-display text-lg font-semibold leading-snug text-slate-900" title={chosen.title}>{shortTitle(chosen.title)}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2"><TypeTag c={chosen} />{status(chosen.id)}</div>
              <p className="mt-2 text-sm text-slate-600">Satellite image: {utcText(chosen.observation_time)}</p>
              {run?.decision && (
                <p className="mt-2 text-sm font-medium text-slate-900" data-testid="overview-decision">
                  {DECISION_PLAIN[run.decision.state]?.title ?? "Investigation complete."}
                </p>
              )}
              <div className="mt-3 flex flex-wrap gap-2">
                {run ? (
                  <>
                    <LinkButton primary href={`/investigation?case=${chosen.id}`}>View results</LinkButton>
                    <LinkButton href={`/reports`}>Report</LinkButton>
                  </>
                ) : (
                  <>
                    <LinkButton primary href={`/detection?case=${chosen.id}`}>Detect possible oil spills</LinkButton>
                    {caseType(chosen) !== "real_benchmark" && <LinkButton href={`/investigation?case=${chosen.id}`}>Investigation</LinkButton>}
                  </>
                )}
              </div>
            </section>
          ) : (
            <section className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">Select a location on the map or a row below.</section>
          )}
          <section aria-label="Investigations" data-testid="overview-cases" className="flex min-h-0 flex-1 flex-col rounded-xl border border-slate-200 bg-white">
            <div role="tablist" aria-label="Investigation type" className="flex gap-1 border-b border-slate-100 p-1.5">
              {GROUPS.map((g) => (
                <button key={g.id} type="button" role="tab" aria-selected={group === g.id} title={g.hint}
                  onClick={() => chooseGroup(g.id)} data-testid={`group-${g.id}`}
                  className={`flex-1 rounded-lg px-2 py-1.5 text-xs font-semibold ${group === g.id ? "bg-[#0b2a4a] text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                  {g.label} <span className="font-normal opacity-70">{counts[g.id]}</span>
                </button>
              ))}
            </div>
            <ul className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto">
              {!inGroup.length && <li className="p-4 text-sm text-slate-500">None stored.</li>}
              {inGroup.map((c) => (
                <li key={c.id}>
                  <button type="button" onClick={() => { setSelected(c.id); setGroup(null); }} data-testid="overview-case" title={c.title}
                    className={`flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left text-sm hover:bg-slate-50 ${chosen?.id === c.id ? "bg-sky-50" : ""}`}>
                    <span className="min-w-0 truncate text-slate-800">{shortTitle(c.title)}</span>
                    {status(c.id)}
                  </button>
                </li>
              ))}
            </ul>
          </section>
          {group === "synthetic" && <p className="text-xs text-slate-500">Synthetic demos use simulated vessels. They are not real vessel evidence.</p>}
        </div>
      </div>
      {dialog && (
        <Dialog title="New investigation" onClose={() => setDialog(false)} testid="new-investigation">
          <p className="mb-4 text-sm text-slate-600">ATLAS does not monitor satellites continuously. Every investigation starts from a specific satellite image.</p>
          <div className="grid gap-3 md:grid-cols-3">
            <div className="rounded-xl border border-slate-200 p-4">
              <p className="font-semibold text-slate-900">Open a prepared investigation</p>
              <p className="mt-1 text-sm text-slate-600">Select an observation on the map or in the list, then detect and investigate.</p>
              <button type="button" onClick={() => setDialog(false)} className="mt-3 text-sm font-medium text-sky-700 hover:underline">Choose from the list</button>
            </div>
            <div className="rounded-xl border border-slate-200 p-4">
              <p className="font-semibold text-slate-900">Upload a new satellite image</p>
              <p className="mt-1 text-sm text-slate-600">Create the investigation and upload an image, vessel reports and wind and current data in Research mode.</p>
              <div className="mt-3"><LinkButton href="/research">Open Research mode</LinkButton></div>
            </div>
            <div className="rounded-xl border border-slate-200 p-4">
              <p className="font-semibold text-slate-900">Acquire external data</p>
              <p className="mt-1 text-sm text-slate-600">Sentinel-1, vessel tracks (NOAA), ERA5 wind and ocean currents are fetched with command-line tools in <code>scripts/</code>. Fetching from this app is not built yet.</p>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
