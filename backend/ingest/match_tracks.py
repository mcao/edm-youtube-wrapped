"""EDM-safe cross-platform track matching (YouTube tracks <-> Spotify tracks)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
import re
import sqlite3
import unicodedata
from typing import Any

from app.artist_credits import clean_artist_credit_display, split_artist_credits
from app.db import get_connection, init_db

AUTO_LINK_THRESHOLD = 0.90
PROVISIONAL_THRESHOLD = 0.70
REMIX_MISMATCH_CAP = 0.65

_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)
_VEVO_SUFFIX_RE = re.compile(r"(?<=\w{3})vevo$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_APOSTROPHE_RE = re.compile(r"['’`´]")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_PLACEHOLDER_RE = re.compile(
    r"^(?:id(?:\s*[-–—/]\s*id)*|unknown(?:\s+artist)?|tbd|n/a|unreleased)$",
    re.IGNORECASE,
)

# Parenthesized/bracketed video noise or original-version metadata to strip from titles.
_NOISE_PAREN_RE = re.compile(
    r"\s*[\(\[]\s*(?:"
    r"official(?:\s+(?:music|lyric|lyrics|audio|hd|4k))?\s+(?:video|audio|visualizer|visualiser|mv)"
    r"|official\s+visualizer"
    r"|music\s+video"
    r"|lyric\s+video"
    r"|lyrics?"
    r"|visualizer|visualiser"
    r"|audio(?:\s+only)?"
    r"|video"
    r"|mv"
    r"|4k(?:\s+remaster(?:ed)?)?"
    r"|hq|hd|uhd|1080p|60fps"
    r"|explicit|clean"
    r"|original(?:\s+mix)?"
    r"|radio\s+edit"
    r"|single\s+version"
    r"|album\s+version"
    r"|(?:(?:19|20)\d{2}\s+)?remaster(?:ed)?"
    r")\s*[\)\]]",
    re.IGNORECASE,
)

# Trailing dash original-version/video noise ("Track - Radio Edit", "Track - Original Mix").
_NOISE_DASH_RE = re.compile(
    r"\s+[-–—]\s*(?:"
    r"official(?:\s+(?:music|lyric|audio))?\s+(?:video|audio|visualizer)"
    r"|music\s+video|lyric\s+video|audio|visualizer"
    r"|original(?:\s+mix)?|radio\s+edit|single\s+version|album\s+version"
    r"|(?:(?:19|20)\d{2}\s+)?remaster(?:ed)?"
    r")\s*$",
    re.IGNORECASE,
)

# Featured artists inside title: "(feat. X)", "[ft. X]", "(with X)"
_TITLE_PAREN_FEAT_RE = re.compile(
    r"\s*[\(\[]\s*(?:featuring|feat\.?|ft\.?|with)\s+([^\)\]]+)[\)\]]",
    re.IGNORECASE,
)
_TITLE_BARE_FEAT_RE = re.compile(
    r"\s+(?:featuring|feat\.?|ft\.?)\s+(.+?)(?=\s*[\(\[]|\s+[-–—]\s+|$)",
    re.IGNORECASE,
)

# Version / remix tags in parentheses/brackets or after trailing dash.
_REMIX_TYPES = (
    r"live\s+edit|"
    r"festival\s+edit|"
    r"club\s+mix|"
    r"extended\s+mix|"
    r"dub\s+mix|"
    r"vip\s+mix|"
    r"vip\s+edit|"
    r"vip|"
    r"remix|"
    r"bootleg|"
    r"rework|"
    r"refix|"
    r"mashup|"
    r"flip|"
    r"edit|"
    r"extended"
)

_PAREN_REMIX_RE = re.compile(
    rf"\s*[\(\[]\s*(?:(?P<artist>[^\)\]]+?)\s+)?(?P<rtype>{_REMIX_TYPES})\s*[\)\]]",
    re.IGNORECASE,
)

_DASH_REMIX_RE = re.compile(
    rf"\s+[-–—]\s+(?:(?P<artist>.+?)\s+)?(?P<rtype>{_REMIX_TYPES})\s*$",
    re.IGNORECASE,
)

_REMIX_TYPE_ONLY_RE = re.compile(
    rf"^(?:(?P<artist>.+?)\s+)?(?P<rtype>{_REMIX_TYPES})$",
    re.IGNORECASE,
)

_CANONICAL_REMIX_TYPES: dict[str, str] = {
    "vip mix": "vip",
    "vip edit": "vip",
    "vip": "vip",
    "extended": "extended mix",
    "extended mix": "extended mix",
    "club mix": "club mix",
    "dub mix": "dub mix",
    "live edit": "live edit",
    "festival edit": "festival edit",
    "remix": "remix",
    "edit": "edit",
    "bootleg": "bootleg",
    "flip": "flip",
    "rework": "rework",
    "refix": "refix",
    "mashup": "mashup",
}

# Words that look like version qualifiers rather than external remix artist names.
_NON_ARTIST_REMIX_PREFIXES: frozenset[str] = frozenset(
    {"live", "festival", "club", "extended", "dub", "vip", "acoustic", "instrumental", "dj"}
)


@dataclass(frozen=True)
class NormalizedTrack:
    """Normalized identity for EDM-safe track comparison."""

    raw_artist: str
    raw_title: str
    raw_remix_artist: str | None
    display_artist: str
    display_title: str
    display_remix_artist: str | None
    primary_artist: str
    artists: tuple[str, ...]
    core_title: str
    remix_artist: str | None
    remix_type: str | None
    remix_key: str | None
    canonical_key: str


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _norm_text(text: str | None) -> str:
    if not text:
        return ""
    cleaned = _strip_accents(text)
    cleaned = _APOSTROPHE_RE.sub("", cleaned)
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned.lower())
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def _compact_text(norm: str) -> str:
    return norm.replace(" ", "")


def _is_placeholder(text: str | None) -> bool:
    raw = _WHITESPACE_RE.sub(" ", (text or "").strip())
    if not raw:
        return True
    return bool(_PLACEHOLDER_RE.match(raw))


def _clean_artist_raw(raw: str | None) -> str:
    text = clean_artist_credit_display(raw)
    if not text:
        return ""
    text = _TOPIC_SUFFIX_RE.sub("", text).strip()
    if _VEVO_SUFFIX_RE.search(text):
        stripped = _VEVO_SUFFIX_RE.sub("", text).strip()
        if stripped:
            text = stripped
    return _WHITESPACE_RE.sub(" ", text).strip()


def _canonicalize_remix_type(raw_type: str | None) -> str | None:
    if not raw_type:
        return None
    key = _WHITESPACE_RE.sub(" ", raw_type.strip().lower())
    return _CANONICAL_REMIX_TYPES.get(key, key)


def _parse_remix_parts(
    raw_artist_part: str | None, raw_type_part: str | None
) -> tuple[str | None, str | None, str | None]:
    """Return (norm_remix_artist, canonical_remix_type, display_remix_artist)."""
    rtype = _canonicalize_remix_type(raw_type_part)
    artist_clean = _clean_artist_raw(raw_artist_part) if raw_artist_part else ""
    artist_norm = _norm_text(artist_clean)

    # Guard against standalone qualifier words being mistaken for a remixer name
    if artist_norm in _NON_ARTIST_REMIX_PREFIXES:
        if rtype == "edit" and artist_norm in {"live", "festival"}:
            rtype = f"{artist_norm} edit"
            artist_norm = ""
            artist_clean = ""
        elif rtype == "mix" or artist_norm == "vip":
            if artist_norm == "vip":
                rtype = "vip"
            artist_norm = ""
            artist_clean = ""

    return (artist_norm or None), rtype, (artist_clean or None)


def _parse_explicit_remix(
    raw_remix: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Parse an explicit remix_artist column value (e.g. 'Chris Lake', 'VIP', 'Dom Dolla Edit')."""
    text = _WHITESPACE_RE.sub(" ", (raw_remix or "").strip())
    if not text or _is_placeholder(text):
        return None, None, None

    match = _REMIX_TYPE_ONLY_RE.match(text)
    if match:
        r_artist, r_type, r_disp = _parse_remix_parts(
            match.group("artist"), match.group("rtype")
        )
        return r_artist, r_type, r_disp

    # Plain remixer name like "Chris Lake" or "Dom Dolla" defaults to remix_type="remix"
    clean_disp = _clean_artist_raw(text)
    norm_remixer = _norm_text(clean_disp)
    if not norm_remixer:
        return None, None, None
    return norm_remixer, "remix", clean_disp


