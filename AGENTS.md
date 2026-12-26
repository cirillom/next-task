# Next Task

Self-hosted, score-ranked task manager: FastAPI and SQLite backend, Svelte frontend, shipped as one Docker image. This repository follows the [Interpretable Context Methodology](https://github.com/RinDig/Interpretable-Context-Methodology) (ICM): folders route you to the context each task needs. Load only what your stage lists.

## Folder map

| Path | What it holds |
| --- | --- |
| `CONTEXT.md` | Task routing. Read it next. |
| `stages/` | The workflow: `01-plan`, `02-build`, `03-review`, `04-release` |
| `_config/ponytail.md` | Coding rules. Read before writing or reviewing any code. |
| `.agents/skills/next-task-deploy/` | Production operations on the VM |
| `backend/`, `frontend/`, `tests/` | The application and its tests |
| `scripts/release.py`, `deployment/ship.py` | Version tooling; merge, release and VM update |
| `docs/plans/` | Design records of shipped features |
| `README.md` | Feature, API and self-hosting reference. Long: read the section you need. |

## Environment

- **OS & Shell**: Windows; preferred user shell is Nushell (`nu`). Keep user-facing commands Nushell-compatible, and run `nu -c "..."` when executing Nushell syntax from PowerShell.
- **Builds & Containers**: Use Docker (`docker build`, `docker compose`) to build and verify the application.
- **Version Control**: Jujutsu (`jj`) with Git as the backend (colocated repo). Prefer `jj` workflows (`jj st`, `jj diff`, `jj log`, `jj bookmark`, `jj git push`) and keep Git metadata compatible with `jj`. A detached Git HEAD is normal here.
- **Skills**: Activate the globally installed Ponytail skills when available (`ponytail`, `ponytail-review`, `ponytail-audit`, `ponytail-debt`, `ponytail-gain`, `ponytail-help`). `_config/ponytail.md` applies either way.
- **Production**: `https://next.studas.com.br`, on SSH host `vmstudas` (`ssh vmstudas`).

## Always

- Push, open a PR, merge, release or touch production only when the user asks for that step. Each is a separate approval unless the user combines them.
- This repository is public. Keep secrets, `.env` values and user data out of files, commits, PRs and output.

## Triggers

- `status`: list the files in each `stages/*/output/` and say which stage each piece of work has reached.
