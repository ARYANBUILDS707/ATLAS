# ATLAS engineering rules

## Read first
- `docs/PROGRESS.md`: current state
- `docs/DEVELOPMENT_PLAN.md`: module scope and acceptance
- `docs/IMPLEMENTATION_AMENDMENT.md`: precedence over V3
- `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`
- `docs/ATLAS_V3_SPECIFICATION.pdf`: scientific source of truth; never modify

## Process
- Work on one module at a time; stop when it is done. No unrelated modules.
- Never commit or push without explicit approval.
- Do not invent requirements. Log ambiguities in `docs/DECISIONS.md` and ask.
- Scientific changes need explicit approval and a decision record.
- Update `docs/PROGRESS.md` with evidence; record defects and limitations.

## Honesty
- Never fabricate tests, results, performance or accuracy.
- A test that was not executed is NOT RUN.
- Scores are compatibility indices, never probability or guilt.
- Forward consistency is not independent source verification.
- Label data as real, synthetic or mixed.

## Boundaries
- `science/` imports no FastAPI, database or frontend code.
- Truth code in `evaluation/` shares no solver code with `science/`.
- API and jobs never read `evaluation/truth/`.
- No database queries inside integration loops; no per-particle Python loops.
- No scientific computation inside HTTP requests.

## Environment
- macOS arm64. Python 3.12 via `uv` (system `python3` is newer). `pnpm` for Node.
- No new dependencies or infrastructure without a stated need.
- Never commit secrets or large raw datasets; keep small fixtures versioned.
- Keep documentation short and actionable.
