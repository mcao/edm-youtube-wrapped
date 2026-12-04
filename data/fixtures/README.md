# Fixtures

Synthetic Google Takeout + Spotify export + enrichment used for local demos and tests **without** real Takeout, Spotify exports, or API keys.

| File / dir | Purpose |
|------------|---------|
| `watch-history.json` | Fake Takeout watch history (year 2026) |
| `enrichment.json` | Pre-baked YouTube metadata (`category_id`, durations, live-set parses, genre tags) for offline fallback |
| `spotify/` | Fake Spotify Extended + Account streaming-history JSON (year 2026) |

## Usage

From `backend/`:

```bash
# Seeds YouTube + Spotify into wrapped.db
python -m ingest --fixture
```

After fixture ingest, `/api/health` reports `available_modes` including `spotify`, and the dashboard shows a **Spotify** toggle.

## Dropping in real exports later

### YouTube Takeout

1. Export Google Takeout → YouTube → `watch-history.json`
2. Copy to `data/watch-history.json` (repo root relative)
3. Set `YOUTUBE_API_KEY` and `GEMINI_API_KEY` in `.env` (MusicBrainz genres need no key)
4. Run:

```bash
python -m ingest --input ../data/watch-history.json
```

### Spotify privacy export

1. Request data at [spotify.com/account/privacy](https://www.spotify.com/account/privacy/) → **Download your data**
2. Prefer **Extended streaming history** (`Streaming_History_Audio_*.json`); Account data (`StreamingHistory_music_*.json`) also works
3. Unzip JSON into `data/spotify/` (see `data/spotify/README.md`)
4. Run (no Spotify API secrets required):

```bash
python -m ingest --spotify
```

Already-fetched YouTube video IDs are skipped on re-runs (SQLite cache in `wrapped.db`). Spotify listens upsert on `(spotify_track_id, listened_at)`.
