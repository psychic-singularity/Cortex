# Feature F002 — Working RAG baseline (Phase 2)

## Scope and acceptance
Approved in chat (4 small commits for Phase 2): add `pgvector` + PostgreSQL FTS schema, configurable embedding/LLM adapters, active-chunk embedding indexing, hybrid RRF retrieval, strict citation-verified generation, and `POST /query` + `cortex index` / `cortex query`.

## Implementation trace
- Commit 1 (`550f289`): Added RAG settings (`config.py`), `VectorType` + `ChunkEmbedding` (`storage.py`), migration `0003` (`pgvector` extension, `chunk_embedding` table, PostgreSQL `ix_chunk_fts` GIN index), `models.py` adapters, and `tests/test_models.py`.
- Commit 2 (`364ea80`): Added `indexing.py` (`index_revision_chunks`, `index_missing_chunks`), transactional embedding option in `ingestion.py`, `cortex index` CLI command, and `tests/test_indexing.py`.
- Commit 3 (`c46e174`): Added `retrieval.py` (active-only dense + FTS/keyword retrieval with RRF fusion and gap reporting), `generation.py` (untrusted evidence framing + strict verbatim citation verification + insufficient-evidence fallback), and `tests/test_retrieval.py` + `tests/test_generation.py`.
- Commit 4: Exposed `POST /query` in `api.py`, `cortex query` in `cli.py`, API/PostgreSQL tests in `tests/test_api.py` and `tests/test_postgres.py`, and updated `.env.example` + project documentation.

## Ledger
| Capability | Status |
|---|---|
| Revisioned ingestion, exact chunks, durable jobs | verified (deterministic HTTP fixtures + PostgreSQL in F001) |
| Live import of user's repository | planned (repository choice pending) |
| Chunk embedding schema, model adapters, indexer | verified (deterministic unit/SQLite fixtures; PG migration pending DB run) |
| Hybrid retrieval, citation verification, `POST /query` | verified (deterministic unit/SQLite/TestClient fixtures; PG vector/FTS test pending DB run) |
| Temporal state, entity/claim extraction (Phase 3) | planned |
| Conflicts and graph expansion (Phase 4) | planned |
| Incremental sync polish, evaluation, synthetic demo (Phase 5) | planned |

## Known limits
- PostgreSQL `pgvector` + FTS tests and `alembic upgrade head` / `alembic check` for `0003` were not executed during this session because Docker Desktop was not running.
- Phase 2 queries only current, non-withdrawn snapshots; historical `valid_at`/`known_at` queries and conflict detection are not implemented yet.
- `HashEmbeddingAdapter` is a deterministic lexical/n-gram projection for offline testing, not a semantic neural embedding model.
