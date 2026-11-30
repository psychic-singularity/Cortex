<div align="center">

# Cortex

**Temporal Memory Engine for GitHub Repository Evidence**

*Answer technical questions from repository evidence, explain why architecture decisions changed over time, distinguish current facts from old proposals, and expose unresolved contradictions.*

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)

</div>

---

## What Cortex Answers

Standard repository RAG treats every document chunk as timeless truth. Old RFCs, reverted PRs, staging configs, and outdated READMEs compete on equal footing with current production state.

Cortex models **observations**, **claims**, **bitemporal state**, and **conflicts** separately so every answer is grounded in time and evidence:

- **Current state:** *"What database does this project currently use?"*
- **Decision rationale:** *"Why was PostgreSQL chosen?"*
- **Point-in-time history:** *"What was the documented database choice before the migration?"*
- **Provenance:** *"Which issue or pull request supports this answer?"*
- **Contradictions:** *"Do the README and architecture document disagree?"*

---

## How It Looks

### Bitemporal Query & Cited Explanation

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
  "answer": "Atlas migrated from MongoDB to PostgreSQL to resolve write-lock contention reported in Issue #14 and approved in ADR-003 (PR #29) [E1][E2][E3].",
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
    },
    {
      "evidence_id": "E3",
      "source_key": "pr:29",
      "source_url": "https://github.com/org/atlas/pull/29",
      "quote": "Merged PostgreSQL storage adapter with production rollout verification."
    }
  ],
  "unresolved_conflicts": [],
  "evidence_gaps": [
    "Discussion history before the first observation is unavailable; edits between syncs may be missing."
  ]
}
```

### Contradiction & Timeline Inspection

When two active documents disagree (e.g., an updated `README.md` vs. a stale configuration doc), Cortex preserves both competing claims instead of silently picking "latest text wins":

```http
GET /conflicts
```

```json
[
  {
    "conflict_id": "cnf_01J9...",
    "subject": "Atlas",
    "predicate": "primary_database",
    "scope": { "environment": "production" },
    "status": "unresolved",
    "claims": [
      { "value": "PostgreSQL", "source_key": "markdown:README.md", "commit_sha": "a91f3c2" },
      { "value": "MongoDB", "source_key": "markdown:docs/config.md", "commit_sha": "a91f3c2" }
    ]
  }
]
```

> Every citation resolves strictly to retrieved evidence supplied to the generator. Repository text is treated as untrusted data, and unsupported questions return `sufficient_evidence: false`.

---

## Architecture

Cortex runs inside a single PostgreSQL database (`pgvector` + full-text search + relational claim/graph tables) without requiring a separate graph database.

```mermaid
flowchart TB
    subgraph Sources["GitHub Ingestion"]
        GH["GitHub REST API & Webhooks"] --> ING["Durable Sync Worker (PG Advisory Lock)"]
        ING --> RAW[("source & revision (Immutable Snapshots)")]
        RAW --> CHK[("chunk (Unicode Offsets)")]
    end

    subgraph Indexing["Indexing & Knowledge Extraction"]
        CHK --> VEC[("pgvector Embeddings")]
        CHK --> FTS[("PostgreSQL FTS (GIN)")]
        CHK --> EXT["Structured Entity & Claim Extraction"]
        EXT --> ENT[("entity & claim + claim_evidence")]
        ENT --> TMP["Bitemporal State & Conflict Engine"]
        TMP --> STV[("state_version [valid, system) & conflict")]
    end

    subgraph Retrieval["Hybrid + GraphRAG Query Engine"]
        Q["POST /query (valid_at, known_at)"] --> RET["pgvector + FTS (RRF Fusion)"]
        Q --> GRP["2-Hop Bounded SQL Graph Expansion"]
        STV --> GRP
        VEC --> RET
        FTS --> RET
        RET --> CTX["Temporally Filtered & Deduplicated Evidence"]
        GRP --> CTX
        CTX --> GEN["Grounded Generator (Untrusted Evidence Framing)"]
        GEN --> RES["Cited Answer + Conflicts + Evidence Gaps"]
    end
