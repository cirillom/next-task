# Next Task

Next Task is a small, self-hosted task manager that ranks each user's unfinished
work with a personal scoring formula. It supports Markdown task descriptions,
subtasks, blocking history, and a Tag Studio-style inheritance DAG.

There is no offline synchronization; the service worker caches only the application shell.

Dates throughout the UI use `dd/mm/yyyy`, and date/time fields use
`dd/mm/yyyy HH:mm` with a 24-hour clock in the device's timezone. API timestamps
are stored and returned in UTC; due dates remain calendar dates without timezone
conversion. Date/time fields accept this explicit format regardless of browser
language. Times skipped by a daylight-saving change are rejected; repeated times
use the device's first occurrence.

Pomodoro sessions keep one active state per account. Starting, skipping, dismissing,
or ending a period on one signed-in device is reflected on the others. The timer uses
a shared UTC deadline rather than per-second writes. In Settings, period-end audio can
be a one-time notification or a repeating alarm that must be dismissed on any device.

## Compact widget view

Open `/phonebox` to preview the plain HTML/CSS/JavaScript Pomodoro widget. It shows
colored tag filters, the current task, ranking scores and the upcoming queue.
**Done & next** completes the task and selects the next ranked task within the
filters, preserving a running timer. With no session it starts focus on the next task.
Task creation and editing stay in the regular application.

Audio follows **Settings -> Pomodoro -> When a period ends**: a short chime or a
repeating alarm until dismissed on either device. Connecting or starting a period
enables audio; after a reload, tap **Enable sound** if shown. Keep the widget open
for audible alerts; Android background playback and volume depend on the device.

In the regular application, create a personal access token in **Settings -> API access**.
Select `profile:read`, `tasks:read`, `tasks:write`, `tags:read`, `pomodoro:read` and
`pomodoro:write`. In PhoneBox, use a **Custom HTML** widget and paste the HTML source
from your server's HTTPS `/phonebox/embed` endpoint. Paste the token into the widget's
connection form. Tokens never belong in HTML source, shortcuts or URLs.

To open a task on the PC, configure a PhoneBox URL shortcut with ID `next-task-open`,
URL `https://YOUR-NEXT-TASK-HOST/#/tasks?task={value}`, and a numeric value range
from 1 to 1000000000000 with step 1. Clicking a task calls PhoneBox's existing
`phonebox.run` bridge with its numeric ID. The PC browser uses its normal signed-in
session. PhoneBox's **Web page** iframe does not provide this bridge; use Custom HTML.
When previewing `/phonebox` directly in a desktop browser, task links open a new tab.

The PAT-only `/api/phonebox` endpoints accept the opaque `null` origin used by
Custom HTML; cookies are rejected and normal API permissions still apply.
PhoneBox's sandbox blocks browser storage, so the token stays in memory until the
widget is recreated, when it must be entered again. Direct browser previews remember
it in local storage. Widget sign-out forgets the token; revoke it in Settings to
disable it everywhere. JavaScript on the application origin can access tokens saved
by direct previews. Regular browser sessions use the existing HttpOnly cookie.

## Task notifications

Users can opt in per device in **Settings -> Task reminders** to receive Web Push
reminders at **09:00** in their saved IANA time zone on task due dates and when a timed
auto-unblock expires. Finishing, abandoning, or deleting a blocking task also records a
grouped notification in the top-bar **Notifications** bell, which serves as the
in-app fallback for denied permissions, unsupported browsers, and offline devices.
Browser push delivery is best effort, keeps Pomodoro period-end sounds unchanged, and
requires HTTPS (on iPhone and iPad, install the app via **Add to Home Screen** first).
Subscriptions only store the browser push endpoint and keys per device and are removed
on sign-out.

Generate a VAPID keypair and configure both `next-task` and the separate
`next-task-notifier` Compose service (`NEXT_TASK_NOTIFIER_INTERVAL_SECONDS`, default
`60`):

