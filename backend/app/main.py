"""FastAPI entrypoint for 2026 Music Wrapped."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sqlite3

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .db import (
    available_modes,
    count_spotify_listens,
    count_youtube_listens,
    db_path,
    get_connection,
    init_db,
)
from .models import Mode, WrappedResponse
from .stats import build_wrapped

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    path = db_path()
    if path.exists():
        try:
            init_db(path)
        except sqlite3.Error as exc:
            logger.warning(
                "Database initialization failed on startup (%s: %s)",
                type(exc).__name__,
                exc,
            )
    yield


app = FastAPI(
    title="2026 Music Wrapped",
    description="Aggregated EDM listening stats from YouTube Takeout + Spotify export.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.exception_handler(sqlite3.Error)
def handle_sqlite_error(_request: Request, exc: sqlite3.Error) -> JSONResponse:
    logger.exception("Unhandled SQLite error (%s): %s", type(exc).__name__, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database temporarily unavailable."},
    )


def get_optional_db() -> Iterator[sqlite3.Connection | None]:
    path = db_path()
    if not path.exists():
        yield None
        return
    try:
        init_db(path)
        with get_connection(path) as conn:
            yield conn
    except sqlite3.Error as exc:
        logger.exception("Database error opening connection (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc


def get_db() -> Iterator[sqlite3.Connection]:
    path = db_path()
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="wrapped.db not found. Run ingest first (see README).",
        )
    try:
        init_db(path)
        with get_connection(path) as conn:
            yield conn
    except sqlite3.Error as exc:
        logger.exception("Database error opening connection (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc


@app.get("/api/health")
def health(conn: sqlite3.Connection | None = Depends(get_optional_db)) -> dict:
    if conn is None:
        return {
            "ok": True,
            "status": "ok",
            "db_exists": False,
            "listen_count": 0,
            "spotify_listen_count": 0,
            "available_modes": [],
        }
    try:
        listen_count = count_youtube_listens(conn)
        spotify_listen_count = count_spotify_listens(conn)
        modes = available_modes(conn)
    except sqlite3.Error as exc:
        logger.exception("Database error in /api/health (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc
    return {
        "ok": True,
        "status": "ok",
        "db_exists": True,
        "listen_count": listen_count,
        "spotify_listen_count": spotify_listen_count,
        "available_modes": modes,
    }


@app.get("/api/wrapped", response_model=WrappedResponse)
def wrapped(
    mode: Mode = Query(
        default="live_sets",
        description=(
            "live_sets = YouTube Live Sets Only; "
            "combined = Live Sets + Songs (yt_music); "
            "spotify = Spotify privacy export only (no YT merge)"
        ),
    ),
    conn: sqlite3.Connection = Depends(get_db),
) -> WrappedResponse:
    try:
        yt_count = count_youtube_listens(conn)
        spotify_count = count_spotify_listens(conn)

        if mode == "spotify":
            if spotify_count == 0:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        "No Spotify listens in wrapped.db. "
                        "Drop export under data/spotify/ and run: "
                        "python -m ingest --spotify"
                    ),
                )
        elif yt_count == 0:
            raise HTTPException(
                status_code=404,
                detail="No listens in wrapped.db. Run: python -m ingest --fixture",
            )
        return build_wrapped(conn, mode)
    except sqlite3.Error as exc:
        logger.exception("Database error in /api/wrapped (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc
