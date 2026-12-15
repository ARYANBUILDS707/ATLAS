"""The PDF investigation report. Every number and map comes from stored results.

It makes no legal, admissibility or responsibility claim.
"""

import io
import os
from datetime import datetime
from xml.sax.saxutils import escape

import matplotlib
import shapely.geometry
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

_FONTS = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
_WIDTH = A4[0] - 32 * mm
_SLICK, _TRACK, _FOOTPRINT, _DENSITY = "#c2410c", "#64748b", "#6d28d9", "Blues"
_FORECAST = "#c98500"


def _fonts() -> None:
    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        for name, file in (("DejaVu", "DejaVuSans.ttf"), ("DejaVu-Bold", "DejaVuSans-Bold.ttf"),
                           ("DejaVu-Mono", "DejaVuSansMono.ttf")):
            pdfmetrics.registerFont(TTFont(name, os.path.join(_FONTS, file)))
        pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold")


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontName="DejaVu", fontSize=8.5,
                          leading=11.5)
    return {
        "title": ParagraphStyle("title", parent=body, fontName="DejaVu-Bold", fontSize=17,
                                leading=21),
        "h": ParagraphStyle("h", parent=body, fontName="DejaVu-Bold", fontSize=11, leading=15,
                            spaceBefore=9, spaceAfter=4),
        "body": body,
        "small": ParagraphStyle("small", parent=body, fontSize=7, leading=9,
                                textColor=colors.HexColor("#475569")),
        "cell": ParagraphStyle("cell", parent=body, fontSize=7, leading=9),
        "warn": ParagraphStyle("warn", parent=body, fontName="DejaVu-Bold",
                               textColor=colors.HexColor("#991b1b"), borderColor=colors.HexColor(
                                   "#991b1b"), borderWidth=0.8, borderPadding=6, spaceBefore=8,
                               spaceAfter=8),
    }


def _value(value: object, digits: int = 2) -> str:
    if value is None:
        return "unavailable"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


class _Doc:
    def __init__(self) -> None:
        _fonts()
        self.styles = _styles()
        self.story: list = []

    def text(self, content: str, style: str = "body") -> None:
        self.story.append(Paragraph(escape(content), self.styles[style]))

    def heading(self, content: str) -> None:
        self.text(content, "h")

    def table(self, rows: list[list], widths: list[float] | None = None, header: bool = True
              ) -> None:
        if not rows or (header and len(rows) == 1):
            self.text("None recorded.", "small")
            return
        cells = [[Paragraph(escape(_value(v)), self.styles["cell"]) for v in row] for row in rows]
        table = Table(cells, colWidths=None if widths is None else [w * _WIDTH for w in widths],
                      repeatRows=1 if header else 0, hAlign="LEFT")
        style = [("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                 ("VALIGN", (0, 0), (-1, -1), "TOP")]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")))
        table.setStyle(TableStyle(style))
        self.story.append(table)

    def facts(self, rows: list[tuple[str, object]]) -> None:
        self.table([list(row) for row in rows], [0.32, 0.68], header=False)

    def figure(self, figure, caption: str) -> None:
        png = io.BytesIO()
        figure.savefig(png, format="png", dpi=170, bbox_inches="tight")
        width, height = figure.get_size_inches()
        plt.close(figure)
        png.seek(0)
        scale = min(1.0, _WIDTH / (width * 72))
        self.story.append(KeepTogether([
            Image(png, width=width * 72 * scale, height=height * 72 * scale),
            Paragraph(escape(caption), self.styles["small"]), Spacer(1, 4)]))


def _rings(geometry: dict):
    polygons = (geometry["coordinates"] if geometry["type"] == "MultiPolygon"
                else [geometry["coordinates"]])
    for polygon in polygons:
        for ring in polygon:
            yield [p[0] for p in ring], [p[1] for p in ring]


