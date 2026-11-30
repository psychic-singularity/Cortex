# Execution flow

## Path 1: evidence ingestion & indexing
1. `cli.py` or `api.py` loads `config.py`, connects through `storage.py`, and inserts `sync_job`.
2. `cli.py worker` invokes `ingestion.py`, obtains a repository advisory lock, and claims a queued/interrupted job.
3. `github.py` checks repository visibility and collects issues, comments, PR details, reviews, inline review comments, and commit-pinned Markdown files.
4. `ingestion.py` matches stable source keys and compares revision hashes; changed snapshots call `chunking.py` and, if an embedder is configured, `indexing.py` (`index_revision_chunks`) in the same transaction.
5. `cli.py index` (`index_missing_chunks`) backfills embeddings for active, non-withdrawn chunks when enabling or switching embedding models.
6. Only a fully enumerated successful inventory marks missing sources withdrawn.

## Path 2: grounded RAG query (`POST /query` / `cortex query`)
1. `api.py` or `cli.py` validates the question and confirms a generator adapter is configured.
2. `retrieval.py` (`retrieve_evidence`) queries only current, non-withdrawn, non-deleted chunks for the repository:
   - Dense candidates via `pgvector` cosine distance (or Python cosine similarity in SQLite unit tests) for `embedder.model_id`.
   - Keyword candidates via PostgreSQL `to_tsvector`/`websearch_to_tsquery` (or deterministic term matching in SQLite unit tests).
   - Reciprocal Rank Fusion (`1 / (60 + rank)`) deduplicates by `chunk_id` and collects latest `sync_job.gaps`.
3. `generation.py` (`answer_question`) assigns sequential `E1..En` IDs, frames chunk text inside `UNTRUSTED_EVIDENCE` markers, and invokes `generator.generate`.
4. Every returned citation must resolve to a supplied `evidence_id` and contain a verbatim substring of that chunk's stored text; otherwise it is discarded, and unsupported answers fall back to `INSUFFICIENT_EVIDENCE_ANSWER`.
