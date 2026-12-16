import { Block, Equation, Term } from "@/components/ui";
import { isV3, num, type ScienceConfig } from "@/components/research/config";

/** The run's transport settings, grouped, each with a one-line meaning. Values come from the run. */
export function RunConfiguration({ config, seed, methodologyId, recorded }: {
  config: ScienceConfig | null;
  seed: number | null;
  methodologyId: string | null;
  recorded: boolean;
}) {
  if (!config?.transport) {
    return (
      <Block title="Run configuration" testid="run-configuration">
        <p className="text-[13px] text-slate-500">The scientific configuration has not loaded.</p>
      </Block>
    );
  }
  const t = config.transport;
  const total = t.members && t.particles_per_member ? t.members * t.particles_per_member : null;
  const groups: { title: string; rows: [string, string, string][] }[] = [
    { title: "Ensemble", rows: [
      ["Ensemble members", num(t.members, 0), "Model variants, each with its own windage, current bias and diffusivity."],
      ["Particles per member", num(t.particles_per_member, 0), "Simulated oil parcels started inside the observed slick."],
      ["Total particles", total === null ? "unavailable" : total.toLocaleString("en-US"), "Members × particles per member."],
      ["Random seed", seed === null ? "chosen at start" : String(seed), "Fixes every random draw, so the run can be reproduced exactly."],
    ] },
    { title: "Time", rows: [
      ["Historical duration", t.horizon_hours === undefined ? "unavailable" : `${num(t.horizon_hours, 1)} h`, "How far back before the satellite image the particles are traced."],
      ["Integration time step", t.integration_step_s === undefined ? "unavailable" : `${num(t.integration_step_s / 60, 1)} min`, "Length of one numerical step (run backwards, so the step is negative)."],
    ] },
    { title: "Wind", rows: [
      ["Windage range", t.windage_min === undefined ? "unavailable" : `${num(t.windage_min * 100, 1)}–${num((t.windage_max ?? 0) * 100, 1)} % of wind speed`, "Share of the 10 m wind that drags floating oil; one value per member, drawn uniformly."],
    ] },
    { title: "Currents", rows: [
      ["Current bias", t.current_bias_sigma_ms === undefined ? "unavailable" : `σ ${num(t.current_bias_sigma_ms)} m/s, bounded at ±${num(t.current_bias_bound_ms)} m/s`, "A constant error added to the current for each member, east and north, to represent model error."],
    ] },
    { title: "Diffusion", rows: [
      ["Diffusivity K", t.diffusivity_min_m2_s === undefined ? "unavailable" : `${num(t.diffusivity_min_m2_s, 1)}–${num(t.diffusivity_max_m2_s, 1)} m²/s (${t.diffusivity_distribution ?? "distribution not recorded"})`, "Strength of random spreading for small-scale motion the fields do not resolve."],
    ] },
    { title: "Mapping", rows: [
      ["Density grid", config.density?.grid_cell_m === undefined ? "unavailable" : `${num(config.density.grid_cell_m / 1000, 1)} km cells`, "Particle positions are counted on an equal-area grid at every saved time."],
      ["Mass regions", config.density?.mass_region_levels?.map((l) => `${l * 100}%`).join(" and ") ?? "unavailable", "Smallest areas holding that share of surviving particles."],
    ] },
  ];
  return (
    <Block title="Run configuration" testid="run-configuration"
      aside={<span className="text-xs text-slate-500">{recorded ? "Recorded with this run" : "Approved configuration; no run selected"} · {methodologyId ?? "methodology not recorded"}</span>}>
      <div className="grid gap-4 sm:grid-cols-2">
        {groups.map((group) => (
          <div key={group.title}>
            <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-cyan-800">{group.title}</h4>
            <dl className="space-y-1.5 text-[13px]">
              {group.rows.map(([name, value, meaning]) => (
                <div key={name}>
                  <dt className="flex flex-wrap justify-between gap-x-2"><span className="text-slate-600">{name}</span>
                    <span className="font-medium tabular-nums text-slate-900">{value}</span></dt>
                  <dd className="text-xs leading-snug text-slate-500">{meaning}</dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </div>
    </Block>
  );
}

/** The transport equation implemented in atlas_science.transport (V3 p8). */
export function TransportModel({ config, methodologyId }: { config: ScienceConfig | null; methodologyId: string | null }) {
  if (!isV3(methodologyId)) {
    return (
      <Block title="Transport model" testid="transport-model">
        <p className="text-[13px] text-slate-600">
          The equations for methodology {methodologyId ?? "(not recorded)"} are not described in this interface.
        </p>
      </Block>
    );
  }
  const t = config?.transport;
  const step = t?.integration_step_s;
  return (
    <Block title="Transport model" testid="transport-model">
      <Equation testid="transport-equation">{`v(x, t) = u_current(x, t) + w · u_wind(x, t) + b

X_mid = X + (Δt / 2) · v(X, t)
X_new = X + Δt · v(X_mid, t + Δt/2) + √(2 K |Δt|) · Z${step ? `

Δt = −${num(step / 60, 1)} min (backwards in time)` : ""}`}</Equation>
      <ul className="mt-3 space-y-2 text-[13px] leading-snug text-slate-700">
        <li><b className="text-slate-900">Ocean current, u_current.</b> Surface current from the environmental file, interpolated in space and time. It is the main term moving the oil.</li>
        <li><b className="text-slate-900">Wind, w · u_wind.</b> The 10 m wind multiplied by the <Term label="windage" explain="the fraction of wind speed transferred to floating oil" /> w{t?.windage_min !== undefined ? ` (${num(t.windage_min * 100, 1)}–${num((t.windage_max ?? 0) * 100, 1)} %)` : ""}.</li>
        <li><b className="text-slate-900">Numerical particle transport.</b> A midpoint (second-order) step: the velocity is evaluated half a step ahead and then applied for the full step. A particle is lost if it leaves the data, the grid or touches land; it is never moved back.</li>
        <li><b className="text-slate-900">Ensemble uncertainty, b and w.</b> Each member draws its own windage, current bias b and diffusivity K from the seed, so the spread of members shows how sensitive the result is to uncertain physics.</li>
        <li><b className="text-slate-900">Diffusion, √(2K|Δt|) · Z.</b> Random spreading with Z drawn from a standard normal distribution. Run backwards it widens the search area; it is a search heuristic, not reversed diffusion.</li>
      </ul>
      <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
        The shaded density and the 50% and 90% regions are model-conditional mass regions. They are not calibrated probabilities of where a source was.
      </p>
    </Block>
  );
}
