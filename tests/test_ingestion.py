from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cortex.github import GitHubError, Snapshot
from cortex.ingestion import enqueue, retry_job, run_job
from cortex.storage import Chunk, Revision, Source, SyncJob

REPO = "test/cortex"


def snapshot(value="Original 🧠\n\n" + "evidence " * 600, key="issue:1"):
    return Snapshot(
        repository_id=123,
        key=key,
        kind="issue",
        url="https://github.com/test/cortex/issues/1",
        text=value,
        raw={"body": value},
        source_timestamp=datetime(2026, 1, 1, tzinfo=UTC),
    )


class Inventory:
    def __init__(self, items, fail=False):
        self.items = items
        self.fail = fail

    def public_repository(self):
        return {"id": self.items[0].repository_id if self.items else 123}

    def inventory(self, paths):
        yield from self.items
        if self.fail:
            raise GitHubError("GitHub HTTP 503; inventory incomplete")


def sync(engine, items, fail=False):
    with Session(engine) as session:
        job_id = enqueue(session, REPO, ["README.md"]).id
    assert run_job(engine, REPO, Inventory(items, fail)) == job_id
    with Session(engine) as session:
        return session.get(SyncJob, job_id)


def counts(engine):
    with Session(engine) as session:
        return tuple(
            session.scalar(select(func.count()).select_from(t)) for t in (Source, Revision)
        )


def test_repeat_edit_revert_and_exact_spans(engine):
    first = snapshot()
    assert sync(engine, [first]).changed == 1
    assert sync(engine, [first]).changed == 0
    assert counts(engine) == (1, 1)
    sync(engine, [snapshot("Changed")])
    sync(engine, [first])
    assert counts(engine) == (1, 3)
    with Session(engine) as session:
        for revision in session.scalars(select(Revision)).all():
            pieces = session.scalars(
                select(Chunk).where(Chunk.revision_id == revision.id).order_by(Chunk.ordinal)
            ).all()
            assert pieces[0].start_offset == 0
            assert pieces[-1].end_offset == len(revision.text)
            for piece in pieces:
                assert piece.text == revision.text[piece.start_offset : piece.end_offset]
            assert revision.source_timestamp.replace(tzinfo=UTC) < revision.observed_at.replace(
                tzinfo=UTC
            )


def test_partial_failure_retry_and_deletion(engine):
    sync(engine, [snapshot(), snapshot("Other", "issue:2")])
    failed = sync(engine, [snapshot("Changed")], fail=True)
    assert failed.status == "failed" and failed.checkpoint == "issue:1"
    with Session(engine) as session:
        assert not any(session.scalars(select(Source.withdrawn)))
        retry_job(session, failed.id, REPO)
    assert run_job(engine, REPO, Inventory([snapshot("Changed")])) == failed.id
    with Session(engine) as session:
        job = session.get(SyncJob, failed.id)
        assert job.status == "succeeded" and job.attempts == 2
        source = session.scalar(select(Source).where(Source.source_key == "issue:2"))
        assert source.withdrawn
        tombstone = session.get(Revision, source.current_revision_id)
        assert tombstone.deleted and tombstone.source_timestamp is None
    before = counts(engine)
    sync(engine, [snapshot("Changed")])
    assert counts(engine) == before
    sync(engine, [snapshot("Changed"), snapshot("Other", "issue:2")])
    with Session(engine) as session:
        assert not any(session.scalars(select(Source.withdrawn)))


def test_orphan_running_job_resumes(engine):
    with Session(engine) as session:
        job = enqueue(session, REPO, [])
        job.status = "running"
        job.attempts = 1
        session.commit()
        job_id = job.id
    run_job(engine, REPO, Inventory([snapshot()]))
    with Session(engine) as session:
        job = session.get(SyncJob, job_id)
        assert job.status == "succeeded" and job.attempts == 2


def test_failed_revision_rolls_back_chunks_and_checkpoint(engine, monkeypatch):
    import cortex.ingestion

    def broken(text):
        yield 0, 1, text[:1]
        raise RuntimeError("sensitive-token-must-not-be-persisted")

    monkeypatch.setattr(cortex.ingestion, "chunks", broken)
    job = sync(engine, [snapshot()])
    assert job.status == "failed" and job.error == "RuntimeError"
    assert job.checkpoint is None and job.processed == 0
    assert counts(engine) == (0, 0)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Chunk)) == 0


def test_retry_requires_failed_status_and_correct_repository(engine):
    with Session(engine) as session:
        job = enqueue(session, REPO, [])
        with pytest.raises(ValueError):
            retry_job(session, job.id, REPO)
        with pytest.raises(LookupError):
            retry_job(session, job.id, "other/repo")


def test_removed_config_path_is_not_tombstoned(engine):
    item = Snapshot(
        123, "markdown:OLD.md", "markdown", "url", "old", {"content": {"sha": "blob"}}, None, "abc"
    )
    with Session(engine) as session:
        enqueue(session, REPO, ["OLD.md"])
    run_job(engine, REPO, Inventory([item]))
    sync(engine, [])
    with Session(engine) as session:
        assert not session.scalar(select(Source.withdrawn))


def test_markdown_unchanged_at_new_commit_reuses_pinned_revision(engine):
    def markdown(sha):
        return Snapshot(
            123,
            "markdown:README.md",
            "markdown",
            f"url/{sha}",
            "same",
            {"content": {"sha": "blob"}},
            None,
            sha,
        )

    sync(engine, [markdown("a")])
    sync(engine, [markdown("b")])
    assert counts(engine) == (1, 1)
    with Session(engine) as session:
        assert session.scalar(select(Revision.commit_sha)) == "a"


def test_repository_replacement_does_not_overwrite(engine):
    sync(engine, [snapshot()])
    item = Snapshot(999, "issue:1", "issue", "url", "replaced", {}, None)
    assert sync(engine, [item]).status == "failed"
    assert counts(engine) == (1, 1)


def test_replacement_with_disjoint_source_ids_is_rejected(engine):
    sync(engine, [snapshot()])
    item = Snapshot(999, "issue:999", "issue", "url", "replaced", {}, None)
    assert sync(engine, [item]).status == "failed"
    assert counts(engine) == (1, 1)


def test_missing_markdown_recorded_as_collection_gap(engine):
    job = sync(engine, [])
    assert "Selected Markdown path absent: README.md" in job.gaps
