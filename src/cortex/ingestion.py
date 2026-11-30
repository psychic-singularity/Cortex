import hashlib
import json
from contextlib import contextmanager

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from cortex.chunking import chunks
from cortex.github import GitHub, GitHubError, Snapshot
from cortex.indexing import index_revision_chunks
from cortex.models import EmbeddingAdapter, ModelError
from cortex.storage import Chunk, Revision, Source, SyncJob, now


class WorkerBusy(RuntimeError):
    pass


def enqueue(session: Session, repository: str, paths: list[str]) -> SyncJob:
    job = SyncJob(repository=repository, markdown_paths=paths)
    session.add(job)
    session.commit()
    return job


@contextmanager
def repository_connection(engine, repository: str):
    """All writes share the lock's connection, so a disconnected worker cannot keep writing."""
    key = int.from_bytes(hashlib.sha256(repository.lower().encode()).digest()[:8], signed=True)
    with engine.connect() as connection:
        locked = engine.dialect.name == "postgresql"
        if locked:
            acquired = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
            connection.commit()
            if not acquired:
                raise WorkerBusy("A worker is already syncing this repository")
        try:
            yield connection
        finally:
            connection.rollback()
            if locked and not connection.invalidated:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                connection.commit()


def fingerprint(snapshot: Snapshot) -> str:
    # Commit SHA and URL are provenance, not content changes: unchanged Markdown at a new
    # repository head reuses its original pinned revision. Raw API snapshots remain immutable.
    metadata = (
        snapshot.raw
        if snapshot.kind != "markdown"
        else {"blob_sha": snapshot.raw["content"]["sha"]}
    )
    payload = json.dumps({"text": snapshot.text, "metadata": metadata}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def save_snapshot(
    session: Session,
    repository: str,
    snapshot: Snapshot,
    embedder: EmbeddingAdapter | None = None,
    embedding_batch_size: int = 32,
) -> bool:
    source = session.scalar(
        select(Source).where(Source.repository == repository, Source.source_key == snapshot.key)
    )
    if source is None:
        source = Source(
            repository=repository,
            repository_id=snapshot.repository_id,
            source_key=snapshot.key,
            kind=snapshot.kind,
            url=snapshot.url,
        )
        session.add(source)
        session.flush()
    elif source.repository_id != snapshot.repository_id:
        raise ValueError("Repository was replaced; refusing to mix evidence identities")
    current = (
        session.get(Revision, source.current_revision_id) if source.current_revision_id else None
    )
    digest = fingerprint(snapshot)
    if current and not current.deleted and current.fingerprint == digest:
        return False
    revision = Revision(
        source_id=source.id,
        fingerprint=digest,
        source_timestamp=snapshot.source_timestamp,
        commit_sha=snapshot.commit_sha,
        text=snapshot.text,
        raw={"source_url": snapshot.url, "payload": snapshot.raw},
    )
    session.add(revision)
    session.flush()
    for ordinal, (start, end, value) in enumerate(chunks(snapshot.text)):
        session.add(
            Chunk(
                revision_id=revision.id,
                ordinal=ordinal,
                start_offset=start,
                end_offset=end,
                text=value,
            )
        )
    session.flush()
    if embedder is not None:
        index_revision_chunks(session, revision.id, embedder, batch_size=embedding_batch_size)
    source.current_revision_id = revision.id
    source.url = snapshot.url
    source.withdrawn = False
    return True


def withdraw(session: Session, source: Source):
    # Absence is an observation, not a valid-time assertion that a past claim became false.
    revision = Revision(
        source_id=source.id,
        fingerprint=hashlib.sha256(b"withdrawn").hexdigest(),
        text="",
        raw={"reason": "absent from completed inventory", "source_url": source.url},
        deleted=True,
    )
    session.add(revision)
    session.flush()
    source.current_revision_id = revision.id
    source.withdrawn = True


def run_job(
    engine,
    repository: str,
    github: GitHub,
    embedder: EmbeddingAdapter | None = None,
    embedding_batch_size: int = 32,
) -> str | None:
    with repository_connection(engine, repository) as connection, Session(connection) as session:
        # Running jobs are orphaned only after acquiring this repository's exclusive lock.
        job = session.scalar(
            select(SyncJob)
            .where(SyncJob.repository == repository, SyncJob.status.in_(["queued", "running"]))
            .order_by(SyncJob.created_at, SyncJob.id)
            .limit(1)
        )
        if job is None:
            return None
        job_id = job.id
        job.status = "running"
        job.started_at = now()
        job.finished_at = None
        job.attempts += 1
        job.error = None
        job.processed = 0
        job.changed = 0
        job.checkpoint = None
        job.gaps = [
            "Discussion history before the first observation is unavailable; "
            "edits between syncs may be missing."
        ]
        session.commit()
        seen = set()
        try:
            repository_id = github.public_repository()["id"]
            recorded_ids = set(
                session.scalars(
                    select(Source.repository_id).where(Source.repository == repository).distinct()
                )
            )
            if recorded_ids and recorded_ids != {repository_id}:
                raise GitHubError("Repository ID changed; refusing to mix evidence identities")
            for snapshot in github.inventory(job.markdown_paths):
                if snapshot.repository_id != repository_id:
                    raise GitHubError("Repository ID changed during inventory")
                if snapshot.key in seen:
                    raise ValueError("Duplicate source in inventory; retry a stable inventory")
                seen.add(snapshot.key)
                job.changed += int(
                    save_snapshot(
                        session,
                        repository,
                        snapshot,
                        embedder=embedder,
                        embedding_batch_size=embedding_batch_size,
                    )
                )
                job.processed += 1
                job.checkpoint = snapshot.key
                session.commit()
            job.gaps = [
                *job.gaps,
                *(
                    f"Selected Markdown path absent: {path}"
                    for path in job.markdown_paths
                    if f"markdown:{path}" not in seen
                ),
            ]
            sources = session.scalars(select(Source).where(Source.repository == repository)).all()
            for source in sources:
                # Config changes are not deletions: reconcile only paths requested by this job.
                in_scope = source.kind != "markdown" or source.source_key in {
                    f"markdown:{p}" for p in job.markdown_paths
                }
                if in_scope and source.source_key not in seen and not source.withdrawn:
                    withdraw(session, source)
                    job.changed += 1
            job.status = "succeeded"
            job.finished_at = now()
            session.commit()
        except Exception as exc:
            session.rollback()
            job = session.get(SyncJob, job_id)
            job.status = "failed"
            # Exception messages may contain credentials, URLs, or raw repository text.
            # Only our adapter's deliberately sanitized errors are safe to persist.
            job.error = (
                str(exc) if isinstance(exc, (GitHubError, ModelError)) else type(exc).__name__
            )
            job.finished_at = now()
            session.commit()
        return job_id


def retry_job(session: Session, job_id: str, repository: str) -> SyncJob:
    job = session.get(SyncJob, job_id)
    if job is None or job.repository != repository:
        raise LookupError("Job not found")
    if job.status != "failed":
        raise ValueError("Only failed jobs can be retried")
    result = session.execute(
        update(SyncJob)
        .where(SyncJob.id == job_id, SyncJob.status == "failed")
        .values(status="queued", finished_at=None)
    )
    if result.rowcount != 1:
        session.rollback()
        raise ValueError("Job was already retried")
    session.commit()
    session.refresh(job)
    return job
