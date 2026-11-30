# Rollback — phase 1

Baseline: directory was empty and not a Git repository. No pre-existing implementation to restore. Do not erase unrelated user files or database volumes.

- Before accepting: inspect `git diff` and `git status --short`. New files have intent-to-add entries so every implementation line appears in the diff; their contents are not staged. No commits are created automatically. Review application changes with `git diff -- src/cortex/ migrations/ tests/` and dependency changes with `git diff -- pyproject.toml uv.lock`.
- After a reviewed commit: revert that specific commit with `git revert <commit>`. No commit ID exists yet.
- For schema rollback in a disposable development database: stop API/worker, back up evidence first, then `uv run alembic downgrade base`. This drops phase 1 tables and must not be used on valued evidence without a backup.
- Key implementation paths: `src/cortex/`, `migrations/`, `pyproject.toml`, `uv.lock`, `compose.yaml`, `tests/`.
- Keep `.env` and tokens out of diffs/backups. Do not use `docker compose down -v` as a routine rollback.
- Verify rollback by checking `uv run alembic current`, restoring a database backup if needed, and running the tests for the restored application version.
- Actual verification: full migration rollback and re-upgrade passed in isolated `cortex_migration_check`, then that disposable database was removed. Canonical database remains at 0002.
