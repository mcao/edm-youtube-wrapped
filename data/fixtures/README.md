# Fixtures

Synthetic Google Takeout + enrichment used for local demos and tests **without** real Takeout or API keys.

| File | Purpose |
|------|---------|
| `watch-history.json` | Fake Takeout watch history (year 2026) |
| `enrichment.json` | Pre-baked YouTube metadata (`category_id`, durations, live-set parses, genre tags) for offline fallback |

## Usage

From `backend/`:

```bash
python -m ingest --fixture
```

## Dropping in real Takeout later

1. Export Google Takeout → YouTube → `watch-history.json`
2. Copy to `data/watch-history.json` (repo root relative)
3. Set `YOUTUBE_API_KEY` and `GEMINI_API_KEY` in `.env` (MusicBrainz genres need no key)
4. Run:

```bash
python -m ingest --input ../data/watch-history.json
```

Already-fetched video IDs are skipped on re-runs (SQLite cache in `wrapped.db`).
