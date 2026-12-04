"""Festival/venue normalization and monthly listening rhythm helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone, tzinfo
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import ListeningRhythm, MonthlyListening

MONTH_LABELS: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

MONTH_FULL_NAMES: tuple[str, ...] = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

WEEKDAY_NAMES: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

# Titles / event strings that clearly represent non-festival videos (vlogs,
# study playlists, podcasts, mixtapes, soundtracks) rather than live events.
_JUNK_EVENT_RE = re.compile(
    r"(?:"
    r"\badhd\b"
    r"|\bfocus\s+(?:music|support)\b"
    r"|\bpeak\s+focus\b"
    r"|\bdeep\s+work\b"
    r"|\bhigh\s+focus\b"
    r"|\bplaylist\b"
    r"|\bsoundtrack\b"
    r"|\bost\b"
    r"|\breacting\s+to\b"
    r"|\bmixing\s+contest\b"
    r"|\bscreen\s+test\b"
    r"|\bhdr\s+video\b"
    r"|\btravel\s+hacking\b"
    r"|\btech\s+upgrade\b"
    r"|\bhunger\s+games\b"
    r"|\beconomy\s+is\s+breaking\b"
    r"|\bworth\s+the\s+hype\b"
    r"|\bi\s+flew\b"
    r"|\boutwork\s+everyone\b"
    r"|\bbest\s+(?:remixes|songs)\s+of\b"
    r"|\bend\s+of\s+the\s+year\b"
    r"|\bprogressive\s+house\s+anthems\b"
    r"|\bfinal\s+week\b"
    r"|\bwarning:"
    r"|\bwhat\s+happens\s+when\b"
    r"|\bmixtape\b"
    r"|\?"
    r")",
    re.IGNORECASE,
)

# Ordered canonical festival / iconic venue aliases (most specific patterns first).
_CANONICAL_FESTIVAL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bultra\s+(?:music\s+festival\s+)?japan\b", re.IGNORECASE), "Ultra Japan"),
    (re.compile(r"\bultra\s+(?:music\s+festival\s+)?europe\b", re.IGNORECASE), "Ultra Europe"),
    (re.compile(r"\bultra\s+(?:music\s+festival\s+)?korea\b", re.IGNORECASE), "Ultra Korea"),
    (re.compile(r"\bultra\s+(?:music\s+festival\s+)?australia\b", re.IGNORECASE), "Ultra Australia"),
    (
        re.compile(
            r"\bultra\s+(?:music\s+festival\s+)?(?:\(\s*)?miami\b"
            r"|\bultra\s+music\s+festival\b"
            r"|\bumf(?:\s+miami)?\b",
            re.IGNORECASE,
        ),
        "Ultra Miami",
    ),
    (re.compile(r"\btomorrowland\s+winter\b", re.IGNORECASE), "Tomorrowland Winter"),
    (re.compile(r"\btomorrowland\s+brasil\b", re.IGNORECASE), "Tomorrowland Brasil"),
    (re.compile(r"\btomorrowland(?:\s+belgium)?\b", re.IGNORECASE), "Tomorrowland"),
    (
        re.compile(
            r"\bedc\s+(?:las\s+)?vegas\b|\belectric\s+daisy\s+carnival\s+(?:las\s+)?vegas\b",
            re.IGNORECASE,
        ),
        "EDC Las Vegas",
    ),
    (re.compile(r"\bedc\s+orlando\b", re.IGNORECASE), "EDC Orlando"),
    (re.compile(r"\bedc\s+m[eé]xico\b", re.IGNORECASE), "EDC Mexico"),
    (re.compile(r"\bred\s+rocks(?:\s+amphitheat(?:re|er))?\b", re.IGNORECASE), "Red Rocks"),
    (re.compile(r"\blost\s+lands(?:\s+music\s+festival)?\b", re.IGNORECASE), "Lost Lands"),
    (re.compile(r"\blollapalooza\s+chicago\b", re.IGNORECASE), "Lollapalooza Chicago"),
    (re.compile(r"\blollapalooza\b", re.IGNORECASE), "Lollapalooza"),
    (re.compile(r"\bcoachella\b", re.IGNORECASE), "Coachella"),
    (re.compile(r"\ba\s+state\s+of\s+trance\b|\basot\b", re.IGNORECASE), "A State of Trance"),
    (re.compile(r"\bboiler\s+room\b", re.IGNORECASE), "Boiler Room"),
    (re.compile(r"\bamsterdam\s+music\s+festival\b|\bamf\b", re.IGNORECASE), "AMF"),
    (re.compile(r"\b(?:the\s+)?gorge(?:\s+amphitheat(?:re|er))?\b", re.IGNORECASE), "The Gorge"),
    (re.compile(r"\bcow\s+palace\b", re.IGNORECASE), "Cow Palace"),
    (
        re.compile(r"\bstorm\s+(?:electronic\s+music\s+)?festival\b", re.IGNORECASE),
        "Storm Festival",
    ),
    (
        re.compile(r"\bsiam\s+songkran(?:\s+music\s+festival)?\b", re.IGNORECASE),
        "Siam Songkran",
    ),
    (re.compile(r"\bawakenings(?:\s+festival)?\b", re.IGNORECASE), "Awakenings"),
    (re.compile(r"\bcreamfields\b", re.IGNORECASE), "Creamfields"),
    (re.compile(r"\bdefqon\.?1\b", re.IGNORECASE), "Defqon.1"),
    (re.compile(r"\belectric\s+forest\b", re.IGNORECASE), "Electric Forest"),
    (re.compile(r"\belectric\s+zoo\b|\bezoo\b", re.IGNORECASE), "Electric Zoo"),
    (re.compile(r"\bbeyond\s+wonderland\b", re.IGNORECASE), "Beyond Wonderland"),
    (re.compile(r"\bescape\s+halloween\b", re.IGNORECASE), "Escape Halloween"),
    (re.compile(r"\bhard\s+summer\b", re.IGNORECASE), "Hard Summer"),
    (re.compile(r"\btime\s+warp\b", re.IGNORECASE), "Time Warp"),
    (re.compile(r"\bmovement\s+detroit\b", re.IGNORECASE), "Movement Detroit"),
    (re.compile(r"\bparookaville\b", re.IGNORECASE), "Parookaville"),
    (re.compile(r"\bmysteryland\b", re.IGNORECASE), "Mysteryland"),
    (re.compile(r"\bs2o\s+bangkok\b", re.IGNORECASE), "S2O Bangkok"),
    (re.compile(r"\bprintworks(?:\s+london)?\b", re.IGNORECASE), "Printworks"),
    (re.compile(r"\bdrumsheds\b", re.IGNORECASE), "Drumsheds"),
    (re.compile(r"\b(?:the\s+)?brooklyn\s+mirage\b", re.IGNORECASE), "Brooklyn Mirage"),
    (re.compile(r"\bcercle\b", re.IGNORECASE), "Cercle"),
)

_LIVE_VENUE_EXTRACT_RE = re.compile(
    r"(?:\blive\s+(?:at|from)\s+(?:the\s+)?|\s+@\s+|\s+\bat\s+)(.+)$",
    re.IGNORECASE,
)
_UNCLOSED_TRAILING_BRACKET_RE = re.compile(r"\s*[\(\[]\s*$")
_BRACKETED_TAG_RE = re.compile(
    r"\s*[\(\[]"
    r"\s*(?:"
    r"(?:19|20)\d{2}"
    r"|(?:official\s+)?(?:full|partial)(?:\s+dj)?\s+set\b[^\)\]]*"
    r"|4k(?:@?60(?:fps)?)?"
    r"|hd"
    r"|livestream"
    r"|w[e]?\s*\d+"
    r"|weekend\s*\d+"
    r"|day\s*\d+"
    r"|night\s*\d+"
    r"|ade"
    r"|\d{1,2}\s+[a-z]{3,9}\s+(?:19|20)\d{2}"
    r"|volume\s+corrected"
    r"|main\s*stage"
    r")\s*[\)\]]",
    re.IGNORECASE,
)
_BARE_NOISE_RE = re.compile(
    r"\b(?:"
    r"(?:official\s+)?(?:full|partial)[-\s]+(?:dj\s+)?set"
    r"|4k(?:@?60(?:fps)?)?"
    r"|livestream"
    r"|main\s*stage"
    r"|weekend\s*\d+"
    r"|we\d+"
    r"|w\d+"
    r"|day\s*\d+"
    r"|night\s*\d+"
    r"|(?:\d{4}-\d{2}-\d{2})"
    r"|(?:\d{2}\.\d{2}\.\d{4})"
    r"|(?:19|20)\d{2}"
    r")\b",
    re.IGNORECASE,
)
_PIPE_SPLIT_RE = re.compile(r"\s*\|\s*")
_NON_VENUE_SUFFIX_RE = re.compile(r"\b(?:live|full\s+set|dj\s+set|set)\s*$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")

_ACRONYM_TOKENS = frozenset(
    {"EDC", "AMF", "LA", "NYC", "UK", "VIP", "ADE", "S2O", "UMF", "DJ", "II", "III", "BOS", "SF", "LDN", "LV"}
)
_MINOR_TITLE_WORDS = frozenset({"of", "the", "and", "in", "at", "on", "de", "la", "del"})


def _smart_title_case(text: str) -> str:
    """Title-case ALL-CAPS or all-lowercase venue names while preserving acronyms & mixed case."""
    has_upper = any(c.isupper() for c in text)
    has_lower = any(c.islower() for c in text)
    if has_upper and has_lower:
        return text

    words = text.split()
    out: list[str] = []
    for idx, word in enumerate(words):
        upper = word.upper()
        if upper in _ACRONYM_TOKENS:
            out.append(upper)
        elif idx > 0 and word.lower() in _MINOR_TITLE_WORDS:
            out.append(word.lower())
        else:
            out.append(word[:1].upper() + word[1:].lower())
    return " ".join(out)


def _match_canonical_festival(text: str) -> str | None:
    for pattern, canonical in _CANONICAL_FESTIVAL_PATTERNS:
        if pattern.search(text):
            return canonical
    return None


def normalize_festival_name(
    raw_event: str | None, video_title: str | None = None
) -> str | None:
    """Normalize a live-set event/venue name into a clean canonical label.

    Returns ``None`` for empty, junk, or unparsed non-event titles.
    """
    event = _WHITESPACE_RE.sub(" ", (raw_event or "").strip())
    title = _WHITESPACE_RE.sub(" ", (video_title or "").strip())

    if not event and not title:
        return None

    # Reject obvious non-festival videos (vlogs, podcasts, study playlists, OSTs)
    if event and _JUNK_EVENT_RE.search(event):
        return None
    if title and _JUNK_EVENT_RE.search(title):
        # If the title itself is clearly a vlog/playlist/mixtape, do not trust either field
        return None

    # 1) Match known festivals and iconic venues on raw_event first, then video_title
    if event:
        matched = _match_canonical_festival(event)
        if matched:
            return matched
    if title:
        matched = _match_canonical_festival(title)
        if matched:
            return matched

    # 2) Clean non-aliased real venue names from raw_event
    if not event:
        return None

    same_as_title = bool(title) and event.lower() == title.lower()
    venue_match = _LIVE_VENUE_EXTRACT_RE.search(event)
    if venue_match:
        candidate = venue_match.group(1).strip()
    else:
        # If event_name was just copied verbatim from a full video title with no
        # "@ / Live at / Live from" venue cue, ignore it as unparsed title noise.
        if same_as_title:
            return None
        candidate = event

    # Take first pipe segment if the second segment is stage/set metadata
    if "|" in candidate:
        candidate = _PIPE_SPLIT_RE.split(candidate)[0].strip()

    candidate = _UNCLOSED_TRAILING_BRACKET_RE.sub("", candidate).strip()
    candidate = _BRACKETED_TAG_RE.sub("", candidate).strip()
    candidate = _BARE_NOISE_RE.sub("", candidate).strip()
    candidate = _UNCLOSED_TRAILING_BRACKET_RE.sub("", candidate).strip()
    candidate = candidate.strip(" -–—|:,()[]")
    candidate = _NON_VENUE_SUFFIX_RE.sub("", candidate).strip(" -–—|:,()[]")
    candidate = _WHITESPACE_RE.sub(" ", candidate)

    if not candidate or len(candidate) < 2 or candidate.isdigit():
        return None
    # Guard against leftover full sentences or DJ-only strings
    if len(candidate) > 50 or len(candidate.split()) > 6:
        return None

    # Re-check canonical aliases after cleanup (e.g. stripped stage/date noise)
    matched = _match_canonical_festival(candidate)
    if matched:
        return matched

    return _smart_title_case(candidate)


_EVENT_YEAR_RE = re.compile(r"\b(199\d|20\d{2})\b")


def extract_event_year(
    raw_event: str | None, video_title: str | None = None
) -> int | None:
    """Extract a 4-digit festival/event year (1990-2099) from event_name or video title."""
    for candidate in (raw_event, video_title):
        if not candidate:
            continue
        match = _EVENT_YEAR_RE.search(candidate)
        if match:
            return int(match.group(1))
    return None


def _resolve_timezone(tz_name: str | None) -> tuple[tzinfo, str]:
    """Resolve an optional IANA timezone name, falling back safely to UTC."""
    if not tz_name:
        return timezone.utc, "UTC"
    cleaned = tz_name.strip()
    if not cleaned or cleaned.upper() == "UTC":
        return timezone.utc, "UTC"
    try:
        return ZoneInfo(cleaned), cleaned
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return timezone.utc, "UTC"


def _parse_listened_at(raw: Any) -> datetime | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _row_seconds(row: Mapping[str, Any]) -> int:
    for key in ("estimated_seconds", "duration_seconds", "seconds"):
        try:
            val = row[key]
        except (KeyError, IndexError, TypeError):
            continue
        if val is not None:
            return max(0, int(val))
    return 0


def _period_for_hour(hour: int) -> str:
    if 0 <= hour <= 4:
        return "Late Night"
    if 5 <= hour <= 11:
        return "Morning"
    if 12 <= hour <= 16:
        return "Afternoon"
    if 17 <= hour <= 20:
        return "Evening"
    return "Night Owl"


def build_listening_timeline(
    rows: Sequence[Mapping[str, Any]],
    year: int,
    tz_name: str | None = None,
) -> tuple[list[MonthlyListening], ListeningRhythm | None]:
    """Compute 12-month listening series and peak rhythm metrics in the target timezone."""
    target_tz, resolved_tz_name = _resolve_timezone(tz_name)
    month_seconds = [0] * 12
    month_counts = [0] * 12
    hour_seconds = [0] * 24
    hour_counts = [0] * 24
    weekday_seconds = [0] * 7
    weekday_counts = [0] * 7
    active_dates: set[str] = set()
    valid_listens = 0

    for row in rows:
        try:
            raw_ts = row["listened_at"]
        except (KeyError, IndexError, TypeError):
            continue
        dt = _parse_listened_at(raw_ts)
        if dt is None:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(target_tz)

        secs = _row_seconds(row)
        valid_listens += 1

        m_idx = dt.month - 1
        month_seconds[m_idx] += secs
        month_counts[m_idx] += 1

        h_idx = dt.hour
        hour_seconds[h_idx] += secs
        hour_counts[h_idx] += 1

        w_idx = dt.weekday()
        weekday_seconds[w_idx] += secs
        weekday_counts[w_idx] += 1

        active_dates.add(dt.date().isoformat())

    if valid_listens == 0:
        return [], None

    monthly = [
        MonthlyListening(
            month=f"{year}-{m_idx + 1:02d}",
            label=MONTH_LABELS[m_idx],
            hours=round(month_seconds[m_idx] / 3600, 1),
            listen_count=month_counts[m_idx],
        )
        for m_idx in range(12)
    ]

    peak_month_idx = max(
        range(12),
        key=lambda i: (month_seconds[i], month_counts[i], -i),
    )
    peak_hour = max(
        range(24),
        key=lambda h: (hour_seconds[h], hour_counts[h], -h),
    )
    peak_weekday_idx = max(
        range(7),
        key=lambda w: (weekday_seconds[w], weekday_counts[w], -w),
    )

    rhythm = ListeningRhythm(
        peak_month=MONTH_FULL_NAMES[peak_month_idx],
        peak_month_hours=round(month_seconds[peak_month_idx] / 3600, 1),
        peak_hour=peak_hour,
        peak_period=_period_for_hour(peak_hour),
        peak_weekday=WEEKDAY_NAMES[peak_weekday_idx],
        active_days=len(active_dates),
        timezone=resolved_tz_name,
    )

    return monthly, rhythm
