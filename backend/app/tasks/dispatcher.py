"""At-least-once outbox delivery and bounded stalled/queued job recovery."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session

from app.core.config import load_settings
from app.models import OutboxEvent, PublicationAttempt, ReviewFile, ReviewRun, ReviewStatus
from app.tasks.celery_app import celery_app, task
from app.tasks.worker import engine_for_worker


@task("reviews.dispatch")
def dispatch() -> None:
    now = datetime.now(UTC)
    with Session(engine_for_worker()) as db, db.begin():
        rows = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.sent_at.is_(None), OutboxEvent.available_at <= now)
            .order_by(OutboxEvent.created_at)
            .with_for_update(skip_locked=True)
            .limit(25)
        ).all()
        for row in rows:
            if row.kind == "analyse" and not load_settings().claude_api_enabled:
                continue
            try:
                celery_app.send_task(
                    "reviews.publish" if row.kind == "publish" else "reviews.analyse",
                    args=[str(row.run_id)],
                    task_id=str(row.id),
                    retry=False,
                    ignore_result=True,
                )
                row.sent_at = now
            except Exception:
                row.attempts += 1
                row.available_at = now + timedelta(seconds=min(300, 2 ** min(row.attempts, 8)))


@task("reviews.reconcile")
def reconcile() -> None:
    now = datetime.now(UTC)
    with Session(engine_for_worker()) as db, db.begin():
        db.execute(
            update(ReviewFile).where(ReviewFile.context_expires_at < now).values(context_lines=None)
        )
        runs = db.scalars(
            select(ReviewRun)
            .where(
                (
                    (ReviewRun.status == ReviewStatus.RUNNING)
                    & (ReviewRun.heartbeat_at < now - timedelta(minutes=5))
                )
                | (
                    (ReviewRun.status == ReviewStatus.QUEUED)
                    & (ReviewRun.created_at < now - timedelta(minutes=2))
                )
            )
            .with_for_update(skip_locked=True)
            .limit(100)
        ).all()
        for run in runs:
            pending = db.scalar(
                select(exists().where(OutboxEvent.run_id == run.id, OutboxEvent.sent_at.is_(None)))
            )
            if pending:
                continue
            if run.status == ReviewStatus.QUEUED:
                recent = db.scalar(
                    select(func.max(OutboxEvent.sent_at)).where(OutboxEvent.run_id == run.id)
                )
                if recent and recent > now - timedelta(minutes=5):
                    continue
                db.add(OutboxEvent(run_id=run.id, kind="analyse"))
                continue
            if run.recovery_count >= 3:
                usable = db.scalar(
                    select(ReviewFile.id)
                    .where(ReviewFile.run_id == run.id, ReviewFile.status == "analysed")
                    .limit(1)
                )
                run.status, run.error_message, run.finished_at = (
                    ReviewStatus.PARTIAL if usable else ReviewStatus.FAILED,
                    "recovery_exhausted",
                    now,
                )
                run.worker_token, run.stage = None, "finished"
                continue
            run.recovery_count += 1
            run.status, run.worker_token = ReviewStatus.QUEUED, None
            db.add(OutboxEvent(run_id=run.id, kind="analyse"))

        publications = db.scalars(
            select(PublicationAttempt)
            .where(
                PublicationAttempt.status.in_(["queued", "preparing", "publishing", "reconciling"]),
                PublicationAttempt.updated_at < now - timedelta(minutes=5),
            )
            .with_for_update(skip_locked=True)
            .limit(100)
        ).all()
        for publication in publications:
            if (
                publication.worker_token
                and publication.lease_expires_at
                and publication.lease_expires_at > now
            ):
                continue
            pending = db.scalar(
                select(
                    exists().where(
                        OutboxEvent.run_id == publication.run_id,
                        OutboxEvent.kind == "publish",
                        OutboxEvent.sent_at.is_(None),
                    )
                )
            )
            if pending:
                continue
            recent = db.scalar(
                select(func.max(OutboxEvent.sent_at)).where(
                    OutboxEvent.run_id == publication.run_id, OutboxEvent.kind == "publish"
                )
            )
            if recent and recent > now - timedelta(minutes=5):
                continue
            publication.worker_token, publication.lease_expires_at = None, None
            if publication.recovery_count >= 3:
                publication.status = (
                    "uncertain" if publication.status in {"publishing", "reconciling"} else "failed"
                )
                publication.error = "publication_recovery_exhausted"
                continue
            publication.recovery_count += 1
            # Preserve publishing/reconciling: the next worker must only reconcile.
            db.add(OutboxEvent(run_id=publication.run_id, kind="publish"))
