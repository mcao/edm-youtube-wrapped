"""Smart splitting of collaboration & featured artist credit strings."""

from __future__ import annotations

import re

# Curated case-insensitive allowlist of real duos, groups, and stylized artist names
# that contain characters (`&`, `+`, `,`, `and`, `Λ`, `≡`, `☰`, etc.) which would
# otherwise be split as collaboration delimiters.
PROTECTED_ARTIST_NAMES: tuple[str, ...] = (
    # Duos / groups with &, +, ,, and, symbols
    "Chase & Status",
    "Chase and Status",
    "Above & Beyond",
    "Above and Beyond",
    "Matisse & Sadko",
    "Matisse and Sadko",
    "Axwell Λ Ingrosso",
    "Axwell /\\ Ingrosso",
    "Axwell & Ingrosso",
    "Third ≡ Party",
    "Third ☰ Party",
    "Third Party",
    "Sultan + Shepard",
    "Sultan & Shepard",
    "Eli & Fur",
    "Eli and Fur",
    "W&W",
    "Dimitri Vegas & Like Mike",
    "Lucas & Steve",
    "Sunnery James & Ryan Marciano",
    "D-Block & S-te-Fan",
    "Aly & Fila",
    "Gabriel & Dresden",
    "Super8 & Tab",
    "Camo & Krooked",
    "Walker & Royce",
    "Jam & Spoon",
    "Gladys Knight & The Pips",
    "Simon & Garfunkel",
    "Florence + The Machine",
    "Florence and the Machine",
    "Mumford & Sons",
    "Earth, Wind & Fire",
    "Hall & Oates",
    "Of Monsters and Men",
    "Tegan and Sara",
    "Dan + Shay",
    "Brooks & Dunn",
    "Big & Rich",
    "Angus & Julia Stone",
    "Belle and Sebastian",
    "Coheed and Cambria",
    "Aly & AJ",
    "Mike & The Mechanics",
    "Hootie & the Blowfish",
    "Tears for Fears",
    "Tyler, The Creator",
    "&ME",
    # Stylized / multi-word EDM & electronic artists
    "RÜFÜS DU SOL",
    "Fred again..",
    "BUNT.",
    "Everything Always",
    "Gorgon City",
    "Swedish House Mafia",
    "The Chainsmokers",
    "Seven Lions",
    "Zeds Dead",
    "Adventure Club",
    "Ganja White Night",
    "Hybrid Minds",
    "Delta Heavy",
    "Pegboard Nerds",
    "Breathe Carolina",
    "Cash Cash",
    "Cosmic Gate",
    "Infected Mushroom",
    "Knife Party",
    "Major Lazer",
    "Duck Sauce",
    "Dog Blood",
    "Jack Ü",
    "Silk City",
    "Purple Disco Machine",
    "Sonny Fodera",
    "Tale Of Us",
    "Mind Against",
    "Agents Of Time",
    "Bob Moses",
    "CamelPhat",
    "Two Shell",
    "Joy Anonymous",
    "Barry Can't Swim",
    "Sammy Virji",
    "Interplanetary Criminal",
    "Nia Archives",
    "Charlotte de Witte",
    "Amelie Lens",
    "Sara Landry",
    "Lilly Palmer",
    "Armin van Buuren",
    "Martin Garrix",
    "John Summit",
    "Dom Dolla",
    "Four Tet",
    "Chris Lake",
    "Oliver Heldens",
    "Don Diablo",
    "Lost Frequencies",
    "Robin Schulz",
    "Felix Jaehn",
    "Jonas Blue",
    "Joel Corry",
    "Becky Hill",
    "Jax Jones",
    "Andy C",
    "A.M.C",
    "Sub Focus",
    "Culture Shock",
    "Sub Zero Project",
    "Da Tweekaz",
    "Sound Rush",
    "Nicky Romero",
    "Steve Aoki",
    "Timmy Trumpet",
    "Vini Vici",
    "Alan Walker",
    "DJ Snake",
    "Yellow Claw",
    "Daily Bread",
    "Pretty Lights",
    "Big Gigantic",
    "Jade Cicada",
    "Liquid Stranger",
    "Of The Trees",
    "Sullivan King",
    "Svdden Death",
    "Ray Volpe",
    "LEVEL UP",
    "Indira Paganotto",
    "Nico Moreno",
    "I Hate Models",
    "Reinier Zonneveld",
    "Adam Beyer",
    "Richie Hawtin",
    "Carl Cox",
    "Boris Brejcha",
    "Stephan Bodzin",
    "Ben Böhmer",
    "Lane 8",
    "Jamie xx",
    "Peggy Gou",
    "Honey Dijon",
    "Michael Bibi",
    "Chris Stussy",
    "Odd Mob",
    "Wax Motif",
    "AC Slater",
    "No Redemption",
    "Julian Jordan",
    "Seth Hills",
    "Justin Mylo",
    "Mike Williams",
    "Sam Feldt",
)

