# Cortex

Cortex is a temporal memory engine for GitHub repository evidence, built one verified phase at a time.

**Current phase: RAG baseline (Phase 2).** Import one public repository's issues, PR descriptions and merge metadata, discussion comments, reviews, inline review comments, and selected Markdown into PostgreSQL, index active chunk embeddings, and answer questions with hybrid (`pgvector` + PostgreSQL full-text) retrieval and strict verbatim citations.

Temporal claims, entity/claim extraction, conflict resolution, and GraphRAG are **planned**, not implemented.

## Run locally (PowerShell)

Requirements: Python 3.12+, uv, Docker Desktop with its Linux engine running.

```powershell
uv sync --locked
Copy-Item .env.example .env
# Edit .env: set CORTEX_REPOSITORY=owner/name and CORTEX_MARKDOWN_PATHS.
# Optionally configure CORTEX_EMBEDDING_PROVIDER and CORTEX_LLM_PROVIDER for RAG.
docker compose up -d db --wait
uv run --locked alembic upgrade head
uv run --locked cortex serve
```

The API documentation is at http://127.0.0.1:8000/docs. The local database binds to **127.0.0.1:55432**, avoiding any existing service on port 5432. Development credentials are in `.env.example` for this loopback database only.

In a second terminal, run the worker:

```powershell
uv run --locked cortex worker
```

In a third terminal, queue a sync, inspect job status, backfill embeddings if needed, and query:

```powershell
uv run --locked cortex sync
uv run --locked cortex job JOB_ID
uv run --locked cortex index
uv run --locked cortex query "What database does this project use?"
```

### API endpoints
- `GET /health` — verifies PostgreSQL connection and Alembic revision `0003`.
- `POST /sync` — queues a sync job (HTTP 202).
- `GET /jobs/{id}` / `POST /jobs/{id}/retry` — inspects or retries a job.
- `POST /query` — retrieves active dense + keyword evidence via RRF, frames repository text as untrusted data, verifies every citation verbatim against supplied chunks, and returns `sufficient_evidence: false` when unsupported.

## Verify

```powershell
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q -m 'not postgres'
$env:CORTEX_TEST_DATABASE_URL='postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex'
uv run --locked pytest -q
uv run --locked alembic check
git diff --check
```

See [test-checklist.md](test-checklist.md) for actual verification results, [feature.md](feature.md) for the capability ledger, and [rollback.md](rollback.md) before undoing schema changes.

## Project records

- [handover.md](handover.md): current state and next steps.
- [architecture.md](architecture.md) and [flow.md](flow.md): module responsibilities and execution paths.
- [decisions.md](decisions.md) and [constraints.md](constraints.md): rationale and boundaries.
- [feature.md](feature.md): capability ledger.
- [test-checklist.md](test-checklist.md) and [rollback.md](rollback.md): checks and recovery.
