"""Aggregate wrapped stats from SQLite, filtered by listening mode."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict

from ingest.gemini import clean_dj_name

from .artist_credits import (
    canonical_artist_key,
    clean_artist_credit_display,
    is_placeholder_name as _is_placeholder_name,
    split_artist_credits,
    split_primary_and_featured_artists,
)
from .models import (
    ArtistHighlight,
    GenreSlice,
    Mode,
    SongVersion,
    SummaryStats,
    TopArtist,
    TopDJ,
    TopFestival,
    TopSet,
    TopSong,
    WrappedResponse,
)
from .story_metrics import (
    build_listening_timeline,
    extract_event_year,
    normalize_festival_name,
)

DEFAULT_WRAPPED_YEAR = 2026
TOP_LIST_LIMIT = 20
ARTIST_HIGHLIGHT_LIMIT = 5
GENRE_TOP_ARTISTS_LIMIT = 4

# Non-genre MusicBrainz / Last.fm meta-tags to drop before aggregation.
EXCLUDED_GENRE_TAGS: frozenset[str] = frozenset(
    {"special purpose artist", "seen live", "unknown", "music", "various artists"}
)

# Broad umbrella genres dropped (0x) whenever an artist has specific subgenres,
# while remaining 1.0x for artists who ONLY carry broad umbrella tags.
UMBRELLA_GENRES: frozenset[str] = frozenset(
    {
        "Electronic",
        "Dance",
        "EDM",
        "Club",
        "House",
        "Pop",
        "Dance-Pop",
        "Electropop",
        "Bass",
        "Electro",
    }
)
UMBRELLA_GENRE_FACTOR = 0.0
_UMBRELLA_GENRES_LOWER: frozenset[str] = frozenset(g.lower() for g in UMBRELLA_GENRES)

# Non-EDM crossover genres down-weighted when an artist also has explicit EDM subgenres.
CROSSOVER_NON_EDM_GENRES: frozenset[str] = frozenset(
    {
        "Indie",
        "Rock",
        "Hip-Hop",
        "Hip Hop",
        "Rap",
        "R&B",
        "RnB",
        "Alternative",
        "Pop Rock",
        "Indie Pop",
        "Indie Rock",
        "Folk",
        "Singer-Songwriter",
        "Soul",
        "Funk",
        "Disco",
    }
)
CROSSOVER_GENRE_FACTOR = 0.15
_CROSSOVER_GENRES_LOWER: frozenset[str] = frozenset(
    g.lower() for g in CROSSOVER_NON_EDM_GENRES
)
_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)
_VERSION_PAREN_RE = re.compile(
    r"\s*[\(\[]"
    r"(?:"
    r"acapp?ella|original\s+mix|radio\s+edit|extended\s+mix|club\s+mix|"
    r"live(?:\s+edit)?|intro(?:\s+edit)?|outro(?:\s+edit)?|short\s+edit|"
    r"official\s+(?:music\s+)?video|official\s+audio|lyric\s+video|visualizer|"
    r"prod\.?\s+by\s+[^\)\]]+|"
    r"vip|remix|edit|bootleg|flip|mashup|rework|remake|"
    r"[^\)\]]+\s+(?:remix|edit|bootleg|flip|mashup|rework|remake|vip)"
    r")"
    r"[\)\]]",
    re.IGNORECASE,
)
_NEUTRAL_VERSION_PAREN_RE = re.compile(
    r"^(?:"
    r"acapp?ella|original\s+mix|radio\s+edit|extended\s+mix|club\s+mix|"
    r"live(?:\s+edit)?|intro(?:\s+edit)?|outro(?:\s+edit)?|short\s+edit|"
    r"official\s+(?:music\s+)?video|official\s+audio|lyric\s+video|visualizer|"
    r"prod\.?\s+by\s+.+"
    r")$",
    re.IGNORECASE,
)
_REMIX_LABEL_SUFFIX_RE = re.compile(
    r"\b(?:remix|edit|bootleg|flip|vip|rework|mashup|remake)\s*$",
    re.IGNORECASE,
)
_REMIX_STRIP_SUFFIX_RE = re.compile(
    r"\s+(?:remix|edit|bootleg|flip|rework|mashup|remake)\s*$",
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")


def _is_placeholder_song(data: dict) -> bool:
    """Return True when a song bucket is an unidentified placeholder like 'Artist - ID'."""
    return _is_placeholder_name(data.get("title")) or (
        _is_placeholder_name(data.get("artist"))
        and _is_placeholder_name(data.get("title"))
    )


def _credits_for_artist_agg(
    artist_raw: str | None, *, include_featured: bool
) -> list[str]:
    """Return non-placeholder artist credits for Top Artists / unique_artists."""
    primaries, featured = split_primary_and_featured_artists(artist_raw)
    selected = primaries + featured if include_featured else primaries
    return [credit for credit in selected if not _is_placeholder_name(credit)]


def _base_song_title_key(title: str | None) -> str:
    """Normalize a song title to group Original + Remix/VIP/Acappella/Edit versions together."""
    cleaned = _VERSION_PAREN_RE.sub("", (title or "").strip()).strip()
    cleaned = _WS_RE.sub(" ", cleaned).lower()
    return cleaned or (title or "").strip().lower()


def _extract_embedded_version(title: str | None) -> str | None:
    """Extract a non-neutral version tag like 'VIP' or 'Opera Edit' embedded in a title."""
    if not title:
        return None
    for match in _VERSION_PAREN_RE.finditer(title):
        inner = match.group(0).strip()[1:-1].strip()
        if not inner or _NEUTRAL_VERSION_PAREN_RE.match(inner):
            continue
        return inner
    return None


def _format_version_label(remix_artist: str | None) -> str:
    trimmed = (remix_artist or "").strip()
    if not trimmed:
        return "Original"
    if _REMIX_LABEL_SUFFIX_RE.search(trimmed):
        return trimmed
    return f"{trimmed} Remix"


def _remix_version_key(remix_artist: str | None) -> str:
    trimmed = (remix_artist or "").strip()
    if not trimmed:
        return "__original__"
    stripped = _REMIX_STRIP_SUFFIX_RE.sub("", trimmed).strip() or trimmed
    return canonical_artist_key(stripped) or stripped.lower()


def _cluster_song_buckets_by_title(
    rows: list[tuple[tuple, dict, set[str]]],
) -> list[list[tuple[tuple, dict]]]:
    """Cluster same-title song buckets whose artist sets overlap, attaching Unknown-artist rows.

    Handles reversed collaboration order (``Alesso & Calvin Harris`` vs ``Calvin Harris & Alesso``),
    mashup artist variations sharing a core producer, and ``Unknown`` artist rows matching a real
    credited song with the same base title.
    """
    credited: list[tuple[tuple, dict, set[str]]] = []
    uncredited: list[tuple[tuple, dict]] = []
    for bucket_key, data, artist_keys in rows:
        if artist_keys:
            credited.append((bucket_key, data, artist_keys))
        else:
            uncredited.append((bucket_key, data))

    if not credited:
        return [[(bk, d) for bk, d in uncredited]] if uncredited else []

    # Union-Find over credited entries sharing any canonical artist key
    parent = list(range(len(credited)))

    def _find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    owner_by_artist: dict[str, int] = {}
    for idx, (_, _, artist_keys) in enumerate(credited):
        for akey in artist_keys:
            prev = owner_by_artist.get(akey)
            if prev is None:
                owner_by_artist[akey] = idx
            else:
                _union(prev, idx)

    clusters_map: dict[int, list[tuple[tuple, dict]]] = defaultdict(list)
    for idx, (bk, data, _) in enumerate(credited):
        clusters_map[_find(idx)].append((bk, data))

    clusters = list(clusters_map.values())
    if uncredited:
        # Attach Unknown-artist rows to the highest-play real cluster for this exact base title
        top_cluster = max(
            clusters,
            key=lambda cl: sum(int(d["play_count"] or 0) for _, d in cl),
        )
        top_cluster.extend(uncredited)

    return clusters


def _build_grouped_top_songs(
    song_agg: dict[tuple, dict],
    *,
    is_all_mode: bool = False,
    default_badge: str | None = None,
    limit: int | None = TOP_LIST_LIMIT,
) -> tuple[list[TopSong], int]:
    """Group songs by base track across versions/remixes, promoting the most-played version as master.

    Returns ``(top_songs[:limit], unique_song_family_count)`` (or all sorted songs when ``limit`` is None).
    """
    by_ns_title: dict[tuple[str, str], list[tuple[tuple, dict, set[str]]]] = defaultdict(list)

    for bucket_key, data in song_agg.items():
        if _is_placeholder_song(data):
            continue

        base_title = _base_song_title_key(data["title"])
        # Preserve unlinked platform isolation in unified "all" mode so unapproved
        # Spotify <-> YouTube tracks never accidentally merge across platforms.
        if is_all_mode:
            ns = "linked" if bucket_key[0] == "recording" else str(bucket_key[0])
        else:
            ns = ""

        # Use all non-placeholder artist credits for overlap matching so reversed collabs
        # ("Alesso & Calvin Harris" vs "Calvin Harris & Alesso") and mashups collapse cleanly.
        artist_keys = {
            canonical_artist_key(c) or c.lower()
            for c in split_artist_credits(data["artist"])
            if not _is_placeholder_name(c)
        }
        by_ns_title[(ns, base_title)].append((bucket_key, data, artist_keys))

    all_clusters: list[list[tuple[tuple, dict]]] = []
    for rows in by_ns_title.values():
        all_clusters.extend(_cluster_song_buckets_by_title(rows))

    grouped_songs: list[TopSong] = []
    for cluster in all_clusters:
        version_map: dict[str, dict] = {}
        for _, data in cluster:
            remix_raw = (data.get("remix_artist") or "").strip() or None
            if remix_raw is None:
                remix_raw = _extract_embedded_version(data.get("title"))
            ver_key = _remix_version_key(remix_raw)

            ver_entry = version_map.setdefault(
                ver_key,
                {
                    "artist_counts": defaultdict(int),
                    "real_artist_counts": defaultdict(int),
                    "title_counts": defaultdict(int),
                    "remix_counts": defaultdict(int),
                    "play_count": 0,
                    "total_seconds": 0,
                    "sources": set(),
                },
            )
            plays = int(data["play_count"] or 0)
            secs = int(data["total_seconds"] or 0)
            ver_entry["play_count"] += plays
            ver_entry["total_seconds"] += secs
            ver_entry["artist_counts"][data["artist"]] += plays
            if not _is_placeholder_name(data["artist"]):
                ver_entry["real_artist_counts"][data["artist"]] += plays
            # Clean title for display when stripping version/neutral parens (e.g. (VIP), (Outro Edit), (Acappella))
            clean_title = data["title"]
            stripped_t = _VERSION_PAREN_RE.sub("", clean_title).strip()
            if stripped_t:
                clean_title = _WS_RE.sub(" ", stripped_t)
            ver_entry["title_counts"][clean_title] += plays
            if remix_raw:
                ver_entry["remix_counts"][remix_raw] += plays
            if "sources" in data:
                ver_entry["sources"].update(data["sources"])
            elif default_badge == "spotify":
                ver_entry["sources"].add("spotify")

        built_versions: list[SongVersion] = []
        family_sources: set[str] = set()
        # Fallback real artist across the whole family in case one version had "Unknown" artist
        family_real_artists: dict[str, int] = defaultdict(int)
        for ver_entry in version_map.values():
            for a_disp, cnt in ver_entry["real_artist_counts"].items():
                family_real_artists[a_disp] += cnt
        fallback_artist = (
            _pick_best_display_name(family_real_artists) if family_real_artists else None
        )

        for ver_entry in version_map.values():
            if ver_entry["real_artist_counts"]:
                ver_artist = _pick_best_display_name(ver_entry["real_artist_counts"])
            elif fallback_artist:
                ver_artist = fallback_artist
            else:
                ver_artist = _pick_best_display_name(ver_entry["artist_counts"])
            ver_title = _pick_best_display_name(ver_entry["title_counts"])
            ver_remix = (
                _pick_best_display_name(ver_entry["remix_counts"])
                if ver_entry["remix_counts"]
                else None
            )
            ver_sources = set(ver_entry["sources"])
            family_sources.update(ver_sources)
            ver_badge = default_badge or _badge_for_sources(ver_sources)
            built_versions.append(
                SongVersion(
                    label=_format_version_label(ver_remix),
                    remix_artist=ver_remix,
                    artist=ver_artist,
                    title=ver_title,
                    play_count=ver_entry["play_count"],
                    total_seconds=ver_entry["total_seconds"],
                    is_master=False,
                    badge=ver_badge,  # type: ignore[arg-type]
                    sources=_ordered_sources(ver_sources),
                )
            )

        # Master = version with highest play_count (tie-break: total_seconds, Original preferred on exact tie)
        built_versions.sort(
            key=lambda v: (
                -v.play_count,
                -v.total_seconds,
                0 if v.remix_artist is None else 1,
                v.label.lower(),
            )
        )
        master = built_versions[0]
        master.is_master = True

        total_plays = sum(v.play_count for v in built_versions)
        total_secs = sum(v.total_seconds for v in built_versions)
        remix_count = sum(1 for v in built_versions if v.remix_artist is not None)
        family_badge = default_badge or _badge_for_sources(family_sources)

        grouped_songs.append(
            TopSong(
                artist=master.artist,
                title=master.title,
                remix_artist=master.remix_artist,
                play_count=total_plays,
                total_seconds=total_secs,
                badge=family_badge,  # type: ignore[arg-type]
                sources=_ordered_sources(family_sources),
                remix_count=remix_count,
                version_count=len(built_versions),
                versions=built_versions,
            )
        )

    grouped_songs.sort(key=lambda s: (s.play_count, s.total_seconds), reverse=True)
    result = grouped_songs if limit is None else grouped_songs[:limit]
    return result, len(all_clusters)


def _format_song_highlight_title(song: TopSong) -> str:
    if song.remix_artist:
        return f"{song.title} ({_format_version_label(song.remix_artist)})"
    return song.title


def _build_artist_top_songs_map(
    grouped_songs: list[TopSong],
    *,
    include_featured: bool,
    limit: int = ARTIST_HIGHLIGHT_LIMIT,
) -> dict[str, list[ArtistHighlight]]:
    """Map canonical artist key -> top grouped songs (sorted by plays/duration)."""
    by_artist: dict[str, list[ArtistHighlight]] = defaultdict(list)
    for song in grouped_songs:
        artist_keys: set[str] = set()
        for credit in _credits_for_artist_agg(
            song.artist, include_featured=include_featured
        ):
            artist_keys.add(canonical_artist_key(credit) or credit.lower())
        for version in song.versions:
            for credit in _credits_for_artist_agg(
                version.artist, include_featured=include_featured
            ):
                artist_keys.add(canonical_artist_key(credit) or credit.lower())

        display_title = _format_song_highlight_title(song)
        for artist_key in artist_keys:
            bucket = by_artist[artist_key]
            if len(bucket) < limit:
                bucket.append(
                    ArtistHighlight(title=display_title, play_count=song.play_count)
                )
    return by_artist


def _pick_best_display_name(display_counts: dict[str, int]) -> str:
    """Prefer mixed-case display spelling over ALL-CAPS/all-lower, then highest frequency."""

    def _score(item: tuple[str, int]) -> tuple[int, int, str]:
        name, count = item
        has_upper = any(c.isupper() for c in name)
        has_lower = any(c.islower() for c in name)
        mixed_case = 1 if (has_upper and has_lower) else 0
        return (mixed_case, count, name)

    return max(display_counts.items(), key=_score)[0]


_SOURCE_ORDER: tuple[str, ...] = ("live_set", "yt_music", "spotify")


def _ordered_sources(sources: set[str]) -> list[str]:
    ordered = [s for s in _SOURCE_ORDER if s in sources]
    extras = sorted(s for s in sources if s not in _SOURCE_ORDER)
    return ordered + extras


def _badge_for_sources(sources: set[str]) -> str:
    if len(sources) >= 2:
        return "both"
    if "spotify" in sources:
        return "spotify"
    if "yt_music" in sources:
        return "yt_music"
    return "live_sets"


_SUMMARY_LIVE_SQL = """
SELECT
    COALESCE(SUM(l.estimated_seconds), 0) AS total_seconds,
    COUNT(l.id) AS total_listens,
    COUNT(DISTINCT CASE WHEN v.classification = 'live_set' THEN v.video_id END) AS sets_played
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification = 'live_set'
"""

_SUMMARY_COMBINED_SQL = """
SELECT
    COALESCE(SUM(l.estimated_seconds), 0) AS total_seconds,
    COUNT(l.id) AS total_listens,
    COUNT(DISTINCT CASE WHEN v.classification = 'live_set' THEN v.video_id END) AS sets_played
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification IN ('live_set', 'yt_music')
"""

_TRACKS_LIVE_SQL = """
SELECT
    t.id,
    t.video_id,
    t.start_seconds,
    t.artist,
    t.title,
    t.remix_artist
