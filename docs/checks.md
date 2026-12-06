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

## Not checked (yet)

- The backend has no type checker: `mypy` reports about 30 existing issues,
  mostly loose typing around responses. Add it once those are cleaned up.
- Browser tests of the player (the ones mentioned in CLAUDE.md) aren't in the
  repository, so the player is still tested by hand.
