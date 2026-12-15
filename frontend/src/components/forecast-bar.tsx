import type { Forecast } from "@/lib/api";

/** Forward drift of the observed slick: its own control, apart from the origin timeline. */
export function ForecastBar({ forecast, hours, onChange }: {
  forecast: Forecast;
  hours: number;
  onChange: (hours: number) => void;
}) {
  const shown = forecast.slices.find((s) => s.hours_after === hours);
  const reasons = [...new Set(forecast.attempts.flatMap((a) => a.failures.map((f) => f.message)))];

  return (
    <div data-testid="forecast" className="flex flex-wrap items-center gap-3 border-t border-line bg-panel px-4 py-1.5 text-xs">
      <span className="font-medium" title="Forward drift of the observed slick: a model simulation, not a forecast">Possible future movement</span>
      {forecast.status === "AVAILABLE" ? (
        <>
          <input type="range" aria-label="Forward drift hours" min={0} max={forecast.hours ?? 0} step={1}
            value={hours} onChange={(e) => onChange(Number(e.target.value))} className="w-48 accent-amber-500" />
          <span>
            {hours === 0 ? `off (up to +${forecast.hours} h)`
              : `+${hours} h · ${shown?.time.slice(11, 16)} UTC · ${Math.round((shown?.surviving_fraction ?? 0) * 100)}% surviving`}
          </span>
          <span className="text-muted">Retrospective simulation, not a validated forecast; not used in scores.</span>
        </>
      ) : (
        <span className="text-muted">
          {forecast.status === "NOT_RUN" ? forecast.semantics : `Unavailable: ${reasons.join("; ")}`}
        </span>
      )}
    </div>
  );
}
