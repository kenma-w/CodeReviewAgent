# Architecture & Engineering Conventions

This document records the core architectural decisions established for the MVP.

## 1. Database Access (Psycopg 3 Async + Sync Split)

- Use `psycopg[binary]` (Psycopg 3) with a single shared set of SQLAlchemy 2.0 ORM models.
- Maintain separate engine/session factories:
  - **Async engine & `AsyncSession`** for FastAPI request handlers.
  - **Sync engine & `Session`** for Celery background tasks.
- Scope one database session per HTTP request or background task execution, with short explicit transactions.

## 2. Backend Layer Boundaries

- **`api/`**: Thin FastAPI routes handling HTTP parsing, authentication dependencies, and Pydantic response serialization.
- **`services/`**: Business logic, database queries, access checks, and transaction boundaries.
- **`integrations/`**: External I/O wrappers for GitHub REST/App APIs (`github.py`) and Anthropic Claude (`claude.py`).
- **`workflows/`**: Thin LangGraph state definitions and nodes that orchestrate services and integrations.

## 3. Schemas, AI Structured Outputs, and Frontend Validation

- Define canonical Pydantic schemas for review findings and API contracts.
- Use Claude structured outputs where supported, paired with server-side validation of file paths, line ranges, and diff sides before storing or publishing.
- Cache stable prompt instructions where beneficial and measure token cache usage/savings per run.
- Use React (JavaScript / JSX) with GitHub-inspired CSS Modules and validate backend API payloads on the frontend with Zod schemas.