```bash
docker compose exec next-task uv run python -m app.cli generate-vapid-keys
```

Set `NEXT_TASK_VAPID_PRIVATE_KEY` and `NEXT_TASK_VAPID_SUBJECT` (a `mailto:` address or
`https://` origin; defaults to `NEXT_TASK_PUBLIC_APP_URL` when HTTPS) in your deployment
environment file. Keep the private key outside Git.

## Desktop keyboard shortcuts

Shortcuts are always enabled. **N** opens New task, **/** focuses Tasks/Tags search, and **?** opens keyboard help. These
single-key actions stay inactive in text fields, editable content, and dialogs.
The help button is available only in Settings; **?** opens it elsewhere.

**Ctrl/Cmd+Enter** opens Add task details in Quick Capture and creates/saves from
the task editor. **Ctrl/Cmd+S** saves a draft from Quick Capture, saves the active task/tag editor, or immediately
flushes Focus working notes. Both keep native validation and disabled/busy guards.
Plain **Enter** continues to insert newlines in descriptions and Quick Capture;
in a single-line task field it submits the form.

**Escape** closes the
innermost picker, popover, or dialog first; closing an editor with unsaved changes
asks for confirmation. Tab and arrow keys use normal browser behavior.
Text composition and browser shortcuts
remain available; there are no global shortcuts for destructive task actions or
changing Pomodoro periods.

## Languages

The interface supports English (`en`) and Brazilian Portuguese (`pt-BR`). Choose a
language on signed-out account pages or in Settings. Signed-in accounts use their
saved preference across devices; existing accounts default to English without
changing their data. Before sign-in, precedence is an explicit browser-stored
choice, the language hint in an account email link, supported browser languages,
then English. Regional English variants such as `en-US` resolve to `en`;
`pt-PT` and generic `pt` do not silently become Brazilian Portuguese.

Language changes update system copy and the document language without reloading
forms or resetting the timer. Number and relative-time displays follow the
language; the date/time contract above stays fixed. The install description and
cached offline page use the same catalogs. Offline copy uses the last displayed
language on that device, then the saved signed-out choice or browser language.

Emails use the recipient's saved language. Operators choose an invitation's
language before the account exists; the recipient can change it on the invitation
page. CLI account creation, invitations, and test emails default to English:

```bash
docker compose exec next-task uv run python -m app.cli invite-user friend@example.com --language pt-BR
docker compose exec next-task uv run python -m app.cli create-user --language pt-BR
docker compose exec next-task uv run python -m app.cli test-email friend@example.com --language pt-BR
```

Examples are translated once, when the account is created. They then belong to the
user. Switching languages never renames tags, translates notes, rewrites tasks,
recreates deleted examples, or changes manually written blocking reasons.

### Translation maintenance

System copy lives in `backend/app/locales/en.json` and `pt-BR.json`; both the
frontend and backend consume these packaged JSON catalogs. `languages.json`
registers language codes and their native names. Frontend messages use ICU syntax
through `intl-messageformat`: use complete sentences, named parameters, and
`{count, plural, one {...} other {...}}` rather than concatenating word fragments.
Backend emails and onboarding use simple named placeholders such as `{link}` and
`{formula}`; keep these messages free of ICU plural/select syntax. Formula variable
names, API fields, URLs, developer logs, and operator CLI output remain stable.

Use `t` for rendered system copy and `message` descriptors for stored errors and
notices so they translate again when the locale changes. `rich` sanitizes trusted
catalog markup and escapes interpolated values; ordinary Svelte rendering escapes
text. API failures carry stable `code`/`params` alongside their English `detail`;
unrecognized failures show a safe localized fallback. Recovery responses stay
identical regardless of account existence.

To add a language, register it, add its complete JSON catalog, import it into the
frontend dictionary map, and define regional aliases deliberately in
`supportedLanguage`. Run `npm --prefix frontend test` for catalog key/parameter
parity, ICU syntax, referenced keys, and untranslated frontend text checks. Include
new system-authored email/onboarding keys in both catalogs. Browser checks run
with `NEXT_TASK_BROWSER_TESTS=1` and a local Chrome/Chromium binary.

## New-account examples

New accounts receive seven editable tags and four example tasks in their selected language when
an invitation is redeemed or an operator runs `create-user`. Account creation and
its examples share one transaction. Existing accounts and later sign-ins are
unaffected; no migration or shared demo account is needed.

The root tags are Personal/Pessoal (green, value 0), Work/Trabalho (blue, value 0),
and Urgent/Urgente (red, value 5). Personal contains Routine/Rotina (0) and
Learning/Aprendizado (1); Work contains Projects/Projetos (1) and
Administrative/Administrativo (0). With the default formula, Urgent raises the
whole score by one third.
Each tag has a short explanation.

The four tasks introduce ranking and the full default formula, hierarchical tags
and their values, deadlines, and creating real work/starting Focus. They form a
normal dependency chain so Next presents them in that order as each is finished
or abandoned, even if the deadline example becomes overdue. Users can edit these
relationships like any others; filters or user edits can change what Next shows.
All creation timestamps match account creation, with no invented work history.
Only the deadline example has a due date: seven calendar days after account
creation, using the server timezone consistently with deadline scoring.

## Abandoning tasks

Use **Abandon** when work is no longer worth doing. The task and its
descendants leave active lists, Next recommendations, Drafts, and focus queues
without being marked finished. In Tasks, open Filters and select
**Status → Abandoned** to find them. **Reopen** brings back the
unfinished branch; descendants abandoned separately remain abandoned. A child
hidden by its parent links to that parent so you can reopen the branch there.
Descendants that were already finished stay finished.

Abandonment preserves notes, tags, dates, relationships, and blocking history.
It resolves outgoing dependency blocks for the whole abandoned branch, allowing
dependent work to proceed once its other blockers are resolved. Those resolutions
remain in history after reopening, matching Finish followed by Reopen. Abandoned
tasks cannot be selected as new blockers. Finishing a parent skips abandoned
branches. Reopened tasks are ranked again using the current formula and dates.

Abandoning a pinned task or its parent clears the Pomodoro pin without changing
the timer. Focus recalculates the next eligible task in the current session scope.
Finished tasks must be reopened before they can be abandoned; drafts inherit
abandonment from their parents but cannot be abandoned separately.

## Docker development

The repository's `docker-compose.yml` builds the current checkout, publishes port
`8000`, and stores disposable development data in `./data-dev`:

```bash
docker compose up --build
```

Database migrations run automatically before the web server starts. Create a
development user from another terminal with:

```bash
docker compose exec next-task uv run python -m app.cli create-user
```

## Releases and homeserver deployment

After the VM Compose file uses the published GHCR image for all Next Task services,
`uv run --frozen python deployment/ship.py <pr-number> minor` merges a CI-green PR, runs and waits for the
release workflow, then calls the VM update command. Use `patch` for a patch release.
It requires authenticated `gh` and SSH access to `vmstudas`; it stops on failure.
GitHub access stays in `gh`'s credential store, SSH access stays in your SSH
configuration, and app secrets stay in the VM's protected `.env`.

CI runs backend lint/tests, release tooling tests, Svelte checks/build, and a
production image build on pushes to `main` and pull requests. It also checks that
Python and npm release versions agree, including both lockfiles.

To release, open **Actions → Release → Run workflow**, select **main**, and choose
`patch` (default), `minor`, or `major`. For example, from `0.4.2` these produce
`0.4.3`, `0.5.0`, and `1.0.0`, respectively. The equivalent CLI command is:

```bash
gh workflow run release.yml --ref main -f bump=patch
```

The workflow updates `pyproject.toml`, `uv.lock`, `frontend/package.json`, and
`frontend/package-lock.json` using uv and npm. After backend and frontend checks
pass, it commits the version change and atomically pushes `main` and the matching
`vMAJOR.MINOR.PATCH` tag. It then publishes the versioned image and `latest` to
`ghcr.io/cirillom/next-task`, and creates a GitHub Release with
`docker-compose.example.yml` attached. The frontend remains a private npm package;
this workflow publishes the Docker image, not packages to npm or PyPI.

The workflow uses the built-in `GITHUB_TOKEN`; repository rules must allow it to
push the release commit to `main` and create version tags. Publication runs in the
same workflow because tags pushed by that token do not trigger another workflow.
Release runs are serialized. If publication fails, use **Re-run failed jobs**;
rerunning the entire run also reuses its existing release commit and version.
If `main` changes during validation, the atomic push fails without creating a
remote tag; rerun to release the updated `main`.

Manually pushed version tags still work when all four files already match the
tag. To check versions or prepare a bump locally with Python 3.12+, uv, and npm:

```bash
python3 scripts/release.py check
python3 scripts/release.py bump patch
```

The local bump command only updates the four version files. It does not commit,
tag, or publish anything, and restores those files if a package manager fails.

The homeserver keeps only deployment configuration in `~/services/next-task`.
Its Compose file pulls the published image and mounts persistent state from
`/mnt/hdd/next-task/data`.

```bash
cd ~/services/next-task
docker compose --env-file ../.env pull
docker compose --env-file ../.env up -d
docker compose --env-file ../.env exec next-task uv run python -m app.cli create-user
```

The image runs as UID/GID `10001`, so prepare the persistent directory first as
documented in the deployment README. Secure cookies are enabled in the homeserver
Compose file.

### Daily backup

A second container, on another machine, can copy a Next Task server every day at 03:00. It uses
the same image and keeps only the latest good copy: both databases and the `NEXT_TASK_`
settings, including the credential secret.

1. Copy `deployment/backup/docker-compose.yml` to the machine that will hold the backup, with a
   `.env` beside it:

   ```dotenv
   NEXT_TASK_BACKUP_SERVER=user@your-server
   # Only for rootless Docker or another container name:
   # NEXT_TASK_BACKUP_COMMAND=docker --context rootless exec next-task /app/.venv/bin/python -m app.backup send
   ```

2. Run `docker compose pull`, `docker compose up -d`, then `docker compose logs`. The container creates its own SSH key
   and prints one line.
3. Add that line to `~/.ssh/authorized_keys` on the server. It allows that key to produce a
   backup and nothing else. The user must be able to run `docker` there.

The first backup runs within ten minutes; `docker compose restart` runs it at once. Failures are
retried every ten minutes and never replace the last good copy. The container becomes unhealthy
when the copy is more than 26 hours old. The server must run a version that includes
`app.backup`.

To restore, stop Next Task, copy `latest/next-task.sqlite3` and `latest/mcp-oauth.sqlite3` over
the files in its data folder, delete any `-wal` and `-shm` files there, and make the files
writable by the container user (`10001`). Put the values of `latest/settings.env` back in its
environment, then start it.

### Invite-only accounts

Public signup is disabled. To invite a beta user, have the app send a link using
the SMTP settings below:

```bash
docker compose --env-file ../.env exec next-task uv run python -m app.cli invite-user person@example.com
docker compose --env-file ../.env exec next-task uv run python -m app.cli revoke-invite person@example.com
```

Run `invite-user` again to resend. Each invocation replaces the previous link;
links expire 24 hours after issuance and work once. If delivery fails, the command
reports an error and invalidates the new link; retry the command to send another.
Configuration failures before issuance leave an existing link unchanged. SMTP
acceptance does not guarantee inbox delivery. A crash after issuance can leave a
pending link; revoke or resend it using the same commands.

Opening an invitation does not consume it. The recipient chooses a display name
and a password of at least 10 characters, then submits the form to create the
account. The invited email is verified through redemption and cannot be replaced
by the form. The user signs in normally afterward. No account is created merely
by sending an invitation. Expired, revoked, replaced, or used links cannot create
accounts. Redemption is limited to 10 attempts per IP per 15 minutes, separately
from login limits.

Existing accounts retain access, including legacy usernames. Operator
`create-user` and `reset-password` commands remain available for emergencies;
`create-user` does not automatically verify an email. Invitations cannot replace
existing accounts. This release does not add an admin UI or require 2FA.

### Account email delivery and verification

New accounts require an email address. Existing accounts keep their current
sign-in value after the migration, including older accounts created with a
username. No existing address is automatically considered verified. In Settings,
a signed-in user can verify their current email or enter a new one and confirm
the request with their password. The link expires after 24 hours and works only
once. A new address becomes the sign-in email only after verification; until
then, the current sign-in value continues to work. An invalid address cannot be
verified. Requests to resend are limited to once per minute per account.

Configure SMTP in the deployment environment file used by Compose (for the
homeserver example, `~/services/.env`). Keep the actual password out of the
repository:

```dotenv
NEXT_TASK_PUBLIC_APP_URL=https://tasks.example.com
NEXT_TASK_SMTP_HOST=smtp.example.com
NEXT_TASK_SMTP_PORT=587
NEXT_TASK_SMTP_SECURITY=starttls
NEXT_TASK_SMTP_USERNAME=your-smtp-username
NEXT_TASK_SMTP_PASSWORD=your-smtp-secret
NEXT_TASK_SMTP_FROM_EMAIL=tasks@example.com
```

`NEXT_TASK_PUBLIC_APP_URL` must be the fixed public HTTPS origin, with no path,
query, or fragment. HTTP is allowed only for `localhost`, `127.0.0.1`, and `::1`
when testing locally. It is never inferred from request headers. Use
`NEXT_TASK_SMTP_SECURITY=ssl` with the server's implicit TLS port if needed;
plaintext SMTP is not supported. Username and password can both be omitted for
an SMTP server that permits unauthenticated delivery over TLS. The same settings
work with a Google, self-hosted, or transactional SMTP server. SMTP settings are
optional until account email delivery is needed; password login continues to
work if the mail server is down.

After deployment, send an operator test message and confirm that it arrives in
the inbox (including the spam folder):

```bash
docker compose --env-file ../.env exec next-task uv run python -m app.cli test-email you@example.com
```

The command reports when the SMTP server accepts the message; inbox delivery
must be checked separately. Mail failures return an error to the user and log
the transport error type without logging credentials or verification links.
For a local trial, use `NEXT_TASK_PUBLIC_APP_URL=http://localhost:8000` in the
repository's ignored `.env`; Compose serves the app at that address.

### Password recovery

Use **Forgot password?** on the sign-in screen to request a reset link for the
account's verified email. Links expire after 30 minutes, work once, and are stored
only as hashes. A successfully sent replacement link supersedes the previous
one; a failed send leaves the previous link available until it expires.

The request always gives the same response for existing, unknown, and unverified
addresses. Address lookup and email delivery run after the HTTP response, so SMTP
timing and delivery errors do not disclose whether an account exists. Requests
are limited to 10 per IP and 3 per address in 15 minutes; exceeding the address
limit keeps the generic response. Reset attempts are limited to 10 per IP in
15 minutes. These limits persist in the database and do not lock password login.

A successful reset revokes all sessions, pending email changes, and outstanding
reset links, clears the account's password lockout, and sends a change
notification. The user must sign in with the new password. Password changes and
operator resets also invalidate outstanding recovery links; changing the verified
email invalidates links sent to the old address.

Delivery runs in the app process rather than a separate worker service. If the
process restarts before sending, request a new link. Mail failures are logged
without addresses, passwords, or links. A notification delivery failure does not
undo a successful password reset. Configure and check SMTP with the operator
`test-email` command before enabling recovery for users.

Older accounts without a verified email still need the operator reset command:

```bash
docker compose exec next-task uv run python -m app.cli reset-password existing-login
```

### Password login limits behind a proxy

Login attempts are counted in the SQLite database, so the limits survive app
restarts and are shared by app processes using the same database:

- Five failed passwords for one account within a rolling 15-minute window lock that account's
  password login for 15 minutes. The response stays the same generic 401 for a
  wrong password, an unknown account, and a temporarily locked account. A
  successful login clears that account's failure count.
- Each client IP gets 30 failed logins in a rolling 15-minute window, across all
  identifiers (including unknown ones). Successful logins do not consume this
  allowance. Further requests receive a generic 429 until enough failures age
  out of the window. Unknown accounts still run a dummy password check before
  the limit is reached.
- Each client IP can make 10 login requests in a rolling 10-second window,
  successful or failed. Further requests receive the same generic 429 before
  password verification. This is an app-level fallback for direct access and
  for deployments without an edge limit.
- Five failed current-password checks within 15 minutes temporarily prevent
  password changes for that account for 15 minutes. An admin CLI password reset
  clears both account limits. Limit records older than a day are removed on login.

The IP limit uses the client address that Uvicorn supplies after processing
`X-Forwarded-For` from a trusted proxy. In the homeserver Compose environment,
set `NEXT_TASK_TRUSTED_PROXY_IPS` to the **proxy container's source IP or CIDR**;
Compose passes it to Uvicorn as `FORWARDED_ALLOW_IPS`. Do not use the public
visitor IP or `*`. Keep port 8000 private to the proxy network, and configure
the proxy to append the actual connecting address to `X-Forwarded-For`. Direct
requests and headers from peers outside the trusted range are ignored for this
purpose. Without a trusted proxy setting, every visitor behind that proxy shares
the same IP limits. Uvicorn's trusted-proxy behavior is covered by the auth tests.

For Nginx, also limit bursts before they reach the app. Place the zone in the
Nginx `http` block:

```nginx
limit_req_zone $binary_remote_addr zone=next_task_login:10m rate=1r/s;
```

In the HTTPS `server` block, add an exact login location using the same upstream
and proxy headers as the existing app location:

```nginx
location = /api/auth/login {
    limit_req zone=next_task_login burst=9 nodelay;
    limit_req_status 429;
    proxy_pass http://next-task:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

The Nginx bucket allows a short burst then refills at one request per second.
Set up Nginx's real-client-IP handling if another trusted proxy sits in front
of it. Validate the configuration with `nginx -t` before reloading Nginx.

After deployment, test through the public HTTPS address with a nonexistent
identifier: 10 rapid login requests from one client IP return generic 401;
request 11 returns 429. Wait at least 10 seconds, then submit 30 wrong passwords
spaced apart to reach the longer IP failure limit; the next request returns 429.
A request from another client network should still get 401. Use nonexistent
identifiers so this check does not lock a real account. The test suite also
verifies that changing `X-Forwarded-For` on an untrusted connection cannot evade
the limit.

Reset a password with direct server access:

```bash
docker compose --env-file ../.env exec next-task uv run python -m app.cli reset-password user@example.com
```

Existing sessions for that user are revoked. Both CLI commands accept
`--password-stdin` for controlled automation without putting a password in process
arguments. After signing in, create tasks and tags directly. Each account has one
task queue and one scoring formula.

## Local development

Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and Node.js 22+ are expected.
From the repository root:

```bash
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

The default development database is `./data/next-task.sqlite3` and is ignored by
Git. In another terminal, start Vite; it proxies `/api` to FastAPI:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. To create a local user from the repository root:

```bash
uv run python -m app.cli create-user
```

### Checks and builds

```bash
uv run ruff check backend scripts tests
uv run pytest backend/tests tests

cd frontend
npm run check
npm run build
```

The complete production artifact can be verified with:

```bash
docker compose build
```

### Migrations

After changing SQLAlchemy models, create and inspect a migration:

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
uv run alembic check
```

Most revisions can be rolled back during development with `uv run alembic downgrade -1`.
The status-to-tag and workspace-removal migrations are one-way; restore a SQLite
backup if either needs to be undone.
Never replace migrations with `Base.metadata.create_all()` in production.

## Undo

After a task is finished, abandoned or deleted, a message offers **Undo** for ten seconds. It
restores the task exactly, including its subtasks, tags, blockers and the tasks it was
blocking. Only each user's latest such action can be undone, within ten minutes, and only if
none of those tasks changed in the meantime. The notifier deletes expired undo data.

## AI text to task

Each user can connect Gemini, OpenAI, Claude or an Ollama server in **Settings -> Text to
task**, and switch between the connected ones. Each starts on its simplest model (for Ollama,
the smallest installed); another can be chosen there. Users can select **+ New task**, enter natural
language in Quick Capture, choose **Text to task**, and review an editable task before
anything is created. The review includes title, Markdown description, priority,
due date, existing tags, and suggested new tags.

The suggested priority follows each user's own scale. The model only judges how urgent the text
sounds; Next Task then picks a number from the priorities that user has set before. A task with
no urgency gets their typical priority. Until they have ten tasks, suggestions go from 1 to 5.

Quick Capture can also save text as a draft. Drafts are full task records that can keep
due date, hierarchy, tags, and other task metadata while remaining on
the dedicated **Drafts** page. **Save draft** keeps priority 0; **Save as task** assigns a
normal priority. Drafts are excluded from normal task lists, Next, and Pomodoro
until activated.

Drafting sends the entered text, the user's tag names and the titles of their open tasks to
the provider in use. API keys are personal, encrypted in SQLite and never returned to
the browser after they are saved. Server-side encryption requires a stable value of at least
32 characters:

```dotenv
NEXT_TASK_CREDENTIAL_SECRET=<random value kept outside Git>
```

Set it before the first API key is saved and keep it unchanged across deployments. If
it is lost or replaced, users must save their API keys again.

Each user can choose a model in Settings from the text models their provider lists.
Replacing or removing a key resets the selection. `NEXT_TASK_GEMINI_MODEL` overrides the
default Gemini model until a user chooses one. For recent Claude models, a request that Claude
declines is retried on another Claude model through Anthropic's `fallbacks` option.

Ollama users enter their own server. Next Task contacts it from its own network, so the address
must be `https://` with a valid certificate and must resolve to public IPv4 addresses only;
private and internal addresses are refused on every request and redirects are not followed.
Ollama has no password: put it behind a proxy that checks a key, and save that key with the
address. It is sent as `Authorization: Bearer <key>`.

Local models can take minutes to load, so raise the read timeout of any reverse proxy in front
of Next Task above its usual 60 seconds.

## Tags

Tags with different parents can share a name, such as `Work > Review` and
`Personal > Review`. Names must still be unique among tags with the same direct
parent, including top-level tags. When names repeat, the app adds parent context
to the displayed name, such as `Review (Work)`; the stored name stays `Review`.

## Scoring formulas

Scores are calculated when tasks are read and are not persisted. Available
variables are `priority`, `ageDays`, `idleDays`, `dueOffsetDays`, `hasDueDate`, and
`tagValue`. `tagValue` sums the score values of a task's direct tags and all their
parent tags, counting each tag once. Tag values can be edited on the **Tags** page.
`ageDays` counts time since creation. `idleDays` counts time since the task was last
worked, or since creation if it has never been worked. The default formula adds both,
so working on a task resets its idle contribution while its age keeps growing.
`hasDueDate` is `1` when a due date exists and `0` otherwise. The
`dueOffsetDays` value is negative before the due date, zero on the due date, and
positive after it. Formulas accept numbers, arithmetic, comparisons, boolean
operations, the `exp()` function, and Python-style conditional expressions.

The default formula is:

```text
(priority * 25 + ageDays * (0.15 + priority * 0.07) + idleDays * (0.1 + priority * 0.03) + (((80 + priority * 20) * exp(dueOffsetDays / 7) if dueOffsetDays < 0 else 80 + priority * 20 + 15 * (1 - exp(-dueOffsetDays / 7)) + dueOffsetDays * (0.15 + priority * 0.05)) if hasDueDate > 0 else 0)) * (1 + tagValue / (10 + (tagValue if tagValue >= 0 else -tagValue)))
```

Priority sets the base score and the rates for age, idle time, and overdue days.
The due-date contribution rises as the date approaches. Tag values scale the
whole score; a value of 5 increases it by one third, while a value of -5 reduces
it by one third.

After deploying a release with a changed default, apply it to every existing
account while the app is running with:

```bash
docker compose --env-file ../.env exec next-task uv run python -m app.cli apply-default-scoring-formula
```

This replaces saved custom formulas too. A database backup is recommended first.

Only the explicitly supported `exp()` function can be called. Other function calls,
attribute access, imports, and arbitrary Python are rejected by the limited expression
evaluator. Finished tasks score zero and are excluded from the normal Next queue.

## API

REST routes live under `/api`. With the backend running, interactive OpenAPI docs
are at `http://localhost:8000/api/docs`; the health check is `/api/health`.

Create named personal access tokens in **Settings -> API access**, confirming your
current password and explicitly choosing permissions. The raw token is shown once;
the server stores only its SHA-256 hash. Tokens expire after 90 days, can be revoked
individually, and are all revoked when the password changes or is reset. Token
creation, listing and revocation use `/api/access-tokens` and require a browser
session; PATs cannot manage tokens or account credentials.

Send the token as `Authorization: Bearer <token>` over HTTPS. Tokens in query strings
are not accepted. Existing account ownership checks apply to every request. An invalid
or expired bearer returns `401`; a missing permission returns `403`, even if a valid
browser cookie is also present. No CORS or cookie policies have been relaxed.

Permissions are selected per resource. `:write` requires the corresponding `:read`;
there is no default permission grant, wildcard, or account-management scope.

| Permission | Reads | Writes with `:write` |
| --- | --- | --- |
| `profile:read` | Your profile through `/api/auth/me` | No write permission |
| `tasks:read`, `tasks:write` | Tasks and drafts, including attached tags and task relationship metadata | Create, edit, finish, abandon, restore, block, unblock and delete tasks/drafts |
| `tags:read`, `tags:write` | Tag definitions, hierarchy and task counts | Create, edit, merge and delete tags and their relationships; merges update task tag assignments |
| `pomodoro:read`, `pomodoro:write` | Timer settings and session state, including pinned task and scope IDs | Change settings, scope and pinned task; start, skip, dismiss or end a session |
| `notifications:read`, `notifications:write` | Notifications, including task titles, and device subscription metadata | Set timezone, manage subscriptions, send test notifications and mark read |
| `settings:read`, `settings:write` | Scoring formula | Change scoring formula |
| `gemini:read`, `gemini:write` | Masked status and available models of every AI provider | Generate task drafts using the AI provider in use; also requires `tasks:read` and `tags:read` |

Reference search and batch resolution require both `tasks:read` and `tags:read`,
including the read-only `POST /api/references/resolve` endpoint. AI provider key/model
management and account email/password/language changes require a browser session.

For example, in Nushell, with the token already set in your environment:

```nu
http get --headers {Authorization: $"Bearer ($env.NEXT_TASK_PAT)"} https://tasks.example.com/api/tasks
```