_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)
_LEADING_DECOR_RE = re.compile(r"^\s*(?:[|•·]+|[-–—]+\s+)+")
_TRAILING_DECOR_RE = re.compile(r"(?:\s+[|•·–—-]+|[|•·]+)\s*$")
_WHITESPACE_RE = re.compile(r"\s+")

# Parenthesized / bracketed featured credits like "(feat. Conrad Sewell)" or "[ft. Oaks & Declan]"
_PAREN_FEAT_RE = re.compile(
    r"[\(\[]\s*(?:featuring|feat\.?|ft\.?|with)\s+([^\)\]]+)[\)\]]",
    re.IGNORECASE,
)

# Collaboration and bare featured credit delimiters.
# Note: `x`, `vs`, `vs.`, `and`, `ft`, `ft.`, `feat`, `feat.`, `featuring`, `with`
# all require whitespace boundaries so artist names like "ISOxo", "Kx5", "Skrillex",
# "Slander", "Alesso", "Maddix" are never split.
_SPLIT_DELIM_RE = re.compile(
    r"(?:"
    r"\s+(?:featuring|feat\.?|ft\.?|with)\s+"
    r"|\s+vs\.?\s+"
    r"|\s+x\s+"
    r"|\s+and\s+"
    r"|\s*[&×+,]\s*"
    r")",
    re.IGNORECASE,
)

_SENTINEL_PREFIX = "\x00PROT"
_SENTINEL_SUFFIX = "\x00"
_SENTINEL_RE = re.compile(r"\x00PROT(\d+)\x00")


def _compile_protected_pattern(names: tuple[str, ...]) -> re.Pattern[str]:
    # Deduplicate and sort longest-first so compound names like
    # "Dimitri Vegas & Like Mike" match before any shorter substring.
    unique_sorted = sorted(
        {name.strip() for name in names if name.strip()},
        key=len,
        reverse=True,
    )
    parts: list[str] = []
    for name in unique_sorted:
        escaped = re.escape(name)
        prefix = r"(?<!\w)" if name[0].isalnum() else r"(?<!\S)"
        suffix = r"(?!\w)" if name[-1].isalnum() else r"(?=$|[\s,;&+×/|()\[\]])"
        parts.append(f"{prefix}{escaped}{suffix}")
    return re.compile("|".join(parts), re.IGNORECASE)


_PROTECTED_RE = _compile_protected_pattern(PROTECTED_ARTIST_NAMES)


def clean_artist_credit_display(raw: str | None) -> str:
    """Clean a raw artist display string without splitting collaborations."""
    text = (raw or "").strip()
    if not text:
        return ""
    text = _TOPIC_SUFFIX_RE.sub("", text).strip()
    text = _LEADING_DECOR_RE.sub("", text).strip()
    text = _TRAILING_DECOR_RE.sub("", text).strip()
    return _WHITESPACE_RE.sub(" ", text)


