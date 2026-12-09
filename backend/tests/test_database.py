"""Migration round trips and real PostgreSQL constraints and async/sync compatibility."""

import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import load_settings
from app.db.base import Base
from app.db.session import create_async_db_engine, create_async_session_factory
from app.models import Installation, PullRequest, Repository, ReviewRun, ReviewStatus, User
from tests.postgres import temporary_database

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_migration_history_has_one_head() -> None:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    assert script.get_heads() == ["0004_publication_leases"]


@pytest.mark.postgres
@pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1",
    reason="Set RUN_POSTGRES_TESTS=1 to test disposable databases on configured PostgreSQL",
)
def test_postgres_migration_round_trip_and_constraints() -> None:
    with temporary_database(load_settings().database_url) as url:
        engine = create_engine(url)
        config = Config(str(BACKEND_ROOT / "alembic.ini"))
        try:
            with engine.connect() as connection:
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
                assert set(inspect(connection).get_table_names()) == {
                    "alembic_version",
                    *Base.metadata.tables,
                }
                assert (
                    compare_metadata(
                        MigrationContext.configure(
                            connection, opts={"compare_server_default": True}
                        ),
                        Base.metadata,
                    )
                    == []
                )
                connection.commit()

            with Session(engine) as session, session.begin():
                user = User(github_user_id=1, username="octocat")
                installation = Installation(
                    github_installation_id=2, owner_github_id=1, owner_login="octocat"
                )
                session.add_all([user, installation])
                session.flush()
                repository = Repository(
                    github_repository_id=3,
                    installation_id=installation.id,
                    owner="octocat",
                    name="hello-world",
                )
                session.add(repository)
                session.flush()
                pr = PullRequest(
                    repository_id=repository.id,
                    number=1,
                    title="Example PR",
                    head_sha="a" * 40,
                    base_sha="b" * 40,
                )
                session.add(pr)
                session.flush()
                run = ReviewRun(
                    pull_request_id=pr.id,
                    head_sha=pr.head_sha,
                    base_sha=pr.base_sha,
                    config_version="1",
                    prompt_version="1",
                    model="test-model",
                )
                session.add(run)
                session.flush()
                assert run.status == ReviewStatus.QUEUED
                assert run.token_usage == {} and run.coverage == {}
                assert run.created_at.tzinfo is not None
                pr_id, repo_id, run_id = pr.id, repository.id, run.id
                installation_id = installation.id

            async def read_from_api_session() -> None:
                async_engine = create_async_db_engine(url.render_as_string(hide_password=False))
                try:
                    factory = create_async_session_factory(async_engine)
                    async with factory() as async_session:
                        assert isinstance(async_session, AsyncSession)
                        saved_run = await async_session.get(ReviewRun, run_id)
                        assert saved_run is not None
                        assert saved_run.head_sha == "a" * 40
                finally:
                    await async_engine.dispose()

            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(read_from_api_session())

            with Session(engine) as session:
                with pytest.raises(IntegrityError), session.begin():
                    session.add(User(github_user_id=1, username="duplicate"))
                    session.flush()
                with pytest.raises(IntegrityError), session.begin():
                    session.add(
                        PullRequest(
                            repository_id=repo_id,
                            number=1,
                            title="Duplicate PR",
                            head_sha="c" * 40,
                            base_sha="b" * 40,
                        )
                    )
                    session.flush()
                with pytest.raises(IntegrityError), session.begin():
                    session.add(
                        ReviewRun(
                            pull_request_id=pr_id,
                            head_sha="a" * 40,
                            base_sha="b" * 40,
                            config_version="1",
                            prompt_version="1",
                            model="test-model",
                        )
                    )
                    session.flush()
                with session.begin():
                    session.add(
                        ReviewRun(
                            pull_request_id=pr_id,
                            head_sha="a" * 40,
                            base_sha="b" * 40,
                            config_version="1",
                            prompt_version="1",
                            model="test-model",
                            attempt=2,
                        )
                    )
                with pytest.raises(IntegrityError), session.begin():
                    session.execute(text("UPDATE review_runs SET status = 'invalid'"))
                with pytest.raises(IntegrityError), session.begin():
                    session.execute(text("UPDATE pull_requests SET number = 0"))
                with pytest.raises(IntegrityError), session.begin():
                    session.execute(
                        text("UPDATE repositories SET installation_id = gen_random_uuid()")
                    )
                with session.begin():
                    saved_installation = session.get(Installation, installation_id)
                    assert saved_installation is not None
                    session.delete(saved_installation)
                assert session.scalar(select(ReviewRun)) is None
                assert session.scalar(select(User)) is not None

            with engine.connect() as connection:
                config.attributes["connection"] = connection
                command.downgrade(config, "base")
                assert inspect(connection).get_table_names() == ["alembic_version"]
                connection.commit()
                command.upgrade(config, "head")
                assert "review_runs" in inspect(connection).get_table_names()
                connection.commit()
        finally:
            engine.dispose()
