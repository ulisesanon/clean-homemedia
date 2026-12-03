# Troubleshooting Reference: Vertical Slice 1 (Docker, Fedora 45, FastAPI & Next.js)

Use this guide when something fails to build, start, or connect during Vertical Slice 1 setup on macOS (M5 MacBook Pro + OrbStack/Docker CLI) or Linux containers.

---

## 1. Known Issues & How They Were Fixed

### Fedora 45 & RPM Fusion (`ffmpeg` / `ffprobe`)
- **Issue:** Fedora 45's default `ffmpeg-free` package lacks broader codecs/containers. Running a duplicate `dnf install ffmpeg` after `dnf swap --allowerasing ffmpeg-free ffmpeg` is redundant, and new Fedora releases can occasionally hit transient mirror or repo sync delays.
- **Fix Applied:** Use `dnf -y --refresh upgrade`, install build/runtime packages (`python3`, `python3-pip`, `gcc`, `libpq-devel`, `curl`) plus the Fedora 45 RPM Fusion free repo, and run a single `dnf -y --refresh swap --allowerasing ffmpeg-free ffmpeg`.
- **What to Check If It Fails:** Inspect the `dnf` output for mirror or repository sync errors; retry with refreshed metadata or verify `ffmpeg` and `ffprobe` exist inside the container.

### Missing Python Dependencies (`requirements.txt` & `psycopg`)
- **Issue:** Copying and installing `requirements.txt` fails if the file is missing or omits the PostgreSQL driver needed by `postgresql+psycopg://`.
- **Fix Applied:** Include `backend/requirements.txt` with `fastapi`, `uvicorn[standard]`, `sqlalchemy`, `psycopg[binary]`, and `alembic`.
- **What to Check If It Fails:** Check `docker compose logs backend` for `ModuleNotFoundError` and confirm `requirements.txt` is inside `./backend`.

### Database & Backend Healthchecks (`docker-compose.yml`)
- **Issue:** Containers can be marked unhealthy or race ahead of each other if healthchecks don't match environment variables or allow startup time.
- **Fix Applied:**
  - `db` uses `pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}` with `start_period: 15s`.
  - `backend` uses `curl -fsS http://localhost:8000/health || exit 1` with `start_period: 20s` and waits for `db` to be `service_healthy`.
- **What to Check If It Fails:** Run `docker compose ps` and `docker compose logs db backend` to see which service failed its healthcheck and why.

### Frontend Container Startup & Dependencies
- **Issue:** Running `npm install` on every restart slows startup when `node_modules` already exists, or fails if `package.json` has not been created yet.
- **Fix Applied:** The `frontend` command checks for `package.json` first and only runs `npm install` when `node_modules/.bin` is missing before starting `npm run dev -- -H 0.0.0.0`.
- **What to Check If It Fails:** Run `docker compose logs frontend` to see if `package.json` is missing or if dependency installation hit a network/lockfile error.

### Browser CORS (`localhost:3000` -> `localhost:8000`)
- **Issue:** Even inside Docker Compose, the browser loads the UI from port `3000` and calls the API on port `8000`, which can trigger CORS errors if origins aren't allowed.
- **Fix Applied:** Configure FastAPI `CORSMiddleware` explicitly for local development origins (`http://localhost:3000` and `http://127.0.0.1:3000`).
- **What to Check If It Fails:** Open browser DevTools (Console/Network tab) on `http://localhost:3000` and look for CORS or `Failed to fetch` messages against `http://localhost:8000/health`.

### Next.js App Router & TypeScript Config
- **Issue:** Hand-created App Router starters can fail type-checking or route generation if root layout files or generated type paths are missing.
- **Fix Applied:** Ensure `src/app/layout.tsx`, `src/app/page.tsx`, `package.json`, `next.config.*`, and `tsconfig.json` are present, with `next-env.d.ts` and `.next/types/**/*.ts` included in `tsconfig.json`.
- **What to Check If It Fails:** Check `docker compose logs frontend` for missing `layout.tsx` or TypeScript errors.

### Git Hygiene & Test Media
- **Issue:** Large sample videos or generated build/cache directories can clutter git history.
- **Fix Applied:** Ignore `test-media/*` (while keeping `test-media/README.md`), `.next/`, `node_modules/`, `next-env.d.ts`, and Python cache files in `.gitignore`.

---

## 2. Quick Verification Checklist

1. **Validate Compose Config:** `docker compose config`
2. **Check Service Status & Logs:** `docker compose ps` and `docker compose logs -f`
3. **Test Backend Health:** `curl -fsS http://localhost:8000/health`
4. **Open Web UI:** Visit `http://localhost:3000` and confirm it shows the backend health status without console errors.
5. **Save Checkpoint When Green:** Once everything works, commit your changes to git before starting the next slice.
