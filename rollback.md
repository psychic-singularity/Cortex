# Rollback

Baseline: Phase 1 was committed at `7ea976c`; Phase 2 adds commits on `main` (`550f289`, `364ea80`, `c46e174`, and the final API/docs commit).

- After a reviewed commit: revert that specific commit with `git revert <commit>`.
- For Phase 2 schema rollback (`0003 -> 0002`) in a database without losing Phase 1 evidence: stop API/worker, back up the database first, then `uv run --locked alembic downgrade 0002`. This drops `chunk_embedding` and `ix_chunk_fts` while preserving `source`, `revision`, `chunk`, and `sync_job`.
- For full schema rollback in a disposable development database: `uv run --locked alembic downgrade base`. This drops all tables and must not be used on valued evidence without a backup.
- Key implementation paths: `src/cortex/`, `migrations/`, `pyproject.toml`, `uv.lock`, `compose.yaml`, `tests/`.
- Keep `.env` and tokens out of diffs/backups. Do not use `docker compose down -v` as a routine rollback.
- Verify rollback by checking `uv run --locked alembic current` and running the tests for the restored application version.
