# Cortex handover

Updated: 2026-11-30 (Asia/Calcutta). Agent: Gemini 4 Hydrogen.

## Current scope
Approved: Phase 2 working RAG baseline in 4 small commits (`550f289`, `364ea80`, `c46e174`, and this final commit).

## Status
- Done: Phase 2 implemented across 4 small commits: `chunk_embedding` schema + migration `0003`, `models.py` adapters, `indexing.py` + `cortex index`, `retrieval.py` + `generation.py` (hybrid dense/FTS RRF + strict citation verification), `POST /query` + `cortex query`, and updated docs/tests.
- Verified: Ruff lint, Ruff format check, `git diff --check`, `cortex --help`, and all 29 non-Postgres fixture/API tests pass (3 Postgres tests deselected).
- Not run in this session: Docker Desktop was not running, so `docker compose up -d db`, `alembic upgrade head` (`0003`), `alembic check`, and `pytest -m postgres` (`test_real_postgres_pgvector_and_fts` + existing PG tests) have NOT been executed yet.
- Pending: Run PostgreSQL migration `0003` + `pytest -m postgres` once Docker Desktop is running; user choice of a small public repository + embedding/LLM config for live end-to-end verification.
- Planned: Phase 3 (entity/claim extraction and temporal `valid_at`/`known_at` state), Phase 4 (conflicts and GraphRAG), Phase 5 (incremental sync, evaluation, synthetic demo).

## Avoid
Do not claim PostgreSQL `pgvector`/FTS checks or live LLM/GitHub runs passed until executed against the running database/providers. Do not claim temporal state, entity extraction, or conflict detection exists yet.

## Next session
1. Start Docker Desktop (`docker compose up -d db --wait`), run `uv run --locked alembic upgrade head`, `uv run --locked alembic check`, and `$env:CORTEX_TEST_DATABASE_URL='postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex'; uv run --locked pytest -q`.
2. Read `constraints.md`, `decisions.md`, `flow.md`, `feature.md`, and `test-checklist.md` before modifying code, then present a plan for Phase 3 (entity/claim extraction and temporal state) or live Phase 2 verification.
