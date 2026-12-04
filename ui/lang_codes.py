"""Google Translate language codes.

Covers the classic ~118-language Google Translate set. Newer codes from the
2024 expansion (ab, ace, ...) are not listed; if one is ever needed, add it
here and validation picks it up automatically.

Language names come from Babel's locale data, so they follow the interface
language. The few codes Babel does not know are covered by FALLBACK_NAMES.
"""

from __future__ import annotations

from babel import Locale

SUPPORTED_LANGUAGES: list[str] = [
    "af",
    "am",
    "ar",
    "as",
    "ay",
    "az",
    "be",
    "bg",
    "bho",
    "bm",
    "bn",
    "bs",
    "ca",
    "ceb",
    "co",
    "cy",
    "da",
    "de",
    "dog",
    "dv",
    "el",
    "en",
    "eo",
    "es",
    "et",
    "eu",
    "fa",
    "fi",
    "fr",
    "fy",
    "ga",
    "gd",
    "gl",
    "gu",
    "ha",
    "haw",
    "he",
    "hi",
    "hmn",
    "ht",
    "hu",
    "hy",
    "id",
    "ig",
    "is",
    "it",
    "ja",
    "jv",
    "ka",
    "kk",
    "km",
    "kn",
    "ko",
    "kri",
    "ku",
    "ky",
    "la",
    "lb",
    "lg",
    "ln",
    "lo",
    "lt",
    "lv",
    "mg",
    "mi",
    "mk",
    "ml",
    "mn",
    "mni-Mtei",
    "mr",
    "ms",
    "mt",
    "my",
    "ne",
    "nl",
    "no",
    "ny",
    "om",
    "or",
    "pa",
    "pl",
    "ps",
    "pt",
    "qu",
    "ro",
    "ru",
    "rw",
    "sa",
    "sd",
    "si",
    "sk",
    "sl",
    "sm",
    "so",
    "sq",
    "sr",
    "st",
    "su",
    "sv",
    "sw",
    "te",
    "tg",
    "th",
    "ti",
    "tk",
    "tl",
    "tr",
    "ts",
    "tt",
    "ug",
    "ur",
    "uz",
    "vi",
    "xh",
    "yo",
    "zh-CN",
    "zh-TW",
    "zu",
]

# Google codes missing from Babel's CLDR data, per interface language.
FALLBACK_NAMES: dict[str, dict[str, str]] = {
    "dog": {"en": "Dogri", "ru": "догри"},
    "kri": {"en": "Krio", "ru": "крио"},
    "mni-Mtei": {"en": "Meiteilon (Manipuri)", "ru": "мейтейлон (манипури)"},
    "zh-CN": {"en": "Chinese (Simplified)", "ru": "китайский (упрощённый)"},
    "zh-TW": {"en": "Chinese (Traditional)", "ru": "китайский (традиционный)"},
}

_LOOKUP = {code.lower(): code for code in SUPPORTED_LANGUAGES}


def normalize_lang(code: str) -> str | None:
    """Return the canonical code for ``code`` (case-insensitive) or None."""
    return _LOOKUP.get(code.strip().lower())


def language_name(code: str, locale: str = "en") -> str:
    """Human-readable name of a Google language code in ``locale``."""
    fallback = FALLBACK_NAMES.get(code, {})
    if fallback:
        return fallback.get(locale) or fallback["en"]
    return Locale.parse(locale).languages.get(code, code).capitalize()


def codes_overview(locale: str = "en") -> str:
    """Compact `<code> — name` listing (HTML, sorted by code) for the bot."""
    lines = [f"<code>{code}</code> — {language_name(code, locale)}" for code in sorted(SUPPORTED_LANGUAGES)]
    return "\n".join(lines)
