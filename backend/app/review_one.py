"""Explicit operator command for the step 14 single-file milestone; no GitHub publishing."""

import argparse
import asyncio
import json

import anthropic
import httpx
from pydantic import ValidationError

from app.core.config import load_settings
from app.core.errors import AppError
from app.core.event_loop import create_event_loop
from app.core.logging import configure_logging
from app.db.session import create_async_db_engine, create_async_session_factory
from app.integrations.claude import ClaudeClient
from app.integrations.github import GitHubClient
from app.services.review_one import review_one


async def run(args: argparse.Namespace) -> int:
    settings = load_settings()
    if not settings.claude_api_enabled:
        print(
            json.dumps({"error": "claude_disabled", "message": "Live Claude calls are disabled."})
        )
        return 1
    settings.require_github_settings()
    settings.require_claude_settings()
    assert settings.anthropic_api_key is not None
    configure_logging(settings.log_level)
    engine = create_async_db_engine(settings.database_url)
    try:
        async with (
            httpx.AsyncClient() as http,
            anthropic.AsyncAnthropic(
                api_key=settings.anthropic_api_key.get_secret_value(), max_retries=2, timeout=30
            ) as ai,
            create_async_session_factory(engine)() as db,
        ):
            owner, name = args.repository.split("/", 1)
            result = await review_one(
                db,
                GitHubClient(settings, http),
                ClaudeClient(settings, ai),
                settings,
                owner=owner,
                name=name,
                number=args.pr,
                path=args.file,
            )
            print(
                json.dumps(
                    {
                        "review_id": str(result.id),
                        "status": result.status.value,
                        "head_sha": result.head_sha,
                        "coverage": result.coverage,
                        "token_usage": result.token_usage,
                        "error": result.error_message,
                    }
                )
            )
            return 1 if result.status.value == "failed" else 0
    except AppError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}))
        return 1
    except (ValidationError, ValueError):
        print(json.dumps({"error": "invalid_external_data"}))
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Send ONE PR file's bounded code context to Claude."
    )
    parser.add_argument("--repository", required=True, help="owner/repository")
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--file", required=True, help="Exact repository-relative changed path")
    parser.add_argument(
        "--allow-code-upload",
        action="store_true",
        help="Confirm selected code context may be sent to Claude",
    )
    args = parser.parse_args()
    if not args.allow_code_upload:
        parser.error("This sends code context to Claude. Add --allow-code-upload to proceed.")
    if args.repository.count("/") != 1 or not all(args.repository.split("/")) or args.pr < 1:
        parser.error("Use --repository owner/repository and a positive --pr number.")
    with asyncio.Runner(loop_factory=create_event_loop) as runner:
        raise SystemExit(runner.run(run(args)))


if __name__ == "__main__":
    main()
