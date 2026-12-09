"""Verify personal installation ownership and current GitHub access before serving data."""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.integrations.github import GitHubClient
from app.models import Installation, Repository, User, UserInstallation
from app.schemas.github import GitHubInstallation, GitHubRepository


async def refresh_access(
    db: AsyncSession, github: GitHubClient, user: User, token: str
) -> tuple[list[Installation], list[Repository]]:
    raw_installations = await github.paginate("/user/installations", token, key="installations")
    verified: list[tuple[GitHubInstallation, list[GitHubRepository]]] = []
    for raw in raw_installations:
        item = GitHubInstallation.model_validate(raw)
        # This MVP supports a single personal owner; organizations are intentionally excluded.
        if item.account.type != "User" or item.account.id != user.github_user_id:
            continue
        repositories: list[GitHubRepository] = []
        if item.suspended_at is None:
            raw_repositories = await github.paginate(
                f"/user/installations/{item.id}/repositories", token, key="repositories"
            )
            repositories = [GitHubRepository.model_validate(v) for v in raw_repositories]
            repositories = [v for v in repositories if v.owner.id == user.github_user_id]
        verified.append((item, repositories))

    installations: list[Installation] = []
    repositories_saved: list[Repository] = []
    async with db.begin():
        await db.execute(delete(UserInstallation).where(UserInstallation.user_id == user.id))
        for item, repositories in verified:
            values = dict(
                github_installation_id=item.id,
                owner_github_id=item.account.id,
                owner_login=item.account.login,
                active=item.suspended_at is None,
            )
            statement = insert(Installation).values(**values)
            installation = (
                await db.scalars(
                    statement.on_conflict_do_update(
                        index_elements=[Installation.github_installation_id], set_=values
                    ).returning(Installation)
                )
            ).one()
            if not installation.active:
                continue
            installations.append(installation)
            db.add(UserInstallation(user_id=user.id, installation_id=installation.id))
            for repo in repositories:
                repo_values = dict(
                    github_repository_id=repo.id,
                    installation_id=installation.id,
                    owner=repo.owner.login,
                    name=repo.name,
                    private=repo.private,
                    active=True,
                )
                stmt = insert(Repository).values(**repo_values)
                saved = (
                    await db.scalars(
                        stmt.on_conflict_do_update(
                            index_elements=[Repository.github_repository_id], set_=repo_values
                        ).returning(Repository)
                    )
                ).one()
                repositories_saved.append(saved)
    return installations, repositories_saved


async def require_repository(
    db: AsyncSession, github: GitHubClient, user: User, token: str, repository_id: uuid.UUID
) -> tuple[Repository, Installation]:
    result = (
        await db.execute(
            select(Repository, Installation)
            .join(Installation, Repository.installation_id == Installation.id)
            .join(UserInstallation, UserInstallation.installation_id == Installation.id)
            .where(
                Repository.id == repository_id,
                Repository.active.is_(True),
                UserInstallation.user_id == user.id,
                Installation.active.is_(True),
                Installation.owner_github_id == user.github_user_id,
            )
        )
    ).first()
    await db.commit()
    if result is None:
        raise AppError("Repository not found.", status_code=404, code="not_found")
    repository, installation = result
    installations = await github.paginate("/user/installations", token, key="installations")
    live = [GitHubInstallation.model_validate(v) for v in installations]
    if not any(
        v.id == installation.github_installation_id
        and v.suspended_at is None
        and v.account.id == user.github_user_id
        and v.account.type == "User"
        for v in live
    ):
        raise AppError(
            "Repository access has been revoked.", status_code=403, code="access_revoked"
        )
    current = GitHubRepository.model_validate(
        await github.object(f"/repositories/{repository.github_repository_id}", token)
    )
    if current.owner.id != user.github_user_id:
        raise AppError(
            "Repository access has been revoked.", status_code=403, code="access_revoked"
        )
    # Use the current name after a rename without changing the stable repository identity.
    repository.owner, repository.name = current.owner.login, current.name
    repository.private = current.private
    await db.commit()
    return repository, installation
