"""End-to-end ingest: Takeout → enrich → SQLite."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.db import get_connection, init_db
from ingest.classify import classify_video
from ingest.gemini import create_genai_client, fetch_grounded_tracklist, parse_live_set
from ingest.genres import fetch_artist_tags, normalize_tags
from ingest.parse_history import load_watch_history, resolve_listen_seconds
from ingest.youtube import fetch_top_comments, fetch_videos, pick_timestamp_source

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = REPO_ROOT / "data" / "watch-history.json"
FIXTURE_HISTORY = REPO_ROOT / "data" / "fixtures" / "watch-history.json"
FIXTURE_ENRICHMENT = REPO_ROOT / "data" / "fixtures" / "enrichment.json"

_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_channel_artist(channel_title: str | None) -> str:
    cleaned = _TOPIC_SUFFIX_RE.sub("", (channel_title or "").strip()).strip()
    return cleaned or "Unknown"


def _is_yt_music_hint(header: str | None, title_url: str | None) -> bool:
    if (header or "").strip().lower() == "youtube music":
        return True
    if title_url:
        host = (urlparse(title_url.strip()).hostname or "").lower().rstrip(".")
        if host == "music.youtube.com":
            return True
    return False


def resolve_watch_history_path(input_path: Path | None = None) -> Path:
    """Resolve Takeout watch-history.json path: explicit arg → WATCH_HISTORY_PATH → default."""
    if input_path is not None:
        return input_path
    env_override = (os.getenv("WATCH_HISTORY_PATH") or "").strip()
    if env_override:
        candidate = Path(env_override).expanduser()
        if not candidate.is_absolute() and not candidate.exists():
            repo_candidate = REPO_ROOT / candidate
            if repo_candidate.exists():
                return repo_candidate
        return candidate
    return DEFAULT_INPUT


def load_enrichment_fixture(path: Path = FIXTURE_ENRICHMENT) -> dict[str, Any]:
    if not path.exists():
        return {"videos": {}, "comments": {}, "genres": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def run_ingest(
    *,
    input_path: Path | None = None,
    db_path: Path | None = None,
    year: int = 2026,
    offline: bool = False,
    use_fixture: bool = False,
    reclassify: bool = False,
    reparse_sets: bool = False,
    web_tracklists: bool = False,
) -> dict[str, Any]:
    """
    Ingest watch history and enrich into wrapped.db.

    - use_fixture: load data/fixtures/watch-history.json (+ enrichment.json)
    - offline: never call live APIs; use enrichment fixture / heuristics
    - reclassify: backfill missing category_id / poisoned stubs (online),
      re-run classify_video across all DB videos, clean '- Topic' tracks, and
      deduplicate case-variant genres
    - reparse_sets: re-run Gemini tracklist parsing on live_set videos even if
      gemini_fetched=1 (preserving existing data on failure and cached genres)
    - web_tracklists: use Gemini Google Search grounding to find verified
      tracklists for live_set videos that currently have 0 tracks
    """
    history_path: Path | None
    if use_fixture:
        history_path = FIXTURE_HISTORY
    elif input_path is not None:
        history_path = input_path
    else:
        env_override = (os.getenv("WATCH_HISTORY_PATH") or "").strip()
        if env_override:
            history_path = resolve_watch_history_path(None)
        elif DEFAULT_INPUT.exists():
            history_path = DEFAULT_INPUT
        elif reclassify or reparse_sets or web_tracklists:
            # Maintenance mode against an existing DB without injecting fixtures
            history_path = None
        else:
            history_path = FIXTURE_HISTORY

    if history_path is not None and not history_path.exists():
        raise FileNotFoundError(
            f"Watch history not found at {history_path}. "
            "Drop Google Takeout watch-history.json at data/watch-history.json "
            "or pass --input / set WATCH_HISTORY_PATH / run with --fixture."
        )

    youtube_key = os.getenv("YOUTUBE_API_KEY") or ""
    gemini_key = os.getenv("GEMINI_API_KEY") or ""
    if not offline and not use_fixture and not youtube_key:
        logger.warning(
            "YOUTUBE_API_KEY is not set; forcing offline=True "
            "(skipping live YouTube, Gemini, and MusicBrainz API calls)."
        )
        offline = True
    else:
        offline = offline or use_fixture

    enrichment = (
        load_enrichment_fixture()
        if (offline or use_fixture)
        else {"videos": {}, "comments": {}, "genres": {}}
    )
    fixture_videos: dict[str, Any] = enrichment.get("videos") or {}
    fixture_comments: dict[str, list[str]] = enrichment.get("comments") or {}
    fixture_genres: dict[str, list[dict[str, Any]]] = enrichment.get("genres") or {}

    entries = load_watch_history(history_path, year=year) if history_path is not None else []
    unique_ids = sorted({e.video_id for e in entries})

    # Header / URL hints from history: preserve YouTube Music metadata if ANY
    # watch entry for a video_id came from YouTube Music / music.youtube.com.
    history_meta: dict[str, dict[str, str]] = {}
    for e in entries:
        existing = history_meta.get(e.video_id)
        if existing is None:
            history_meta[e.video_id] = {
                "header": e.header,
                "title_url": e.title_url,
                "title": e.title,
            }
        elif _is_yt_music_hint(e.header, e.title_url) and not _is_yt_music_hint(
            existing["header"], existing["title_url"]
        ):
            history_meta[e.video_id] = {
                "header": e.header,
                "title_url": e.title_url,
                "title": e.title or existing["title"],
            }

    target = init_db(db_path)

    # Preload existing videos in bulk (avoiding per-video SELECTs later)
    with get_connection(target) as conn:
        already_fetched: set[str] = set()
        existing_video_ids: set[str] = set()
        prior_classifications: dict[str, str] = {}
        reclassify_backfill_ids: list[str] = []
        for row in conn.execute(
            """
            SELECT video_id, youtube_fetched, category_id,
                   duration_seconds, channel_title, classification
            FROM videos
            """
        ):
            vid = row["video_id"]
            existing_video_ids.add(vid)
            prior_classifications[vid] = row["classification"]
            if row["youtube_fetched"] == 1:
                already_fetched.add(vid)
                if reclassify and (
                    row["category_id"] is None
                    or (
                        row["duration_seconds"] == 180
                        and row["channel_title"] == "Unknown"
                    )
                ):
                    reclassify_backfill_ids.append(vid)

    need_fetch_set: set[str] = {vid for vid in unique_ids if vid not in already_fetched}
    if reclassify and not offline:
        need_fetch_set.update(reclassify_backfill_ids)
        need_fetch_set.update(existing_video_ids - already_fetched)
    need_fetch = sorted(need_fetch_set)
    fetched: dict[str, dict[str, Any]] = {}
    fetched_from_youtube: set[str] = set()

    stats: dict[str, Any] = {
        "history_entries": len(entries),
        "unique_videos": len(unique_ids),
        "youtube_fetched": 0,
        "live_sets_parsed": 0,
        "web_tracklists_found": 0,
        "genres_written": 0,
        "listens_upserted": 0,
        "reclassified": 0,
        "topic_tracks_cleaned": 0,
        "genre_dups_removed": 0,
        "offline": offline,
        "year": year,
        "input": str(history_path) if history_path is not None else None,
        "db": str(target),
    }

    with ExitStack() as stack:
        http_client: httpx.Client | None = None
        genai_client: Any = None
        if not offline:
            http_client = stack.enter_context(httpx.Client(timeout=30.0))
            if gemini_key:
                try:
                    genai_client = create_genai_client(gemini_key)
                except Exception as exc:
                    logger.warning(
                        "Failed to initialize Gemini client (%s: %s); falling back to heuristics",
                        type(exc).__name__,
                        exc,
                    )

        if need_fetch:
            if offline:
                for vid in need_fetch:
                    if vid in fixture_videos:
                        fetched[vid] = fixture_videos[vid]
                    else:
                        meta = history_meta.get(vid, {})
                        fetched[vid] = {
                            "title": meta.get("title") or vid,
                            "description": "",
                            "channel_title": "Unknown",
                            "category_id": None,
                            "duration_seconds": 180,
                            "thumbnail_url": None,
                        }
            else:
                logger.info(
                    "Fetching YouTube metadata for %d video(s)...",
                    len(need_fetch),
                )
                api_fetched = fetch_videos(need_fetch, youtube_key, client=http_client)
                fetched_from_youtube = set(api_fetched.keys())
                fetched.update(api_fetched)
                # Fill gaps from fixture if any IDs missing from API (leave youtube_fetched=0)
                for vid in need_fetch:
                    if vid not in fetched and vid in fixture_videos:
                        fetched[vid] = fixture_videos[vid]

        # Phase 1: Commit videos, stubs, listens, and yt_music single-track rows
        # BEFORE any slow per-set or per-artist network I/O.
        with get_connection(target) as conn:
            for vid, data in fetched.items():
                meta = history_meta.get(vid, {})
                title = data.get("title") or meta.get("title") or vid
                description = data.get("description") or ""
                duration = data.get("duration_seconds")
                channel_title = data.get("channel_title")
                category_id = data.get("category_id")
                if category_id is not None:
                    category_id = str(category_id)
                classification = classify_video(
                    duration_seconds=duration,
                    title=title,
                    description=description,
                    header=meta.get("header"),
                    title_url=meta.get("title_url"),
                    category_id=category_id,
                    channel_title=channel_title,
                )
                yt_fetched_flag = 1 if vid in fetched_from_youtube else 0
                conn.execute(
                    """
                    INSERT INTO videos (
                        video_id, title, description, channel_title, category_id,
                        duration_seconds, thumbnail_url, classification,
                        youtube_fetched, enriched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                        title=excluded.title,
                        description=excluded.description,
                        channel_title=excluded.channel_title,
                        category_id=excluded.category_id,
                        duration_seconds=excluded.duration_seconds,
                        thumbnail_url=excluded.thumbnail_url,
                        classification=excluded.classification,
                        youtube_fetched=MAX(videos.youtube_fetched, excluded.youtube_fetched),
                        enriched_at=excluded.enriched_at
                    """,
                    (
                        vid,
                        title,
                        description,
                        channel_title,
                        category_id,
                        duration,
                        data.get("thumbnail_url"),
                        classification,
                        yt_fetched_flag,
                        _now(),
                    ),
                )
                existing_video_ids.add(vid)
                if yt_fetched_flag:
                    stats["youtube_fetched"] += 1

            # Ensure stub rows exist for listens even if missing from API/fixtures
            # (stubs stay youtube_fetched = 0 so a later online run fetches real metadata).
            for vid in unique_ids:
                if vid in existing_video_ids:
                    continue
                meta = history_meta.get(vid, {})
                stub = fixture_videos.get(vid) or {
                    "title": meta.get("title") or vid,
                    "description": "",
                    "channel_title": "Unknown",
                    "category_id": None,
                    "duration_seconds": 180,
                    "thumbnail_url": None,
                }
                category_id = stub.get("category_id")
                if category_id is not None:
                    category_id = str(category_id)
                classification = classify_video(
                    duration_seconds=stub.get("duration_seconds"),
                    title=stub.get("title") or vid,
                    description=stub.get("description") or "",
                    header=meta.get("header"),
                    title_url=meta.get("title_url"),
                    category_id=category_id,
                    channel_title=stub.get("channel_title"),
                )
                conn.execute(
                    """
                    INSERT INTO videos (
                        video_id, title, description, channel_title, category_id,
                        duration_seconds, thumbnail_url, classification,
                        youtube_fetched, enriched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        vid,
                        stub.get("title") or vid,
                        stub.get("description") or "",
                        stub.get("channel_title"),
                        category_id,
                        stub.get("duration_seconds"),
                        stub.get("thumbnail_url"),
                        classification,
                        _now(),
                    ),
                )
                existing_video_ids.add(vid)

            # Preload video durations in bulk to avoid N+1 SELECTs inside listens loop
            video_durations: dict[str, int | None] = {
                row["video_id"]: row["duration_seconds"]
                for row in conn.execute("SELECT video_id, duration_seconds FROM videos")
            }

            # Listens
            for e in entries:
                estimated = resolve_listen_seconds(e, video_durations.get(e.video_id))
                conn.execute(
                    """
                    INSERT INTO listens (video_id, listened_at, estimated_seconds, source_header)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(video_id, listened_at) DO UPDATE SET
                        estimated_seconds=excluded.estimated_seconds,
                        source_header=excluded.source_header
                    """,
                    (
                        e.video_id,
                        e.listened_at.isoformat(),
                        estimated,
                        e.header,
                    ),
                )
                stats["listens_upserted"] += 1

            if reclassify:
                # Build best source_header per video from existing listens
                db_headers: dict[str, str] = {}
                for lr in conn.execute(
                    """
                    SELECT video_id, source_header
                    FROM listens
                    WHERE source_header IS NOT NULL
                    """
                ):
                    vid_l = lr["video_id"]
                    hdr = lr["source_header"]
                    if not hdr:
                        continue
                    existing_hdr = db_headers.get(vid_l)
                    if existing_hdr is None or (
                        _is_yt_music_hint(hdr, None)
                        and not _is_yt_music_hint(existing_hdr, None)
                    ):
                        db_headers[vid_l] = hdr

                all_videos = conn.execute(
                    """
                    SELECT video_id, title, description, channel_title,
                           category_id, duration_seconds, classification
                    FROM videos
                    ORDER BY video_id
                    """
                ).fetchall()

                for vrow in all_videos:
                    vid = vrow["video_id"]
                    meta = history_meta.get(vid, {})
                    header = meta.get("header")
                    title_url = meta.get("title_url")
                    db_hdr = db_headers.get(vid)
                    if db_hdr and (
                        not header
                        or (
                            _is_yt_music_hint(db_hdr, None)
                            and not _is_yt_music_hint(header, title_url)
                        )
                    ):
                        header = db_hdr

                    new_cls = classify_video(
                        duration_seconds=vrow["duration_seconds"],
                        title=vrow["title"] or "",
                        description=vrow["description"] or "",
                        header=header,
                        title_url=title_url,
                        category_id=vrow["category_id"],
                        channel_title=vrow["channel_title"],
                    )
                    current_cls = vrow["classification"]
                    prev_cls = prior_classifications.get(vid, current_cls)

                    if current_cls != new_cls:
                        conn.execute(
                            "UPDATE videos SET classification = ? WHERE video_id = ?",
                            (new_cls, vid),
                        )

                    if prev_cls != new_cls:
                        stats["reclassified"] += 1
                        if prev_cls == "live_set" and new_cls != "live_set":
                            conn.execute(
                                "DELETE FROM tracks WHERE video_id = ?",
                                (vid,),
                            )
                            conn.execute(
                                """
                                UPDATE videos
                                SET gemini_fetched = 0,
                                    performing_djs_json = NULL,
                                    event_name = NULL
                                WHERE video_id = ?
                                """,
                                (vid,),
                            )
                        elif prev_cls == "yt_music" and new_cls != "yt_music":
                            conn.execute(
                                "DELETE FROM tracks WHERE video_id = ?",
                                (vid,),
                            )

                # Clean trailing " - Topic" on pre-existing yt_music rows in tracks
                topic_rows = conn.execute(
                    """
                    SELECT t.id, t.video_id, t.start_seconds, t.artist, t.title
                    FROM tracks t
                    JOIN videos v ON v.video_id = t.video_id
                    WHERE v.classification = 'yt_music'
                    ORDER BY t.id
                    """
                ).fetchall()
                for trow in topic_rows:
                    raw_artist = trow["artist"] or ""
                    if not _TOPIC_SUFFIX_RE.search(raw_artist):
                        continue
                    cleaned_artist = _clean_channel_artist(raw_artist)
                    if cleaned_artist == raw_artist:
                        continue
                    existing_clean = conn.execute(
                        """
                        SELECT id FROM tracks
                        WHERE video_id = ? AND start_seconds = ? AND artist = ? AND title = ?
                        """,
                        (
                            trow["video_id"],
                            trow["start_seconds"],
                            cleaned_artist,
                            trow["title"],
                        ),
                    ).fetchone()
                    if existing_clean is not None:
                        conn.execute("DELETE FROM tracks WHERE id = ?", (trow["id"],))
                    else:
                        conn.execute(
                            "UPDATE tracks SET artist = ? WHERE id = ?",
                            (cleaned_artist, trow["id"]),
                        )
                    stats["topic_tracks_cleaned"] += 1

                # Deduplicate pre-M2 case-variant rows in genres, keeping highest weight
                seen_genre_keys: set[tuple[str, str, str]] = set()
                dup_genre_ids: list[int] = []
                for grow in conn.execute(
                    """
                    SELECT id, artist, COALESCE(track_title, '') AS track_title, tag, weight
                    FROM genres
                    ORDER BY weight DESC, id ASC
                    """
                ):
                    gkey = (
                        (grow["artist"] or "").strip().lower(),
                        (grow["track_title"] or ""),
                        (grow["tag"] or "").strip().lower(),
                    )
                    if gkey in seen_genre_keys:
                        dup_genre_ids.append(int(grow["id"]))
                    else:
                        seen_genre_keys.add(gkey)
                if dup_genre_ids:
                    conn.executemany(
                        "DELETE FROM genres WHERE id = ?",
                        [(gid,) for gid in dup_genre_ids],
                    )
                    stats["genre_dups_removed"] = len(dup_genre_ids)

            # Song-like (yt_music): treat as single-track rows for artist/song charts
            yt_rows = conn.execute(
                """
                SELECT video_id, title, channel_title FROM videos
                WHERE classification = 'yt_music'
                  AND NOT EXISTS (SELECT 1 FROM tracks t WHERE t.video_id = videos.video_id)
                """
            ).fetchall()
            for row in yt_rows:
                artist = _clean_channel_artist(row["channel_title"])
                # Prefer "Artist - Title" from video title when present
                title = row["title"] or "Unknown"
                if " - " in title:
                    left, right = title.split(" - ", 1)
                    artist, title = _clean_channel_artist(left), right.strip()
                conn.execute(
                    """
                    INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
                    VALUES (?, 0, ?, ?, NULL)
                    ON CONFLICT(video_id, start_seconds, artist, title) DO NOTHING
                    """,
                    (row["video_id"], artist, title),
                )

            from app.db import expected_min_tracks

            if reparse_sets:
                live_rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT video_id, title, description, channel_title, duration_seconds,
                               performing_djs_json, event_name, gemini_fetched,
                               (SELECT COUNT(*) FROM tracks t WHERE t.video_id = videos.video_id) AS existing_track_count
                        FROM videos
                        WHERE classification = 'live_set'
                        ORDER BY video_id
                        """
                    ).fetchall()
                ]
            elif web_tracklists:
                all_live_rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT video_id, title, description, channel_title, duration_seconds,
                               performing_djs_json, event_name, gemini_fetched,
                               (SELECT COUNT(*) FROM tracks t WHERE t.video_id = videos.video_id) AS existing_track_count
                        FROM videos
                        WHERE classification = 'live_set'
                        ORDER BY video_id
                        """
                    ).fetchall()
                ]
                live_rows = [
                    r
                    for r in all_live_rows
                    if r["gemini_fetched"] == 0
                    or int(r["existing_track_count"] or 0)
                    < expected_min_tracks(r["duration_seconds"])
                ]
            else:
                live_rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT video_id, title, description, channel_title, duration_seconds,
                               performing_djs_json, event_name, gemini_fetched,
                               (SELECT COUNT(*) FROM tracks t WHERE t.video_id = videos.video_id) AS existing_track_count
                        FROM videos
                        WHERE classification = 'live_set' AND gemini_fetched = 0
                        ORDER BY video_id
                        """
                    ).fetchall()
                ]

        logger.info(
            "Phase 1 committed: %d listens across %d videos (%d live set(s) queued for parsing)",
            stats["listens_upserted"],
            stats["unique_videos"],
            len(live_rows),
        )

        # Preload comments cache in bulk before Phase 2
        cached_comments: dict[str, list[str]] = {}
        if not offline and live_rows:
            with get_connection(target) as conn:
                for r in conn.execute("SELECT video_id, comments_json FROM comments_cache"):
                    try:
                        cached_comments[r["video_id"]] = json.loads(r["comments_json"])
                    except json.JSONDecodeError:
                        continue

        # Phase 2: Per-live-set comment fetch + Gemini parse (each set commits independently)
        total_sets = len(live_rows)
        for idx, row in enumerate(live_rows, start=1):
            vid = row["video_id"]
            existing_track_count = int(row.get("existing_track_count") or 0)
            is_sparse_existing = (
                row["gemini_fetched"] == 1
                and not reparse_sets
                and existing_track_count < expected_min_tracks(row.get("duration_seconds"))
            )
            if row["gemini_fetched"] == 1 and (offline or not gemini_key):
                logger.warning(
                    "Skipping reparse of live_set %s (already gemini_fetched=1; requires online Gemini)",
                    vid,
                )
                continue

            logger.info(
                "[%d/%d] Parsing live set %s: %s",
                idx,
                total_sets,
                vid,
                (row["title"] or "")[:72],
            )

            comments: list[str] = []
            comments_ok = True
            if offline:
                comments = fixture_comments.get(vid) or []
            elif vid in cached_comments:
                comments = cached_comments[vid]
            else:
                try:
                    comments = fetch_top_comments(vid, youtube_key, client=http_client)
                except Exception as exc:
                    logger.warning(
                        "Failed to fetch YouTube comments for %s (not caching, %s: %s)",
                        vid,
                        type(exc).__name__,
                        exc,
                    )
                    comments = []
                    comments_ok = False
                else:
                    # Cache only verified comment responses (200 OK or 403 commentsDisabled)
                    cached_comments[vid] = comments
                    with get_connection(target) as conn:
                        conn.execute(
                            """
                            INSERT INTO comments_cache (video_id, comments_json, fetched_at)
                            VALUES (?, ?, ?)
                            ON CONFLICT(video_id) DO UPDATE SET
                                comments_json=excluded.comments_json,
                                fetched_at=excluded.fetched_at
                            """,
                            (vid, json.dumps(comments), _now()),
                        )

            # Prefer fixture-provided structured parse when running offline
            fixture_parse = (fixture_videos.get(vid) or {}).get("live_set_parse")
            used_web_tracklist = False
            if offline and fixture_parse:
                parsed = fixture_parse
                gemini_ok = False
            else:
                ts_source = pick_timestamp_source(row["description"] or "", comments)
                should_try_web = (
                    web_tracklists
                    and not offline
                    and bool(gemini_key)
                    and (not ts_source or is_sparse_existing)
                )
                if should_try_web:
                    logger.info(
                        "[%d/%d] Searching web for tracklist (%d existing): %s (%s)...",
                        idx,
                        total_sets,
                        existing_track_count,
                        (row["title"] or "")[:72],
                        vid,
                    )
                    grounded_text = fetch_grounded_tracklist(
                        title=row["title"] or "",
                        video_id=vid,
                        channel_title=row.get("channel_title"),
                        api_key=gemini_key,
                        client=genai_client,
                    )
                    if grounded_text:
                        ts_source = grounded_text
                        used_web_tracklist = True
                    elif row["gemini_fetched"] == 1 and not reparse_sets:
                        logger.info(
                            "[%d/%d] No web tracklist found for %s; preserving existing metadata/tracks",
                            idx,
                            total_sets,
                            vid,
                        )
                        continue

                parsed = parse_live_set(
                    title=row["title"] or "",
                    description=row["description"] or "",
                    timestamp_text=ts_source,
                    api_key=None if offline else (gemini_key or None),
                    use_gemini=not offline and bool(gemini_key),
                    client=None if offline else genai_client,
                    video_id=vid,
                )
                gemini_ok = (
                    bool(parsed.get("from_gemini")) and not offline and comments_ok
                )

            if row["gemini_fetched"] == 1 and not gemini_ok:
                logger.warning(
                    "Gemini reparse failed for live_set %s; preserving existing tracks and metadata",
                    vid,
                )
                continue

            parsed_tracks = parsed.get("tracks") or []
            if (
                is_sparse_existing
                and existing_track_count > 0
                and len(parsed_tracks) <= existing_track_count
            ):
                logger.info(
                    "[%d/%d] Web tracklist for %s had %d <= %d existing track(s); preserving existing tracklist",
                    idx,
                    total_sets,
                    vid,
                    len(parsed_tracks),
                    existing_track_count,
                )
                continue

            parsed_djs = parsed.get("performing_djs") or []
            if not parsed_djs and row["gemini_fetched"] == 1 and row.get("performing_djs_json"):
                djs_json_to_save = row["performing_djs_json"]
            else:
                djs_json_to_save = json.dumps(parsed_djs)

            parsed_event = (parsed.get("event_name") or "").strip()
            if not parsed_event and row["gemini_fetched"] == 1 and row.get("event_name"):
                event_name_to_save = row["event_name"]
            else:
                event_name_to_save = parsed_event or row["title"]

            with get_connection(target) as conn:
                conn.execute(
                    """
                    UPDATE videos SET
                        performing_djs_json = ?,
                        event_name = ?,
                        gemini_fetched = MAX(gemini_fetched, ?),
                        enriched_at = ?
                    WHERE video_id = ?
                    """,
                    (
                        djs_json_to_save,
                        event_name_to_save,
                        1 if gemini_ok else 0,
                        _now(),
                        vid,
                    ),
                )
                if gemini_ok:
                    # Replace prior offline/heuristic/sparse tracks with authoritative Gemini parse
                    conn.execute("DELETE FROM tracks WHERE video_id = ?", (vid,))
                for track in parsed_tracks:
                    conn.execute(
                        """
                        INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(video_id, start_seconds, artist, title) DO UPDATE SET
                            remix_artist=excluded.remix_artist
                        """,
                        (
                            vid,
                            int(track.get("start_seconds") or 0),
                            (track.get("artist") or "Unknown").strip(),
                            (track.get("title") or "Unknown").strip(),
                            track.get("remix_artist"),
                        ),
                    )
            stats["live_sets_parsed"] += 1
            if used_web_tracklist and parsed_tracks:
                stats["web_tracklists_found"] += 1
            logger.info(
                "[%d/%d] Saved %s: %d track(s), DJs=%s",
                idx,
                total_sets,
                vid,
                len(parsed_tracks),
                ", ".join(parsed_djs) or "none",
            )

        # Phase 3: Genres (MusicBrainz → Gemini allowlist → fixture);
        # preload existing genre artists + negative-cached artists in bulk;
        # each artist commits independently so partial progress survives interruptions.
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
            skip_artist_keys = known_genre_artists | negative_cached_artists
            raw_artists = [
                r["artist"]
                for r in conn.execute(
                    """
                    SELECT DISTINCT artist
                    FROM tracks
                    WHERE artist IS NOT NULL AND artist != ''
                    ORDER BY artist
                    """
                ).fetchall()
            ]

        from app.artist_credits import collect_genre_lookup_artists

        pending_artists = collect_genre_lookup_artists(raw_artists, skip_artist_keys)

        total_artists = len(pending_artists)
        if total_artists:
            logger.info(
                "Phase 3: looking up genres for %d unique artist(s) (from %d raw track credits)...",
                total_artists,
                len(raw_artists),
            )

        for idx, artist in enumerate(pending_artists, start=1):
            artist_key = artist.strip().lower()
            tags: list[tuple[str, float]] = []
            lookup_status: dict[str, bool] = {"ok": True}
            if offline:
                raw = fixture_genres.get(artist) or fixture_genres.get(artist_key) or []
                tags = normalize_tags([(t["tag"], float(t.get("weight", 1))) for t in raw])
            else:
                tags = fetch_artist_tags(
                    artist,
                    client=http_client,
                    gemini_api_key=gemini_key or None,
                    use_gemini=bool(gemini_key),
                    gemini_client=genai_client,
                    status=lookup_status,
                )
                if not tags:
                    raw = (
                        fixture_genres.get(artist)
                        or fixture_genres.get(artist_key)
                        or []
                    )
                    if raw:
                        tags = normalize_tags(
                            [(t["tag"], float(t.get("weight", 1))) for t in raw]
                        )

            if not tags:
                # Only negative-cache when an online lookup genuinely succeeded with 0 tags
                if not offline and lookup_status.get("ok"):
                    with get_connection(target) as conn:
                        conn.execute(
                            """
                            INSERT INTO artist_genre_lookups (artist_key, looked_up_at)
                            VALUES (?, ?)
                            ON CONFLICT(artist_key) DO UPDATE SET
                                looked_up_at=excluded.looked_up_at
                            """,
                            (artist_key, _now()),
                        )
                logger.info(
                    "[%d/%d] Genre lookup: %s -> no tags",
                    idx,
                    total_artists,
                    artist,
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
                    stats["genres_written"] += 1
            logger.info(
                "[%d/%d] Genre lookup: %s -> %s",
                idx,
                total_artists,
                artist,
                ", ".join(tag for tag, _ in tags[:5]),
            )

    # Phase 4: Record last ingest timestamp and wrapped year
    with get_connection(target) as conn:
        conn.execute(
            """
            INSERT INTO meta (key, value) VALUES ('last_ingest_at', ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (_now(),),
        )
        if history_path is not None:
            conn.execute(
                """
                INSERT INTO meta (key, value) VALUES ('wrapped_year', ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (str(year),),
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO meta (key, value) VALUES ('wrapped_year', ?)
                """,
                (str(year),),
            )

    return stats
