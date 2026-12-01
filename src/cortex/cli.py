import argparse
import json
import time

import uvicorn

from cortex.api import JobView, QueryView, create_app
from cortex.config import Settings
from cortex.generation import answer_question
from cortex.github import GitHub
from cortex.indexing import index_missing_chunks
from cortex.ingestion import WorkerBusy, enqueue, retry_job, run_job
from cortex.models import ModelError, build_embedder, build_generator
from cortex.storage import SyncJob, database, sessions


def _close_if_supported(resource) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        close()


def main():
    parser = argparse.ArgumentParser(description="Cortex GitHub evidence memory engine")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sync", help="Queue an import; run worker separately")
    commands.add_parser("index", help="Generate missing embeddings for active chunks")
    query_cmd = commands.add_parser("query", help="Answer a question from indexed evidence")
    query_cmd.add_argument("question")
    query_cmd.add_argument("--top-k", type=int, default=None)
    worker = commands.add_parser("worker", help="Process durable jobs")
    worker.add_argument("--once", action="store_true", help="Process at most one job, then exit")
    for name in ("job", "retry"):
        command = commands.add_parser(name)
        command.add_argument("id")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    settings = Settings()
    engine = database(settings.database_url)
    factory = sessions(engine)
    if args.command == "serve":
        uvicorn.run(create_app(settings, engine), host="127.0.0.1", port=args.port)
        return
    if args.command == "query":
        embedder = build_embedder(settings)
        generator = build_generator(settings)
        if generator is None:
            _close_if_supported(embedder)
            raise SystemExit("Configure CORTEX_LLM_PROVIDER before querying")
        try:
            with factory() as session:
                result = answer_question(
                    session=session,
                    repository=settings.repository,
                    question=args.question,
                    generator=generator,
                    embedder=embedder,
                    top_k=args.top_k or settings.retrieval_top_k,
                )
            print(json.dumps(QueryView.model_validate(result).model_dump(mode="json"), indent=2))
        except (ModelError, ValueError) as exc:
            raise SystemExit(str(exc)) from None
        finally:
            _close_if_supported(embedder)
            _close_if_supported(generator)
        return
    if args.command == "index":
        embedder = build_embedder(settings)
        if embedder is None:
            raise SystemExit("Configure CORTEX_EMBEDDING_PROVIDER before indexing chunks")
        try:
            with factory() as session:
                indexed = index_missing_chunks(
                    session,
                    settings.repository,
                    embedder,
                    batch_size=settings.embedding_batch_size,
                )
            print(
                json.dumps(
                    {
                        "repository": settings.repository,
                        "embedding_model": embedder.model_id,
                        "indexed_chunks": indexed,
                    },
                    indent=2,
                )
            )
        except ModelError as exc:
            raise SystemExit(str(exc)) from None
        finally:
            _close_if_supported(embedder)
        return
    if args.command == "worker":
        github = GitHub(settings.repository, settings.github_token.get_secret_value())
        embedder = build_embedder(settings)
        try:
            while True:
                try:
                    job_id = run_job(
                        engine,
                        settings.repository,
                        github,
                        embedder=embedder,
                        embedding_batch_size=settings.embedding_batch_size,
                    )
                except WorkerBusy:
                    if args.once:
                        raise SystemExit("Another worker holds the repository lock") from None
                    job_id = None
                if job_id:
                    with factory() as session:
                        job = session.get(SyncJob, job_id)
                        print(JobView.model_validate(job).model_dump_json())
                        if args.once and job.status == "failed":
                            raise SystemExit(1)
                if args.once:
                    break
                if not job_id:
                    time.sleep(2)
        finally:
            github.close()
            _close_if_supported(embedder)
        return
    with factory() as session:
        if args.command == "sync":
            job = enqueue(session, settings.repository, settings.markdown_paths)
        elif args.command == "retry":
            job = retry_job(session, args.id, settings.repository)
        else:
            job = session.get(SyncJob, args.id)
            if job is None or job.repository != settings.repository:
                raise SystemExit("Job not found")
        print(json.dumps(JobView.model_validate(job).model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    main()