FROM tracks t
JOIN videos v ON v.video_id = t.video_id
WHERE v.classification = 'live_set'
ORDER BY t.video_id, t.start_seconds, t.id
"""

_TRACKS_COMBINED_SQL = """
SELECT
    t.id,
    t.video_id,
    t.start_seconds,
    t.artist,
    t.title,
    t.remix_artist
FROM tracks t
JOIN videos v ON v.video_id = t.video_id
WHERE v.classification IN ('live_set', 'yt_music')
ORDER BY t.video_id, t.start_seconds, t.id
"""

_LISTENS_LIVE_SQL = """
SELECT
    l.video_id,
    l.estimated_seconds,
    l.listened_at,
    v.classification
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification = 'live_set'
"""

_LISTENS_COMBINED_SQL = """
SELECT
    l.video_id,
    l.estimated_seconds,
    l.listened_at,
    v.classification
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification IN ('live_set', 'yt_music')
"""

_TOP_SETS_SQL = """
SELECT
    v.video_id,
    v.title,
    v.event_name,
    v.channel_title,
    v.thumbnail_url,
    v.performing_djs_json,
    COUNT(l.id) AS listen_count,
    SUM(l.estimated_seconds) AS total_seconds
FROM videos v
JOIN listens l ON l.video_id = v.video_id
WHERE v.classification = 'live_set'
{year_clause}
GROUP BY v.video_id
ORDER BY listen_count DESC, total_seconds DESC
LIMIT 20
"""


def _read_wrapped_year(conn: sqlite3.Connection, *, mode: Mode) -> int:
    if mode == "spotify":
        keys: tuple[str, ...] = ("spotify_year", "wrapped_year")
    elif mode == "all":
        keys = ("wrapped_year", "spotify_year")
    else:
        keys = ("wrapped_year",)
    for key in keys:
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        except sqlite3.OperationalError:
            return DEFAULT_WRAPPED_YEAR
        if row and row["value"]:
            try:
                return int(str(row["value"]).strip())
            except ValueError:
                continue
    return DEFAULT_WRAPPED_YEAR


def _parse_djs(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(data, list):
        return [str(x) for x in data if x]
    return []


def _genre_slices(
    conn: sqlite3.Connection,
    artist_play_counts: dict[str, int],
    genre_play_records: list[tuple[list[str], list[str], int]] | None = None,
    artist_display_names: dict[str, str] | None = None,
) -> list[GenreSlice]:
    # Defensively deduplicate mixed-case artist/tag rows so older DBs without
    # COLLATE NOCASE constraints cannot double-count an artist's genre weight.
    db_artist_tags: dict[str, dict[str, tuple[str, float]]] = defaultdict(dict)
    db_artist_display: dict[str, str] = {}
    for g in conn.execute("SELECT artist, track_title, tag, weight FROM genres ORDER BY id"):
        raw_artist = (g["artist"] or "").strip()
        artist_key = canonical_artist_key(raw_artist) or raw_artist.lower()
        if not artist_key:
            continue
        if raw_artist and artist_key not in db_artist_display:
            db_artist_display[artist_key] = raw_artist
        tag = (g["tag"] or "").strip()
        if not tag:
            continue
        tag_key = tag.lower()
        if tag_key in EXCLUDED_GENRE_TAGS:
            continue
        raw_weight = 1.0 if g["weight"] is None else float(g["weight"])
        if raw_weight <= 0:
            continue
        existing = db_artist_tags[artist_key].get(tag_key)
        if existing is None:
            db_artist_tags[artist_key][tag_key] = (tag, raw_weight)
        else:
            db_artist_tags[artist_key][tag_key] = (
                existing[0],
                max(existing[1], raw_weight),
            )

    effective_artist_plays: dict[str, int] = defaultdict(int)
    if genre_play_records is not None:
        for split_keys, fallback_keys, plays in genre_play_records:
            if plays <= 0:
                continue
            matched_splits = [k for k in split_keys if k in db_artist_tags]
            if matched_splits:
                for k in matched_splits:
                    effective_artist_plays[k] += plays
            else:
                for fk in fallback_keys:
                    if fk in db_artist_tags:
                        effective_artist_plays[fk] += plays
                        break
    else:
        for artist_key, plays in artist_play_counts.items():
            if plays > 0 and artist_key in db_artist_tags:
                effective_artist_plays[artist_key] += plays

    genre_weights: dict[str, float] = defaultdict(float)
    genre_display: dict[str, str] = {}
    genre_artist_weights: dict[str, dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    display_lookup = artist_display_names or {}

    for artist_key, plays in effective_artist_plays.items():
        if plays <= 0:
            continue
        tag_map = db_artist_tags.get(artist_key)
        if not tag_map:
            continue

        # Prefer explicit EDM subgenres over broad umbrellas ("House", "Pop", "Electronic",
        # "Dance", "EDM", "Club", etc.) and non-EDM crossover tags, while preserving full
        # 1.0x weight for artists who ONLY have broad tags (keeping per-artist total mass
        # equal to `plays`).
        has_edm_specific = any(
            tag_key not in _UMBRELLA_GENRES_LOWER
            and tag_key not in _CROSSOVER_GENRES_LOWER
            for tag_key in tag_map
        )
        has_non_umbrella = any(
            tag_key not in _UMBRELLA_GENRES_LOWER for tag_key in tag_map
        )
        adjusted: dict[str, tuple[str, float]] = {}
        for tag_key, (display_tag, raw_weight) in tag_map.items():
            if has_non_umbrella and tag_key in _UMBRELLA_GENRES_LOWER:
                eff_weight = raw_weight * UMBRELLA_GENRE_FACTOR
            elif has_edm_specific and tag_key in _CROSSOVER_GENRES_LOWER:
                eff_weight = raw_weight * CROSSOVER_GENRE_FACTOR
            else:
                eff_weight = raw_weight
            if eff_weight > 0:
                adjusted[tag_key] = (display_tag, eff_weight)

        sum_weights = sum(weight for _, weight in adjusted.values())
        if sum_weights <= 0:
            continue
        artist_label = (
            display_lookup.get(artist_key)
            or db_artist_display.get(artist_key)
            or artist_key
        )
        for tag_key, (display_tag, eff_weight) in adjusted.items():
            genre_display.setdefault(tag_key, display_tag)
            contrib = (eff_weight / sum_weights) * plays
            genre_weights[tag_key] += contrib
            genre_artist_weights[tag_key][artist_label] += contrib

    total_w = sum(genre_weights.values()) or 1.0
    ranked = sorted(
        genre_weights.items(),
        key=lambda item: (-item[1], genre_display[item[0]]),
    )[:12]
    return [
        GenreSlice(
            genre=genre_display[tag_key],
            weight=round(w, 2),
            share=round(w / total_w, 4),
            top_artists=[
                artist_name
                for artist_name, _ in sorted(
                    genre_artist_weights[tag_key].items(),
                    key=lambda item: (-item[1], item[0].lower()),
                )[:GENRE_TOP_ARTISTS_LIMIT]
            ],
        )
        for tag_key, w in ranked
    ]


def _estimate_listen_track_durations(
    tracks: list[sqlite3.Row], estimated_seconds: int
) -> list[tuple[sqlite3.Row, int]]:
    """Return ``(track_row, played_seconds)`` for tracks heard during one listen.

    - Timestamped tracks are included only when ``start_seconds < estimated_seconds``.
    - Each timestamped track runs until ``min(next_start_seconds, estimated_seconds)``,
      or until ``estimated_seconds`` for the final timestamp group. If multiple tracks
      share the same ``start_seconds``, their shared interval is split evenly so
      durations are non-negative and never double-counted.
    - Untimestamped tracks (``start_seconds IS NULL``) are included when
      ``estimated_seconds > 0``: if a video has only untimestamped tracks, listen
      time is split evenly across them; if mixed with timestamped tracks, they get 0s
      so timestamped durations are not double-counted.
    """
    listen_secs = max(0, int(estimated_seconds or 0))
    if listen_secs <= 0 or not tracks:
        return []

    timestamped_by_start: dict[int, list[sqlite3.Row]] = defaultdict(list)
    untimestamped: list[sqlite3.Row] = []
    for track in tracks:
        raw_start = track["start_seconds"]
        if raw_start is None:
            untimestamped.append(track)
        else:
            start = max(0, int(raw_start))
            if start < listen_secs:
                timestamped_by_start[start].append(track)

    results: list[tuple[sqlite3.Row, int]] = []
    sorted_starts = sorted(timestamped_by_start.keys())
    for idx, start in enumerate(sorted_starts):
        group = timestamped_by_start[start]
        next_start = (
            sorted_starts[idx + 1] if idx + 1 < len(sorted_starts) else listen_secs
        )
        end = min(next_start, listen_secs)
        span = max(0, end - start)
        per_track = span // len(group)
        for track in group:
            results.append((track, per_track))

    if untimestamped:
        per_untimestamped = (
            listen_secs // len(untimestamped) if not sorted_starts else 0
        )
        for track in untimestamped:
            results.append((track, per_untimestamped))

    return results


def _genre_fallback_keys(
    artist_display: str, artist_raw: str | None, split_keys: list[str]
) -> list[str]:
    """Ordered fallback artist keys when split credits have no rows in `genres`."""
    split_set = set(split_keys)
    fallbacks: list[str] = []
    for candidate in (artist_display, (artist_raw or "").strip()):
        key = canonical_artist_key(candidate) or candidate.strip().lower()
        if key and key not in split_set and key not in fallbacks:
            fallbacks.append(key)
    return fallbacks


def _load_active_recording_maps(
    conn: sqlite3.Connection,
) -> tuple[dict[int, int], dict[str, int], dict[int, tuple[str, str, str | None]]]:
    """Load active cross-platform links (rejected=0 AND (reviewed=1 OR confidence>=0.90))."""
    try:
        rows = conn.execute(
            """
            SELECT
                rl.recording_id,
                rl.source,
                rl.source_item_id,
                r.primary_artist,
                r.title,
                r.remix_artist
            FROM recording_links rl
            JOIN recordings r ON r.id = rl.recording_id
            WHERE rl.rejected = 0
              AND (rl.reviewed = 1 OR rl.confidence >= 0.90)
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return {}, {}, {}

    sources_by_rec: dict[int, set[str]] = defaultdict(set)
    rec_meta: dict[int, tuple[str, str, str | None]] = {}
    yt_candidates: list[tuple[int, int]] = []
    sp_candidates: list[tuple[str, int]] = []

    for row in rows:
        rec_id = int(row["recording_id"])
        src = row["source"]
        item_id = str(row["source_item_id"])
        sources_by_rec[rec_id].add(src)
        rec_meta.setdefault(
            rec_id,
            (
                clean_artist_credit_display(row["primary_artist"]) or "Unknown",
                (row["title"] or "Unknown").strip(),
                row["remix_artist"],
            ),
        )
        if src == "youtube_track":
            try:
                yt_candidates.append((int(item_id), rec_id))
            except ValueError:
                continue
        elif src == "spotify":
            sp_candidates.append((item_id, rec_id))

    merged_rec_ids = {
        rec_id
        for rec_id, srcs in sources_by_rec.items()
        if "youtube_track" in srcs and "spotify" in srcs
    }
    yt_to_rec = {tid: rid for tid, rid in yt_candidates if rid in merged_rec_ids}
    sp_to_rec = {sid: rid for sid, rid in sp_candidates if rid in merged_rec_ids}
    active_meta = {rid: rec_meta[rid] for rid in merged_rec_ids}
    return yt_to_rec, sp_to_rec, active_meta


