# 2026 Music Wrapped

Local Spotify-Wrapped-style year-in-review for EDM listening on YouTube / YouTube Music **and** Spotify (privacy export), with multi-year support and EDM-safe cross-platform song matching (`mode=all`).

Monorepo:

- `backend/` — FastAPI stats API + Takeout / Spotify ingest + enrichment pipeline
- `frontend/` — React + Vite + Tailwind + Recharts + Framer Motion dashboard
- `data/fixtures/` — synthetic Takeout + Spotify export + enrichment so demos run without personal data
- `data/spotify/` — drop folder for your Spotify privacy JSON (gitignored; see README there)
- `wrapped.db` — SQLite cache (gitignored), created by ingest

## Quick start (Docker Compose)

One command runs the FastAPI API + the Vite-built frontend (nginx). Fixture data is seeded on first boot — **no API keys required** for the demo.

```bash
docker compose up --build
```

Open [http://localhost:5173](http://localhost:5173) (nginx serves the SPA and proxies `/api`). Direct API: [http://localhost:8000/api/health](http://localhost:8000/api/health).

### Using your host `wrapped.db` with Docker

The default `docker compose up --build` keeps its fixture DB in a named Docker volume (`wrapped-data`) so demos stay zero-config. To share your real host `./wrapped.db` (created natively or ingested via Docker), layer the opt-in `docker-compose.local.yml` override:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up --build
```

`docker-compose.local.yml` bind-mounts the host directory (`${WRAPPED_HOST_DB_DIR:-.}` → `/app/host-db`) and points `WRAPPED_DB_PATH` at `/app/host-db/wrapped.db`. Mounting the containing directory instead of a single file keeps SQLite WAL sidecars (`wrapped.db-wal`, `wrapped.db-shm`) persisted alongside `wrapped.db` and avoids Docker creating a directory if `wrapped.db` does not exist yet.

Re-ingest directly into your host `./wrapped.db`:

```bash
# drop Takeout at data/watch-history.json and/or Spotify JSON in data/spotify/ first
docker compose -f docker-compose.yml -f docker-compose.local.yml run --rm backend \
  python -m ingest --input /app/data/watch-history.json --spotify
```

On Linux, if your host user ID differs from `1000:1000` (the non-root `appuser` inside the backend image), pass `LOCAL_UID=$(id -u) LOCAL_GID=$(id -g)` in front of the `docker compose` command.

### Env file / API keys (never bake secrets into images)

Secrets stay on the host. Images do **not** `COPY` `.env`, and `.dockerignore` excludes it.

1. Copy the example file once:

   ```bash
   cp .env.example .env
   # edit .env — add YOUTUBE_API_KEY / GEMINI_API_KEY when you need live ingest
   ```

2. Compose injects host `.env` into the backend process when the file exists (`env_file`, `required: false` so fixture demo still works without it).

3. To also **mount** `.env` as a file (so `python-dotenv` `load_dotenv` sees `/app/.env` the same way as native runs), uncomment this volume under `backend` in `docker-compose.yml` after creating `.env`:

   ```yaml
   volumes:
     - ./.env:/app/.env:ro
   ```

   Or pass an override without editing the file:

   ```bash
   docker compose run --rm \
     --env-file .env \
     -v "$(pwd)/.env:/app/.env:ro" \
     backend python -m ingest --input /app/data/watch-history.json
   ```

Re-ingest into the default Docker volume with live APIs (keys from the mounted / injected `.env`):

```bash
# drop Takeout at data/watch-history.json first
docker compose run --rm --env-file .env backend \
  python -m ingest --input /app/data/watch-history.json
```

Stop / reset:

```bash
docker compose down
docker compose down -v   # also drop the SQLite volume
```

## Quick start (native fixture demo)

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Build SQLite from synthetic fixtures (no API keys required)
python -m ingest --fixture

# Serve API
uvicorn app.main:app --reload --port 8000
```

API:

- `GET /api/health` — includes `listen_count`, `spotify_listen_count`, `available_modes`, and `available_years`
- `GET /api/status` — DB counts (`youtube_listens`, `live_sets`, `yt_music_songs`, `spotify_listens`, `spotify_tracks`, `matched_recordings`, `provisional_matches`), `available_modes`, `available_years`, and last ingest timestamps
- `GET /api/wrapped?mode=live_sets|combined|spotify|all&year=YYYY` — optional `year` filter (e.g. `?year=2025`); `mode=all` merges YouTube + Spotify plays only for high-confidence (`>= 0.90`) or manually approved recordings
- `POST /api/import/spotify` & `POST /api/import/youtube` — multipart upload (`file` `.json`/`.zip`, max 50 MB, zip-slip safe, plus optional `year` and `offline`) that ingests into `wrapped.db` and runs cross-platform track matching when both sources exist
- `GET /api/sets/missing-tracklists` & `POST /api/sets/{video_id}/tracklist` — list live sets with 0 parsed tracks and paste/save a manual tracklist (with optional Gemini parsing, split-artist genre enrichment, and Spotify track matching)

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Vite proxies `/api` → `http://127.0.0.1:8000`.

## Tests & CI

### Backend

Offline unit tests (no network) cover watch-history duration deltas, `classify_video` rules, genre `normalize_tags`, ingest, and API responses:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest -v
```

### Frontend

Unit/component tests (Vitest + Testing Library), linting (`oxlint`), strict test type-checking, and production build:

```bash
cd frontend
npm ci
npm test
npm run lint
npx tsc -p tsconfig.test.json --noEmit
npm run build
```

### GitHub Actions CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs two parallel jobs on every push to `main` and every pull request targeting `main` (canceling redundant in-progress runs per ref):

- **`backend`** (Python 3.12): installs `backend/requirements-dev.txt`, runs `pytest -v`, and verifies an offline fixture ingest smoke check (`python -m ingest --fixture --db /tmp/ci-fixture.db`).
- **`frontend`** (Node 22): installs with `npm ci` and runs `npm test`, `npm run lint`, `npx tsc -p tsconfig.test.json --noEmit`, and `npm run build`.

## Environment variables

Copy `.env.example` → `.env` (never commit real keys; never bake them into Docker images):

| Variable | Used for |
|----------|----------|
| `YOUTUBE_API_KEY` | YouTube Data API v3 — snippet, contentDetails, top comments |
| `GEMINI_API_KEY` | Gemini structured outputs for live-set DJs / event / tracklist **and** genre allowlist fallback |
| `GEMINI_MODEL` | Optional Gemini model id for live-set tracklist parsing (default: `gemini-3.8-flash`). Do not use shut-down `gemini-2.0-flash`. |
| `GEMINI_GENRE_MODEL` | Optional Gemini model id for genre allowlist classification (default: `gemini-3.5-flash-lite`). Do not use shut-down `gemini-2.0-flash-lite`. |

Optional:

- `MUSICBRAINZ_USER_AGENT` — override the MusicBrainz User-Agent (default identifies this app; **no API key** — MusicBrainz requires a meaningful UA and ~1 req/s)
- `WRAPPED_DB_PATH` — override SQLite path (default: repo-root `wrapped.db`; Compose uses `/app/var/wrapped.db`)
- `WATCH_HISTORY_PATH` — override Takeout `watch-history.json` path when `--input` is omitted (default: `data/watch-history.json`)

## Ingest CLI

Run from `backend/` (so `python -m ingest` resolves):

```bash
# Demo / tests — synthetic YouTube + Spotify history + enrichment
python -m ingest --fixture

# Real Takeout (after you drop the file in)
python -m ingest --input ../data/watch-history.json

# Real Spotify privacy export (no Spotify API secrets)
python -m ingest --spotify
python -m ingest --spotify ../data/spotify
python -m ingest --spotify /path/to/Streaming_History_Audio_2025-2026_0.json

# Both (Takeout path + Spotify drop folder; automatically runs track matching)
python -m ingest --input ../data/watch-history.json --spotify

# Ingest another year into the same wrapped.db (multi-year)
python -m ingest --input ../data/watch-history.json --spotify --year 2025

# Cross-platform EDM-safe track matching & provisional review (0.70–0.89)
python -m ingest --match-tracks
python -m ingest --review-matches
python -m ingest --approve-match <LINK_ID>
python -m ingest --reject-match <LINK_ID>

# Use Gemini Google Search grounding to find tracklists for 0-track live sets
python -m ingest --web-tracklists

# Force offline heuristics even if keys exist
python -m ingest --input ../data/watch-history.json --offline
```

### Pipeline behavior

1. Load `watch-history.json`, keep **2026** entries, estimate listen duration from consecutive timestamp deltas, drop listens estimated **&lt; 45s**
2. YouTube Data API — unique video IDs → snippet + contentDetails + top 100 comments (cached in SQLite)
3. Classify (no extra API calls — uses Takeout header/URL + existing `videos.list` snippet fields):
   - `live_set` — duration **&gt; 25m** AND title/description matches live set / festival / mix keywords (**wins first**)
   - `yt_music` (song-like) — duration **&lt; 12m** AND any of:
     - Takeout header `YouTube Music` / `music.youtube.com` URL
     - `snippet.categoryId == 10` (Music) from the existing videos fetch
     - strong channel heuristics: `*VEVO` or `* - Topic`
4. Live sets — timestamps from description (or highest-timestamp top comment; optionally falling back to Gemini Google Search grounding with `--web-tracklists`) → Gemini structured parse (`performing_djs`, `event_name`, `tracks`)
5. Genres — **MusicBrainz** artist `genres`+`tags` (normalized via `GENRE_ALIASES`); if empty/weak (&lt;2 tags), **Gemini** allowlist classify; else fixture offline
6. Persist everything in `wrapped.db`; re-runs **skip** already-fetched YouTube / Gemini / genre work

Genre tags/genres from MusicBrainz are CC BY-NC-SA — fine for personal non-commercial Wrapped; attribute MusicBrainz.

### Dropping in real Takeout later

1. Google Takeout → YouTube → download `watch-history.json`
2. Place it at **`data/watch-history.json`** (or pass `--input`)
3. Fill `.env` with `YOUTUBE_API_KEY` and `GEMINI_API_KEY` (MusicBrainz needs no key)
4. `cd backend && python -m ingest --input ../data/watch-history.json`

### Dropping in Spotify privacy export

1. Open [spotify.com/account/privacy](https://www.spotify.com/account/privacy/) → **Download your data**
2. Request **Extended streaming history** (preferred; up to ~30 days) and/or **Account data** (faster year slice)
3. Unzip the email download and copy audio streaming JSON into **`data/spotify/`**
   - Extended: `Streaming_History_Audio_YYYY-YYYY_N.json` (legacy: `endsong_N.json`)
   - Account: `StreamingHistory_music_N.json` (legacy: `StreamingHistoryN.json`)
4. `cd backend && python -m ingest --spotify`  
   Filters to **2026**, drops plays **&lt; 45s**, ignores podcasts/video history. No Spotify client secrets.

See `data/spotify/README.md` and `data/fixtures/README.md`.

## Frontend modes

Prominent toggle (`Spotify` appears when `spotify_listens` exist; `All Music` appears when both YouTube and Spotify listens exist):

- **YouTube Live Sets Only** → `mode=live_sets`
- **Live Sets + Songs** → `mode=combined` (includes `yt_music` song-like videos)
- **Spotify** → `mode=spotify` (privacy export only)
- **All Music** → `mode=all` (unified YouTube + Spotify; only auto-links `>= 0.90` or manually approved recordings, never merging mismatched remixes/VIPs/edits or unreviewed provisional matches)

Story sections: total hours, top sets, top DJs (YouTube modes), top artists, top songs (with live / song / both / Spotify badges), genre chart.

**Share stories:** open *Share stories* for vertical 9:16 slides of key stats. Download the current (or all) slides as PNG, or use *Print / PDF* for a print-friendly share sheet.

## Project layout

```
.github/
  workflows/
    ci.yml                 # GitHub Actions CI (backend + frontend)
backend/
  app/                     # FastAPI + stats
  ingest/                  # CLI + enrichment modules
  Dockerfile
  docker-entrypoint.sh
  requirements.txt
  requirements-dev.txt
frontend/                  # Vite React app (+ nginx Dockerfile for Compose)
data/
  fixtures/                # synthetic Takeout + Spotify + enrichment
  spotify/                 # your Spotify export JSON (gitignored; README tracked)
  watch-history.json       # your real Takeout (gitignored)
docker-compose.yml
docker-compose.local.yml   # opt-in host wrapped.db override (WAL-safe directory mount)
.env.example
wrapped.db                 # generated (gitignored; default Compose uses a named volume)
```
