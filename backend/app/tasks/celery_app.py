"""Celery delivers IDs only; PostgreSQL owns all review state."""

from collections.abc import Callable
from typing import cast

from celery import Celery  # type: ignore[import-untyped]
from celery.signals import setup_logging  # type: ignore[import-untyped]

from app.core.config import load_settings
from app.core.logging import configure_logging

settings = load_settings()


def configure_worker_logging(**kwargs: object) -> None:
    configure_logging(settings.log_level)


setup_logging.connect(configure_worker_logging, weak=False)

celery_app = Celery(
    "reviews",
    broker=settings.celery_broker_url,
    include=["app.tasks.worker", "app.tasks.dispatcher", "app.tasks.publish"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_concurrency=2,
    task_time_limit=600,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "dispatch-outbox": {"task": "reviews.dispatch", "schedule": 5.0},
        "recover-stalled": {"task": "reviews.reconcile", "schedule": 60.0},
    },
)


def task[**P, R](name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Keep our handler signatures typed at the untyped Celery library boundary."""
    return cast(Callable[[Callable[P, R]], Callable[P, R]], celery_app.task(name=name))
