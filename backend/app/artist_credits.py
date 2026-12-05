"""Smart splitting of collaboration & featured artist credit strings."""

from __future__ import annotations

import re
import unicodedata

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

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)
_LEADING_DECOR_RE = re.compile(r"^\s*(?:[|•·]+|[-–—]+\s+)+")
_TRAILING_DECOR_RE = re.compile(r"(?:\s+[|•·–—-]+|[|•·]+)\s*$")
_LEADING_FEAT_RE = re.compile(
    r"^(?:featuring|feat\.?|ft\.?|with|w/|pres\.?|presents)\s+",
    re.IGNORECASE,
)
_TRAILING_COUNTRY_CODE_RE = re.compile(r"\s*\([A-Z]{2}\)\s*$")
_UNBALANCED_OPEN_PAREN_RE = re.compile(r"\s*\([^)]*$")
_WHITESPACE_RE = re.compile(r"\s+")

# Parenthesized / bracketed featured credits like "(feat. Conrad Sewell)" or "[ft. Oaks & Declan]"
_PAREN_FEAT_RE = re.compile(
    r"[\(\[]\s*(?:featuring|feat\.?|ft\.?|with)\s+([^\)\]]+)[\)\]]",
    re.IGNORECASE,
)
# Balanced non-featured parentheticals like "(Years & Years)" or "(UA)" that should not
# be split internally on `&`/`/` delimiters.
_BALANCED_PAREN_RE = re.compile(r"\([^()]*\)")

# Collaboration and bare featured credit delimiters.
# Note: `x`, `vs`, `vs.`, `and`, `ft`, `ft.`, `feat`, `feat.`, `featuring`, `with`,
# `w/`, `pres.`, `presents`, and spaced ` / ` all require whitespace boundaries so
# artist names like "ISOxo", "Kx5", "Skrillex", "Slander", "Alesso", "Maddix",
# "KI/KI", "AR/CO", and "NO/ME" are never split.
_SPLIT_DELIM_RE = re.compile(
    r"(?:"
    r"\s+(?:featuring|feat\.?|ft\.?|with|w/|pres\.?|presents)\s+"
    r"|\s+vs\.?\s+"
    r"|\s+x\s+"
    r"|\s+and\s+"
    r"|\s+/\s+"
    r"|\s*[&×+,]\s*"
    r")",
    re.IGNORECASE,
)

_SENTINEL_PREFIX = "\x00PROT"
_SENTINEL_SUFFIX = "\x00"
_SENTINEL_RE = re.compile(r"\x00PROT(\d+)\x00")
_CANON_SYMBOLS_RE = re.compile(r"[≡☰]+")
_CANON_DASHES_RE = re.compile(r"[-–—]+")
_CANON_QUOTES_RE = re.compile(r'["“”]+')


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


def canonical_artist_key(name: str | None) -> str:
    """Return a deduplication key folding diacritics, stylized symbols, and minor punctuation.

    Examples:
        ``Tiësto`` and ``Tiesto`` -> ``"tiesto"``
        ``Third ≡ Party``, ``Third ☰ Party``, and ``Third Party`` -> ``"third party"``
        ``Fred again..`` and ``Fred again…`` -> ``"fred again"``
        ``Pusha-T`` and ``Pusha T`` -> ``"pusha t"``
    """
    text = _CONTROL_CHARS_RE.sub("", (name or "").strip())
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("’", "'").replace("‘", "'").replace("…", "...")
    text = _CANON_QUOTES_RE.sub("", text)
    text = _CANON_SYMBOLS_RE.sub(" ", text)
    text = _CANON_DASHES_RE.sub(" ", text)
    text = text.lower().strip()
    text = text.rstrip(".")
    return _WHITESPACE_RE.sub(" ", text).strip()


def clean_artist_credit_display(raw: str | None) -> str:
    """Clean a raw artist display string without splitting collaborations."""
    text = _CONTROL_CHARS_RE.sub("", (raw or "").strip())
    if not text:
        return ""
    text = _TOPIC_SUFFIX_RE.sub("", text).strip()
    text = _LEADING_DECOR_RE.sub("", text).strip()
    text = _TRAILING_DECOR_RE.sub("", text).strip()
    return _WHITESPACE_RE.sub(" ", text)


def _clean_credit_fragment(fragment: str) -> str:
    text = _CONTROL_CHARS_RE.sub("", fragment.strip())
    text = _TOPIC_SUFFIX_RE.sub("", text).strip()
    text = _LEADING_DECOR_RE.sub("", text).strip()
    text = _TRAILING_DECOR_RE.sub("", text).strip()
    text = _TRAILING_COUNTRY_CODE_RE.sub("", text).strip()
    # Strip stray wrapping brackets/punctuation while preserving balanced trailing parens
    # (e.g. "Olly Alexander (Years & Years)") and trailing dots (e.g. "Fred again..", "BUNT.")
    text = text.strip(" \t\r\n,;&+×[]")
    if text.startswith("(") and text.endswith(")") and text.count("(") == 1 and text.count(")") == 1:
        text = text[1:-1].strip()
    elif text.count("(") > text.count(")"):
        text = _UNBALANCED_OPEN_PAREN_RE.sub("", text).strip()
    elif text.count(")") > text.count("("):
        text = text.rstrip(")").strip()
    text = _LEADING_FEAT_RE.sub("", text).strip()
    text = _TRAILING_COUNTRY_CODE_RE.sub("", text).strip()
    text = _TOPIC_SUFFIX_RE.sub("", text).strip()
    return _WHITESPACE_RE.sub(" ", text)