def _outline(axes, geometry: dict | None, **style) -> None:
    if not geometry:
        return
    label = style.pop("label", None)
    for x, y in _rings(geometry):
        axes.plot(x, y, label=label, **style)
        label = None


def _geographic(axes, latitude: float) -> None:
    import math

    axes.set_aspect(1 / math.cos(math.radians(latitude)))
    axes.set_xlabel("longitude (°E)")
    axes.set_ylabel("latitude (°N)")
    axes.tick_params(labelsize=7)
    axes.ticklabel_format(useOffset=False)


def _origin_map(slick: dict, piece: dict, tracks: list[dict], vessel: str | None):
    figure, axes = plt.subplots(figsize=(6.4, 5.0))
    cells = piece["density"]["features"]
    colormap = plt.get_cmap(_DENSITY)
    for cell in cells:
        x, y = next(_rings(cell["geometry"]))
        axes.fill(x, y, color=colormap(0.25 + 0.7 * cell["properties"]["relative"]), lw=0)
    for feature in piece["regions"]["features"]:
        level = feature["properties"]["level"]
        _outline(axes, feature["geometry"], color="black", lw=1.0 if level == 0.5 else 0.7,
                 ls="-" if level == 0.5 else "--", label=f"{level:.0%} ensemble mass")
    _outline(axes, slick, color=_SLICK, lw=1.8, label="observed slick")
    xs = [x for f in [*cells, {"geometry": slick}] for ring in _rings(f["geometry"])
          for x in ring[0]]
    ys = [y for f in [*cells, {"geometry": slick}] for ring in _rings(f["geometry"])
          for y in ring[1]]
    pad = 0.05
    axes.set_xlim(min(xs) - pad, max(xs) + pad)
    axes.set_ylim(min(ys) - pad, max(ys) + pad)
    for feature in tracks:
        if feature["properties"]["kind"] != "interpolation_supported":
            continue
        chosen = feature["properties"]["vessel_id"] == vessel
        for index, line in enumerate(feature["geometry"]["coordinates"]):
            axes.plot([p[0] for p in line], [p[1] for p in line],
                      color="#047857" if chosen else _TRACK, lw=1.6 if chosen else 0.6,
                      zorder=3 if chosen else 2,
                      label=f"vessel {vessel}" if chosen and index == 0 else None)
    _geographic(axes, sum(ys) / len(ys))
    handles, labels = axes.get_legend_handles_labels()
    unique = dict(zip(labels, handles, strict=True))
    axes.legend(unique.values(), unique.keys(), fontsize=6, loc="upper right")
    return figure


def _series(times: list[str], values: list[float | None], label: str):
    figure, axes = plt.subplots(figsize=(6.4, 1.8))
    x = [datetime.fromisoformat(t) for t in times]
    axes.plot(x, [float("nan") if v is None else v for v in values], color="#1d4ed8", lw=1.4)
    axes.set_ylim(-0.02, 1.02)
    axes.set_ylabel(label, fontsize=7)
    axes.tick_params(labelsize=6)
    axes.grid(lw=0.3, color="#cbd5e1")
    return figure


def _footprint_map(observed: dict | None, simulated: dict | None, latitude: float):
    figure, axes = plt.subplots(figsize=(4.6, 3.6))
    _outline(axes, (observed or {}).get("geometry"), color=_SLICK, lw=1.6,
             label="observed (rasterized)")
    _outline(axes, (simulated or {}).get("geometry"), color=_FOOTPRINT, lw=1.3, ls="--",
             label="simulated")
    _geographic(axes, latitude)
    axes.legend(fontsize=6)
    return figure


_PLAIN = {
    "SUPPORTED_LEADS": "A vessel stands out, as an UNVERIFIED lead for expert review.",
    "AMBIGUOUS": "Multiple vessels have similar evidence; none can be singled out.",
    "UNKNOWN_SOURCE": "No vessel can be reliably distinguished as the source.",
    "BLOCKED": "Supporting data was incomplete, so no vessel was tested.",
}
# Readable score names; the equations stay in the appendix and in the methodology.
_SCORE = {"L": "Origin fit at peak (L)", "S": "Local support (S)",
          "R0": "Preliminary compatibility (R0)", "F": "Forward match, median IoU (F)",
          "R": "Final compatibility (R)"}


