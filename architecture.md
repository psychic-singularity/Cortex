# Architecture — phase 2 (RAG baseline)

```text
CLI / FastAPI (/sync, /jobs/{id}, /query, /health)
                  │
                  ├─► PostgreSQL sync_job ◄── CLI worker (one repository advisory lock)
                  │                                   │
                  │                          GitHub REST adapter (read only)
                  │                                   │
                  │                    source → revision → exact-offset chunk → chunk_embedding
                  │
                  └─► retrieval.py (pgvector cosine + PostgreSQL FTS, RRF fusion)
                                      │
                               generation.py (untrusted evidence framing + strict citation check)
```

- `config.py`: validated environment settings, repository, Markdown paths, and embedding/LLM adapter config.
- `github.py`: public access gate, pagination, bounded retries, stable IDs, pinned Markdown snapshots.
- `storage.py`: SQLAlchemy schema (`source`, `revision`, `chunk`, `chunk_embedding`, `sync_job`) and `VectorType` PostgreSQL/SQLite mapping.
- `chunking.py`: versioned deterministic exact-offset chunks (`chars-v1`).
- `models.py`: `EmbeddingAdapter` (`HashEmbeddingAdapter`, `OpenAICompatibleEmbeddingAdapter`) and `GeneratorAdapter` (`OpenAICompatibleGeneratorAdapter`), untrusted-evidence prompt builder, and sanitized `ModelError`.
- `indexing.py`: idempotent active-chunk embedding indexer (`index_revision_chunks`, `index_missing_chunks`).
- `ingestion.py`: durable queue, worker locking, transactional revision + chunk + optional embedding commits, full-inventory reconciliation.
- `retrieval.py`: active-evidence-only dense (`pgvector`) + keyword (PostgreSQL FTS) retrieval with RRF deduplication.
- `generation.py`: evidence-grounded answer generation, verbatim citation verification against supplied chunks, and insufficient-evidence refusal.
- `api.py` / `cli.py`: local operational interfaces (`serve`, `sync`, `worker`, `index`, `query`, `job`, `retry`).
- `migrations/`: versioned schema through `0003` (`chunk_embedding` + PostgreSQL `ix_chunk_fts` GIN index).

Entity/claim extraction, temporal `valid_at`/`known_at` state, conflict resolution, and GraphRAG remain deferred to Phases 3–5.
