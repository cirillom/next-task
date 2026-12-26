# Local checks

`.github/workflows/ci.yml` is the source of truth for required checks. Run these from the repository root. They are independent, so run them in parallel.

```
uv run --frozen python scripts/release.py check
uv run --frozen ruff check backend scripts tests
uv run --frozen pytest backend/tests tests
npm --prefix frontend run check
npm --prefix frontend test
```

## Local Docker

Start Docker Desktop first, then run:

```
docker compose up --build --detach
docker compose ps
docker compose logs --tail 100
```

- The app is at `http://localhost:8000`. Data stays in the ignored `data-dev/` folder. Migrations run on start and change that database.
- Compose reads the local `.env`. If it holds real SMTP or push credentials, the local app can send real messages.
- For a first user, see "Docker development" in the README.
- `docker compose down` stops the app and keeps `data-dev/`.

## Windows caveats

- `ModuleNotFoundError` during tests usually means `.venv` is stale. Run `uv sync --frozen`.
- Four tests in `tests/test_release.py` that bump versions fail on Windows because Python cannot launch `npm` by that name. They must pass in Linux CI.
- Browser tests are skipped unless `NEXT_TASK_BROWSER_TESTS` is `1`. CI runs them.
