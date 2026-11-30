from datetime import datetime

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from cortex.config import Settings
from cortex.ingestion import enqueue, retry_job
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


def create_app(settings: Settings | None = None, engine=None) -> FastAPI:
    settings = settings or Settings()
    engine = engine or database(settings.database_url)
    factory = sessions(engine)
    app = FastAPI(title="Cortex — ingestion foundation", version="0.1.0")

    @app.get("/health")
    def health():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT id FROM sync_job LIMIT 1"))
                version = connection.scalar(text("SELECT version_num FROM alembic_version"))
                if version != "0002":
                    raise HTTPException(503, "Database schema needs migration")
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable or migrations missing") from None
        return {"status": "ready", "phase": "ingestion"}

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

    return app