_MASHUP_SPLIT_RE = re.compile(r"\s+(?:vs\.?|w/)\s+", re.IGNORECASE)
_BARE_FEAT_SPLIT_RE = re.compile(r"\s+(?:featuring|feat\.?|ft\.?)\s+", re.IGNORECASE)


def split_primary_and_featured_artists(raw: str | None) -> tuple[list[str], list[str]]:
    """Split a credit string into ``(primary_artists, secondary_artists)``.

    Primary artists are the lead/collaborating artists on the main track (left side
    of any ``vs.`` / ``w/`` mashup, before any ``ft.`` / ``feat.`` / ``featuring`` /
    ``(with ...)`` markers). Featured vocalists and right-hand-side mashup acapella /
    sample artists (e.g. ``vs. Coldplay``, ``w/ Katy Perry``) are placed in
    ``secondary_artists`` so default Wrapped stats stay focused on primary EDM artists
    while letting users opt in to secondary credits.
    """
    cleaned = clean_artist_credit_display(raw)
    if not cleaned:
        return [], []

    # Protect known duo/stylized names before splitting mashups
    protected_tokens: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        idx = len(protected_tokens)
        protected_tokens.append(match.group(0).strip())
        return f"{_SENTINEL_PREFIX}{idx}{_SENTINEL_SUFFIX}"

    def _restore(text: str) -> str:
        prev = None
        cur = text
        while cur != prev:
            prev = cur
            cur = _SENTINEL_RE.sub(lambda m: protected_tokens[int(m.group(1))], cur)
        return cur

    masked = _PROTECTED_RE.sub(_stash, cleaned)
    chunks = _MASHUP_SPLIT_RE.split(masked)

    primaries: list[str] = []
    secondary: list[str] = []
    primary_seen: set[str] = set()
    secondary_seen: set[str] = set()

    for chunk_idx, chunk in enumerate(chunks):
        paren_feat_chunks: list[str] = []

        def _capture_paren_feat(match: re.Match[str]) -> str:
            paren_feat_chunks.append(_restore(match.group(1)))
            return ""

        without_paren_feat = _PAREN_FEAT_RE.sub(_capture_paren_feat, chunk)
        feat_match = _BARE_FEAT_SPLIT_RE.search(without_paren_feat)
        if feat_match:
            lead_raw = _restore(without_paren_feat[: feat_match.start()])
            trailing_feat_raw = _restore(without_paren_feat[feat_match.end() :])
            featured_sources = [trailing_feat_raw, *paren_feat_chunks]
        else:
            lead_raw = _restore(without_paren_feat)
            featured_sources = paren_feat_chunks

        if chunk_idx == 0:
            for credit in split_artist_credits(lead_raw):
                key = canonical_artist_key(credit) or credit.lower()
                if key not in primary_seen:
                    primary_seen.add(key)
                    primaries.append(credit)
        else:
            # Right-hand mashup halves (e.g. "vs. Coldplay", "w/ Katy Perry") go to secondary
            featured_sources = [lead_raw, *featured_sources]

        for feat_src in featured_sources:
            for credit in split_artist_credits(feat_src):
                key = canonical_artist_key(credit) or credit.lower()
                if key not in primary_seen and key not in secondary_seen:
                    secondary_seen.add(key)
                    secondary.append(credit)

    # Edge case: credit had only featured markers (e.g. "feat. Pedro Costa")
    if not primaries and secondary:
        return secondary, []

    return primaries, secondary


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

    # 2b) Protect remaining balanced non-featured parens (e.g. "(Years & Years)", "(UA)")
    # so collaboration delimiters inside parentheses do not shatter a single artist credit.
    masked = _BALANCED_PAREN_RE.sub(_stash_protected, masked)

    # 3) Split on collaboration & featured markers
    raw_parts = _SPLIT_DELIM_RE.split(masked)

    # 4) Restore sentinels, clean each part, and deduplicate canonically
    def _restore(text: str) -> str:
        # Restore twice in case a protected artist name sat inside a protected paren group.
        prev = None
        cur = text
        while cur != prev:
            prev = cur
            cur = _SENTINEL_RE.sub(lambda m: protected_tokens[int(m.group(1))], cur)
        return cur

    results: list[str] = []
    seen: set[str] = set()
    for part in raw_parts:
        restored = _clean_credit_fragment(_restore(part))
        if not restored:
            continue
        key = canonical_artist_key(restored) or restored.lower()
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

