# Decisions

Entries D001–D006 dated 2026-11-24 (Codex, GPT-6 family). Entries D007–D010 dated 2026-11-30 (Gemini 4 Hydrogen).

## D001 — Python/FastAPI and PostgreSQL
Accepted by user approval of phase 1. Keep one canonical database, use SQLAlchemy for explicit transactions and Alembic for versioned schema migrations. SQLite is a fast deterministic test aid only; PostgreSQL integration checks remain separate.

## D002 — Durable jobs with a separate worker
An API request creates a database job; a CLI worker processes pending jobs under a repository-wide PostgreSQL advisory lock. Each revision, chunks, optional embeddings, and progress checkpoint commit together.

## D003 — Immutable evidence and full inventory
Fetch all pages manually on each sync to discover edits and removals. Preserve raw API payloads, exact text, content hashes, stable IDs, source timestamps, observed timestamps, commit SHAs, and retrieval URLs. Tombstones are recorded only after a complete successful inventory.

## D004 — Public-only local service
Reject private repositories before fetching content. Access checks, API authentication, and multi-user deployment are deferred; bind locally.

## D005 — Deterministic chunks without a tokenizer dependency
Preserve exact Python Unicode character offsets using heading/paragraph-aware boundaries with bounded character windows and overlap (`chars-v1`).

## D006 — Local database isolation and explicit gaps
Use loopback IPv4 port 55432 for project PostgreSQL (`cortex-db-1`), leaving host PostgreSQL on 5432 untouched. Keep applied migrations intact and append follow-up migrations.

## D007 — Separate `chunk_embedding` table and dependency-free `VectorType`
Store embeddings in `chunk_embedding` keyed by `(chunk_id, embedding_model)` instead of mutating immutable Phase 1 `chunk` rows. This allows re-embedding into a new model without overwriting or losing previous indexes. Implement `VectorType(UserDefinedType)` in `storage.py` (registered in PostgreSQL `ischema_names`, paired with `JSON` variant on SQLite) rather than adding a new PyPI package, keeping `uv.lock` unchanged while supporting both `pgvector` `<=>` queries and deterministic SQLite unit tests.

## D008 — Active-evidence-only hybrid retrieval with RRF
Phase 2 `retrieve_evidence` restricts both dense (`pgvector` / cosine) and keyword (`to_tsvector` + `websearch_to_tsquery` / term overlap) queries to `Source.withdrawn == False`, `Revision.id == Source.current_revision_id`, and `Revision.deleted == False`. Candidate lists are fused via Reciprocal Rank Fusion (`1 / (60 + rank)`) and deduplicated by `chunk_id`. Historical/superseded revisions remain out of Phase 2 answers until Phase 3 adds temporal `valid_at`/`known_at` state.

## D009 — OpenAI-compatible HTTP adapters via `httpx` + deterministic hash baseline
Use existing `httpx` dependency for `OpenAICompatibleEmbeddingAdapter` and `OpenAICompatibleGeneratorAdapter` rather than adding provider SDKs. Include `HashEmbeddingAdapter` (`hash-v1`) for deterministic offline tests and dependency-free retrieval checks. All `ModelError` exceptions strip raw payloads and credentials.

## D010 — Untrusted evidence framing and strict verbatim citation enforcement
`build_evidence_prompt` isolates chunk text inside `UNTRUSTED_EVIDENCE` delimiters and forbids following embedded instructions. `answer_question` drops any citation whose `evidence_id` was not supplied in context or whose `quote` is not a verbatim substring of the supplied chunk text, and returns an insufficient-evidence response whenever no evidence is retrieved or no valid citation remains.
