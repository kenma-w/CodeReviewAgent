"""Import all mapped tables so Alembic sees the complete schema."""

from app.models.auth import LoginState, UserInstallation, UserSession
from app.models.core import Installation, PullRequest, Repository, ReviewRun, ReviewStatus, User
from app.models.jobs import (
    FindingFeedback,
    OutboxEvent,
    PublicationAttempt,
    RepositorySettings,
    WebhookEvent,
)
from app.models.reviews import ReviewFile, StoredFinding

__all__ = [
    "RepositorySettings",
    "OutboxEvent",
    "WebhookEvent",
    "FindingFeedback",
    "PublicationAttempt",
    "Installation",
    "PullRequest",
    "Repository",
    "ReviewRun",
    "ReviewStatus",
    "User",
    "LoginState",
    "UserInstallation",
    "UserSession",
    "ReviewFile",
    "StoredFinding",
]
