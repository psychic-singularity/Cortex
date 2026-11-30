# Cortex

Cortex is a temporal memory engine for GitHub repository evidence, built one verified phase at a time.

**Current phase: evidence ingestion.** Import one public repository's issues, PR descriptions and merge metadata, discussion comments, reviews, inline review comments, and selected Markdown. Preserve immutable revisions, source links, timestamps, raw snapshots, and exact-offset chunks in PostgreSQL.

Question answering, embeddings, temporal claims, conflicts, and GraphRAG are **planned**, not implemented.

## Run locally (PowerShell)

Requirements: Python 3.12+, uv, Docker Desktop with its Linux engine running.

```powershell
uv sync --locked
Copy-Item .env.example .env
# Edit .env: choose a small public repository you own or have permission to use.
# Set CORTEX_REPOSITORY=owner/name and the exact Markdown paths to collect.
docker compose up -d db --wait
uv run --locked alembic upgrade head
uv run --locked cortex serve
```

The API documentation is at http://127.0.0.1:8000/docs. The local database binds to **127.0.0.1:55432**, avoiding the existing service on port 5432. Development credentials are in `.env.example`; they are for this loopback development database only. The PostgreSQL/pgvector image is pinned by digest. The vector extension and embeddings are deferred.

In a second terminal, run the worker:

```powershell
uv run --locked cortex worker
```

In a third terminal, queue a sync and poll its job:

```powershell
uv run --locked cortex sync
uv run --locked cortex job JOB_ID
```

Alternatively, `POST /sync` returns HTTP 202 and a job ID. `GET /jobs/{id}` reports status, attempts, progress, collection gaps, and sanitized failures. `GET /health` checks database/schema readiness, not GitHub connectivity or worker availability.

To process at most one job and exit:

```powershell
uv run --locked cortex worker --once
```

A failed one-shot worker exits nonzero. For a failed job, run `uv run --locked cortex retry JOB_ID` or `POST /jobs/{id}/retry`, then run the worker again. A continuously running worker picks up queued jobs and resumes interrupted running jobs after acquiring the repository lock. Failed jobs require an explicit retry; long rate limits never tie up a worker indefinitely.

The example repository is only a configuration sample. Replace it before importing; large repositories require many requests. Public data can be read without a token. An optional read-only token raises authenticated API limits; do not grant unnecessary private-repository privileges. Private repositories are rejected. No GitHub write requests are made.

## Evidence semantics

- Stable keys use GitHub object IDs or Markdown paths. Each source points to its current immutable revision.
- Repeating identical observations creates no duplicate revisions or chunks. Changed text or discussion metadata creates a revision; reverting to older text creates a new revision too.
- Markdown is fetched at a resolved repository commit SHA; its source time comes from the most recent commit touching that path. Identical blobs at later repository heads reuse the original pinned revision.
- Discussion source times are update/submission timestamps, not claim effective dates. `observed_at` is when Cortex stored the revision. Neither establishes valid-time state.
- Discussion text combines title, two newlines, and body; comments preserve body text. Chunks address this stored revision text with half-open Unicode character offsets `[start_offset, end_offset)`, not byte offsets.
- Full inventory is replayed on retries because page positions can change upstream. Checkpoints show the last committed source; they are not resumable GitHub cursors. Progress counters describe the current attempt; revisions committed by earlier failed attempts remain stored.
- Only complete inventories reconcile missing sources into tombstone revisions. An HTTP/access failure does not withdraw previously stored evidence. A removed Markdown selection is not treated as an upstream deletion.
- Missing selected Markdown and unavailable pre-observation edit history are reported as collection gaps. GitHub discussion collections are not atomic snapshots; concurrent upstream edits may require another sync.
- Raw repository text remains untrusted data. There are no model calls or executable actions derived from it.

This service is intended for local operation. Private-repository authorization, a shared hosted API, and a retrieval/evidence endpoint are outside this phase. SQLite is used only in deterministic tests; worker concurrency relies on PostgreSQL advisory locks.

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

PostgreSQL tests create and remove the reserved `cortex_test` schema; point them at a disposable development database, and do not run this suite concurrently against the same database. They never modify canonical tables in the public schema. Without the test URL, PostgreSQL tests are explicitly skipped. Tests use deterministic GitHub HTTP fixtures and make no live model calls. Live repository import results are not claimed as verified by the fixture suite.

See [test-checklist.md](test-checklist.md) for actual verification results and [rollback.md](rollback.md) before undoing schema changes. `docker compose stop db` stops the project database while retaining evidence.

## Project records

- [handover.md](handover.md): current state and next steps.
- [architecture.md](architecture.md) and [flow.md](flow.md): module responsibilities and execution paths.
- [decisions.md](decisions.md) and [constraints.md](constraints.md): rationale and boundaries.
- [feature.md](feature.md): phase 1 lifecycle and capability ledger.
- [test-checklist.md](test-checklist.md) and [rollback.md](rollback.md): checks and recovery.

Dependencies and transitive versions are locked in `uv.lock`. Parser `github-v1` and chunker `chars-v1` are recorded with derived data. No embedding or LLM identifiers exist yet. Agent attribution: Codex, GPT-6 family; the exact runtime model revision is not exposed.

GitHub adapter references: [issues and PR overlap](https://docs.github.com/en/rest/issues/issues), [pull request discussions](https://docs.github.com/en/rest/pulls/pulls), [pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api), [repository contents](https://docs.github.com/en/rest/repos/contents), and [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api).
