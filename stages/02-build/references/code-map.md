# Code map

Do not move these folders for organization alone: the Dockerfile, CI, Alembic and tests depend on their paths.

## Backend (`backend/app/`)

| Path | Role |
| --- | --- |
| `main.py`, `config.py`, `database.py` | App setup, settings, database session |
| `models.py`, `pomodoro_models.py` | SQLAlchemy tables |
| `schemas.py`, `ai_schemas.py`, `pomodoro_schemas.py` | API request and response shapes |
| `routes/` | HTTP endpoints, one file per area |
| `services/` | Logic shared by routes: scoring, tasks, tags, mail, notifications, AI providers |
| `auth/` | Permissions, rate limits, password and session security |
| `mcp/` | MCP server and its OAuth provider |
| `notifier.py` | Notification worker, run as a second container |
| `cli.py` | Operator commands |
| `locales/` | Translation catalogs, also used by the frontend build |

Migrations: `backend/alembic/versions/`. Tests: `backend/tests/`.

## Frontend (`frontend/`)

| Path | Role |
| --- | --- |
| `src/App.svelte`, `src/pages/` | Shell and one component per page |
| `src/lib/components/`, `src/lib/api/`, `src/lib/i18n/` | Shared UI, API client, translations |
| `src/lib/*.ts` | Markdown, tags, formatting and other helpers |
| `src/styles.css` | Global styles |
| `public/` | Service worker and the standalone `/phonebox` widget |

Tests: `frontend/tests/`.

## Release tooling

`scripts/release.py`, `deployment/ship.py` and `.github/workflows/`. Their tests are in the root `tests/`, along with some migration tests.
