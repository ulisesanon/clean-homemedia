# Automatic checks

Every pull request (and every push to `main`) is checked by GitHub before
anyone merges it. On the pull request page, a **green tick** means all checks
passed; a **red cross** means one failed, and **Details** shows which line
went wrong. Dependabot also opens a pull request once a month when a
dependency has a newer version; the same checks run on it, so a green tick
means it's safe to merge.

## What is checked

| Check | What it catches |
|---|---|
| **Backend: ruff** | Mistakes in the Python code (unused imports, likely bugs, untidy formatting) |
| **Backend: pytest** | The backend's tests, run against a real PostgreSQL: file-name parsing, byte ranges, Live TV playlists and guides, sign-in rules, managing people, progress saving, the kids' lock, HLS conversion jobs and the cache size limit, Watch Party rooms and live connections, the Live TV relay's safety checks, the poster proxy, Radarr/Sonarr requests and the library webhook (TMDB, Radarr, Sonarr and IPTV providers are faked; nothing goes on the internet) |
| **Frontend: eslint** | Mistakes in the web page's code (React and Next.js rules) |
| **Frontend: tsc** | Type errors in the TypeScript |
| **Frontend: vitest** | The page's helper functions: titles, grouping shows, Continue Watching, sorting, Pick for Me, Direct-vs-HLS choice |
| **Frontend: build** | The page still builds for production |
| **Browser tests** | A real Chrome plays two short test videos against the real backend and database (Playwright). Player: only one progress save at a time and only the newest waiting position is sent; a late save for the previous video stays with it and doesn't move the new one's resume spot; switching Direct → HLS continues from the same spot; closing the tab saves your place. Watch Party: two windows follow each other's play, jump and pause, and nothing bounces back |
| **Scripts** | The backup scripts parse and the Compose files are valid |

Three React rules meant for the React Compiler (`set-state-in-effect`,
`refs`, `purity`) are reported as warnings, not failures: the player and
Watch Party use those patterns on purpose and were verified in the browser.
New code should avoid them.

## Running the checks yourself

**Backend** (needs Python 3.12+ and a PostgreSQL to test against; the
project's own database works while it's running with `docker compose up`):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
TEST_DATABASE_URL=postgresql+psycopg://mediauser@localhost:5432/mediaserver_test PGPASSWORD=changeme_local_dev pytest
```

The tests **drop and recreate every table** in the database they're given,
so never point `TEST_DATABASE_URL` at the real one. Create a separate one once:

```bash
docker compose exec db createdb -U mediauser mediaserver_test
```

Without a database the database tests are skipped and the rest still run.

**Frontend** (Node 22):

```bash
cd frontend
npm ci
npm run lint && npm run typecheck && npm test
```

**Browser tests** (Node 22, Python 3.12+ with the backend's packages, FFmpeg,
and a PostgreSQL with an empty database whose name ends in `_e2e`: every run
**wipes it**, and any other name is refused). Playwright starts the backend
and the page by itself, makes two 60-second test videos with FFmpeg, creates
a test account with the setup code from the backend's log, and stops
everything at the end. It takes about half a minute:

```bash
docker compose exec db createdb -U mediauser mediaserver_e2e   # once
docker compose stop backend frontend   # the tests need ports 8000 and 3000

cd frontend
npm ci && npx playwright install chromium   # once
E2E_DATABASE_URL=postgresql+psycopg://mediauser@localhost:5432/mediaserver_e2e \
  PGPASSWORD=changeme_local_dev PYTHON=../backend/.venv/bin/python npm run e2e
```

`PYTHON` is the Python that has the backend's packages (the virtual
environment from the backend steps above). Test files are in `frontend/e2e`;
the run's videos and the backend's log are in `frontend/e2e/.run`. When a
test fails on GitHub, the run's page has a **browser-test-report** download
under "Artifacts": open `playwright-report/index.html` for a step-by-step
replay of the failed test, and `backend.log` for the backend's side.

How the timing tests stay the same on every run: they hold the player's
progress saves (and, in one test, the video file) back on purpose and let
them through one by one, instead of hoping a slow network happens. There are
no automatic retries, so a test that fails only sometimes shows up as a
failure instead of being hidden. Each test was checked by putting the bug it
guards against back into the code and watching it fail.

## Not checked (yet)

- The backend has no type checker: `mypy` reports about 30 existing issues,
  mostly loose typing around responses. Add it once those are cleaned up.
- The browser tests cover the progress saving and Watch Party syncing only.
  Subtitles, audio/quality choices, Live TV, sign-in screens and the kids'
  lock are still tested by hand in the browser (the backend's side of each
  is covered by pytest).
- The Watch Party member list isn't checked: in development mode React
  connects twice, and if the first connection's clean-up runs after the
  second one has taken over the same member, the backend deletes that member
  and the host disappears from everyone's list (seen in about 1 run in 10;
  syncing is unaffected). A backend fix is a separate task.
