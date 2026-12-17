"""Turkish-aware text normalization and dosage strength extraction."""

from __future__ import annotations

import re
import unicodedata

_TURKISH_TRANSLATION = str.maketrans(
    {
        "İ": "i",
        "I": "i",
        "ı": "i",
        "ğ": "g",
        "Ğ": "g",
        "ü": "u",
        "Ü": "u",
        "ş": "s",
        "Ş": "s",
        "ö": "o",
        "Ö": "o",
        "ç": "c",
        "Ç": "c",
        "â": "a",
        "Â": "a",
        "î": "i",
        "Î": "i",
        "û": "u",
        "Û": "u",
        "µ": "u",
        "μ": "u",
    }
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9.%]+")
_NUMBER_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mcg|ug|mg|g|ml|l|iu|%)")
_STRENGTH_RE = re.compile(
    r"(?<![a-z0-9])(\d+(?:[.,]\d+)?)\s*(mcg|ug|mg|g|ml|l|iu|%)(?![a-z])"
)


def normalize_text(value: str | None) -> str:
    """Return a lowercase, ASCII-folded, whitespace-collapsed representation.

    Turkish dotted/dotless i variants are mapped to ``i`` so OCR variations
    such as ``ILAC`` / ``İlaç`` / ``ilac`` compare equal. Decimal commas are
    converted to dots and strengths like ``500MG`` become ``500 mg``.
    """
    if not value:
        return ""
    text = value.translate(_TURKISH_TRANSLATION).lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace(",", ".")
    text = _NON_ALNUM_RE.sub(" ", text)
    text = _NUMBER_UNIT_RE.sub(lambda m: f"{m.group(1)} {m.group(2)}", text)
    return " ".join(text.split())


def normalize_identifier(value: str | None) -> str:
    """Normalize a barcode/QR/alias value for storage and lookup."""
    if not value:
        return ""
    return re.sub(r"\s+", "", value).strip().upper()


def tokenize(normalized_text: str) -> list[str]:
    return normalized_text.split()


def _canonical_strength(value: str, unit: str) -> str:
    amount = float(value.replace(",", "."))
    unit = unit.lower()
    if unit in {"mcg", "ug"}:
        amount /= 1000.0
        unit = "mg"
    elif unit == "g":
        amount *= 1000.0
        unit = "mg"
    elif unit == "l":
        amount *= 1000.0
        unit = "ml"
    # Normalize float noise (0.001 * 1000 etc.) while keeping readable values.
    amount = round(amount, 6)
    return f"{unit}:{amount:g}"


def extract_strengths(normalized_text: str) -> frozenset[str]:
    """Extract canonical dosage strengths from already normalized text.

    Mass units are converted to mg and volume units to ml so ``0.5 g`` and
    ``500 mg`` are treated as the same strength. Other units (iu, %) are kept.
    """
    if not normalized_text:
        return frozenset()
    found: set[str] = set()
    for match in _STRENGTH_RE.finditer(normalized_text):
        amount, unit = match.groups()
        if unit == "ug":
            unit = "mcg"
        found.add(_canonical_strength(amount, unit))
    return frozenset(found)
