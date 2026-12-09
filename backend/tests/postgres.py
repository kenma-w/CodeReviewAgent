"""Isolated PostgreSQL databases for migration tests; never migrate the app database."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url


@contextmanager
def temporary_database(database_url: str) -> Iterator[URL]:
    """Create and remove only a uniquely named database owned by this test invocation."""
    url = make_url(database_url)
    name = f"cra_test_{uuid.uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    # The identifier comes exclusively from a UUID, never from configuration or user input.
    quoted_name = admin.dialect.identifier_preparer.quote(name)
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {quoted_name}")
        try:
            yield url.set(database=name)
        finally:
            with admin.connect() as connection:
                connection.exec_driver_sql(f"DROP DATABASE {quoted_name}")
    finally:
        admin.dispose()
