# Feature F001 — Evidence ingestion foundation

## Scope and acceptance
Approved in chat: preserve one public repository's issues, PR discussions/reviews/merge metadata, selected Markdown, revisions, chunks and durable job state. Repeated sync is idempotent; edits and removals preserve history; failures safely retry.

## Implementation trace
- Initial state: empty directory, no Git repository, no implementation.
- Approach: SQLAlchemy/Alembic, public-only GitHub REST adapter, separate worker, transaction per source observation, complete inventory reconciliation.
- Results: 19 tests passed, including PostgreSQL persistence/retry and exclusive worker locking. Lint/format and schema drift checks pass. Actual CLI HTTP readiness and isolated migration rollback/re-upgrade passed. See test-checklist.md.
- Environment attempts: started Docker Desktop, discovered an existing host PostgreSQL on 5432, moved the project binding to 55432. A localhost IPv6 connection stalled; stopped that test/migration process and switched to explicit IPv4. Initial migration generation against the host service failed authentication; no host schema changes were made.
- Test iteration: SQLite removed timezone metadata and made a timestamp string comparison fail; normalize only that fixture comparison and separately assert timezone-aware PostgreSQL persistence. No production timestamp behavior was relaxed.
- Final audit iteration: restricting GitHub pagination to standard HTTPS initially rejected httpx URLs whose default port is represented as None. The six failing adapter tests exposed it; permit None/443 and keep alternate-port rejection coverage. All tests now pass.
- Windows config iteration: PowerShell UTF-8 output introduced a BOM in a simplified alembic.ini, causing a parser failure. Rewrote the config without BOM and reran Alembic's schema check successfully.
- Live import: not run; user repository selection pending. No measured retrieval or model-quality claims.

## Ledger
| Capability | Status |
|---|---|
| Revisioned ingestion, exact chunks, durable jobs | verified (deterministic HTTP fixtures + PostgreSQL) |
| Live import of user's repository | planned (repository choice pending) |
| Baseline RAG and citations | planned |
| Temporal state, entity/claim extraction | planned |
| Conflicts and graph expansion | planned |
| Evaluation and synthetic demo | planned |

## Known limits
No historical backfill of edited discussion text; raw snapshots record what was available at observation. No private repository support. Full inventory costs API requests. No claim validity inferred from GitHub timestamps.
