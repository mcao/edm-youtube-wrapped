"""FastAPI entrypoint for 2026 Music Wrapped."""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .db import (
    available_modes,
    connect,
    count_spotify_listens,
    count_youtube_listens,
    db_path,
    init_db,
)
from .models import Mode, WrappedResponse
from .stats import build_wrapped

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

app = FastAPI(
    title="2026 Music Wrapped",
    description="Aggregated EDM listening stats from YouTube Takeout + Spotify export.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/api/health")
def health() -> dict:
    path = db_path()
    exists = path.exists()
    listen_count = 0
    spotify_listen_count = 0
    modes: list[str] = []
    if exists:
        # Ensure Spotify tables exist on older DBs before counting.
        init_db(path)
        conn = connect(path)
        try:
            listen_count = count_youtube_listens(conn)
            spotify_listen_count = count_spotify_listens(conn)
            modes = available_modes(conn)
        finally:
            conn.close()
    return {
        "ok": True,
        "db_path": str(path),
        "db_exists": exists,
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
) -> WrappedResponse:
    path = db_path()
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="wrapped.db not found. Run ingest first (see README).",
        )
    init_db(path)
    conn = connect(path)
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
    finally:
        conn.close()
