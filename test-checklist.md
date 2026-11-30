# Verification checklist

Actual results: 2026-11-24. Python 3.12.9, PostgreSQL 17.12; exact dependency versions in uv.lock.

| Command | Expected result | Actual |
|---|---|---|
| `uv sync --locked` | Locked dependencies install | PASS, 35 packages checked |
| `uv run ruff check .` | No lint errors | PASS |
| `uv run ruff format --check .` | No formatting changes needed | PASS, 26 Python files |
| `$env:CORTEX_TEST_DATABASE_URL='postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex'; uv run pytest -q` | All fixture and PostgreSQL tests pass | PASS, 19 tests, 1 upstream warning |
| `docker compose up -d db`; `docker compose ps` | PostgreSQL ready | PASS, cortex-db-1 healthy on 55432 |
| `uv run alembic upgrade head`; `uv run alembic current` | Schema applied | PASS, 0002 (head) |
| `uv run alembic check` | No schema drift | PASS, no new upgrade operations |
| `uv run pytest -q -m postgres` with test URL set | Real PostgreSQL persistence/locking checks pass | PASS, 2 tests |
| `uv run cortex --help` | CLI commands listed | PASS |
| `git diff --check` | No whitespace errors | PASS |

Behavior checks: repeated sync creates no duplicate revisions/chunks; edits and reverted text create revisions; exact offsets survive Unicode; failed partial inventory never tombstones; successful deletion creates a tombstone; retries retain progress; API pagination and rate-limit handling; private repository rejected; pinned Markdown and PR review data; API readiness and job polling.

Also verified repository replacement with disjoint source IDs, explicit missing-file gaps, transport retry sanitization, orphaned running jobs, per-revision atomic rollback, and Markdown deduplication across repository-head changes.

## Additional checks actually run
- Isolated migration database `cortex_migration_check`: upgrade head → check → downgrade base → upgrade head → current. All succeeded; database removed afterwards. Canonical evidence tables were not downgraded.
- Started the real CLI HTTP server on port 8011, polled `GET /health`, received `{"status":"ready","phase":"ingestion"}`, then terminated that server. Only the Docker database is left running.
- TestClient emits an upstream Starlette deprecation warning about httpx. It does not fail the suite; no warning filters were added. Keep this visible for a separate dependency update.
- No live GitHub import or model-quality evaluation has been run. These are not covered by the passing fixture suite.

## Reproduce rollback check safely
Use a new disposable database and point CORTEX_DATABASE_URL at it before running downgrade. See rollback.md; never use the canonical database for destructive verification.
