"""CLI: python -m ingest --fixture | --input … | --spotify [path]"""

from __future__ import annotations

import json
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

from ingest.pipeline import DEFAULT_INPUT, FIXTURE_HISTORY, run_ingest  # noqa: E402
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
    help=f"Path to Google Takeout watch-history.json (default: {DEFAULT_INPUT})",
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
    year: int,
    db_path: Path | None,
) -> None:
    """Ingest YouTube Takeout and/or Spotify privacy export into wrapped.db."""
    spotify_requested = spotify_path is not None
    run_spotify = fixture or spotify_requested
    # YouTube runs on --fixture, explicit --input, default Takeout drop, or when
    # neither Spotify-only nor fixture was requested and the default file exists.
    run_youtube = fixture or input_path is not None or (
        not spotify_requested and DEFAULT_INPUT.exists()
    )

    if not run_youtube and not run_spotify:
        click.echo(
            "Nothing to ingest.\n"
            f"  • Drop Takeout JSON at: {DEFAULT_INPUT}\n"
            f"  • Drop Spotify export under: {DEFAULT_SPOTIFY_DIR}\n"
            f"  • Or pass: --input /path/to/watch-history.json\n"
            f"  • Or pass: --spotify [path/to/spotify/export]\n"
            f"  • Or demo with: python -m ingest --fixture\n",
            err=True,
        )
        raise SystemExit(2)

    if run_youtube and not fixture and input_path is None and not DEFAULT_INPUT.exists():
        click.echo(
            "No watch history found.\n"
            f"  • Drop Takeout JSON at: {DEFAULT_INPUT}\n"
            f"  • Or pass: --input /path/to/watch-history.json\n"
            f"  • Or demo with: python -m ingest --fixture\n",
            err=True,
        )
        raise SystemExit(2)

    result: dict = {}

    if run_youtube:
        yt_stats = run_ingest(
            input_path=input_path,
            db_path=db_path,
            year=year,
            offline=offline,
            use_fixture=fixture,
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

    if list(result.keys()) == ["youtube"]:
        click.echo(json.dumps(result["youtube"], indent=2))
    elif list(result.keys()) == ["spotify"]:
        click.echo(json.dumps(result["spotify"], indent=2))
    else:
        click.echo(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