def _build_spotify_wrapped(
    conn: sqlite3.Connection,
    year: int | None = None,
    *,
    include_featured: bool = False,
    tz_name: str | None = None,
) -> WrappedResponse:
    year_where = "WHERE substr(l.listened_at, 1, 4) = ?" if year is not None else ""
    year_params: tuple[str, ...] = (str(year),) if year is not None else ()

    summary_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(l.duration_seconds), 0) AS total_seconds,
            COUNT(l.id) AS total_listens
        FROM spotify_listens l
        {year_where}
        """,
        year_params,
    ).fetchone()

    total_seconds = int(summary_row["total_seconds"] or 0)
    total_listens = int(summary_row["total_listens"] or 0)

    spotify_listen_rows = conn.execute(
        f"""
        SELECT l.listened_at, l.duration_seconds
        FROM spotify_listens l
        {year_where}
        """,
        year_params,
    ).fetchall()

    song_rows = conn.execute(
        f"""
        SELECT
            t.artist_name AS artist,
            t.track_name AS title,
            t.remix_artist,
            COUNT(l.id) AS play_count,
            SUM(l.duration_seconds) AS total_seconds
        FROM spotify_listens l
        JOIN spotify_tracks t ON t.spotify_track_id = l.spotify_track_id
        {year_where}
        GROUP BY t.artist_name, t.track_name, t.remix_artist
        """,
        year_params,
    ).fetchall()

    song_agg: dict[tuple[str, str, str | None], dict] = {}
    artist_agg: dict[str, dict] = {}
    genre_play_records: list[tuple[list[str], list[str], int]] = []

    for row in song_rows:
        artist_raw = row["artist"]
        artist = clean_artist_credit_display(artist_raw) or "Unknown"
        title = (row["title"] or "Unknown").strip()
        remix = row["remix_artist"]
        plays = int(row["play_count"] or 0)
        secs = int(row["total_seconds"] or 0)

        key = (artist.lower(), title.lower(), (remix or "").lower() or None)
        bucket = song_agg.setdefault(
            key,
            {
                "artist": artist,
                "title": title,
                "remix_artist": remix,
                "play_count": 0,
                "total_seconds": 0,
            },
        )
        bucket["play_count"] += plays
        bucket["total_seconds"] += secs

        split_credits = _credits_for_artist_agg(
            artist_raw, include_featured=include_featured
        )
        split_keys: list[str] = []
        for credit in split_credits:
            artist_key = canonical_artist_key(credit) or credit.lower()
            split_keys.append(artist_key)
            ab = artist_agg.setdefault(
                artist_key,
                {
                    "display_counts": defaultdict(int),
                    "play_count": 0,
                    "total_seconds": 0,
                },
            )
            ab["display_counts"][credit] += plays
            ab["play_count"] += plays
            ab["total_seconds"] += secs

        genre_play_records.append(
            (split_keys, _genre_fallback_keys(artist, artist_raw, split_keys), plays)
        )

    tracks_played = sum(bucket["play_count"] for bucket in song_agg.values())
    all_grouped_songs, unique_songs = _build_grouped_top_songs(
        song_agg,
        is_all_mode=False,
        default_badge="spotify",
        limit=None,
    )
    top_songs = all_grouped_songs[:TOP_LIST_LIMIT]
    artist_top_songs = _build_artist_top_songs_map(
        all_grouped_songs, include_featured=include_featured
    )
    wrapped_year = year if year is not None else _read_wrapped_year(conn, mode="spotify")

    summary = SummaryStats(
        mode="spotify",
        year=wrapped_year,
        total_hours=round(total_seconds / 3600, 1),
        total_listens=total_listens,
        sets_played=0,
        tracks_played=tracks_played,
        unique_artists=len(artist_agg),
        unique_songs=unique_songs,
    )

    artist_display_names = {
        k: _pick_best_display_name(data["display_counts"])
        for k, data in artist_agg.items()
    }
    top_artists = sorted(
        [
            TopArtist(
                name=artist_display_names[artist_key],
                play_count=data["play_count"],
                total_seconds=data["total_seconds"],
                sources=["spotify"],
                top_songs=artist_top_songs.get(artist_key, []),
            )
            for artist_key, data in artist_agg.items()
        ],
        key=lambda a: (a.play_count, a.total_seconds),
        reverse=True,
    )[:TOP_LIST_LIMIT]

    artist_names = {k: data["play_count"] for k, data in artist_agg.items()}
    top_genres = _genre_slices(
        conn,
        artist_names,
        genre_play_records,
        artist_display_names=artist_display_names,
    )
    monthly_listening, listening_rhythm = build_listening_timeline(
        spotify_listen_rows, wrapped_year, tz_name=tz_name
    )

    return WrappedResponse(
        summary=summary,
        top_sets=[],
        top_djs=[],
        top_artists=top_artists,
        top_songs=top_songs,
        top_genres=top_genres,
        top_festivals=[],
        monthly_listening=monthly_listening,
        listening_rhythm=listening_rhythm,
    )


def build_wrapped(
    conn: sqlite3.Connection,
    mode: Mode,
    year: int | None = None,
    *,
    include_featured: bool = False,
    tz_name: str | None = None,
) -> WrappedResponse:
    if mode == "spotify":
        return _build_spotify_wrapped(
            conn,
            year=year,
            include_featured=include_featured,
            tz_name=tz_name,
        )

    is_all_mode = mode == "all"
    year_and = " AND substr(l.listened_at, 1, 4) = ? " if year is not None else ""
    year_where = " WHERE substr(l.listened_at, 1, 4) = ? " if year is not None else ""
    year_params: tuple[str, ...] = (str(year),) if year is not None else ()

    summary_sql = (
        (_SUMMARY_LIVE_SQL if mode == "live_sets" else _SUMMARY_COMBINED_SQL)
        + year_and
    )
    tracks_sql = _TRACKS_LIVE_SQL if mode == "live_sets" else _TRACKS_COMBINED_SQL
    listens_sql = (
        (_LISTENS_LIVE_SQL if mode == "live_sets" else _LISTENS_COMBINED_SQL)
        + year_and
    )

    summary_row = conn.execute(summary_sql, year_params).fetchone()

    total_seconds = int(summary_row["total_seconds"] or 0)
    total_listens = int(summary_row["total_listens"] or 0)
    sets_played = int(summary_row["sets_played"] or 0)

    # Load parsed tracks per video so each listen filters tracks by start_seconds < estimated_seconds
    # and estimates per-track duration from consecutive start_seconds deltas.
    tracks_by_video: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in conn.execute(tracks_sql):
        tracks_by_video[row["video_id"]].append(row)

    listen_rows = conn.execute(listens_sql, year_params).fetchall()

    yt_to_rec: dict[int, int] = {}
    sp_to_rec: dict[str, int] = {}
    rec_meta: dict[int, tuple[str, str, str | None]] = {}
    if is_all_mode:
        yt_to_rec, sp_to_rec, rec_meta = _load_active_recording_maps(conn)

    song_agg: dict[tuple, dict] = {}
    artist_agg: dict[str, dict] = {}
    genre_play_records: list[tuple[list[str], list[str], int]] = []

    def _record_play(
        artist_raw: str | None,
        title_raw: str | None,
        remix: str | None,
        classification: str,
        plays: int,
        seconds: int,
        *,
        recording_id: int | None = None,
    ) -> None:
        artist = clean_artist_credit_display(artist_raw) or "Unknown"
        title = (title_raw or "Unknown").strip()
        if recording_id is not None and recording_id in rec_meta:
            rec_artist, rec_title, rec_remix = rec_meta[recording_id]
            key: tuple = ("recording", recording_id)
            disp_artist, disp_title, disp_remix = rec_artist, rec_title, rec_remix
        elif is_all_mode:
            platform_ns = "spotify" if classification == "spotify" else "youtube"
            key = (platform_ns, artist.lower(), title.lower(), (remix or "").lower() or None)
            disp_artist, disp_title, disp_remix = artist, title, remix
        else:
            key = (artist.lower(), title.lower(), (remix or "").lower() or None)
            disp_artist, disp_title, disp_remix = artist, title, remix

        bucket = song_agg.setdefault(
            key,
            {
                "artist": disp_artist,
                "title": disp_title,
                "remix_artist": disp_remix,
                "play_count": 0,
                "total_seconds": 0,
                "sources": set(),
            },
        )
        bucket["play_count"] += plays
        bucket["total_seconds"] += seconds
        bucket["sources"].add(classification)

        split_credits = _credits_for_artist_agg(
            artist_raw, include_featured=include_featured
        )
        split_keys: list[str] = []
        for credit in split_credits:
            artist_key = canonical_artist_key(credit) or credit.lower()
            split_keys.append(artist_key)
            ab = artist_agg.setdefault(
                artist_key,
                {
                    "display_counts": defaultdict(int),
                    "play_count": 0,
                    "total_seconds": 0,
                    "sources": set(),
                },
            )
            ab["display_counts"][credit] += plays
            ab["play_count"] += plays
            ab["total_seconds"] += seconds
            ab["sources"].add(classification)

        genre_play_records.append(
            (split_keys, _genre_fallback_keys(artist, artist_raw, split_keys), plays)
        )

    for listen in listen_rows:
        video_tracks = tracks_by_video.get(listen["video_id"])
        if not video_tracks:
            continue
        for track, played_seconds in _estimate_listen_track_durations(
            video_tracks, int(listen["estimated_seconds"] or 0)
        ):
            track_id = int(track["id"]) if track["id"] is not None else None
            rec_id = yt_to_rec.get(track_id) if (is_all_mode and track_id is not None) else None
            _record_play(
                track["artist"],
                track["title"],
                track["remix_artist"],
                listen["classification"],
                1,
                played_seconds,
                recording_id=rec_id,
            )

    # For yt_music without parsed tracks, fall back to video title/channel
    if mode in ("combined", "all"):
        yt_fallback = conn.execute(
            f"""
            SELECT
                COALESCE(NULLIF(v.channel_title, ''), 'Unknown') AS artist,
                v.title,
                NULL AS remix_artist,
                'yt_music' AS classification,
                COUNT(l.id) AS play_count,
                SUM(l.estimated_seconds) AS total_seconds
            FROM videos v
            JOIN listens l ON l.video_id = v.video_id
            WHERE v.classification = 'yt_music'
              AND l.estimated_seconds > 0
              {year_and}
              AND NOT EXISTS (SELECT 1 FROM tracks t WHERE t.video_id = v.video_id)
            GROUP BY v.video_id
            """,
            year_params,
        ).fetchall()
        for row in yt_fallback:
            cleaned_artist = (
                _TOPIC_SUFFIX_RE.sub("", (row["artist"] or "").strip()).strip()
                or "Unknown"
            )
            _record_play(
                cleaned_artist,
                row["title"],
                row["remix_artist"],
                row["classification"],
                int(row["play_count"] or 0),
                int(row["total_seconds"] or 0),
            )

    # Combine Spotify listens & tracks when mode == "all"
    timeline_rows: list[sqlite3.Row] = list(listen_rows)
    if is_all_mode:
        try:
            sp_summary = conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(l.duration_seconds), 0) AS total_seconds,
                    COUNT(l.id) AS total_listens
                FROM spotify_listens l
                {year_where}
                """,
                year_params,
            ).fetchone()
            total_seconds += int(sp_summary["total_seconds"] or 0)
            total_listens += int(sp_summary["total_listens"] or 0)

            sp_listen_rows = conn.execute(
                f"""
                SELECT l.listened_at, l.duration_seconds
                FROM spotify_listens l
                {year_where}
                """,
                year_params,
            ).fetchall()
            timeline_rows.extend(sp_listen_rows)

            sp_song_rows = conn.execute(
                f"""
                SELECT
                    t.spotify_track_id,
                    t.artist_name AS artist,
                    t.track_name AS title,
                    t.remix_artist,
                    COUNT(l.id) AS play_count,
                    SUM(l.duration_seconds) AS total_seconds
                FROM spotify_listens l
                JOIN spotify_tracks t ON t.spotify_track_id = l.spotify_track_id
                {year_where}
                GROUP BY t.spotify_track_id
                """,
                year_params,
            ).fetchall()
        except sqlite3.OperationalError:
            sp_song_rows = []

        for row in sp_song_rows:
            rec_id = sp_to_rec.get(row["spotify_track_id"])
            _record_play(
                row["artist"],
                row["title"],
                row["remix_artist"],
                "spotify",
                int(row["play_count"] or 0),
                int(row["total_seconds"] or 0),
                recording_id=rec_id,
            )

    tracks_played = sum(bucket["play_count"] for bucket in song_agg.values())
    all_grouped_songs, unique_songs = _build_grouped_top_songs(
        song_agg,
        is_all_mode=is_all_mode,
        limit=None,
    )
    top_songs = all_grouped_songs[:TOP_LIST_LIMIT]
    artist_top_songs = _build_artist_top_songs_map(
        all_grouped_songs, include_featured=include_featured
    )
    wrapped_year = year if year is not None else _read_wrapped_year(conn, mode=mode)

    set_rows = conn.execute(
        _TOP_SETS_SQL.format(year_clause=year_and),
        year_params,
    ).fetchall()

    def _cleaned_set_djs(raw: str | None) -> list[str]:
        cleaned_list: list[str] = []
        seen: set[str] = set()
        for raw_dj in _parse_djs(raw):
            dj = clean_dj_name(raw_dj)
            if not dj or _is_placeholder_name(dj):
                continue
            key = canonical_artist_key(dj) or dj.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned_list.append(dj)
        return cleaned_list

    top_sets = [
        TopSet(
            video_id=r["video_id"],
            title=r["title"],
            event_name=r["event_name"],
            channel_title=r["channel_title"],
            thumbnail_url=r["thumbnail_url"],
            listen_count=int(r["listen_count"]),
            total_seconds=int(r["total_seconds"] or 0),
            performing_djs=_cleaned_set_djs(r["performing_djs_json"]),
        )
        for r in set_rows
    ]

    dj_agg: dict[str, dict] = {}
    dj_sets: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    festival_agg: dict[str, dict] = {}
    for r in conn.execute(
        f"""
        SELECT
            v.video_id,
            v.title,
            v.event_name,
            v.performing_djs_json,
            COUNT(l.id) AS listen_count,
            SUM(l.estimated_seconds) AS total_seconds
        FROM videos v
        JOIN listens l ON l.video_id = v.video_id
        WHERE v.classification = 'live_set'
        {year_and}
        GROUP BY v.video_id
        ORDER BY v.video_id
        """,
        year_params,
    ):
        seen_in_set: set[str] = set()
        set_djs: list[tuple[str, str]] = []
        listen_count = int(r["listen_count"])
        secs = int(r["total_seconds"] or 0)
        set_title = (r["title"] or "").strip() or (r["event_name"] or "").strip()
        for raw_dj in _parse_djs(r["performing_djs_json"]):
            dj = clean_dj_name(raw_dj)
            if not dj or _is_placeholder_name(dj):
                continue
            dj_key = canonical_artist_key(dj) or dj.lower()
            if dj_key in seen_in_set:
                continue
            seen_in_set.add(dj_key)
            set_djs.append((dj_key, dj))
            if set_title:
                dj_sets[dj_key].append((set_title, listen_count, secs))
            bucket = dj_agg.setdefault(
                dj_key,
                {
                    "display_counts": defaultdict(int),
                    "set_ids": set(),
                    "listen_count": 0,
                    "total_seconds": 0,
                },
            )
            bucket["display_counts"][dj] += listen_count
            bucket["set_ids"].add(r["video_id"])
            bucket["listen_count"] += listen_count
            bucket["total_seconds"] += secs

        fest_name = normalize_festival_name(r["event_name"], r["title"])
        if fest_name:
            fest_key = fest_name.lower()
            fb = festival_agg.setdefault(
                fest_key,
                {
                    "display_counts": defaultdict(int),
                    "set_ids": set(),
                    "year_set_ids": defaultdict(set),
                    "listen_count": 0,
                    "total_seconds": 0,
                    "dj_display_counts": defaultdict(lambda: defaultdict(int)),
                    "dj_listen_counts": defaultdict(int),
                },
            )
            fb["display_counts"][fest_name] += listen_count
            fb["set_ids"].add(r["video_id"])
            event_year = extract_event_year(r["event_name"], r["title"])
            if event_year is not None:
                fb["year_set_ids"][str(event_year)].add(r["video_id"])
            fb["listen_count"] += listen_count
            fb["total_seconds"] += secs
            for dj_key, dj in set_djs:
                if (normalize_festival_name(dj) or "").lower() == fest_key:
                    continue
                fb["dj_display_counts"][dj_key][dj] += listen_count
                fb["dj_listen_counts"][dj_key] += listen_count

    summary = SummaryStats(
        mode=mode,
        year=wrapped_year,
        total_hours=round(total_seconds / 3600, 1),
        total_listens=total_listens,
        sets_played=sets_played,
        tracks_played=tracks_played,
        unique_artists=len(artist_agg),
        unique_songs=unique_songs,
        unique_djs=len(dj_agg),
    )

    dj_best_name = {
        dj_key: _pick_best_display_name(data["display_counts"])
        for dj_key, data in dj_agg.items()
    }

    top_djs = sorted(
        [
            TopDJ(
                name=dj_best_name[dj_key],
                set_count=len(data["set_ids"]),
                listen_count=data["listen_count"],
                total_seconds=data["total_seconds"],
            )
            for dj_key, data in dj_agg.items()
        ],
        key=lambda d: (d.listen_count, d.total_seconds),
        reverse=True,
    )[:TOP_LIST_LIMIT]

    top_festivals = sorted(
        [
            TopFestival(
                name=_pick_best_display_name(data["display_counts"]),
                set_count=len(data["set_ids"]),
                listen_count=data["listen_count"],
                total_seconds=data["total_seconds"],
                djs=[
                    dj_best_name.get(
                        dj_key,
                        _pick_best_display_name(data["dj_display_counts"][dj_key]),
                    )
                    for dj_key, _ in sorted(
                        data["dj_listen_counts"].items(),
                        key=lambda item: (-item[1], item[0]),
                    )[:6]
                ],
                year_counts={
                    yr: len(sids)
                    for yr, sids in sorted(
                        data["year_set_ids"].items(),
                        key=lambda item: item[0],
                        reverse=True,
                    )
                },
            )
            for data in festival_agg.values()
        ],
        key=lambda f: (-f.listen_count, -f.total_seconds, f.name.lower()),
    )[:TOP_LIST_LIMIT]

    artist_display_names = {
        k: _pick_best_display_name(data["display_counts"])
        for k, data in artist_agg.items()
    }
    artist_top_sets = {
        dj_key: [
            ArtistHighlight(title=title, play_count=plays)
            for title, plays, _ in sorted(
                entries, key=lambda item: (-item[1], -item[2], item[0].lower())
            )[:ARTIST_HIGHLIGHT_LIMIT]
        ]
        for dj_key, entries in dj_sets.items()
    }

    top_artists = sorted(
        [
            TopArtist(
                name=artist_display_names[artist_key],
                play_count=data["play_count"],
                total_seconds=data["total_seconds"],
                sources=_ordered_sources(data["sources"]),
                top_songs=artist_top_songs.get(artist_key, []),
                top_sets=artist_top_sets.get(artist_key, []),
            )
            for artist_key, data in artist_agg.items()
        ],
        key=lambda a: (a.play_count, a.total_seconds),
        reverse=True,
    )[:TOP_LIST_LIMIT]

    artist_names = {k: data["play_count"] for k, data in artist_agg.items()}
    top_genres = _genre_slices(
        conn,
        artist_names,
        genre_play_records,
        artist_display_names=artist_display_names,
    )
    monthly_listening, listening_rhythm = build_listening_timeline(
        timeline_rows, wrapped_year, tz_name=tz_name
    )

    return WrappedResponse(
        summary=summary,
        top_sets=top_sets,
        top_djs=top_djs,
        top_artists=top_artists,
        top_songs=top_songs,
        top_genres=top_genres,
        top_festivals=top_festivals,
        monthly_listening=monthly_listening,
        listening_rhythm=listening_rhythm,
    )