def normalize_track_identity(
    artist: str,
    title: str,
    remix_artist: str | None = None,
) -> NormalizedTrack:
    """Normalize artist, title, and remix identity for EDM-safe matching."""
    raw_artist = (artist or "").strip()
    raw_title = (title or "").strip()

    display_artist = _clean_artist_raw(raw_artist) or "Unknown"

    # Extract featured artists from title before stripping noise/remixes
    working_title = raw_title
    featured_raw: list[str] = []

    def _collect_feat(m: re.Match[str]) -> str:
        featured_raw.append(m.group(1).strip())
        return ""

    working_title = _TITLE_PAREN_FEAT_RE.sub(_collect_feat, working_title)
    working_title = _TITLE_BARE_FEAT_RE.sub(_collect_feat, working_title)

    # Strip video suffixes & original-version release metadata
    prev = None
    while prev != working_title:
        prev = working_title
        working_title = _NOISE_PAREN_RE.sub("", working_title)
        working_title = _NOISE_DASH_RE.sub("", working_title)
    working_title = _WHITESPACE_RE.sub(" ", working_title).strip()

    # Extract remix info from title (parenthesized/bracketed or trailing dash)
    extracted_remix_artist: str | None = None
    extracted_remix_type: str | None = None
    extracted_display_remix: str | None = None

    paren_matches = list(_PAREN_REMIX_RE.finditer(working_title))
    if paren_matches:
        last_m = paren_matches[-1]
        extracted_remix_artist, extracted_remix_type, extracted_display_remix = (
            _parse_remix_parts(last_m.group("artist"), last_m.group("rtype"))
        )
        working_title = _PAREN_REMIX_RE.sub("", working_title).strip()
    else:
        dash_m = _DASH_REMIX_RE.search(working_title)
        if dash_m:
            extracted_remix_artist, extracted_remix_type, extracted_display_remix = (
                _parse_remix_parts(dash_m.group("artist"), dash_m.group("rtype"))
            )
            working_title = working_title[: dash_m.start()].strip()

    # Re-strip any trailing video noise exposed after removing remix tag
    working_title = _NOISE_PAREN_RE.sub("", working_title)
    working_title = _NOISE_DASH_RE.sub("", working_title)
    working_title = _WHITESPACE_RE.sub(" ", working_title).strip(" -–—")
    display_title = working_title or raw_title or "Unknown"

    # Combine explicit remix_artist with extracted title remix info
    exp_artist, exp_type, exp_disp = _parse_explicit_remix(remix_artist)
    final_remix_artist = exp_artist or extracted_remix_artist
    final_remix_type = exp_type or extracted_remix_type
    final_display_remix = exp_disp or extracted_display_remix

    # If explicit remix_artist gave only the name (defaulting to 'remix'), but the
    # title explicitly had a more specific type (e.g. 'edit' or 'vip'), keep it.
    if (
        exp_artist
        and extracted_remix_type
        and exp_type == "remix"
        and extracted_remix_type != "remix"
    ):
        final_remix_type = extracted_remix_type

    if final_remix_artist and final_remix_type:
        remix_key: str | None = f"{final_remix_artist}|{final_remix_type}"
    elif final_remix_type:
        remix_key = final_remix_type
    elif final_remix_artist:
        remix_key = f"{final_remix_artist}|remix"
    else:
        remix_key = None

    # Split and normalize artists (main credits + featured credits from title)
    split_main = split_artist_credits(display_artist)
    if not split_main and display_artist:
        split_main = [display_artist]

    norm_artists_list: list[str] = []
    seen_artists: set[str] = set()
    for credit in split_main:
        na = _norm_text(_clean_artist_raw(credit))
        if na and na not in seen_artists:
            seen_artists.add(na)
            norm_artists_list.append(na)
    for feat_chunk in featured_raw:
        for credit in split_artist_credits(feat_chunk):
            na = _norm_text(_clean_artist_raw(credit))
            if na and na not in seen_artists:
                seen_artists.add(na)
                norm_artists_list.append(na)

    primary_artist = norm_artists_list[0] if norm_artists_list else _norm_text(display_artist)
    core_title = _norm_text(display_title)
    canonical_key = f"{primary_artist}|{core_title}|{remix_key or ''}"

    return NormalizedTrack(
        raw_artist=raw_artist,
        raw_title=raw_title,
        raw_remix_artist=remix_artist,
        display_artist=display_artist,
        display_title=display_title,
        display_remix_artist=final_display_remix,
        primary_artist=primary_artist,
        artists=tuple(norm_artists_list),
        core_title=core_title,
        remix_artist=final_remix_artist,
        remix_type=final_remix_type,
        remix_key=remix_key,
        canonical_key=canonical_key,
    )


