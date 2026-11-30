# Execution flow

## Modified path: phase 1 evidence ingestion
1. `cli.py` or `api.py` loads `config.py`, connects through `storage.py`, and inserts `sync_job`.
2. `cli.py worker` invokes `ingestion.py`, obtains a repository advisory lock, and claims a queued/interrupted job.
3. `github.py` checks repository visibility; lists issues (including PR discussion threads), issue comments, PR details, reviews, inline review comments, and selected Markdown files at a resolved commit SHA.
4. `ingestion.py` matches stable source keys and compares revision hashes; changed snapshots call `chunking.py`.
5. Source, revision, chunks, and durable checkpoint commit together per item. Repeated observations reuse unchanged revisions.
6. Only a fully enumerated successful inventory may mark missing sources deleted. Failed inventory retains previously active evidence.
7. Job records success/failure and counts. A retry replays inventory, preserving prior per-item commits. API polling exposes progress without raw source content or credentials.

Current snapshots are observations, not simultaneous GitHub transactions. Full import time windows may contain concurrent upstream edits. Commit-pinned Markdown is internally consistent; discussion snapshots are best effort.
