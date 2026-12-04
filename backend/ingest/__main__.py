"""CLI: python -m ingest --fixture | --input … | --spotify [path]"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

import click
from dotenv import load_dotenv

# Ensure backend/ is on sys.path when run as `python -m ingest`
BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

load_dotenv(REPO_ROOT / ".env")

from app.db import db_path as resolve_default_db_path  # noqa: E402
from ingest.match_tracks import (  # noqa: E402
    list_provisional_matches,
    match_youtube_spotify_tracks,
    set_match_review,
)
from ingest.pipeline import (  # noqa: E402
    DEFAULT_INPUT,
    FIXTURE_HISTORY,
    resolve_watch_history_path,
    run_ingest,
)
from ingest.spotify_pipeline import (  # noqa: E402
    DEFAULT_SPOTIFY_DIR,
    FIXTURE_SPOTIFY_DIR,
    run_spotify_ingest,
)


@click.command()
@click.option(
    "--input",
    "input_path",
    type=click.Path(path_type=Path, exists=False),
    default=None,
    help=(
        "Path to Google Takeout watch-history.json "
        f"(default: WATCH_HISTORY_PATH env var or {DEFAULT_INPUT})"
    ),
)
@click.option(
    "--spotify",
    "spotify_path",
    type=click.Path(path_type=Path, exists=False),
    default=None,
    is_flag=False,
    flag_value=str(DEFAULT_SPOTIFY_DIR),
    help=(
        "Ingest Spotify privacy streaming history. "
        f"Optional path to a JSON file or directory (default: {DEFAULT_SPOTIFY_DIR}). "
        "Pass --spotify alone to use the default drop folder."
    ),
)
@click.option(
    "--fixture",
    is_flag=True,
    default=False,
    help=(
        f"Use synthetic YouTube fixtures at {FIXTURE_HISTORY} and Spotify fixtures at "
        f"{FIXTURE_SPOTIFY_DIR} (no Takeout / Spotify export / API keys required)"
    ),
)
@click.option(
    "--offline",
    is_flag=True,
    default=False,
    help="Skip live YouTube/Gemini/MusicBrainz calls; use fixtures + heuristics",
)
@click.option(
    "--reclassify",
    is_flag=True,
    default=False,
    help=(
        "Backfill missing category_id / poisoned stubs (online), re-run video "
        "classification across the DB, clean '- Topic' tracks, and deduplicate genres"
    ),
)
@click.option(
    "--reparse-sets",
    is_flag=True,
    default=False,
    help=(
        "Re-run Gemini tracklist parsing on live_set videos even if already "
        "gemini_fetched=1 (preserves existing data on failure and cached genres)"
    ),
)
@click.option(
    "--web-tracklists",
    is_flag=True,
    default=False,
    help=(
        "Use Gemini Google Search grounding to find tracklists for 0-track or "
        "incomplete (< duration_min / 4 tracks) live sets"
    ),
)
@click.option(
    "--match-tracks",
    is_flag=True,
    default=False,
    help="Run cross-platform EDM-safe track matching (YouTube tracks <-> Spotify tracks)",
)
@click.option(
    "--review-matches",
    is_flag=True,
    default=False,
    help="Print pending provisional YouTube <-> Spotify matches (0.70 <= score < 0.90) as JSON",
)
@click.option(
    "--approve-match",
    "approve_match_id",
    type=int,
    default=None,
    help="Approve a provisional recording_links entry by ID so plays merge in mode=all",
)
@click.option(
    "--reject-match",
    "reject_match_id",
    type=int,
    default=None,
    help="Reject a recording_links entry by ID so tracks stay separate",
)
@click.option(
    "-q",
    "--quiet",
    is_flag=True,
    default=False,
    help="Suppress per-item progress logs on stderr (warnings and errors only)",
)
@click.option("--year", default=2026, show_default=True, help="Filter history to this year")
@click.option(
    "--db",
    "db_path",
    type=click.Path(path_type=Path),
    default=None,
    help="SQLite path (default: repo-root wrapped.db)",
)
def main(
    input_path: Path | None,
    spotify_path: Path | None,
    fixture: bool,
    offline: bool,
    reclassify: bool,
    reparse_sets: bool,
    web_tracklists: bool,
    match_tracks: bool,
    review_matches: bool,
    approve_match_id: int | None,
    reject_match_id: int | None,
    quiet: bool,
    year: int,
    db_path: Path | None,
) -> None:
    """Ingest YouTube Takeout and/or Spotify privacy export into wrapped.db."""
    logging.basicConfig(
        level=logging.WARNING,
        format="%(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    logging.getLogger("ingest").setLevel(logging.WARNING if quiet else logging.INFO)

    if approve_match_id is not None and reject_match_id is not None:
        click.echo("Specify either --approve-match or --reject-match, not both.", err=True)
        raise SystemExit(2)

    if approve_match_id is not None:
        try:
            updated = set_match_review(db_path, approve_match_id, approve=True)
        except LookupError as exc:
            click.echo(str(exc), err=True)
            raise SystemExit(2) from exc
        click.echo(json.dumps(updated, indent=2))
        return

    if reject_match_id is not None:
        try:
            updated = set_match_review(db_path, reject_match_id, approve=False)
        except LookupError as exc:
            click.echo(str(exc), err=True)
            raise SystemExit(2) from exc
        click.echo(json.dumps(updated, indent=2))
        return

    if review_matches:
        pending = list_provisional_matches(db_path)
        click.echo(json.dumps(pending, indent=2))
        return

    spotify_requested = spotify_path is not None
    run_spotify = fixture or spotify_requested
    default_history = resolve_watch_history_path(None)
    env_history_set = bool((os.getenv("WATCH_HISTORY_PATH") or "").strip())
    # Standalone --match-tracks should not trigger default YouTube ingest
    standalone_match_only = (
        match_tracks
        and not fixture
        and input_path is None
        and not spotify_requested
        and not reclassify
        and not reparse_sets
        and not web_tracklists
    )

    # YouTube runs on --fixture, explicit --input, --reclassify/--reparse-sets/--web-tracklists,
    # WATCH_HISTORY_PATH env, or when neither Spotify-only nor standalone --match-tracks
    # was requested and the default file exists.
    run_youtube = (
        not standalone_match_only
        and (
            fixture
            or input_path is not None
            or reclassify
            or reparse_sets
            or web_tracklists
            or (not spotify_requested and (env_history_set or default_history.exists()))
        )
    )

    if standalone_match_only:
        match_stats = match_youtube_spotify_tracks(db_path=db_path)
        click.echo(json.dumps(match_stats, indent=2))
        return

    if not run_youtube and not run_spotify:
        click.echo(
            "Nothing to ingest.\n"
            f"  • Drop Takeout JSON at: {DEFAULT_INPUT}\n"
            f"  • Drop Spotify export under: {DEFAULT_SPOTIFY_DIR}\n"
            f"  • Or set WATCH_HISTORY_PATH=/path/to/watch-history.json\n"
            f"  • Or pass: --input /path/to/watch-history.json\n"
            f"  • Or pass: --spotify [path/to/spotify/export]\n"
            f"  • Or run track matching: python -m ingest --match-tracks\n"
            f"  • Or demo with: python -m ingest --fixture\n",
            err=True,
        )
        raise SystemExit(2)

    target_db = db_path if db_path is not None else resolve_default_db_path()
    db_maintenance_only = (
        (reclassify or reparse_sets or web_tracklists)
        and not fixture
        and input_path is None
        and not env_history_set
        and not default_history.exists()
        and target_db.exists()
    )

    if (
        run_youtube
        and not fixture
        and input_path is None
        and not default_history.exists()
        and not db_maintenance_only
    ):
        click.echo(
            f"No watch history found at {default_history}.\n"
            f"  • Drop Takeout JSON at: {DEFAULT_INPUT}\n"
            f"  • Or set WATCH_HISTORY_PATH=/path/to/watch-history.json\n"
            f"  • Or pass: --input /path/to/watch-history.json\n"
            f"  • Or demo with: python -m ingest --fixture\n",
            err=True,
        )
        raise SystemExit(2)

    if run_youtube and not fixture and not offline and not (os.getenv("YOUTUBE_API_KEY") or "").strip():
        click.echo(
            "Warning: YOUTUBE_API_KEY is not set; forcing offline mode "
            "(skipping live YouTube, Gemini, and MusicBrainz API calls).",
            err=True,
        )

    result: dict = {}

    if run_youtube:
        yt_stats = run_ingest(
            input_path=input_path,
            db_path=db_path,
            year=year,
            offline=offline,
            use_fixture=fixture,
            reclassify=reclassify,
            reparse_sets=reparse_sets,
            web_tracklists=web_tracklists,
        )
        result["youtube"] = yt_stats

    if run_spotify:
        sp_input = None if fixture else Path(spotify_path) if spotify_path else DEFAULT_SPOTIFY_DIR
        try:
            sp_stats = run_spotify_ingest(
                input_path=sp_input,
                db_path=db_path,
                year=year,
                offline=offline,
                use_fixture=fixture,
            )
        except FileNotFoundError as exc:
            click.echo(str(exc), err=True)
            raise SystemExit(2) from exc
        result["spotify"] = sp_stats

    if match_tracks or (run_youtube and run_spotify):
        result["matches"] = match_youtube_spotify_tracks(db_path=db_path)

    if list(result.keys()) == ["youtube"]:
        click.echo(json.dumps(result["youtube"], indent=2))
    elif list(result.keys()) == ["spotify"]:
        click.echo(json.dumps(result["spotify"], indent=2))
    else:
        click.echo(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
