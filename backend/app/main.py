"""FastAPI entrypoint for 2026 Music Wrapped."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import sqlite3
import stat
import tempfile
import zipfile

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import httpx

from ingest.gemini import create_genai_client, parse_live_set
from ingest.genres import fetch_artist_tags
from ingest.match_tracks import (
    AUTO_LINK_THRESHOLD,
    PROVISIONAL_THRESHOLD,
    match_youtube_spotify_tracks,
)
from ingest.parse_spotify import is_spotify_history_filename
from ingest.pipeline import run_ingest
from ingest.spotify_pipeline import run_spotify_ingest

from .artist_credits import collect_genre_lookup_artists
from .db import (
    available_modes,
    available_years,
    count_spotify_listens,
    count_youtube_listens,
    db_path,
    get_connection,
    init_db,
)
from .models import (
    DataStatusResponse,
    ImportResponse,
    MatchSummary,
    MissingTracklistSet,
    Mode,
    PasteTracklistRequest,
    PasteTracklistResponse,
    WrappedResponse,
)
from .stats import build_wrapped

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

MAX_UPLOAD_BYTES = 50 * 1024 * 1024        # 50 MB raw upload cap
MAX_EXTRACTED_BYTES = 150 * 1024 * 1024    # 150 MB uncompressed ZIP extraction cap
_UPLOAD_CHUNK_BYTES = 1024 * 1024          # 1 MB upload read chunk
_ZIP_CHUNK_BYTES = 64 * 1024               # 64 KB ZIP stream chunk
_ALLOWED_UPLOAD_EXTS = frozenset({".json", ".zip"})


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
    allow_methods=["GET", "POST"],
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


def _safe_scalar_int(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    try:
        row = conn.execute(sql, params).fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row[0] if row and row[0] is not None else 0)


def _safe_meta_value(conn: sqlite3.Connection, key: str) -> str | None:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return None
    if row and row["value"]:
        return str(row["value"])
    return None


def _validate_zip_member_path(member_name: str, dest_root: Path) -> Path:
    """Validate a ZIP member path against zip-slip traversal and return safe target path."""
    if not member_name or "\x00" in member_name:
        raise HTTPException(status_code=400, detail="ZIP archive contains an invalid path.")
    if member_name.startswith(("/", "\\")):
        raise HTTPException(
            status_code=400,
            detail="ZIP archive contains an unsafe absolute path.",
        )

    posix_parts = PurePosixPath(member_name).parts
    win_parts = PureWindowsPath(member_name).parts
    for parts in (posix_parts, win_parts):
        if any(part in ("..", "") for part in parts):
            raise HTTPException(
                status_code=400,
                detail="ZIP archive contains an unsafe path traversal entry.",
            )
    if win_parts and ":" in win_parts[0]:
        raise HTTPException(
            status_code=400,
            detail="ZIP archive contains an unsafe drive-prefixed path.",
        )

    rel_path = Path(*[p for p in PurePosixPath(member_name.replace("\\", "/")).parts if p != "."])
    target = (dest_root / rel_path).resolve()
    if not target.is_relative_to(dest_root):
        raise HTTPException(
            status_code=400,
            detail="ZIP archive entry escapes extraction directory.",
        )
    return target


def _safe_extract_matching_zip(
    zip_path: Path,
    dest_dir: Path,
    matcher: Callable[[str], bool],
    *,
    max_extracted_bytes: int = MAX_EXTRACTED_BYTES,
) -> list[Path]:
    """Safely extract matching files from a ZIP archive with zip-slip, symlink, and zip-bomb guards."""
    dest_root = dest_dir.resolve()
    extracted: list[Path] = []
    total_extracted = 0

    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="Invalid or corrupted ZIP archive.") from exc

    with zf:
        infos = zf.infolist()
        # Validate every member first so unsafe archives are always rejected even if non-matching
        safe_targets: list[tuple[zipfile.ZipInfo, Path]] = []
        for info in infos:
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise HTTPException(
                    status_code=400,
                    detail="ZIP archive contains an unsafe symlink entry.",
                )
            if info.is_dir():
                _validate_zip_member_path(info.filename.rstrip("/\\") or "dir", dest_root)
                continue
            target = _validate_zip_member_path(info.filename, dest_root)
            safe_targets.append((info, target))

        for info, target in safe_targets:
            rel_parts = target.relative_to(dest_root).parts
            if "__MACOSX" in rel_parts:
                continue
            basename = target.name
            if not matcher(basename):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                while True:
                    chunk = src.read(_ZIP_CHUNK_BYTES)
                    if not chunk:
                        break
                    total_extracted += len(chunk)
                    if total_extracted > max_extracted_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail="Extracted ZIP contents exceed maximum allowed size (150 MB).",
                        )
                    dst.write(chunk)
            extracted.append(target)

    return extracted


async def _save_upload_file(upload: UploadFile, dest_dir: Path) -> tuple[Path, str]:
    """Validate upload extension/size and write to a temporary file inside dest_dir."""
    filename = (upload.filename or "").strip()
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Please upload a .json or .zip file.",
        )

    dest_path = dest_dir / f"upload{ext}"
    total_bytes = 0
    try:
        with dest_path.open("wb") as out:
            while True:
                chunk = await upload.read(_UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Uploaded file exceeds maximum allowed size (50 MB).",
                    )
                out.write(chunk)
    finally:
        await upload.close()

    if total_bytes == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    return dest_path, ext


def _public_stats(stats: dict) -> dict:
    """Strip internal filesystem paths from ingest stats returned over HTTP."""
    return {k: v for k, v in stats.items() if k not in {"db", "input"}}


def _format_matches(match_stats: dict[str, int] | None) -> dict[str, int]:
    if not match_stats:
        return {"auto_linked": 0, "provisional": 0, "unmatched": 0}
    return {
        "auto_linked": int(match_stats.get("auto_linked", 0)),
        "provisional": int(match_stats.get("provisional", 0)),
        "unmatched": int(match_stats.get("unmatched", 0)),
    }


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
            "available_years": [],
        }
    try:
        listen_count = count_youtube_listens(conn)
        spotify_listen_count = count_spotify_listens(conn)
        modes = available_modes(conn)
        years = available_years(conn)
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
        "available_years": years,
    }


@app.get("/api/status", response_model=DataStatusResponse)
def data_status(
    conn: sqlite3.Connection | None = Depends(get_optional_db),
) -> DataStatusResponse:
    if conn is None:
        return DataStatusResponse(db_exists=False)
    try:
        youtube_listens = count_youtube_listens(conn)
        live_sets = _safe_scalar_int(
            conn, "SELECT COUNT(*) FROM videos WHERE classification = 'live_set'"
        )
        yt_music_songs = _safe_scalar_int(
            conn, "SELECT COUNT(*) FROM videos WHERE classification = 'yt_music'"
        )
        spotify_listens = count_spotify_listens(conn)
        spotify_tracks = _safe_scalar_int(conn, "SELECT COUNT(*) FROM spotify_tracks")
        matched_recordings = _safe_scalar_int(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT recording_id
                FROM recording_links
                WHERE rejected = 0 AND (reviewed = 1 OR confidence >= ?)
                GROUP BY recording_id
                HAVING SUM(CASE WHEN source = 'youtube_track' THEN 1 ELSE 0 END) > 0
                   AND SUM(CASE WHEN source = 'spotify' THEN 1 ELSE 0 END) > 0
            )
            """,
            (AUTO_LINK_THRESHOLD,),
        )
        provisional_matches = _safe_scalar_int(
            conn,
            """
            SELECT COUNT(*)
            FROM recording_links
            WHERE source = 'youtube_track'
              AND reviewed = 0
              AND rejected = 0
              AND confidence >= ?
              AND confidence < ?
            """,
            (PROVISIONAL_THRESHOLD, AUTO_LINK_THRESHOLD),
        )
        modes = available_modes(conn)
        years = available_years(conn)
        last_ingest_at = _safe_meta_value(conn, "last_ingest_at")
        last_spotify_ingest_at = _safe_meta_value(conn, "last_spotify_ingest_at")
    except sqlite3.Error as exc:
        logger.exception("Database error in /api/status (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc

    return DataStatusResponse(
        db_exists=True,
        youtube_listens=youtube_listens,
        live_sets=live_sets,
        yt_music_songs=yt_music_songs,
        spotify_listens=spotify_listens,
        spotify_tracks=spotify_tracks,
        matched_recordings=matched_recordings,
        provisional_matches=provisional_matches,
        available_modes=modes,
        available_years=years,
        last_ingest_at=last_ingest_at,
        last_spotify_ingest_at=last_spotify_ingest_at,
    )


@app.get("/api/wrapped", response_model=WrappedResponse)
def wrapped(
    mode: Mode = Query(
        default="live_sets",
        description=(
            "live_sets = YouTube Live Sets Only; "
            "combined = Live Sets + Songs (yt_music); "
            "spotify = Spotify privacy export only; "
            "all = Unified YouTube + Spotify (EDM-safe canonical song merge)"
        ),
    ),
    year: int | None = Query(
        default=None,
        ge=2000,
        le=2100,
        description="Optional 4-digit year filter (e.g. 2025 or 2026)",
    ),
    include_featured: bool = Query(
        default=False,
        description=(
            "When false (default), count only primary artists per track; "
            "when true, also include featured / secondary artists (e.g. ft. vocalists)."
        ),
    ),
    tz: str | None = Query(
        default=None,
        max_length=64,
        description="Optional IANA timezone (e.g. America/Los_Angeles) for listening rhythm buckets.",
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
        elif mode == "all":
            if yt_count == 0 and spotify_count == 0:
                raise HTTPException(
                    status_code=404,
                    detail="No listens in wrapped.db. Run: python -m ingest --fixture",
                )
        elif yt_count == 0:
            raise HTTPException(
                status_code=404,
                detail="No listens in wrapped.db. Run: python -m ingest --fixture",
            )
        return build_wrapped(
            conn,
            mode,
            year=year,
            include_featured=include_featured,
            tz_name=tz,
        )
    except sqlite3.Error as exc:
        logger.exception("Database error in /api/wrapped (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc


def _run_spotify_upload_ingest(
    saved_path: Path,
    ext: str,
    extract_dir: Path,
    target_db: Path,
    year: int,
    offline: bool,
) -> tuple[dict, dict[str, int]]:
    if ext == ".zip":
        matched_files = _safe_extract_matching_zip(
            saved_path,
            extract_dir,
            is_spotify_history_filename,
        )
        if not matched_files:
            raise HTTPException(
                status_code=400,
                detail=(
                    "No Spotify streaming history JSON files found in ZIP archive "
                    "(expected Streaming_History_Audio_*.json, StreamingHistory*.json, or endsong*.json)."
                ),
            )
        ingest_input = extract_dir
    else:
        ingest_input = saved_path

    effective_offline = offline or not bool((os.getenv("GEMINI_API_KEY") or "").strip())
    try:
        stats = run_spotify_ingest(
            input_path=ingest_input,
            db_path=target_db,
            year=year,
            offline=effective_offline,
            use_fixture=False,
        )
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid Spotify streaming history export: {exc}",
        ) from exc

    with get_connection(target_db) as conn:
        yt_track_count = _safe_scalar_int(conn, "SELECT COUNT(*) FROM tracks")

    match_stats = (
        match_youtube_spotify_tracks(db_path=target_db)
        if yt_track_count > 0
        else None
    )
    return _public_stats(stats), _format_matches(match_stats)


def _run_youtube_upload_ingest(
    saved_path: Path,
    ext: str,
    extract_dir: Path,
    target_db: Path,
    year: int,
    offline: bool,
) -> tuple[dict, dict[str, int]]:
    if ext == ".zip":
        matched_files = _safe_extract_matching_zip(
            saved_path,
            extract_dir,
            lambda name: name.lower() == "watch-history.json",
        )
        if not matched_files:
            raise HTTPException(
                status_code=400,
                detail="No watch-history.json found in ZIP archive.",
            )
        history_file = matched_files[0]
    else:
        history_file = saved_path

    effective_offline = offline or not bool((os.getenv("YOUTUBE_API_KEY") or "").strip())
    try:
        stats = run_ingest(
            input_path=history_file,
            db_path=target_db,
            year=year,
            offline=effective_offline,
            use_fixture=False,
        )
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid YouTube Takeout watch-history export: {exc}",
        ) from exc

    with get_connection(target_db) as conn:
        sp_track_count = _safe_scalar_int(conn, "SELECT COUNT(*) FROM spotify_tracks")

    match_stats = (
        match_youtube_spotify_tracks(db_path=target_db)
        if sp_track_count > 0
        else None
    )
    return _public_stats(stats), _format_matches(match_stats)


@app.post("/api/import/spotify", response_model=ImportResponse)
async def import_spotify(
    file: UploadFile = File(...),
    year: int = Form(default=2026, ge=2000, le=2100),
    offline: bool = Form(default=False),
) -> ImportResponse:
    target = db_path()
    with tempfile.TemporaryDirectory(prefix="wrapped-spotify-import-") as tmp:
        tmp_root = Path(tmp)
        saved_path, ext = await _save_upload_file(file, tmp_root)
        extract_dir = tmp_root / "extracted"
        extract_dir.mkdir(exist_ok=True)
        stats, matches = await run_in_threadpool(
            _run_spotify_upload_ingest,
            saved_path,
            ext,
            extract_dir,
            target,
            year,
            offline,
        )

    return ImportResponse(
        ok=True,
        source="spotify",
        year=year,
        stats=stats,
        matches=MatchSummary(**matches),
    )


@app.post("/api/import/youtube", response_model=ImportResponse)
async def import_youtube(
    file: UploadFile = File(...),
    year: int = Form(default=2026, ge=2000, le=2100),
    offline: bool = Form(default=False),
) -> ImportResponse:
    target = db_path()
    with tempfile.TemporaryDirectory(prefix="wrapped-youtube-import-") as tmp:
        tmp_root = Path(tmp)
        saved_path, ext = await _save_upload_file(file, tmp_root)
        extract_dir = tmp_root / "extracted"
        extract_dir.mkdir(exist_ok=True)
        stats, matches = await run_in_threadpool(
            _run_youtube_upload_ingest,
            saved_path,
            ext,
            extract_dir,
            target,
            year,
            offline,
        )

    return ImportResponse(
        ok=True,
        source="youtube",
        year=year,
        stats=stats,
        matches=MatchSummary(**matches),
    )


@app.get("/api/sets/missing-tracklists", response_model=list[MissingTracklistSet])
def missing_tracklists(
    conn: sqlite3.Connection | None = Depends(get_optional_db),
) -> list[MissingTracklistSet]:
    if conn is None:
        return []
    from app.db import expected_min_tracks

    try:
        rows = conn.execute(
            """
            SELECT
                v.video_id,
                v.title,
                v.channel_title,
                v.duration_seconds,
                (SELECT COUNT(*) FROM tracks t WHERE t.video_id = v.video_id) AS track_count,
                COUNT(l.id) AS listen_count,
                COALESCE(SUM(l.estimated_seconds), 0) AS total_seconds
            FROM videos v
            LEFT JOIN listens l ON l.video_id = v.video_id
            WHERE v.classification = 'live_set'
            GROUP BY v.video_id, v.title, v.channel_title, v.duration_seconds
            ORDER BY listen_count DESC, total_seconds DESC, v.title ASC
            """
        ).fetchall()
    except sqlite3.Error as exc:
        logger.exception(
            "Database error in /api/sets/missing-tracklists (%s): %s",
            type(exc).__name__,
            exc,
        )
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc

    results: list[MissingTracklistSet] = []
    for row in rows:
        tc = int(row["track_count"] or 0)
        expected = expected_min_tracks(row["duration_seconds"])
        if tc >= expected:
            continue
        results.append(
            MissingTracklistSet(
                video_id=row["video_id"],
                title=row["title"] or "",
                channel_title=row["channel_title"],
                listen_count=int(row["listen_count"] or 0),
                total_seconds=int(row["total_seconds"] or 0),
                track_count=tc,
                expected_min_tracks=expected,
            )
        )
    return results


def _enrich_pasted_track_genres(
    target: Path,
    raw_artists: list[str],
    *,
    gemini_key: str,
) -> int:
    """Lookup genres for newly discovered split solo/duo artists, reusing DB caches."""
    with get_connection(target) as conn:
        known_genre_artists = {
            (r["artist"] or "").strip().lower()
            for r in conn.execute("SELECT DISTINCT artist FROM genres")
            if r["artist"]
        }
        negative_cached_artists = {
            (r["artist_key"] or "").strip().lower()
            for r in conn.execute("SELECT artist_key FROM artist_genre_lookups")
            if r["artist_key"]
        }

    pending_artists = collect_genre_lookup_artists(
        raw_artists,
        known_genre_artists | negative_cached_artists,
    )
    if not pending_artists:
        return 0

    genai_client = None
    try:
        genai_client = create_genai_client(gemini_key)
    except Exception as exc:
        logger.warning(
            "Failed to initialize Gemini client for pasted-tracklist genres (%s: %s)",
            type(exc).__name__,
            exc,
        )

    genres_written = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    with httpx.Client(timeout=30.0) as http_client:
        for artist in pending_artists:
            artist_key = artist.strip().lower()
            lookup_status: dict[str, bool] = {"ok": True}
            tags = fetch_artist_tags(
                artist,
                client=http_client,
                gemini_api_key=gemini_key,
                use_gemini=True,
                gemini_client=genai_client,
                status=lookup_status,
            )
            if not tags:
                if lookup_status.get("ok"):
                    with get_connection(target) as conn:
                        conn.execute(
                            """
                            INSERT INTO artist_genre_lookups (artist_key, looked_up_at)
                            VALUES (?, ?)
                            ON CONFLICT(artist_key) DO UPDATE SET
                                looked_up_at=excluded.looked_up_at
                            """,
                            (artist_key, now_iso),
                        )
                continue

            with get_connection(target) as conn:
                conn.execute(
                    "DELETE FROM artist_genre_lookups WHERE artist_key = ?",
                    (artist_key,),
                )
                for tag, weight in tags[:8]:
                    conn.execute(
                        """
                        INSERT INTO genres (artist, track_title, tag, weight)
                        VALUES (?, '', ?, ?)
                        ON CONFLICT(artist, track_title, tag) DO UPDATE SET
                            weight=excluded.weight
                        """,
                        (artist, tag, weight),
                    )
                    genres_written += 1

    return genres_written


def _save_pasted_tracklist(
    target: Path,
    video_id: str,
    tracklist_text: str,
    *,
    use_gemini: bool,
) -> PasteTracklistResponse:
    cleaned_text = tracklist_text.strip()
    if not cleaned_text:
        raise HTTPException(
            status_code=400,
            detail="Tracklist text must not be empty.",
        )

    if not target.exists():
        raise HTTPException(
            status_code=404,
            detail="wrapped.db not found. Run ingest first (see README).",
        )

    init_db(target)
    with get_connection(target) as conn:
        video_row = conn.execute(
            """
            SELECT video_id, title, description, event_name, performing_djs_json
            FROM videos
            WHERE video_id = ?
            """,
            (video_id,),
        ).fetchone()

    if video_row is None:
        raise HTTPException(
            status_code=404,
            detail=f"Video not found: {video_id}",
        )

    gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    should_use_gemini = bool(use_gemini and gemini_key)

    parsed = parse_live_set(
        title=video_row["title"] or "",
        description=video_row["description"] or "",
        timestamp_text=cleaned_text,
        api_key=gemini_key if should_use_gemini else None,
        use_gemini=should_use_gemini,
        video_id=video_id,
    )
    parsed_tracks = parsed.get("tracks") or []
    if not parsed_tracks:
        raise HTTPException(
            status_code=400,
            detail="Could not parse any tracks from the provided tracklist text.",
        )

    existing_djs: list[str] = []
    raw_existing_djs = video_row["performing_djs_json"]
    if raw_existing_djs:
        try:
            loaded = json.loads(raw_existing_djs)
            if isinstance(loaded, list):
                existing_djs = [str(d).strip() for d in loaded if str(d).strip()]
        except json.JSONDecodeError:
            existing_djs = []

    parsed_djs = [
        d.strip()
        for d in (parsed.get("performing_djs") or [])
        if isinstance(d, str) and d.strip()
    ]
    has_meaningful_parsed_djs = bool(parsed_djs) and not (
        len(parsed_djs) == 1 and parsed_djs[0].lower() == "unknown"
    )
    final_djs = parsed_djs if has_meaningful_parsed_djs else existing_djs

    parsed_event = (parsed.get("event_name") or "").strip()
    final_event_name = parsed_event or video_row["event_name"]
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_connection(target) as conn:
        conn.execute("DELETE FROM tracks WHERE video_id = ?", (video_id,))
        for track in parsed_tracks:
            conn.execute(
                """
                INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(video_id, start_seconds, artist, title) DO UPDATE SET
                    remix_artist=excluded.remix_artist
                """,
                (
                    video_id,
                    int(track.get("start_seconds") or 0),
                    (track.get("artist") or "Unknown").strip(),
                    (track.get("title") or "Unknown").strip(),
                    track.get("remix_artist"),
                ),
            )
        tracks_saved = _safe_scalar_int(
            conn,
            "SELECT COUNT(*) FROM tracks WHERE video_id = ?",
            (video_id,),
        )
        conn.execute(
            """
            UPDATE videos
            SET performing_djs_json = ?,
                event_name = ?,
                gemini_fetched = 1,
                enriched_at = ?
            WHERE video_id = ?
            """,
            (
                json.dumps(final_djs),
                final_event_name,
                now_iso,
                video_id,
            ),
        )
        has_spotify_listens = count_spotify_listens(conn) > 0

    genres_written = 0
    if should_use_gemini:
        raw_artists = [
            (track.get("artist") or "").strip()
            for track in parsed_tracks
            if (track.get("artist") or "").strip()
        ]
        genres_written = _enrich_pasted_track_genres(
            target,
            raw_artists,
            gemini_key=gemini_key,
        )

    if has_spotify_listens:
        match_youtube_spotify_tracks(db_path=target)

    return PasteTracklistResponse(
        ok=True,
        video_id=video_id,
        tracks_saved=tracks_saved,
        performing_djs=final_djs,
        genres_written=genres_written,
    )


@app.post("/api/sets/{video_id}/tracklist", response_model=PasteTracklistResponse)
async def paste_set_tracklist(
    video_id: str,
    payload: PasteTracklistRequest,
) -> PasteTracklistResponse:
    target = db_path()
    try:
        return await run_in_threadpool(
            _save_pasted_tracklist,
            target,
            video_id,
            payload.tracklist_text,
            use_gemini=payload.use_gemini,
        )
    except sqlite3.Error as exc:
        logger.exception(
            "Database error in POST /api/sets/%s/tracklist (%s): %s",
            video_id,
            type(exc).__name__,
            exc,
        )
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable.",
        ) from exc
