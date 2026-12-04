# Spotify privacy export drop folder

Drop your Spotify **Download your data** streaming-history JSON here (or pass the path to `python -m ingest --spotify /path`).

Request the export at [spotify.com/account/privacy](https://www.spotify.com/account/privacy/) → **Download your data**. Tick **Account data** (faster ~year history) and/or **Extended streaming history** (lifetime; preferred — includes track URIs + skip flags). Processing can take days; confirm the email when Spotify asks.

## Expected filenames

Place the unzipped JSON files in this directory (subfolders are scanned). Ingest keeps **calendar year 2026** audio plays with **≥ 45s** `msPlayed` / `ms_played` and ignores podcasts / video rows.

| Package | Typical filenames | Notes |
|---------|-------------------|-------|
| **Extended streaming history** (preferred) | `Streaming_History_Audio_YYYY-YYYY_N.json` | Older exports: `endsong_N.json`. Fields: `ts`, `ms_played`, `master_metadata_*`, `spotify_track_uri`, `skipped`, `platform`. |
| **Account data** (year slice) | `StreamingHistory_music_N.json` | Legacy: `StreamingHistoryN.json`. Fields: `endTime`, `artistName`, `trackName`, `msPlayed`. |

**Ignored** (not music charts): `Streaming_History_Video_*.json`, `Streaming_History_Episode_*.json`, podcast history files.

## Ingest

From `backend/`:

```bash
# Default drop folder (this directory)
python -m ingest --spotify

# Explicit file or directory
python -m ingest --spotify ../data/spotify
python -m ingest --spotify ../data/spotify/Streaming_History_Audio_2025-2026_0.json

# Demo without a personal export
python -m ingest --fixture
```

Your real export stays local (gitignored). Fixtures live under `data/fixtures/spotify/`.

No Spotify API secrets are required for export ingest.
