"""Regenerate a finished run's PDF report with the current report layout, as a SEPARATE file.

Reads only: the run's stored, hash-checked artifacts and database rows. Writes only OUT_PDF. The
run's own report.pdf, evidence package, manifest, audit log and code identity are not changed; the
regenerated report states where it came from and keeps the run's original code commit.

With --publish the PDF is also stored beside the run as `presentation_report.pdf` with a
`presentation_report.json` record (never overwritten) so the app can offer it, clearly labelled.
It is not one of the run's recorded artifacts: the run's manifest, package and integrity check are
unchanged.

Run from backend/:
  uv run python ../scripts/regenerate_report.py RUN_ID OUT_PDF [--publish]
"""

import hashlib
import json
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from atlas_api.config import get_settings
from atlas_api.db import make_engine
from atlas_api.models import AuditEvent
from atlas_api.reporting.package import report_context
from atlas_api.reporting.report import build_report
from atlas_api.storage import LocalArtifactStore, run_artifact_key


def _tree() -> str:
    root = Path(__file__).resolve().parents[1]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout.strip()
    return f"{head}{'-dirty' if dirty else ''}"


def main(run_id: str, out: Path, publish: bool = False) -> None:
    settings = get_settings()
    engine = make_engine(settings)
    store = LocalArtifactStore(settings.artifact_root)
    with Session(engine) as session:
        view, context, _ = report_context(session, store, uuid.UUID(run_id), require_success=True)
        original = context["software"]["code_commit"]
        context["regenerated"] = (
            f"Regenerated presentation report, {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}, "
            f"with the report builder of working tree {_tree()}, from the run's stored and "
            f"hash-checked artifacts. The scientific results are unchanged. The run itself was "
            f"computed by code {original}. The original report.pdf inside the run's evidence "
            "package is unchanged and remains the record of the run.")
        pdf = build_report(view, context)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pdf)
    digest = hashlib.sha256(pdf).hexdigest()
    print(out, len(pdf), digest)
    if publish:
        rid = uuid.UUID(run_id)
        with Session(engine) as session, session.begin():
            from atlas_api.models import Run
            run = session.get(Run, rid)
            record = {"sha256": digest, "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "report_builder_tree": _tree(), "run_code_commit": run.code_commit,
                      "label": "Regenerated presentation report: new layout, same stored results. "
                               "The run's own report is inside its evidence package and is unchanged."}
            store.publish(run_artifact_key(run.case_id, rid, "presentation_report.pdf"), pdf)
            store.publish(run_artifact_key(run.case_id, rid, "presentation_report.json"),
                          json.dumps(record, indent=1).encode())
            session.add(AuditEvent(case_id=run.case_id, run_id=rid, event_type="presentation_report_published",
                                   details={"sha256": digest}))
        print("published beside the run")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), "--publish" in sys.argv[3:])
