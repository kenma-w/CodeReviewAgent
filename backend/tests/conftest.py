"""Opt-in, isolated PostgreSQL integration fixtures."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from app.core.config import load_settings
from tests.postgres import temporary_database


@pytest.fixture
def postgres_url() -> Iterator[URL]:
    if os.environ.get("RUN_POSTGRES_TESTS") != "1":
        pytest.skip("Set RUN_POSTGRES_TESTS=1 for disposable PostgreSQL integration tests")
    with temporary_database(load_settings().database_url) as url:
        engine = create_engine(url)
        try:
            with engine.connect() as connection:
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
        finally:
            engine.dispose()
        yield url
