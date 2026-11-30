from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import text

from cortex.api import create_app
from cortex.config import Settings


def test_enqueue_poll_and_missing_job(engine):
    app = create_app(Settings(repository="test/cortex", markdown_paths=[]), engine)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 503
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
            connection.execute(text("INSERT INTO alembic_version VALUES ('0002')"))
        assert client.get("/health").json()["status"] == "ready"
        response = client.post("/sync")
        assert response.status_code == 202
        job = response.json()
        assert job["status"] == "queued" and job["attempts"] == 0
        polled = client.get(f"/jobs/{job['id']}").json()
        # SQLite strips timezone metadata; the PostgreSQL suite checks aware persistence.
        first_time = datetime.fromisoformat(job.pop("created_at")).replace(tzinfo=None)
        read_time = datetime.fromisoformat(polled.pop("created_at")).replace(tzinfo=None)
        assert first_time == read_time
        assert polled == job
        assert client.get("/jobs/missing").status_code == 404
        assert client.post(f"/jobs/{job['id']}/retry").status_code == 409
