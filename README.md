# 2026 Music Wrapped

Local Spotify-Wrapped-style year-in-review for EDM listening on YouTube / YouTube Music.

Monorepo:

- `backend/` — FastAPI stats API + Takeout ingest / enrichment pipeline
- `frontend/` — React + Vite + Tailwind + Recharts + Framer Motion dashboard
- `data/fixtures/` — synthetic Takeout + enrichment so demos run without Google Takeout
- `wrapped.db` — SQLite cache (gitignored), created by ingest

## Quick start (fixture demo)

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

- `GET /api/health`
- `GET /api/wrapped?mode=live_sets|combined`

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Vite proxies `/api` → `http://127.0.0.1:8000`.

## Tests

Offline unit tests (no network) cover watch-history duration deltas, `classify_video` rules, and genre `normalize_tags`:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest
```

Or: `python -m pytest` from `backend/`.

## Environment variables

Copy `.env.example` → `.env` (never commit real keys):

| Variable | Used for |
|----------|----------|
| `YOUTUBE_API_KEY` | YouTube Data API v3 — snippet, contentDetails, top comments |
| `GEMINI_API_KEY` | Gemini structured outputs for live-set DJs / event / tracklist **and** genre allowlist fallback |
| `GEMINI_MODEL` | Optional Gemini model id override (applies to live-set parse **and** genre classify). When unset: `gemini-3.8-flash` for live sets, `gemini-3.5-flash-lite` for genres. Do not use shut-down `gemini-2.0-flash` / `gemini-2.0-flash-lite`. |

Optional:

- `MUSICBRAINZ_USER_AGENT` — override the MusicBrainz User-Agent (default identifies this app; **no API key** — MusicBrainz requires a meaningful UA and ~1 req/s)
- `WRAPPED_DB_PATH` — override SQLite path (default: repo-root `wrapped.db`)
- `WATCH_HISTORY_PATH` — documented default Takeout path: `data/watch-history.json`

## Ingest CLI

Run from `backend/` (so `python -m ingest` resolves):

```bash
# Demo / tests — synthetic history + enrichment
python -m ingest --fixture

# Real Takeout (after you drop the file in)
python -m ingest --input ../data/watch-history.json

# Force offline heuristics even if keys exist
python -m ingest --input ../data/watch-history.json --offline
```

### Pipeline behavior

1. Load `watch-history.json`, keep **2026** entries, estimate listen duration from consecutive timestamp deltas, drop listens estimated **&lt; 45s**
2. YouTube Data API — unique video IDs → snippet + contentDetails + top comments (cached in SQLite)
3. Classify (no extra API calls — uses Takeout header/URL + existing `videos.list` snippet fields):
   - `live_set` — duration **&gt; 25m** AND title/description matches live set / festival / mix keywords (**wins first**)
   - `yt_music` (song-like) — duration **&lt; 12m** AND any of:
     - Takeout header `YouTube Music` / `music.youtube.com` URL
     - `snippet.categoryId == 10` (Music) from the existing videos fetch
     - strong channel heuristics: `*VEVO` or `* - Topic`
4. Live sets — timestamps from description (or highest-timestamp top comment) → Gemini structured parse (`performing_djs`, `event_name`, `tracks`)
5. Genres — **MusicBrainz** artist `genres`+`tags` (normalized via `GENRE_ALIASES`); if empty/weak (&lt;2 tags), **Gemini** allowlist classify; else fixture offline
6. Persist everything in `wrapped.db`; re-runs **skip** already-fetched YouTube / Gemini / genre work

Genre tags/genres from MusicBrainz are CC BY-NC-SA — fine for personal non-commercial Wrapped; attribute MusicBrainz.

### Dropping in real Takeout later

1. Google Takeout → YouTube → download `watch-history.json`
2. Place it at **`data/watch-history.json`** (or pass `--input`)
3. Fill `.env` with `YOUTUBE_API_KEY` and `GEMINI_API_KEY` (MusicBrainz needs no key)
4. `cd backend && python -m ingest --input ../data/watch-history.json`

See also `data/fixtures/README.md`.

## Frontend modes

Prominent toggle:

- **YouTube Live Sets Only** → `mode=live_sets`
- **Live Sets + Songs** → `mode=combined` (includes `yt_music` song-like videos)

Story sections: total hours, top sets, top DJs, top artists, top songs (with live / song / both badges), genre chart.

**Share stories:** open *Share stories* for vertical 9:16 slides of key stats. Download the current (or all) slides as PNG, or use *Print / PDF* for a print-friendly share sheet.

## Project layout

```
backend/
  app/           # FastAPI + stats
  ingest/        # CLI + enrichment modules
  requirements.txt
frontend/        # Vite React app
data/
  fixtures/      # synthetic Takeout + enrichment
  watch-history.json   # your real Takeout (gitignored)
.env.example
wrapped.db       # generated (gitignored)
```
