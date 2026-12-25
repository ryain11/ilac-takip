"""Turkish-aware text normalization and dosage strength extraction."""

from __future__ import annotations

from functools import lru_cache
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

_THOUSANDS_RE = re.compile(r"(?<![\d.])([1-9]\d{0,2}(?:\.\d{3})+)(?!\d)")
_NON_ALNUM_RE = re.compile(r"(\d)\s*/\s*(?=\d)|[^a-z0-9.%]+")
_SENTENCE_DOT_RE = re.compile(r"(?<!\d)\.|\.(?!\d)")
_NUMBER_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mcg|ug|mg|g|ml|l|iu|%)")
_STRENGTH_RE = re.compile(
    r"(?<![a-z0-9])(\d+(?:[.,]\d+)?(?:/\d+(?:[.,]\d+)?)*)\s*(mcg|ug|mg|g|ml|l|iu|%)(?![a-z])"
)
_PERCENT_PREFIX_RE = re.compile(r"(?<![a-z0-9])%\s*(\d+(?:[.,]\d+)?)(?![a-z0-9])")
_AIM_ID_RE = re.compile(r"^\][A-Za-z]\d")
_GS1_GTIN_RE = re.compile(r"^(?:\(01\)|01)\s*(\d{14})")


@lru_cache(maxsize=16384)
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
    text = _THOUSANDS_RE.sub(lambda m: m.group(1).replace(".", ""), text)
    text = text.replace(",", ".")
    text = _NON_ALNUM_RE.sub(lambda m: f"{m.group(1)}/" if m.group(1) else " ", text)
    text = _SENTENCE_DOT_RE.sub(" ", text)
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
    return f"{unit}:{format(amount, '.6f').rstrip('0').rstrip('.')}"


def extract_strengths(normalized_text: str) -> frozenset[str]:
    """Extract canonical dosage strengths from already normalized text.

    Mass units are converted to mg and volume units to ml so ``0.5 g`` and
    ``500 mg`` are treated as the same strength. Other units (iu, %) are kept.
    """
    if not normalized_text:
        return frozenset()
    found: set[str] = set()
    for match in _STRENGTH_RE.finditer(normalized_text):
        amounts, unit = match.groups()
        if unit == "ug":
            unit = "mcg"
        for amount in amounts.split("/"):
            found.add(_canonical_strength(amount, unit))
    for match in _PERCENT_PREFIX_RE.finditer(normalized_text):
        found.add(_canonical_strength(match.group(1), "%"))
    return frozenset(found)


def extract_gtin(value: str | None) -> str | None:
    """Return the GTIN-14 of a GS1 scan (``01`` application identifier).

    Accepts the raw scanned string with an optional symbology identifier
    (``]d2``), the ``01`` form and the human-readable ``(01)`` form.
    """
    if not value:
        return None
    match = _GS1_GTIN_RE.match(_AIM_ID_RE.sub("", value.strip()))
    return match.group(1) if match else None
