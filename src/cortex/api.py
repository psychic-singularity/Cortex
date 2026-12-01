from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from cortex.config import Settings
from cortex.generation import answer_question
from cortex.ingestion import enqueue, retry_job
from cortex.models import (
    EmbeddingAdapter,
    GeneratorAdapter,
    ModelError,
    build_embedder,
    build_generator,
)
from cortex.storage import SyncJob, database, sessions


class JobView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repository: str
    status: str
    attempts: int
    checkpoint: str | None
    processed: int
    changed: int
    error: str | None
    gaps: list[str]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    top_k: int | None = Field(default=None, ge=1, le=50)

    @field_validator("question")
    @classmethod
    def non_empty_question(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("question must not be empty")
        return stripped


class CitationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    evidence_id: str
    chunk_id: str
    revision_id: str
    source_key: str
    source_kind: str
    source_url: str
    commit_sha: str | None
    start_offset: int
    end_offset: int
    quote_start_offset: int
    quote_end_offset: int
    quote: str


class QueryView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    answer: str
    sufficient_evidence: bool
    citations: list[CitationView]
    evidence_gaps: list[str]
    retrieved_count: int
    embedding_model: str | None
    generator_model: str


def _close_if_supported(resource) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        close()


def create_app(
    settings: Settings | None = None,
    engine=None,
    embedder: EmbeddingAdapter | None = None,
    generator: GeneratorAdapter | None = None,
) -> FastAPI:
    settings = settings or Settings()
    engine = engine or database(settings.database_url)
    factory = sessions(engine)
    owned_embedder = build_embedder(settings) if embedder is None else None
    owned_generator = build_generator(settings) if generator is None else None
    active_embedder = embedder if embedder is not None else owned_embedder
    active_generator = generator if generator is not None else owned_generator

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            _close_if_supported(owned_embedder)
            _close_if_supported(owned_generator)

    app = FastAPI(title="Cortex — RAG baseline", version="0.2.0", lifespan=lifespan)

    @app.get("/health")
    def health():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT id FROM sync_job LIMIT 1"))
                version = connection.scalar(text("SELECT version_num FROM alembic_version"))
                if version != "0004":
                    raise HTTPException(503, "Database schema needs migration")
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable or migrations missing") from None
        return {"status": "ready", "phase": "rag-baseline"}

    @app.post("/sync", response_model=JobView, status_code=202)
    def sync():
        with factory() as session:
            return JobView.model_validate(
                enqueue(session, settings.repository, settings.markdown_paths)
            )

    @app.get("/jobs/{job_id}", response_model=JobView)
    def job_status(job_id: str):
        with factory() as session:
            job = session.get(SyncJob, job_id)
            if job is None or job.repository != settings.repository:
                raise HTTPException(404, "Job not found")
            return JobView.model_validate(job)

    @app.post("/jobs/{job_id}/retry", response_model=JobView, status_code=202)
    def retry(job_id: str):
        with factory() as session:
            try:
                return JobView.model_validate(retry_job(session, job_id, settings.repository))
            except LookupError:
                raise HTTPException(404, "Job not found") from None
            except ValueError:
                raise HTTPException(409, "Only failed jobs can be retried") from None

    @app.post("/query", response_model=QueryView)
    def query(body: QueryRequest):
        if active_generator is None:
            raise HTTPException(503, "Generator provider is not configured")
        with factory() as session:
            try:
                result = answer_question(
                    session=session,
                    repository=settings.repository,
                    question=body.question,
                    generator=active_generator,
                    embedder=active_embedder,
                    top_k=body.top_k or settings.retrieval_top_k,
                )
            except ModelError as exc:
                raise HTTPException(502, str(exc)) from None
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            return QueryView.model_validate(result)

    return app
