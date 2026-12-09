"""Step 14: analyse one exact-commit file and persist validated results and coverage."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.integrations.claude import ClaudeClient
from app.integrations.github import GitHubClient
from app.models import (
    Installation,
    PullRequest,
    Repository,
    ReviewFile,
    ReviewRun,
    ReviewStatus,
    StoredFinding,
)
from app.schemas.findings import FileAnalysis, validate_locations
from app.schemas.github import GitHubInstallation, GitHubPullRequest, GitHubRepository
from app.services.context import build_context, context_side
from app.services.diffs import NormalizedFile, normalize_files, validate_path

logger = logging.getLogger(__name__)


async def create_run(
    db: AsyncSession,
    installation: GitHubInstallation,
    repository: GitHubRepository,
    pr: GitHubPullRequest,
    settings: Settings,
    requested_path: str,
) -> ReviewRun:
    config = {
        "scope": "single_file",
        "model": settings.claude_model,
        "prompt_version": "single-file-v1",
        "file_path": requested_path,
        "max_files": settings.review_max_files,
        "max_changed_lines": settings.review_max_changed_lines,
        "max_context_bytes": settings.review_max_context_bytes,
        "max_output_tokens": settings.review_max_output_tokens,
    }
    version = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    config["pr_author"] = pr.user.login
    async with db.begin():
        values = dict(
            github_installation_id=installation.id,
            owner_github_id=installation.account.id,
            owner_login=installation.account.login,
            active=True,
        )
        stmt = insert(Installation).values(**values)
        saved_installation = (
            await db.scalars(
                stmt.on_conflict_do_update(
                    index_elements=[Installation.github_installation_id], set_=values
                ).returning(Installation)
            )
        ).one()
        repo_values = dict(
            github_repository_id=repository.id,
            installation_id=saved_installation.id,
            owner=repository.owner.login,
            name=repository.name,
            private=repository.private,
        )
        repo_stmt = insert(Repository).values(**repo_values)
        saved_repo = (
            await db.scalars(
                repo_stmt.on_conflict_do_update(
                    index_elements=[Repository.github_repository_id], set_=repo_values
                ).returning(Repository)
            )
        ).one()
        pr_values = dict(
            repository_id=saved_repo.id,
            number=pr.number,
            title=pr.title,
            state=pr.state,
            draft=pr.draft,
            head_sha=pr.head.sha,
            base_sha=pr.base.sha,
        )
        pr_stmt = insert(PullRequest).values(**pr_values)
        # The upsert locks the PR row, serializing attempt allocation for this PR.
        saved_pr = (
            await db.scalars(
                pr_stmt.on_conflict_do_update(
                    constraint="uq_pull_requests_repository_number", set_=pr_values
                ).returning(PullRequest)
            )
        ).one()
        previous = await db.scalar(
            select(func.max(ReviewRun.attempt)).where(
                ReviewRun.pull_request_id == saved_pr.id,
                ReviewRun.head_sha == pr.head.sha,
                ReviewRun.config_version == version,
            )
        )
        run = ReviewRun(
            pull_request_id=saved_pr.id,
            head_sha=pr.head.sha,
            base_sha=pr.base.sha,
            config_version=version,
            config_snapshot=config,
            prompt_version="single-file-v1",
            model=settings.claude_model,
            attempt=(previous or 0) + 1,
            status=ReviewStatus.RUNNING,
            stage="fetching_files",
            started_at=datetime.now(UTC),
        )
        db.add(run)
        await db.flush()
    return run


async def review_one(
    db: AsyncSession,
    github: GitHubClient,
    claude: ClaudeClient,
    settings: Settings,
    *,
    owner: str,
    name: str,
    number: int,
    path: str,
) -> ReviewRun:
    validate_path(path)
    if number < 1:
        raise ValueError("PR number must be positive")
    repo_path = f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
    installation = GitHubInstallation.model_validate(
        await github.object(repo_path + "/installation", github.app_token())
    )
    if installation.account.type != "User" or installation.suspended_at is not None:
        raise AppError(
            "An active personal installation is required.", code="installation_ineligible"
        )
    token = await github.installation_token(installation.id)
    repository = GitHubRepository.model_validate(await github.object(repo_path, token))
    if repository.owner.id != installation.account.id:
        raise AppError(
            "Repository installation owner does not match.", code="installation_ineligible"
        )
    pr = await github.pull_request(owner, name, number, token)
    run = await create_run(db, installation, repository, pr, settings, path)
    files: list[NormalizedFile] = []
    analysis: FileAnalysis | None = None
    incomplete = False
    selected: NormalizedFile | None = None
    failure: str | None = None
    try:
        if pr.draft or pr.state != "open":
            run.status = ReviewStatus.SKIPPED
            run.summary = "PR is a draft or is closed. No code was analysed."
        else:
            items = await github.changed_files(owner, name, number, token)
            files = normalize_files(
                items,
                max_files=settings.review_max_files,
                max_changed_lines=settings.review_max_changed_lines,
            )
            incomplete = len(items) != pr.changed_files
            selected = next((v for v in files if v.path == path), None)
            if selected is None:
                raise AppError("Requested file is not in the PR.", code="file_not_in_pr")
            for file in files:
                if file.path != path and file.skip_reason is None:
                    file.skip_reason, file.incomplete = "single_file_milestone", True
            if selected.skip_reason:
                run.status = ReviewStatus.SKIPPED
                run.summary = f"Requested file was skipped: {selected.skip_reason}."
            else:
                side = context_side(selected)
                ref = pr.base.sha if side == "LEFT" else pr.head.sha
                content_path = (selected.previous_path or path) if side == "LEFT" else path
                content = await github.file_content(owner, name, content_path, ref, token)
                context = build_context(selected, content, pr, settings.review_max_context_bytes)
                current = await github.pull_request(owner, name, number, token)
                if current.head.sha != run.head_sha or current.base.sha != run.base_sha:
                    run.status = ReviewStatus.SUPERSEDED
                    run.summary = "PR changed during ingestion. No code was analysed."
                elif current.state != "open" or current.draft:
                    run.status = ReviewStatus.SKIPPED
                    run.summary = "PR became ineligible before analysis. No code was analysed."
                else:
                    run.stage = "analysing_file"
                    await db.commit()
                    result = await claude.analyse(context)
                    run.token_usage = result.usage
                    if result.error or result.analysis is None:
                        raise AppError(
                            "Claude did not produce a valid analysis.",
                            code=result.error or "claude_invalid_output",
                        )
                    analysis = validate_locations(result.analysis, selected)
                    run.summary = analysis.summary
                    current = await github.pull_request(owner, name, number, token)
                    if (
                        current.head.sha != run.head_sha
                        or current.base.sha != run.base_sha
                        or current.state != "open"
                        or current.draft
                    ):
                        run.status = ReviewStatus.SUPERSEDED
                    else:
                        incomplete |= any(v.incomplete for v in files)
                        run.status = ReviewStatus.PARTIAL if incomplete else ReviewStatus.COMPLETED
    except Exception as exc:
        # Provider exceptions may contain source or credentials; persist safe codes only.
        failure = (
            exc.code
            if isinstance(exc, AppError)
            else "invalid_findings"
            if isinstance(exc, ValueError)
            else "review_failed"
        )
        run.error_message = failure
        run.status = ReviewStatus.PARTIAL if analysis is not None else ReviewStatus.FAILED
        if run.summary is None:
            run.summary = "Analysis could not be completed. See the error code and coverage."
        incomplete = True
        logger.warning(
            "Single-file analysis did not fully complete",
            extra={"review_id": str(run.id), "error_code": failure},
        )

    skipped = failed_files = 0
    for file in files:
        is_selected = file is selected
        analysed = is_selected and analysis is not None
        reason = file.skip_reason
        status = "analysed" if analysed else "skipped"
        if is_selected and not analysed and failure:
            status, reason = "failed", failure
        elif is_selected and not analysed and reason is None:
            reason = run.status.value
        skipped += status == "skipped"
        failed_files += status == "failed"
        db.add(ReviewFile(run_id=run.id, path=file.path, status=status, reason=reason))
    if analysis is not None:
        for finding in analysis.findings:
            db.add(StoredFinding(run_id=run.id, **finding.model_dump(mode="json")))
    run.coverage = {
        "scope": "single_file",
        "files_total": pr.changed_files,
        "files_fetched": len(files),
        "analysed": int(analysis is not None),
        "skipped": skipped,
        "failed": failed_files,
        "complete": run.status == ReviewStatus.COMPLETED and not incomplete,
    }
    run.stage = "finished"
    run.finished_at = datetime.now(UTC)
    # Findings, coverage, usage and terminal state become visible atomically.
    await db.commit()
    return run
