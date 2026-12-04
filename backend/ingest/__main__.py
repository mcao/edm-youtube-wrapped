"""CLI: python -m ingest --fixture | --input path/to/watch-history.json"""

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


@click.command()
@click.option(
    "--input",
    "input_path",
    type=click.Path(path_type=Path, exists=False),
    default=None,
    help=f"Path to Google Takeout watch-history.json (default: {DEFAULT_INPUT})",
)
@click.option(
    "--fixture",
    is_flag=True,
    default=False,
    help=f"Use synthetic fixture at {FIXTURE_HISTORY} (no Takeout / API keys required)",
)
@click.option(
    "--offline",
    is_flag=True,
    default=False,
    help="Skip live YouTube/Gemini/Last.fm calls; use fixtures + heuristics",
)
@click.option("--year", default=2026, show_default=True, help="Filter Takeout to this year")
@click.option(
    "--db",
    "db_path",
    type=click.Path(path_type=Path),
    default=None,
    help="SQLite path (default: repo-root wrapped.db)",
)
def main(
    input_path: Path | None,
    fixture: bool,
    offline: bool,
    year: int,
    db_path: Path | None,
) -> None:
    """Ingest YouTube watch history and enrich into wrapped.db."""
    if not fixture and input_path is None and not DEFAULT_INPUT.exists():
        click.echo(
            "No watch history found.\n"
            f"  • Drop Takeout JSON at: {DEFAULT_INPUT}\n"
            f"  • Or pass: --input /path/to/watch-history.json\n"
            f"  • Or demo with: python -m ingest --fixture\n",
            err=True,
        )
        raise SystemExit(2)

    stats = run_ingest(
        input_path=input_path,
        db_path=db_path,
        year=year,
        offline=offline,
        use_fixture=fixture,
    )
    click.echo(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
