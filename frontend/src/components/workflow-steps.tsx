/** The investigation workflow, as a progress indicator derived from what exists. */
export function WorkflowSteps({ steps, blocked }: {
  steps: { label: string; done: boolean }[];
  blocked?: boolean;
}) {
  const current = steps.findIndex((s) => !s.done);
  return (
    <nav aria-label="Investigation workflow" data-testid="workflow"
      className="relative flex w-full min-w-0 max-w-full items-center gap-1 overflow-x-auto border-b border-line bg-panel/80 px-4 py-1.5">
      <ol className="flex min-w-max items-center gap-1 text-[11px]">
        {steps.map((step, index) => {
          const state = step.done ? "done" : index === current ? (blocked && index >= 5 ? "blocked" : "current") : "pending";
          const tone = {
            done: "border-emerald-700/70 bg-emerald-950/40 text-emerald-200",
            current: "border-cyan-500 bg-cyan-950/50 text-cyan-100 shadow-[0_0_0_1px_rgba(34,184,216,0.25)]",
            blocked: "border-red-700 bg-red-950/50 text-red-200",
            pending: "border-line text-muted",
          }[state];
          return (
            <li key={step.label} className="flex items-center gap-1" data-state={state}
              aria-current={state === "current" ? "step" : undefined}>
              <span className={`flex items-center gap-1.5 rounded-full border px-2 py-0.5 ${tone}`}>
                <span aria-hidden className="font-semibold tabular-nums">{step.done ? "✓" : index + 1}</span>
                {step.label}
                <span className="sr-only">{state}</span>
              </span>
              {index < steps.length - 1 && <span aria-hidden className="h-px w-3 bg-line" />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
