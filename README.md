# AI-Powered GitHub Code Review Agent

An automated pull request review system that connects to GitHub repositories via a GitHub App, analyzes Python and JavaScript/TypeScript diffs using Claude, presents structured findings in a React dashboard, and publishes summaries and inline comments back to GitHub.

## Planned Architecture

- **Backend API:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2.0 (Psycopg 3 async)
- **Background Processing:** Celery (Linux container) + Redis + PostgreSQL outbox pattern (Psycopg 3 sync)
- **Workflow & AI:** LangGraph + Anthropic Python SDK (Claude structured outputs + prompt caching)
- **Frontend:** React (JSX), Vite, CSS Modules (GitHub Primer-inspired UI), TanStack Query, React Router, Zod
- **Infrastructure:** Docker Compose (PostgreSQL, Redis, API, Celery worker)

## Repository Layout

```text
.
├── backend/    # FastAPI API, LangGraph workflows, Celery tasks, Alembic migrations
├── docs/       # Architecture notes and design decisions
├── .gitignore
└── README.md
```

## Status

Currently being built incrementally step-by-step. See `docs/architecture.md` for agreed design conventions.
