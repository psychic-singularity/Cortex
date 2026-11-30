<div align="center">

# Cortex

**Temporal Memory Engine for GitHub Repository Evidence**

*Distinguish current project facts from superseded proposals, trace why engineering decisions changed, and surface unresolved contradictions — backed by immutable snapshots and verbatim citations.*

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Status](https://img.shields.io/badge/Phase-2%20RAG%20Baseline-informational?style=flat-square)

</div>

---

## Why Cortex?

Standard repository RAG treats every document chunk as timeless truth. Old RFCs, reverted PRs, staging configs, and outdated READMEs compete on equal footing with current production state.

Cortex separates **raw historical observations** from **accepted project state**:

- **What database does this project currently use?** *(current state)*
- **Why was PostgreSQL chosen?** *(decision rationale across issues & PRs)*
- **What was documented before the migration?** *(bitemporal point-in-time query — planned Phase 3)*
- **Do the README and architecture doc disagree?** *(conflict detection — planned Phase 4)*

---

## How It Will Look

### 1. Target Query Experience (Full MVP Vision — Phases 3–5)

```http
POST /query
Content-Type: application/json

{
  "question": "Why did Atlas migrate to PostgreSQL?",
  "valid_at": "2026-03-25T12:00:00Z",
  "known_at": "2026-03-25T12:00:00Z"
}
```

```json
{
  "answer": "Atlas migrated from MongoDB to PostgreSQL to resolve write-lock contention reported in Issue #14 and approved in ADR-003 (PR #29) [E1][E2].",
  "sufficient_evidence": true,
  "interpreted_at": {
    "valid_at": "2026-03-25T12:00:00Z",
    "known_at": "2026-03-25T12:00:00Z"
  },
  "citations": [
    {
      "evidence_id": "E1",
      "source_key": "issue:14",
      "source_url": "https://github.com/org/atlas/issues/14",
      "quote": "Write latency spikes above 900ms during peak ingestion on MongoDB."
    },
    {
      "evidence_id": "E2",
      "source_key": "markdown:docs/adr-003.md",
      "commit_sha": "a91f3c2",
      "quote": "Approved: migrate primary production store to PostgreSQL 17."
    }
  ],
  "unresolved_conflicts": [],
  "evidence_gaps": [
    "Discussion history before the first observation is unavailable; edits between syncs may be missing."
  ]
}
```

### 2. Current Query Output (Implemented Now — Phase 2)

Available today via `POST /query` and `cortex query`:

```json
{
  "answer": "Atlas production uses PostgreSQL [E1].",
  "sufficient_evidence": true,
  "citations": [
    {
      "evidence_id": "E1",
      "chunk_id": "9f2a...",
      "revision_id": "4b11...",
      "source_key": "markdown:README.md",
      "source_kind": "markdown",
      "source_url": "https://github.com/org/atlas/blob/abc123/README.md",
      "commit_sha": "abc123",
      "start_offset": 0,
      "end_offset": 184,
      "quote": "Atlas production uses PostgreSQL."
    }
  ],
  "evidence_gaps": [],
  "retrieved_count": 4,
  "embedding_model": "hash-v1",
  "generator_model": "gpt-4o-mini"
}
```

> Every citation is verified verbatim against the exact chunk supplied to the generator. Unverifiable citations are dropped, and unsupported questions return `sufficient_evidence: false`.

---

## Architecture Overview

> See [architecture.md](architecture.md) for detailed module diagrams, bitemporal semantics, and schema design.

```mermaid
flowchart LR
    GH["GitHub REST API (Public Repo)"] --> ING["Durable Ingestion & Reconciliation"]
    ING --> DB[("PostgreSQL 17: source, revision, chunk")]
    DB --> IDX["Active Chunk Indexer"]
    IDX --> VEC[("pgvector: chunk_embedding")]
    IDX --> FTS[("GIN Index: to_tsvector")]
    VEC --> RET["Hybrid RRF Retrieval"]
    FTS --> RET
    RET --> GEN["Grounded Generator (Untrusted Evidence Framing)"]
    GEN --> API["FastAPI / CLI"]

    DB -. "Phase 3–4 (Planned)" .-> EXT["Entity & Claim Extraction"]
    EXT -.-> TMP["Bitemporal State & Conflicts"]
    TMP -.-> GR["2-Hop SQL Graph Expansion"]
    GR -.-> RET
```

| Layer | Technology | Role |
|---|---|---|
| **API & CLI** | Python 3.12, FastAPI, argparse | Local loopback service (`/sync`, `/jobs/{id}`, `/query`, `/health`) & CLI |
| **Canonical Store** | PostgreSQL 17 (`psycopg` + SQLAlchemy + Alembic) | Immutable revisions, exact-offset chunks, durable sync jobs & advisory locks |
| **Semantic Search** | `pgvector` (`chunk_embedding`) | Model-versioned vector embeddings per active chunk |
| **Keyword Search** | PostgreSQL FTS (`to_tsvector` + `websearch_to_tsquery`) | Exact symbol, error-code, and identifier matching |
| **Fusion & Grounding** | Reciprocal Rank Fusion + strict citation checker | Deduplicated retrieval, `UNTRUSTED_EVIDENCE` isolation, verbatim quote verification |
| **Model Adapters** | `httpx` OpenAI-compatible + `HashEmbeddingAdapter` | Configurable embedding/LLM endpoints without vendor lock-in |
| **Temporal & Graph** | *(Planned — Phases 3–4)* | `entity`, `claim`, `state_version`, `conflict` tables in the same PostgreSQL DB |

---

## Phased Delivery Ledger

| Phase | Scope | Status |
|---|---|---|
| **1 — Evidence Ingestion** | Public GitHub snapshots (issues, comments, PRs/reviews, pinned Markdown), immutable revisions, exact Unicode chunks, durable jobs | **Verified** *(HTTP fixtures + PostgreSQL)* |
| **2 — Working RAG Baseline** | `chunk_embedding` schema (`0003`), model adapters, transactional/CLI indexing, hybrid RRF retrieval, strict citation verification, `POST /query` & `cortex query` | **Implemented / Unit-Verified** *(SQLite + TestClient; PG migration `0003` & PG vector/FTS test pending DB run)* |
| **3 — Extraction & Temporal State** | `entity`, `claim`, `claim_evidence`, `state_version`, `valid_at` / `known_at` bitemporal queries | **Planned** |
| **4 — Conflicts & GraphRAG** | Scope-aware conflict detection, manual resolution endpoints, 2-hop bounded SQL graph expansion | **Planned** |
| **5 — Incremental Sync, Eval & Demo** | Concurrency version guards, 40–60 question benchmark suite, synthetic migration demo | **Planned** |

---

## Quickstart (PowerShell)

**Requirements:** Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and Docker Desktop (Linux containers).

### 1. Install, Configure & Migrate

```powershell
uv sync --locked
Copy-Item .env.example .env
# Edit .env:
#   CORTEX_REPOSITORY=owner/name
#   CORTEX_MARKDOWN_PATHS=["README.md"]
#   Optional RAG: CORTEX_EMBEDDING_PROVIDER=deterministic|openai_compatible
#                 CORTEX_LLM_PROVIDER=openai_compatible

docker compose up -d db --wait
uv run --locked alembic upgrade head
```

> Local PostgreSQL binds to **`127.0.0.1:55432`** so any host PostgreSQL on `5432` stays untouched.

### 2. Run API, Worker, Sync & Query

```powershell
# Terminal 1 — API server (Swagger UI at http://127.0.0.1:8000/docs)
uv run --locked cortex serve

# Terminal 2 — Durable background worker (uses PG advisory lock per repo)
uv run --locked cortex worker

# Terminal 3 — Queue import, backfill embeddings if needed, and ask questions
uv run --locked cortex sync
uv run --locked cortex job JOB_ID
uv run --locked cortex index
uv run --locked cortex query "What database does this project use?"
```

---

## Endpoints & CLI Commands

| Interface | Command / Route | Purpose |
|---|---|---|
| **Readiness** | `GET /health` | Checks PostgreSQL connection and Alembic revision `0003` |
| **Sync** | `POST /sync` · `cortex sync` | Enqueues a durable repository import job (HTTP `202`) |
| **Worker** | `cortex worker [--once]` | Claims queued/interrupted jobs under an exclusive PG advisory lock |
| **Job Status** | `GET /jobs/{id}` · `cortex job ID` | Polls progress, collection gaps, and sanitized error messages |
| **Retry** | `POST /jobs/{id}/retry` · `cortex retry ID` | Re-queues a failed job safely |
| **Index** | `cortex index` | Backfills missing `chunk_embedding` rows for active chunks |
| **Query** | `POST /query` · `cortex query "..."` | Runs hybrid RRF retrieval and returns strictly cited answers |

---

## Verification

```powershell
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q -m 'not postgres'

# With Docker PostgreSQL running on 127.0.0.1:55432:
$env:CORTEX_TEST_DATABASE_URL='postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex'
uv run --locked pytest -q
uv run --locked alembic check
git diff --check
```

- Non-PostgreSQL suite (unit, ingestion, indexing, retrieval, citation verification, FastAPI `TestClient`): **29 passed** (`3` PostgreSQL tests deselected when Docker is stopped).
- PostgreSQL integration suite (`-m postgres`) and migration `0003` `alembic check` require Docker Desktop running — see [test-checklist.md](test-checklist.md) for current run status.

---

## Project Layout

```text
Cortex/
├── compose.yaml              # Pinned pgvector/pgvector:pg17 container (127.0.0.1:55432)
├── pyproject.toml            # Dependencies and ruff/pytest config (locked in uv.lock)
├── migrations/               # Alembic migrations (0001 -> 0003)
├── src/cortex/
│   ├── config.py             # Validated Settings (repo, paths, DB, model providers)
│   ├── storage.py            # SQLAlchemy models + VectorType (pgvector / SQLite JSON)
│   ├── github.py             # Public-only GitHub REST adapter + commit-pinned Markdown
│   ├── chunking.py           # Deterministic Unicode-offset chunker (chars-v1)
│   ├── models.py             # Embedding & LLM adapters + untrusted prompt framing
│   ├── indexing.py           # Idempotent active-chunk embedding indexer
│   ├── ingestion.py          # Advisory-locked durable sync worker & reconciliation
│   ├── retrieval.py          # Active-only pgvector + FTS hybrid RRF retrieval
│   ├── generation.py         # Verbatim citation verification & insufficient-evidence guard
│   ├── api.py                # FastAPI application (/health, /sync, /jobs, /query)
│   └── cli.py                # cortex CLI entrypoint
└── tests/                    # Deterministic fixture suites + opt-in PostgreSQL suite
```
