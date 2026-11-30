# Architecture — phase 1

```text
CLI / FastAPI (/sync, /jobs/{id}, /health)
                  │
                  ▼
PostgreSQL sync_job ◄── CLI worker (one repository advisory lock)
                              │
                     GitHub REST adapter (read only)
                              │
                   inventory of source snapshots
                              │
                 source → revision → exact-offset chunk
```

- `config.py`: validated environment settings, one repository and selected Markdown paths.
- `github.py`: public access gate, pagination, bounded retries, stable IDs, pinned Markdown snapshots.
- `storage.py`: SQLAlchemy schema and session factory; canonical PostgreSQL persistence.
- `chunking.py`: versioned deterministic exact-offset chunks.
- `ingestion.py`: durable queue, worker locking, revision transactions, full-inventory reconciliation.
- `api.py` / `cli.py`: local operational interfaces. API creates jobs; worker performs imports.
- `migrations/`: initial versioned schema. No automatic schema writes at API startup.
- `tests/`: deterministic HTTP fixtures plus an opt-in PostgreSQL integration suite.

No embeddings, claims, accepted state, graph expansion, or model adapters exist in this phase.
