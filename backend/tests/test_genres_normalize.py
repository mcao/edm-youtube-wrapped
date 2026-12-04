"""Unit tests for genre tag normalization (offline, no network)."""

from __future__ import annotations

from ingest.genres import (
    GENRE_ALIASES,
    SKIP_TAGS,
    normalize_tag,
    normalize_tags,
)


def test_normalize_tag_aliases_common_edm_labels():
    assert normalize_tag("drum and bass") == "Drum & Bass"
    assert normalize_tag("DnB") == "Drum & Bass"
    assert normalize_tag("tech-house") == "Tech House"
    assert normalize_tag("psy-trance") == "Psytrance"
    assert normalize_tag("ukg") == "UK Garage"
    assert normalize_tag("hip hop") == "Hip-Hop"
    assert normalize_tag("EDM") == "EDM"
    assert normalize_tag("  House  ") == "House"


def test_normalize_tag_skips_noise_and_empty():
    assert normalize_tag("") is None
    assert normalize_tag("   ") is None
    for noise in SKIP_TAGS:
        assert normalize_tag(noise) is None
    assert normalize_tag("seen live") is None
    assert normalize_tag("favorites") is None


def test_normalize_tag_no_dead_mixed_case_alias_keys():
    assert "dnB" not in GENRE_ALIASES
    assert all(k == k.lower() for k in GENRE_ALIASES)
    assert normalize_tag("DnB") == "Drum & Bass"


def test_normalize_tag_soft_match_longest_key_and_word_boundaries():
    # Longest matching alias key wins over shorter prefixes/substrings.
    assert normalize_tag("riddim mix pack") == "Riddim"
    assert normalize_tag("phonk night") == "Phonk"
    assert normalize_tag("deep house music") == "Deep House"
    assert normalize_tag("tech house vibes") == "Tech House"
    assert normalize_tag("melodic techno session") == "Melodic Techno"
    assert normalize_tag("liquid drum & bass") == "Drum & Bass"
    assert normalize_tag("contemporary r&b") == "R&B"
    assert normalize_tag("east coast hip-hop") == "Hip-Hop"
    # Word boundaries prevent substring false positives ("pop", "rap", "wave", "bass")
    assert normalize_tag("popular") != "Pop"
    assert normalize_tag("scraping") != "Hip-Hop"
    assert normalize_tag("microwave") != "Wave"
    assert normalize_tag("ambassador") != "Bass"


def test_normalize_tag_rejects_nationality_role_and_meta_tags():
    for non_genre in (
        "american",
        "British",
        "dutch",
        "swedish",
        "dj",
        "producer",
        "male vocalists",
        "female vocalists",
        "seen live",
        "berlin",
    ):
        assert normalize_tag(non_genre) is None, f"Expected None for {non_genre!r}"


def test_normalize_tag_title_cases_short_unknown_alpha():
    assert normalize_tag("shoegaze") == "Shoegaze"
    # Too long / non-alpha (and no alias substring) → dropped
    assert normalize_tag("this is a very long unknown tag name") is None
    assert normalize_tag("genre#1") is None


def test_normalize_tags_merges_aliases_and_sorts_by_weight():
    merged = normalize_tags(
        [
            ("drum and bass", 3.0),
            ("dnb", 2.0),
            ("house", 4.0),
            ("seen live", 99.0),
            ("", 1.0),
            ("techno", 1.5),
        ]
    )
    assert dict(merged)["Drum & Bass"] == 5.0  # 3 + 2 merged
    assert dict(merged)["House"] == 4.0
    assert dict(merged)["Techno"] == 1.5
    assert all(tag != "seen live" for tag, _ in merged)
    # Descending weight order
    weights = [w for _, w in merged]
    assert weights == sorted(weights, reverse=True)
    assert merged[0][0] == "Drum & Bass"


def test_normalize_tags_preserves_canonical_passthrough_via_alias_values():
    # Values already in alias map still resolve through lowercase keys
    assert set(GENRE_ALIASES.values())  # sanity: aliases populated
    assert normalize_tags([("Hardstyle", 1.0), ("hardstyle", 2.0)]) == [
        ("Hardstyle", 3.0)
    ]
