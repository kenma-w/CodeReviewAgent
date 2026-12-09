"""Wait for API pre-deploy migrations before starting background processes."""

import time
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import load_settings


def wait_for_schema(engine: Engine, *, timeout: float = 120) -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    expected = set(ScriptDirectory.from_config(config).get_heads())
    deadline = time.monotonic() + timeout
    while True:
        try:
            with engine.connect() as connection:
                if set(MigrationContext.configure(connection).get_current_heads()) == expected:
                    return
        except SQLAlchemyError:
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError(
                "Database migrations are not ready; background process was not started"
            )
        time.sleep(2)


def main() -> None:
    engine = create_engine(load_settings().database_url, connect_args={"connect_timeout": 3})
    try:
        wait_for_schema(engine)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