def _token_sort_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    sa = " ".join(sorted(a.split()))
    sb = " ".join(sorted(b.split()))
    return SequenceMatcher(None, sa, sb).ratio()


def score_track_pair(
    yt_norm: NormalizedTrack,
    sp_norm: NormalizedTrack,
    *,
    yt_duration_ms: int | None = None,
    sp_duration_ms: int | None = None,
    isrc_match: bool = False,
    mbid_match: bool = False,
) -> tuple[float, str]:
    """Score similarity between normalized YouTube and Spotify track identities.

    Returns ``(confidence, match_method)`` where ``confidence`` is clamped to
    ``[0.0, 1.0]``. Enforces the EDM rule that mismatched remixes/VIPs/edits
    never auto-merge (penalized by -0.25 and capped strictly below 0.70).
    """
    yt_rk = yt_norm.remix_key
    sp_rk = sp_norm.remix_key
    remix_exact_match = yt_rk is not None and sp_rk is not None and yt_rk == sp_rk
    remix_mismatch = yt_rk != sp_rk

    # 1) Title similarity (max 0.50 exact, max 0.44 fuzzy)
    title_exact = bool(yt_norm.core_title) and yt_norm.core_title == sp_norm.core_title
    if title_exact:
        title_score = 0.50
    elif yt_norm.core_title and sp_norm.core_title:
        seq_sim = SequenceMatcher(None, yt_norm.core_title, sp_norm.core_title).ratio()
        tok_sim = _token_sort_ratio(yt_norm.core_title, sp_norm.core_title)
        title_sim = max(seq_sim, tok_sim)
        if title_sim >= 0.55:
            title_score = 0.44 * title_sim
        else:
            title_score = 0.20 * title_sim
    else:
        title_score = 0.0

    # 2) Artist overlap (max 0.42 exact primary / compact match)
    yt_primary = yt_norm.primary_artist
    sp_primary = sp_norm.primary_artist
    yt_compact = _compact_text(yt_primary)
    sp_compact = _compact_text(sp_primary)

    yt_artist_set = set(yt_norm.artists) | ({yt_primary} if yt_primary else set())
    sp_artist_set = set(sp_norm.artists) | ({sp_primary} if sp_primary else set())
    yt_compact_set = {_compact_text(a) for a in yt_artist_set if a}
    sp_compact_set = {_compact_text(a) for a in sp_artist_set if a}

    artist_exact = bool(yt_primary and sp_primary) and (
        yt_primary == sp_primary or (bool(yt_compact) and yt_compact == sp_compact)
    )
    if artist_exact:
        artist_score = 0.42
    elif (
        (yt_primary and yt_primary in sp_artist_set)
        or (sp_primary and sp_primary in yt_artist_set)
        or (yt_compact and yt_compact in sp_compact_set)
        or (sp_compact and sp_compact in yt_compact_set)
    ):
        artist_score = 0.38
    elif yt_artist_set & sp_artist_set or yt_compact_set & sp_compact_set:
        shared = len(yt_compact_set & sp_compact_set)
        denom = max(len(yt_compact_set), len(sp_compact_set), 1)
        artist_score = 0.30 + 0.08 * (shared / denom)
    elif yt_primary and sp_primary:
        artist_sim = max(
            SequenceMatcher(None, yt_primary, sp_primary).ratio(),
            SequenceMatcher(None, yt_compact, sp_compact).ratio(),
        )
        artist_score = 0.34 * artist_sim if artist_sim >= 0.82 else 0.0
    else:
        artist_score = 0.0

    score = title_score + artist_score

    # 3) Strong identifier signals
    if isrc_match:
        score += 0.45
    if mbid_match:
        score += 0.20

    # 4) Remix identity bonus / penalty
    if remix_exact_match:
        score += 0.10
    elif remix_mismatch:
        score -= 0.25

    # 5) Duration prior when both track durations are known
    if (
        yt_duration_ms is not None
        and sp_duration_ms is not None
        and yt_duration_ms > 0
        and sp_duration_ms > 0
    ):
        diff_ratio = abs(yt_duration_ms - sp_duration_ms) / max(yt_duration_ms, sp_duration_ms)
        if diff_ratio <= 0.08:
            score += 0.05
        elif diff_ratio > 0.20:
            score -= 0.15

    # Hard EDM invariant: never auto-merge or provisionally link different remixes/VIPs/edits
    if remix_mismatch:
        score = min(score, REMIX_MISMATCH_CAP)

    score = round(max(0.0, min(1.0, score)), 4)

    if isrc_match and not remix_mismatch:
        method = "isrc"
    elif mbid_match and not remix_mismatch and not (title_exact and artist_exact):
        method = "mb_url"
    elif title_exact and artist_exact and not remix_mismatch:
        method = "normalized"
    else:
        method = "fuzzy"

    return score, method


