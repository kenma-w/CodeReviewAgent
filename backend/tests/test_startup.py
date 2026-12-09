"""Background processes cannot start against an unmigrated database."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from app.wait_for_schema import wait_for_schema


@pytest.mark.postgres
def test_workers_wait_for_the_current_migration(postgres_url: URL) -> None:
    engine = create_engine(postgres_url)
    try:
        wait_for_schema(engine, timeout=0)
        with engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '0003_jobs'"))
        with pytest.raises(RuntimeError, match="migrations are not ready"):
            wait_for_schema(engine, timeout=0)
    finally:
        engine.dispose()
