# Decisions

All entries dated 2026-11-24, agent Codex (GPT-6 family; exact runtime revision unavailable).

## D001 — Python/FastAPI and PostgreSQL
Accepted by user approval of phase 1. Match the supplied brief, keep one canonical database, and leave pgvector/FTS for phase 2. Use SQLAlchemy for explicit transactions and Alembic for versioned schema migrations. SQLite is a fast deterministic test aid only; PostgreSQL integration checks remain separate.

## D002 — Durable jobs with a separate worker
An API request creates a database job; it does not start an in-process background task. A CLI worker processes pending jobs. Repository-wide PostgreSQL advisory locking prevents concurrent imports and stale workers from writing out of order. A worker crash leaves a resumable running job; locks are connection-scoped and released on disconnect. Each revision, chunks, and progress checkpoint commit together. Retry replays inventory safely rather than trusting mutable pagination cursors.

## D003 — Immutable evidence and full inventory
Fetch all pages manually on each sync, including closed items, to discover edits and removals. Preserve raw API payloads, exact text, content hashes, stable IDs, source timestamps, observed timestamps, commit SHAs, and retrieval URLs. Store a new observation revision when content or meaningful metadata changes relative to the current revision, including a return to older content. Tombstones are recorded only after a complete successful inventory. Missing sources withdraw evidence, not historical truth. GitHub does not expose all past text edits: collection gaps remain explicit.

## D004 — Public-only local service
Reject private repositories before fetching content. Access checks, API authentication and multi-user deployment are deferred; bind locally. A transient fetch/access failure must never trigger inventory deletion reconciliation. No evidence/query endpoint is exposed yet.

## D005 — Deterministic chunks without a tokenizer dependency
Preserve exact Python Unicode character offsets using heading/paragraph-aware boundaries with bounded character windows and overlap. Approximate 500 tokens with 2,000 characters; this is not an exact token guarantee. Version the parser/chunker. Embeddings and extraction are deferred so evidence integrity can be tested independently.

## D006 — Local database isolation and explicit gaps
The host already runs PostgreSQL on 5432; use loopback IPv4 port 55432 rather than touching that service. IPv6 localhost caused a stalled connection attempt against the IPv4-only Docker binding, so defaults use 127.0.0.1. Pin the database image by digest. Schema revision 0002 records per-job collection gaps and uses 64-bit repository IDs. Keep the already-applied initial migration intact for auditability; add a follow-up migration rather than rewriting history. Guard repository identity before any source writes, including inventories whose IDs do not overlap old sources.