def _get_or_create_recording(
    conn: sqlite3.Connection,
    sp_norm: NormalizedTrack,
    *,
    duration_ms: int | None = None,
) -> int:
    row = conn.execute(
        "SELECT id FROM recordings WHERE canonical_key = ?",
        (sp_norm.canonical_key,),
    ).fetchone()
    if row is not None:
        return int(row["id"])

    cur = conn.execute(
        """
        INSERT INTO recordings (
            primary_artist, title, remix_artist, duration_ms, canonical_key
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            sp_norm.display_artist,
            sp_norm.display_title,
            sp_norm.display_remix_artist,
            duration_ms,
            sp_norm.canonical_key,
        ),
    )
    return int(cur.lastrowid)


def match_youtube_spotify_tracks(db_path: Path | None = None) -> dict[str, int]:
    """Match discrete YouTube ``tracks`` rows against ``spotify_tracks`` rows.

    - Auto-links pairs with confidence >= 0.90.
    - Creates provisional links (reviewed=0) for 0.70 <= confidence < 0.90.
    - Skips pairs with confidence < 0.70.
    - Preserves all existing manual review decisions (reviewed=1 or rejected=1).
    """
    target = init_db(db_path)

    with get_connection(target) as conn:
        yt_rows = conn.execute(
            """
            SELECT
                t.id,
                t.video_id,
                t.artist,
                t.title,
                t.remix_artist,
                v.classification,
                v.duration_seconds
            FROM tracks t
            JOIN videos v ON v.video_id = t.video_id
            WHERE v.classification IN ('live_set', 'yt_music')
            ORDER BY t.id
            """
        ).fetchall()

        sp_rows = conn.execute(
            """
            SELECT
                spotify_track_id,
                track_name,
                artist_name,
                remix_artist
            FROM spotify_tracks
            ORDER BY spotify_track_id
            """
        ).fetchall()

        if not yt_rows or not sp_rows:
            rec_count = int(
                conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0]
            )
            return {
                "auto_linked": 0,
                "provisional": 0,
                "unmatched": len(yt_rows),
                "recordings": rec_count,
            }

        # Existing manual decisions on youtube_track links must never be overwritten
        existing_yt_links: dict[str, sqlite3.Row] = {
            row["source_item_id"]: row
            for row in conn.execute(
                """
                SELECT id, recording_id, source_item_id, confidence, reviewed, rejected
                FROM recording_links
                WHERE source = 'youtube_track'
                """
            ).fetchall()
        }

        # Normalize and index Spotify tracks for fast candidate retrieval
        sp_entries: list[tuple[sqlite3.Row, NormalizedTrack]] = []
        by_canonical: dict[str, list[int]] = defaultdict(list)
        by_title: dict[str, list[int]] = defaultdict(list)
        by_artist: dict[str, list[int]] = defaultdict(list)

        for row in sp_rows:
            if _is_placeholder(row["track_name"]) or _is_placeholder(row["artist_name"]):
                continue
            norm = normalize_track_identity(
                row["artist_name"],
                row["track_name"],
                row["remix_artist"],
            )
            if not norm.core_title or not norm.primary_artist:
                continue
            idx = len(sp_entries)
            sp_entries.append((row, norm))
            by_canonical[norm.canonical_key].append(idx)
            by_title[norm.core_title].append(idx)
            for a in norm.artists:
                by_artist[a].append(idx)
                by_artist[_compact_text(a)].append(idx)

        auto_linked = 0
        provisional = 0
        unmatched = 0

        for yt_row in yt_rows:
            yt_item_id = str(yt_row["id"])
            existing = existing_yt_links.get(yt_item_id)
            if existing is not None and (existing["reviewed"] == 1 or existing["rejected"] == 1):
                if existing["rejected"] == 0:
                    auto_linked += 1
                else:
                    unmatched += 1
                continue

            if _is_placeholder(yt_row["title"]) or _is_placeholder(yt_row["artist"]):
                unmatched += 1
                continue

            yt_norm = normalize_track_identity(
                yt_row["artist"],
                yt_row["title"],
                yt_row["remix_artist"],
            )
            if not yt_norm.core_title or not yt_norm.primary_artist:
                unmatched += 1
                continue

            # Candidate lookup: canonical key -> exact title -> shared artist
            candidate_idxs: set[int] = set()
            candidate_idxs.update(by_canonical.get(yt_norm.canonical_key, ()))
            candidate_idxs.update(by_title.get(yt_norm.core_title, ()))
            for a in yt_norm.artists:
                candidate_idxs.update(by_artist.get(a, ()))
                candidate_idxs.update(by_artist.get(_compact_text(a), ()))

            if not candidate_idxs:
                # Fallback scan only when artist spelling may be fuzzy (e.g. typo)
                candidate_idxs = set(range(len(sp_entries)))

            best_score = 0.0
            best_method = "fuzzy"
            best_idx: int | None = None

            for idx in sorted(candidate_idxs):
                _, sp_norm = sp_entries[idx]
                score, method = score_track_pair(yt_norm, sp_norm)
                if score > best_score:
                    best_score = score
                    best_method = method
                    best_idx = idx

            if best_idx is None or best_score < PROVISIONAL_THRESHOLD:
                # Remove stale unreviewed link if score dropped below threshold
                if existing is not None and existing["reviewed"] == 0 and existing["rejected"] == 0:
                    conn.execute("DELETE FROM recording_links WHERE id = ?", (existing["id"],))
                unmatched += 1
                continue

            sp_row, sp_norm = sp_entries[best_idx]
            recording_id = _get_or_create_recording(conn, sp_norm)

            # Link ALL Spotify tracks sharing the same canonical_key to this recording
            # (e.g. Extended URI + Account-data name: track for the exact same song)
            for same_idx in by_canonical.get(sp_norm.canonical_key, [best_idx]):
                same_sp_row = sp_entries[same_idx][0]
                conn.execute(
                    """
                    INSERT INTO recording_links (
                        recording_id, source, source_item_id, confidence,
                        match_method, reviewed, rejected
                    ) VALUES (?, 'spotify', ?, 1.0, 'normalized', 1, 0)
                    ON CONFLICT(source, source_item_id) DO NOTHING
                    """,
                    (recording_id, same_sp_row["spotify_track_id"]),
                )

            conn.execute(
                """
                INSERT INTO recording_links (
                    recording_id, source, source_item_id, confidence,
                    match_method, reviewed, rejected
                ) VALUES (?, 'youtube_track', ?, ?, ?, 0, 0)
                ON CONFLICT(source, source_item_id) DO UPDATE SET
                    recording_id=excluded.recording_id,
                    confidence=excluded.confidence,
                    match_method=excluded.match_method
                WHERE recording_links.reviewed = 0 AND recording_links.rejected = 0
                """,
                (recording_id, yt_item_id, best_score, best_method),
            )

            if best_score >= AUTO_LINK_THRESHOLD:
                auto_linked += 1
            else:
                provisional += 1

        rec_count = int(
            conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0]
        )

    return {
        "auto_linked": auto_linked,
        "provisional": provisional,
        "unmatched": unmatched,
        "recordings": rec_count,
    }


def list_provisional_matches(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return unreviewed provisional matches (0.70 <= confidence < 0.90)."""
    target = init_db(db_path)
    with get_connection(target) as conn:
        rows = conn.execute(
            """
            SELECT
                rl.id AS link_id,
                rl.recording_id,
                rl.source_item_id,
                rl.confidence,
                rl.match_method,
                t.id AS track_id,
                t.video_id,
                t.artist AS yt_artist,
                t.title AS yt_title,
                t.remix_artist AS yt_remix_artist,
                r.primary_artist AS rec_artist,
                r.title AS rec_title,
                r.remix_artist AS rec_remix_artist,
                (
                    SELECT st.spotify_track_id
                    FROM recording_links sl
                    JOIN spotify_tracks st ON st.spotify_track_id = sl.source_item_id
                    WHERE sl.recording_id = rl.recording_id
                      AND sl.source = 'spotify'
                      AND sl.rejected = 0
                    ORDER BY sl.id
                    LIMIT 1
                ) AS spotify_track_id,
                (
                    SELECT st.artist_name
                    FROM recording_links sl
                    JOIN spotify_tracks st ON st.spotify_track_id = sl.source_item_id
                    WHERE sl.recording_id = rl.recording_id
                      AND sl.source = 'spotify'
                      AND sl.rejected = 0
                    ORDER BY sl.id
                    LIMIT 1
                ) AS sp_artist,
                (
                    SELECT st.track_name
                    FROM recording_links sl
                    JOIN spotify_tracks st ON st.spotify_track_id = sl.source_item_id
                    WHERE sl.recording_id = rl.recording_id
                      AND sl.source = 'spotify'
                      AND sl.rejected = 0
                    ORDER BY sl.id
                    LIMIT 1
                ) AS sp_title
            FROM recording_links rl
            JOIN recordings r ON r.id = rl.recording_id
            LEFT JOIN tracks t ON CAST(rl.source_item_id AS INTEGER) = t.id
            WHERE rl.source = 'youtube_track'
              AND rl.reviewed = 0
              AND rl.rejected = 0
              AND rl.confidence >= ?
              AND rl.confidence < ?
            ORDER BY rl.confidence DESC, rl.id ASC
            """,
            (PROVISIONAL_THRESHOLD, AUTO_LINK_THRESHOLD),
        ).fetchall()

    return [
        {
            "link_id": int(row["link_id"]),
            "recording_id": int(row["recording_id"]),
            "confidence": float(row["confidence"]),
            "match_method": row["match_method"],
            "youtube": {
                "track_id": int(row["track_id"]) if row["track_id"] is not None else None,
                "video_id": row["video_id"],
                "artist": row["yt_artist"],
                "title": row["yt_title"],
                "remix_artist": row["yt_remix_artist"],
            },
            "spotify": {
                "spotify_track_id": row["spotify_track_id"],
                "artist": row["sp_artist"] or row["rec_artist"],
                "title": row["sp_title"] or row["rec_title"],
                "remix_artist": row["rec_remix_artist"],
            },
        }
        for row in rows
    ]


def set_match_review(
    db_path: Path | None,
    link_id: int,
    *,
    approve: bool,
) -> dict[str, Any]:
    """Approve or reject a recording_links entry by id (preserved on future runs)."""
    target = init_db(db_path)
    rejected_val = 0 if approve else 1
    with get_connection(target) as conn:
        existing = conn.execute(
            """
            SELECT id, recording_id, source, source_item_id, confidence, match_method
            FROM recording_links
            WHERE id = ?
            """,
            (link_id,),
        ).fetchone()
        if existing is None:
            raise LookupError(f"recording_link id {link_id} not found")

        conn.execute(
            """
            UPDATE recording_links
            SET reviewed = 1, rejected = ?
            WHERE id = ?
            """,
            (rejected_val, link_id),
        )

    return {
        "link_id": int(existing["id"]),
        "recording_id": int(existing["recording_id"]),
        "source": existing["source"],
        "source_item_id": existing["source_item_id"],
        "confidence": float(existing["confidence"]),
        "match_method": existing["match_method"],
        "reviewed": 1,
        "rejected": rejected_val,
        "approved": approve,
    }
