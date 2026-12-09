"""Psycopg 3 async (FastAPI) and sync (Celery/Alembic) SQLAlchemy engine factories."""

from collections.abc import AsyncIterator
from typing import cast

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker


def create_async_db_engine(database_url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine backed by Psycopg 3."""
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_async_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory yielding one AsyncSession per FastAPI request."""
    return async_sessionmaker(engine, expire_on_commit=False)


def create_sync_db_engine(database_url: str) -> Engine:
    """Create a sync SQLAlchemy engine backed by Psycopg 3 for Celery tasks and migrations."""
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_sync_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a sync session factory yielding one Session per Celery task."""
    return sessionmaker(engine, expire_on_commit=False)


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency that scopes one AsyncSession to the incoming HTTP request."""
    session_factory = cast(
        async_sessionmaker[AsyncSession],
        request.app.state.async_session_factory,
    )
    async with session_factory() as session:
        yield session