```

### Core Guarantees

- **Bitemporal memory:** Tracks **valid time** (`[valid_from, valid_to)`) separately from **system time** (`[system_from, system_to)`). Historical queries satisfy both:
  ```text
  valid_from  <= valid_at < valid_to
  system_from <= known_at < system_to
  ```
- **Assertions ≠ accepted state:** Old proposals (`PROPOSES`), approved decisions, and merged changes (`IMPLEMENTS`) remain preserved as historical evidence without overwriting accepted state unless supported by transition evidence (`SUPERSEDES`, `MOTIVATED_BY`).
- **Scope-aware conflict detection:** Staging and production environments can differ legitimately without triggering false conflicts; competing values in the same scope stay exposed until resolved with a recorded rationale.
- **Bounded 2-hop GraphRAG:** Expands from query entities across explicit claim edges (`USES`, `PROPOSES`, `IMPLEMENTS`, `SUPERSEDES`, `MOTIVATED_BY`), checking temporal eligibility and evidence spans on every hop.
- **Strict grounding:** Every citation must match a supplied evidence ID and verbatim substring from stored chunks.

---

## Stack

| Component | Choice |
|---|---|
| **Backend** | Python 3.12 + FastAPI |
| **Canonical Storage** | PostgreSQL 17 (`psycopg`, SQLAlchemy, Alembic) |
| **Semantic Search** | `pgvector` |
| **Exact / Keyword Search** | PostgreSQL full-text search (`to_tsvector` + `websearch_to_tsquery`) |
| **Graph Retrieval** | Relational `entity` and `claim` tables with bounded 2-hop SQL traversal |
| **Model Adapters** | Configurable `httpx` OpenAI-compatible embedding & LLM adapters + deterministic baseline |
| **Interface** | FastAPI Swagger UI & `cortex` CLI |

---

## API Surface

| Endpoint | Purpose |
|---|---|
| `POST /sync` | Queue repository import or incremental update; return job ID |
| `GET /jobs/{id}` | Inspect sync progress, collection gaps, and sanitized failures |
| `POST /jobs/{id}/retry` | Re-queue a failed job safely |
| `POST /query` | Answer questions with citations, temporal interpretation, and conflicts |
| `GET /entities/{id}/timeline` | Inspect accepted and disputed history for an entity |
| `GET /conflicts` | List unresolved competing claims |
| `POST /conflicts/{id}/resolve` | Record a reviewer resolution and rationale |
| `GET /health` | Verify database and schema readiness |

---

## Quickstart (PowerShell)

**Requirements:** Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and Docker Desktop (Linux containers).

```powershell
uv sync --locked
Copy-Item .env.example .env
# Configure CORTEX_REPOSITORY, CORTEX_MARKDOWN_PATHS, and model provider env vars

docker compose up -d db --wait
uv run --locked alembic upgrade head
```

Run the API server, worker, and CLI in separate terminals:

```powershell
# Terminal 1 — API server (http://127.0.0.1:8000/docs)
uv run --locked cortex serve

# Terminal 2 — Durable sync worker
uv run --locked cortex worker

# Terminal 3 — Sync, index, and query
uv run --locked cortex sync
uv run --locked cortex job JOB_ID
uv run --locked cortex index
uv run --locked cortex query "Why did Atlas migrate to PostgreSQL?"
```

---

## Repository Structure

```text
Cortex/
├── compose.yaml              # Pinned pgvector/pgvector:pg17 container (127.0.0.1:55432)
├── pyproject.toml            # Dependencies and ruff/pytest configuration (uv.lock)
├── migrations/               # Versioned Alembic schema migrations
├── src/cortex/
│   ├── api.py                # FastAPI endpoints
│   ├── cli.py                # CLI entrypoint
│   ├── config.py             # Validated settings
│   ├── github.py             # GitHub REST adapter & commit-pinned Markdown snapshots
│   ├── ingestion.py          # Advisory-locked durable sync & reconciliation
│   ├── chunking.py           # Deterministic Unicode-offset chunker
│   ├── indexing.py           # Active-chunk embedding indexer
│   ├── models.py             # Embedding & LLM adapters + untrusted prompt framing
│   ├── storage.py            # SQLAlchemy schema & VectorType
│   ├── retrieval.py          # Hybrid pgvector + FTS + RRF & graph expansion
│   ├── generation.py         # Grounded answer generation & verbatim citation check
│   ├── extraction.py         # Entity & claim extraction
│   ├── entities.py           # Identity & alias resolution
│   ├── temporal.py           # Bitemporal interval & state versioning
│   └── reconciliation.py     # Conflict detection & resolution
├── tests/                    # Deterministic fixture & PostgreSQL integration tests
├── demo/                     # Synthetic migration repository demo
└── eval/                     # Benchmark questions, runner, and reports
```
