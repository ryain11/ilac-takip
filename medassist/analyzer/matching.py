"""Fuzzy medication name, alias and active-ingredient matching."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import re

from ..models import MedicationSnapshot
from .normalizer import (
    extract_gtin,
    extract_strengths,
    normalize_identifier,
    normalize_text,
    tokenize,
)

# Tokens that describe the dosage form rather than the product identity.
# OCR may miss or vary these words, so they are not required for a match.
FORM_TOKENS = frozenset(
    {
        "tablet",
        "tableti",
        "film",
        "filmtablet",
        "kapsul",
        "kapsulu",
        "surup",
        "suruplu",
        "damla",
        "sprey",
        "merhem",
        "jel",
        "krem",
        "enjeksiyon",
        "solusyon",
        "suspansiyon",
        "oral",
        "adet",
    }
)

# Words that distinguish product variants (Parol vs Parol Plus). A variant
# word read on the package must also appear in the registered name or aliases.
VARIANT_TOKENS = frozenset(
    {
        "plus",
        "forte",
        "fort",
        "extra",
        "ekstra",
        "ultra",
        "retard",
        "sr",
        "xr",
        "depo",
        "junior",
        "duo",
        "max",
        "kids",
    }
)

_STRENGTH_TOKEN_RE = re.compile(
    r"^\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)*$|^%\d+(?:\.\d+)?$|^(?:mcg|ug|mg|g|ml|l|iu|%)$"
)


@dataclass(frozen=True)
class TextMatch:
    score: float
    name_score: float
    ingredient_score: float
    strength_conflict: bool
    source: str  # "name", "alias", "ingredient" or "none"
    variant_conflict: bool = False
    strength_read: bool = False


class OcrText:
    """Normalized OCR text prepared once and compared against every medication."""

    def __init__(self, normalized: str) -> None:
        self.normalized = normalized
        self.tokens = frozenset(tokenize(normalized))
        informative = [
            t
            for t in tokenize(normalized)
            if not _STRENGTH_TOKEN_RE.match(t) and t not in FORM_TOKENS
        ]
        self.strengths = extract_strengths(normalized)
        self.variant_tokens = self.tokens & VARIANT_TOKENS
        self.by_length: dict[int, list[str]] = {}
        for token in self.tokens:
            self.by_length.setdefault(len(token), []).append(token)
        self._matcher = SequenceMatcher(None)
        self._matcher.set_seq2(" ".join(informative))


def prepare_ocr(ocr_norm: str) -> OcrText:
    return OcrText(ocr_norm)


def _informative_tokens(normalized: str) -> list[str]:
    tokens = tokenize(normalized)
    informative = [
        t
        for t in tokens
        if not _STRENGTH_TOKEN_RE.match(t) and t not in FORM_TOKENS
    ]
    return informative or tokens


@lru_cache(maxsize=65536)
def _tokens_similar(needle: str, token: str) -> bool:
    return SequenceMatcher(None, needle, token).ratio() >= 0.86


def _token_matches(needle: str, ocr: OcrText) -> bool:
    if needle in ocr.tokens:
        return True
    # A similarity of at least 0.86 needs the lengths to be within about 0.75-1.33.
    for size in range(max(1, len(needle) * 7 // 10), len(needle) * 14 // 10 + 2):
        for token in ocr.by_length.get(size, ()):
            if _tokens_similar(needle, token):
                return True
    return False


def _similarity(candidate_norm: str, ocr: OcrText) -> tuple[float, float]:
    """Compare one normalized textual field against prepared OCR text.

    Returns ``(combined_score, token_coverage)``. Only the informative tokens
    (brand/ingredient words, not strength or form words) are compared, so a
    shared "40 mg film tablet" does not make two different products similar.
    """
    informative = _informative_tokens(candidate_norm)
    ocr._matcher.set_seq1(" ".join(informative))
    char_ratio = ocr._matcher.ratio()
    matched = 0.0
    for token in informative:
        if token in ocr.tokens:
            matched += 1.0
        elif _token_matches(token, ocr):
            matched += 0.9
    coverage = matched / len(informative)
    score = max(char_ratio, coverage * 0.92)
    return min(1.0, score), min(1.0, coverage)


def textual_similarity(candidate_text: str, ocr_text: str) -> tuple[float, float]:
    """Compare one canonical textual field against normalized OCR text.

    Returns ``(combined_score, token_coverage)``.
    """
    candidate_norm = normalize_text(candidate_text)
    if not candidate_norm or not ocr_text:
        return 0.0, 0.0
    return _similarity(candidate_norm, prepare_ocr(ocr_text))


def _strengths_conflict(med_strengths: frozenset[str], ocr_strengths: frozenset[str]) -> bool:
    if not med_strengths or not ocr_strengths:
        return False
    # OCR must not introduce a strength the registered product does not have.
    return not ocr_strengths.issubset(med_strengths)


def strengths_conflict(medication: MedicationSnapshot, ocr_norm: str) -> bool:
    """True when OCR reports a strength absent from the registered product."""
    med_strengths = extract_strengths(normalize_text(medication.dosage_strength))
    return _strengths_conflict(med_strengths, extract_strengths(ocr_norm))


def match_medication(
    medication: MedicationSnapshot, ocr: OcrText | str
) -> TextMatch:
    """Score a medication against normalized OCR text.

    Name/alias matches can reach full confidence. Active-ingredient-only
    matches (including aliases that only name the ingredient) are capped by
    the analyzer so they can never be auto-approved.
    """
    if isinstance(ocr, str):
        ocr = prepare_ocr(ocr)

    ingredient_norm = normalize_text(medication.active_ingredient)
    ingredient_score = 0.0
    ingredient_words: set[str] = set()
    if ingredient_norm:
        ingredient_words = set(_informative_tokens(ingredient_norm))
        ingredient_score, _coverage = _similarity(ingredient_norm, ocr)

    name_score = 0.0
    source = "none"
    identity_tokens: set[str] = set()
    for index, variant in enumerate([medication.name, *medication.aliases]):
        variant_norm = normalize_text(variant)
        if not variant_norm:
            continue
        identity_tokens.update(tokenize(variant_norm))
        score, _coverage = _similarity(variant_norm, ocr)
        if ingredient_words and set(_informative_tokens(variant_norm)) <= ingredient_words:
            ingredient_score = max(ingredient_score, score)
        elif score > name_score:
            name_score = score
            source = "name" if index == 0 else "alias"

    med_strengths = extract_strengths(normalize_text(medication.dosage_strength))
    conflict = _strengths_conflict(med_strengths, ocr.strengths)
    strength_read = bool(med_strengths) and med_strengths <= ocr.strengths
    variant_conflict = bool(ocr.variant_tokens - identity_tokens)

    if name_score >= ingredient_score:
        return TextMatch(
            score=name_score,
            name_score=name_score,
            ingredient_score=ingredient_score,
            strength_conflict=conflict,
            source=source if name_score > 0 else "none",
            variant_conflict=variant_conflict,
            strength_read=strength_read,
        )
    return TextMatch(
        score=ingredient_score,
        name_score=name_score,
        ingredient_score=ingredient_score,
        strength_conflict=conflict,
        source="ingredient" if ingredient_score > 0 else "none",
        variant_conflict=variant_conflict,
        strength_read=strength_read,
    )


def normalize_barcode(value: str | None) -> str:
    return normalize_identifier(value)


def barcode_keys(value: str | None) -> frozenset[str]:
    """Keys under which a scanned or stored barcode can be matched.

    Includes the GS1 GTIN of a DataMatrix scan and, for GTIN-14 values with a
    leading zero, the 13-digit EAN without it (same product).
    """
    raw = normalize_barcode(value)
    if not raw:
        return frozenset()
    keys = {raw}
    gtin = extract_gtin(value)
    if gtin:
        keys.add(gtin)
    for key in list(keys):
        if len(key) == 14 and key.isdigit() and key.startswith("0"):
            keys.add(key[1:])
    return frozenset(keys)