def build_report(view, context: dict) -> bytes:
    summary, case, slick = context["summary"], context["case"], context["slick"]
    inputs, candidates = context["inputs"], context["candidates"]
    software, validation = context["software"], summary["validation"]
    decision = summary["decision"]["decision"]
    regenerated = context.get("regenerated")
    doc = _Doc()

    doc.text("ATLAS maritime spill source investigation", "title")
    doc.text(f"Case {summary['case_id']} · run {summary['run_id']}", "small")
    doc.text(f"Scientific validation: {validation['scientific_validation']}. MVP acceptance: "
             f"{validation['mvp_acceptance'].replace('_', ' ')}. Failed criteria: "
             f"{', '.join(validation['failed_criteria']) or 'methodology not assessed'}. "
             f"Data mode: {case.data_mode.upper()}. Research prototype output: not a validated "
             "attribution, not a legal finding.", "warn")
    if regenerated:
        doc.text(regenerated, "small")

    # 1. Executive summary: plain language, no score names
    metrics = slick.metrics or {}
    tested = [c for c in candidates if c["final_score"] is not None]
    shortlisted = [c for c in candidates if (c["selection"] or "").upper() == "SHORTLISTED"]
    transport = view.run.config.get("transport", {})
    slices = view.slices() if view.has("origin_slices.nc") else []
    doc.heading("Executive summary")
    state = decision["state"] if decision else None
    doc.text(_PLAIN.get(state, "No decision was recorded."), "body")
    doc.facts([
        ("What was observed", f"{case.data_mode} observation at {summary['observation_time']} UTC, "
                              f"area {_value(metrics.get('area_km2'))} km², review status "
                              f"{slick.review_status}"),
        ("How far back the origin was traced", f"{transport.get('horizon_hours')} h"),
        ("Vessels assessed", len(candidates)),
        ("Vessels simulated as possible sources", len(tested) or len(shortlisted)),
        ("Simulation particles", (transport.get("members", 0) * transport.get("particles_per_member", 0))
         or "see configuration"),
        ("Particles still in the domain at the end",
         _value(slices[0]["surviving_fraction"]) if slices else "not recorded"),
        ("Possible future movement", view.forecast()["status"].lower().replace("_", " ")),
    ])
    doc.text("Meaning: a ranking of evidence compatibility, not a probability of responsibility. "
             "An unknown or non-vessel source is always possible. The method has failed its own "
             "validation tests, so every lead needs independent investigation.", "small")

    # 2. Main findings
    doc.heading("Main findings")
    if decision is None:
        doc.text("No decision was recorded.")
    else:
        shown = summary["decision"]["presentation"]
        doc.text(f"{shown['decision_label']} (stored state {decision['state']})"
                 f"{' (degraded evidence)' if decision['degraded'] else ''}")
        doc.table([["Reason code"], *[[code] for code in decision["reason_codes"]]])
        if decision["state"] == "SUPPORTED_LEADS":
            doc.text(f"{shown['lead_label']}: "
                     + ", ".join(shown["unverified_candidate_leads"]) + ". " + shown["notice"],
                     "warn")
    detail = summary["decision"]
    doc.facts([("Rank flips across sensitivity", detail["rank_flip"]),
               ("Eligibility instability", detail["eligibility_instability"]),
               ("Plausible vessels not tested", ", ".join(detail["plausible_untested"]) or "none"),
               ("Unknown or non-vessel source", "always possible")])
    doc.facts([
        ("Case title", case.title),
        ("Observation time (UTC)", summary["observation_time"]),
        ("Slick source", slick.source),
        ("Review", f"{slick.review_status}: {slick.review_notes or 'no notes'}"),
        ("Area (km²)", metrics.get("area_km2")),
        ("Perimeter (km)", None if "perimeter_m" not in metrics else metrics["perimeter_m"] / 1000),
        ("Centroid (lat, lon)", f"{metrics.get('centroid_lat', 0):.4f}, "
                                f"{metrics.get('centroid_lon', 0):.4f}"),
        ("Axis ratio", metrics.get("axis_ratio")),
        ("Orientation (° from north)", metrics.get("orientation_deg")),
        ("Lookback horizon (h)", transport.get("horizon_hours")),
    ])

    # 3. Origin and drift maps
    tracks = view.document("tracks.geojson")["features"] if view.has("tracks.geojson") else []
    leader = candidates[0] if candidates else None
    geometry = view.slick_geometry()
    if slices:
        doc.heading("Possible origin (historical reconstruction)")
        doc.text("Model-conditional origin plausibility from the ensemble backtrack. The regions "
                 "hold 50% and 90% of ensemble mass; they are not probability or confidence "
                 "regions and say nothing about slick age.")
        valid = [s for s in slices if s["quality"] != "invalid"]
        if valid:
            wanted = leader["peak_time"] if leader and leader["peak_time"] else valid[0]["time"]
            piece = view.slice_at(datetime.fromisoformat(wanted))
            vessel = leader["vessel_id"] if leader else None
            doc.figure(_origin_map(geometry, piece, tracks, vessel),
                       f"Origin surface at {piece['time']} ({piece['quality']} slice), with "
                       "recorded vessel paths. " + (
                           f"Highlighted: {vessel}, the first listed candidate, at its peak time."
                           if vessel else ""))
        doc.figure(_series([s["time"] for s in slices],
                           [s["surviving_fraction"] for s in slices], "surviving fraction"),
                   "Particle survival by time (observation at the right).")
        picked = slices[::18] + ([slices[-1]] if (len(slices) - 1) % 18 else [])
        rows = [["Time (UTC)", "Quality", "Surviving", "50% area (km²)", "90% area (km²)"]]
        for item in picked:
            regions = view.contours(datetime.fromisoformat(item["time"]))["features"]
            area = {f["properties"]["level"]: f["properties"]["area_m2"] / 1e6 for f in regions}
            rows.append([item["time"], item["quality"], item["surviving_fraction"], area.get(0.5),
                         area.get(0.9)])
        doc.table(rows, [0.3, 0.14, 0.16, 0.2, 0.2])
    _forecast(doc, view.forecast(), geometry, shapely.geometry.shape(geometry).centroid.y)

    # 4. Shortlisted vessel evidence
    doc.heading("Shortlisted vessel evidence")
    doc.text("Vessels whose recorded tracks met the possible origin areas strongly enough to be "
             "simulated as sources. Scores are compatibility indices, not probabilities of "
             "responsibility; 'unavailable' is not zero. All vessels are listed in Appendix A.",
             "small")
    focus = shortlisted or tested
    doc.table([["Vessel", _SCORE["R0"], _SCORE["F"], _SCORE["R"], "Peak time"],
               *[[c["vessel_id"], c["preliminary_score"], c["forward_median_iou"],
                  c["final_score"], (c["peak_time"] or "")[11:16] or None] for c in focus]],
              [0.2, 0.22, 0.22, 0.2, 0.16])
    forward = view.forward()
    doc.heading("Testing possible sources (forward consistency)")
    if not forward["available"]:
        doc.text(f"Not run: {forward['reason']}.")
    else:
        doc.text("Simulated drift from hypothesised releases compared with the observed slick. It "
                 "reuses the backtracking transport model and is not independent verification.")
        doc.table([["Vessel", "Release", "Time", "Status", "IoU", "Survival", "Centroid (km)"],
                   *[[c["vessel_id"], h["hypothesis"]["shape"],
                      h["hypothesis"]["bin_time"][11:16], h["status"], h["iou"], h["survival"],
                      None if h["centroid_error_m"] is None else h["centroid_error_m"] / 1000]
                     for c in forward["candidates"] for h in c["hypotheses"]]],
                  [0.18, 0.11, 0.09, 0.15, 0.13, 0.14, 0.2])
        best = next((h for c in forward["candidates"]
                     if leader and c["vessel_id"] == leader["vessel_id"]
                     for h in c["hypotheses"] if h["hypothesis"]["best"]), None)
        if best and best["footprint"]:
            doc.figure(_footprint_map(forward["observed_footprint"], best["footprint"],
                                      metrics.get("centroid_lat", 0)),
                       f"Best hypothesis of {leader['vessel_id']}: simulated and observed "
                       "footprints on the 1 km evaluation grid.")

    # 5. Scientific limitations
    doc.heading("Scientific limitations and methodology validation")
    doc.table([["Code", "Statement"],
               *[[item["code"], item["statement"]] for item in validation["limitations"]],
               ["MODEL", "Results are conditional on the surface transport model and its stated "
                         "uncertainty ranges; no weathering or oil-fate physics."],
               ["AIS", "Vessels not transmitting AIS cannot be assessed."],
               ["REAL", "No matched real incident has been validated."]], [0.37, 0.63])
    doc.text(f"Methodology ID: {validation['methodology_id'] or 'not recorded'}. Status read when "
             "this report was generated.", "small")

    # 6. Inputs, coverage, sensitivity, reproducibility
    doc.heading("Inputs and provenance")
    doc.table([["Kind", "Mode", "Provider", "Product", "Licence", "SHA-256 (start)"],
               *[[i["kind"], i["data_mode"], i["provider"] or "not stated",
                  i["product_id"] or "not stated", i["license"] or "not stated", i["sha256"][:12]]
                 for i in inputs]], [0.16, 0.1, 0.17, 0.2, 0.22, 0.15])
    preflight = summary.get("preflight") or {}
    doc.heading("Environmental coverage")
    doc.facts([
        ("Preflight", "passed" if preflight.get("passed") else "not recorded"),
        ("Native cadence (h)", None if "native_cadence_s" not in preflight
         else preflight["native_cadence_s"] / 3600),
        ("Maximum current (m/s)", preflight.get("max_current_ms")),
        ("Maximum wind (m/s)", preflight.get("max_wind_ms")),
        ("Domain buffer (km)", None if "buffer_m" not in preflight
         else preflight["buffer_m"] / 1000),
    ])
    sensitivity = view.sensitivity()
    doc.heading("Sensitivity")
    final = sensitivity.get("final") or {}
    doc.table([["Spatial tolerance", "Weight R0 / F", "Order by R"],
               *[[row["tolerance"].removeprefix("tolerance_"), f"{row['weight_r0']} / {row['weight_f']}",
                  " > ".join(row["order"]) or "none eligible"]
                 for row in final.get("sensitivity", [])]], [0.2, 0.15, 0.65])
    doc.heading("Reproducibility")
    commit = software["code_commit"] or "unknown"
    if software["uncommitted_changes"]:
        commit += ": the working tree had uncommitted changes, so this commit does not identify " \
                  "the code that ran"
    doc.facts([("Seed", summary["seed"]), ("Configuration hash", view.run.config_hash),
               ("Input hash", view.run.input_hash), ("Source commit", commit),
               ("Python", software["python"]),
               ("Libraries", ", ".join(f"{k} {v}" for k, v in
                                       sorted(software["dependencies"].items())
                                       if k != "python"))])
    doc.text("The package manifest lists every file with its SHA-256.", "small")

    # Appendix: complete tables, unchanged content
    doc.heading("Appendix A. All assessed vessels")
    doc.text("R0 = 0.75 L + 0.25 S; R = 0.6 R0 + 0.4 F. " + "; ".join(
        f"{k}: {v}" for k, v in _SCORE.items()) + ". 'unavailable' is not zero.", "small")
    doc.table([["Vessel", "L", "S", "R0", "F", "R", "Peak time", "Selection", "Excluded because"],
               *[[c["vessel_id"], c["peak_fit"], c["support_fit"], c["preliminary_score"],
                  c["forward_median_iou"], c["final_score"], (c["peak_time"] or "")[11:16] or None,
                  (c["selection"] or "excluded").lower().replace("_", " "),
                  ", ".join(c["exclusions"]).lower().replace("_", " ") or "-"]
                 for c in candidates]],
              [0.14, 0.055, 0.055, 0.055, 0.115, 0.115, 0.115, 0.13, 0.22])
    doc.heading("Appendix B. AIS evidence and coverage")
    doc.table([["Vessel", "Local coverage", "Global coverage", "Usable bins", "Total bins"],
               *[[c["vessel_id"], c["local_coverage"], c["global_coverage"], c["eligible_bins"],
                  c["total_bins"]] for c in candidates]], [0.3, 0.2, 0.2, 0.15, 0.15])
    doc.heading("Appendix C. AIS anomalies (context only, never scored)")
    doc.table([["Vessel", "Type", "Start", "End", "Value"],
               *[[c["vessel_id"], a["type"], a["start"], a["end"], a["value"]]
                 for c in candidates for a in c["anomalies"]]], [0.2, 0.2, 0.23, 0.23, 0.14])

    def footer(canvas, document):
        canvas.setFont("DejaVu", 6.5)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawString(16 * mm, 9 * mm, f"ATLAS research prototype · validation "
                          f"{validation['scientific_validation']} · run {summary['run_id']}")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"page {document.page}")

    out = io.BytesIO()
    SimpleDocTemplate(
        out, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
        bottomMargin=15 * mm, title="ATLAS investigation report", invariant=1,
    ).build(doc.story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def _forecast(doc: _Doc, forecast: dict, slick: dict, latitude: float) -> None:
    doc.heading("Possible future movement (forward drift of the observed slick)")
    doc.text(forecast["semantics"])
    if forecast["status"] != "AVAILABLE":
        doc.text(f"Forward drift: {forecast['status']}. The historical investigation above does "
                 "not depend on it.")
        doc.table([["Horizon (h)", "Why it could not run"],
                   *[[a["hours"], "; ".join(f["message"] for f in a["failures"])]
                     for a in forecast["attempts"]]], [0.15, 0.85])
        return
    doc.text(f"Retrospective simulation to +{forecast['hours']:g} h from the observation. It is "
             "not part of the origin reconstruction and is not used in any score.")
    doc.table([["Hours after", "Time (UTC)", "Quality", "Surviving", "50% area (km²)",
                "90% area (km²)"],
               *[[f"+{s['hours_after']:g}", s["time"], s["quality"], s["surviving_fraction"],
                  _km2(s["area_m2"].get("0.5")), _km2(s["area_m2"].get("0.9"))]
                 for s in forecast["slices"]]], [0.12, 0.27, 0.12, 0.13, 0.18, 0.18])
    last = [f for f in forecast["contours"]["features"]
            if f["properties"]["hours_after"] == forecast["hours"]]
    if not last:
        return
    figure, axes = plt.subplots(figsize=(4.8, 3.8))
    _outline(axes, slick, color=_SLICK, lw=1.6, label="observed slick")
    for feature in last:
        level = feature["properties"]["level"]
        _outline(axes, feature["geometry"], color=_FORECAST, lw=1.4,
                 ls="-" if level == 0.5 else "--", label=f"{level:.0%} mass at the horizon")
    _geographic(axes, latitude)
    axes.legend(fontsize=6)
    doc.figure(figure, f"Observed slick and simulated mass regions at +{forecast['hours']:g} h.")


def _km2(area_m2: float | None) -> float | None:
    return None if area_m2 is None else area_m2 / 1e6