def _clean_credit_fragment(fragment: str) -> str:
    text = _TOPIC_SUFFIX_RE.sub("", fragment.strip()).strip()
    text = _LEADING_DECOR_RE.sub("", text).strip()
    text = _TRAILING_DECOR_RE.sub("", text).strip()
    # Strip stray wrapping brackets/parens/quotes/punctuation while preserving trailing dots (e.g. "Fred again..", "BUNT.")
    text = text.strip(" \t\r\n,;&+×()[]")
    text = _TOPIC_SUFFIX_RE.sub("", text).strip()
    return _WHITESPACE_RE.sub(" ", text)


def split_artist_credits(raw: str | None) -> list[str]:
    """Split a collaboration/featured artist string into individual artist names.

    Protected duos and stylized artist names (e.g. ``Chase & Status``,
    ``Above & Beyond``, ``Matisse & Sadko``, ``Third ≡ Party``,
    ``Florence + The Machine``) are preserved intact even inside compound credits.
    """
    cleaned = clean_artist_credit_display(raw)
    if not cleaned:
        return []

    # 1) Protect known duo / stylized artist names with temporary sentinel tokens
    protected_tokens: list[str] = []

    def _stash_protected(match: re.Match[str]) -> str:
        idx = len(protected_tokens)
        protected_tokens.append(match.group(0).strip())
        return f"{_SENTINEL_PREFIX}{idx}{_SENTINEL_SUFFIX}"

    masked = _PROTECTED_RE.sub(_stash_protected, cleaned)

    # 2) Unwrap parenthesized/bracketed featured credits into comma-delimited credits
    masked = _PAREN_FEAT_RE.sub(lambda m: f", {m.group(1)}", masked)

    # 3) Split on collaboration & featured markers
    raw_parts = _SPLIT_DELIM_RE.split(masked)

    # 4) Restore sentinels, clean each part, and deduplicate case-insensitively
    def _restore(text: str) -> str:
        return _SENTINEL_RE.sub(lambda m: protected_tokens[int(m.group(1))], text)

    results: list[str] = []
    seen: set[str] = set()
    for part in raw_parts:
        restored = _clean_credit_fragment(_restore(part))
        if not restored:
            continue
        key = restored.lower()
        if key in seen:
            continue
        seen.add(key)
        results.append(restored)

    return results


_PLACEHOLDER_RE = re.compile(
    r"^(?:id(?:\s*[-–—/]\s*id)*|unknown(?:\s+artist)?|tbd|n/a|unreleased)$",
    re.IGNORECASE,
)
_NON_ALNUM_EDGE_RE = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)


def is_placeholder_name(name: str | None) -> bool:
    """Return True for placeholder artist/track names like ID, ID-ID, Unknown, TBD."""
    raw = re.sub(r"\s+", " ", (name or "").strip())
    if not raw:
        return True
    if _PLACEHOLDER_RE.match(raw):
        return True
    trimmed = _NON_ALNUM_EDGE_RE.sub("", raw).strip()
    if not trimmed:
        return False
    return bool(_PLACEHOLDER_RE.match(trimmed))


def collect_genre_lookup_artists(
    raw_artists: list[str] | tuple[str, ...],
    skip_keys: set[str],
) -> list[str]:
    """Expand raw track artist strings into unique non-placeholder solo/duo artists.

    Splitting collaboration credits before MusicBrainz/Gemini genre lookups avoids
    wasting API calls on every ``"A & B ft. C"`` combination when ``A``, ``B``,
    and ``C`` are already cached (or can be queried cleanly as individual artists).
    """
    pending: list[str] = []
    seen_keys: set[str] = set()
    for raw in raw_artists:
        for credit in split_artist_credits(raw):
            if is_placeholder_name(credit):
                continue
            key = credit.strip().lower()
            if not key or key in skip_keys or key in seen_keys:
                continue
            seen_keys.add(key)
            pending.append(credit)
    return pending

