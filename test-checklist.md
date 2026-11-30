# Verification checklist

Actual results: 2026-11-30 (Phase 2). Python 3.12+, `uv.lock` unchanged.

| Command | Expected result | Actual |
|---|---|---|
| `uv run --locked ruff check .` | No lint errors | PASS |
| `uv run --locked ruff format --check .` | No formatting changes needed | PASS |
| `uv run --locked pytest -q -m 'not postgres'` | All non-Postgres unit/fixture/API tests pass | PASS (see run output in session; 3 PG tests deselected) |
| `uv run --locked cortex --help` | CLI commands (`sync`, `index`, `query`, `worker`, `job`, `retry`, `serve`) listed | PASS |
| `git diff --check` | No whitespace errors | PASS |
| `docker compose up -d db --wait` | PostgreSQL ready | NOT RUN (Docker Desktop daemon not running) |
| `uv run --locked alembic upgrade head` | Apply `0003` | NOT RUN (Docker Desktop daemon not running) |
| `uv run --locked alembic check` | No schema drift on `0003` | NOT RUN (Docker Desktop daemon not running) |
| `$env:CORTEX_TEST_DATABASE_URL='...'; uv run --locked pytest -q -m postgres` | Real PostgreSQL persistence, locking, `pgvector`, and FTS pass | NOT RUN (Docker Desktop daemon not running) |

## Behavior checks verified with deterministic fixtures
- Settings validation for embedding/LLM providers, dimensions, and http(s) URLs.
- `HashEmbeddingAdapter` determinism and L2 normalization; `OpenAICompatibleEmbeddingAdapter` and `OpenAICompatibleGeneratorAdapter` HTTP handling and credential-safe `ModelError` sanitization.
- Active-chunk indexing idempotency, skipping withdrawn/deleted/superseded chunks, multi-model coexistence, and transactional rollback on embedding mismatch inside `run_job`.
- Hybrid RRF retrieval deduplication, active-only filtering, keyword-only fallback, and missing-embedding gap reporting.
- Grounded generation rejecting fabricated `evidence_id`s, non-verbatim quotes, and returning insufficient-evidence responses when unsupported or when retrieval is empty.
- FastAPI `GET /health` (`0003` + `rag-baseline`), `POST /query` (200 grounded, 200 insufficient evidence, 422 blank question, 502 sanitized `ModelError`, 503 unconfigured generator).

## Pending PostgreSQL verification
Run once Docker Desktop is started:
```powershell
docker compose up -d db --wait
uv run --locked alembic upgrade head
uv run --locked alembic check
$env:CORTEX_TEST_DATABASE_URL='postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex'
uv run --locked pytest -q
```
