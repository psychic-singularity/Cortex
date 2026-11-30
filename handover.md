# Cortex handover

Updated: 2026-11-24 (Asia/Calcutta). Agent: Codex, GPT-6 family; exact runtime model revision is not exposed.

## Current scope
Approved: phase 1, evidence ingestion for one public GitHub repository. The workspace began empty, without Git history. User approved the plan in chat before implementation.

## Status
- Done: approved phase 1 implemented: public GitHub adapter, immutable revisions, exact chunks, durable jobs, local API/CLI, schema migrations, documentation.
- Verified: 19 tests passed including two PostgreSQL tests; lint/format, schema drift check, isolated migration roundtrip, and actual CLI server readiness smoke passed.
- Environment: Docker Desktop was started; project database `cortex-db-1` is healthy on 127.0.0.1:55432. Existing host PostgreSQL on 5432 was left alone. Stop project DB with `docker compose stop db` if desired.
- Review state: Git initialized locally; files marked intent-to-add so `git diff` includes new files. No commit, remote, .env, or GitHub writes. Canonical database migrated to 0002; no live repository imported.
- Pending: user choice of a small public repository and Markdown paths for first live import. Asked in chat; no response yet at handoff.
- Planned: grounded RAG, temporal state, claims, conflict resolution, GraphRAG, evaluation.

## Avoid
Do not claim retrieval or temporal intelligence exists. Do not infer deployment from a merged PR. Do not reconstruct missing historical edits from current GitHub content. Do not ingest private repositories in phase 1.

## Next session
Read constraints.md, decisions.md, flow.md, feature.md, and test-checklist.md before modifying code. Present a why/how plan and obtain user approval for the next logical implementation scope.

## Watchouts
Fixture verification is not a live GitHub import result. Private-repository support and RAG are absent. TestClient emits a non-failing upstream Starlette deprecation warning for httpx. A future test-client dependency migration should be a separate reviewed change. Exact versions are in uv.lock.
