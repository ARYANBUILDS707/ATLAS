/** The investigation workflow as one compact line: where you are and what comes next. */
export function WorkflowSteps({ steps, blocked }: {
  steps: { label: string; done: boolean }[];
  blocked?: boolean;
}) {
  const current = steps.findIndex((s) => !s.done);
  const doneCount = steps.filter((s) => s.done).length;
  const state = current === -1 ? "complete" : blocked && current >= 5 ? "blocked" : "current";
  const now = current === -1 ? "All steps complete" : steps[current].label;
  return (
    <nav aria-label="Investigation workflow" data-testid="workflow"
      className="flex w-full min-w-0 max-w-full items-center gap-4 border-b border-line bg-panel/80 px-5 py-2 text-xs">
      <span className="shrink-0 font-medium text-slate-300" data-state={state}>
        Step {Math.min(doneCount + 1, steps.length)} of {steps.length}
        <span className="sr-only"> {state}</span>
      </span>
      <span className={`truncate font-semibold ${state === "blocked" ? "text-red-300" : "text-cyan-200"}`}>{now}</span>
      <div role="progressbar" aria-valuemin={0} aria-valuemax={steps.length} aria-valuenow={doneCount}
        aria-label="Investigation progress" className="ml-auto hidden h-1.5 w-48 overflow-hidden rounded-full bg-line sm:block">
        <div className={`h-full rounded-full ${state === "blocked" ? "bg-red-400" : "bg-cyan-400"}`}
          style={{ width: `${(doneCount / steps.length) * 100}%` }} />
      </div>
      <ol className="sr-only">
        {steps.map((s, i) => <li key={s.label} data-state={s.done ? "done" : i === current ? "current" : "pending"}>{s.label}</li>)}
      </ol>
    </nav>
  );
}
