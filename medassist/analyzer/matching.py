"""Fuzzy medication name, alias and active-ingredient matching."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from ..models import MedicationSnapshot
from .normalizer import (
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

_STRENGTH_TOKEN_RE = re.compile(
    r"^\d+(?:\.\d+)?$|^(?:mcg|ug|mg|g|ml|l|iu|%)$"
)


@dataclass(frozen=True)
class TextMatch:
    score: float
    name_score: float
    ingredient_score: float
    strength_conflict: bool
    source: str  # "name", "alias", "ingredient" or "none"


def _informative_tokens(normalized: str) -> list[str]:
    tokens = tokenize(normalized)
    informative = [
        t
        for t in tokens
        if not _STRENGTH_TOKEN_RE.match(t) and t not in FORM_TOKENS
    ]
    return informative or tokens


def _token_matches(needle: str, haystack_tokens: list[str]) -> bool:
    if needle in haystack_tokens:
        return True
    for token in haystack_tokens:
        if SequenceMatcher(None, needle, token).ratio() >= 0.86:
            return True
    return False


def textual_similarity(candidate_text: str, ocr_text: str) -> tuple[float, float]:
    """Compare one canonical textual field against normalized OCR text.

    Returns ``(combined_score, token_coverage)``. The score rewards either a
    strong full-string similarity or full coverage of the informative tokens
    of the canonical field (brand + strength), while ignoring form words and
    extra OCR text on the package.
    """
    candidate_norm = normalize_text(candidate_text)
    if not candidate_norm or not ocr_text:
        return 0.0, 0.0
    char_ratio = SequenceMatcher(None, candidate_norm, ocr_text).ratio()
    canonical_tokens = tokenize(candidate_norm)
    ocr_tokens = tokenize(ocr_text)
    informative = _informative_tokens(candidate_norm)
    if not informative:
        return char_ratio, 0.0
    matched = 0.0
    for token in informative:
        if token in ocr_tokens:
            matched += 1.0
        elif _token_matches(token, ocr_tokens):
            matched += 0.9
    coverage = matched / len(informative)
    score = max(char_ratio, coverage * 0.92)
    return min(1.0, score), min(1.0, coverage)


def _strengths_conflict(med_strengths: frozenset[str], ocr_strengths: frozenset[str]) -> bool:
    if not med_strengths or not ocr_strengths:
        return False
    # OCR must not introduce a strength the registered product does not have.
    return not ocr_strengths.issubset(med_strengths)


def strengths_conflict(medication: MedicationSnapshot, ocr_norm: str) -> bool:
    """True when OCR reports a strength absent from the registered product."""
    med_strengths = extract_strengths(normalize_text(medication.dosage_strength))
    return _strengths_conflict(med_strengths, extract_strengths(ocr_norm))


def match_medication(medication: MedicationSnapshot, ocr_norm: str) -> TextMatch:
    """Score a medication against normalized OCR text.

    Name/alias matches can reach full confidence. Active-ingredient-only
    matches are capped by the analyzer so they can never be auto-approved.
    """
    ocr_strengths = extract_strengths(ocr_norm)
    med_strengths = extract_strengths(normalize_text(medication.dosage_strength))

    name_score = 0.0
    source = "none"
    name_variants = [medication.name, *medication.aliases]
    for variant in name_variants:
        score, _coverage = textual_similarity(variant, ocr_norm)
        if score > name_score:
            name_score = score
            source = "name" if variant == medication.name else "alias"

    ingredient_score = 0.0
    if medication.active_ingredient:
        ingredient_score, _coverage = textual_similarity(
            medication.active_ingredient, ocr_norm
        )

    conflict = _strengths_conflict(med_strengths, ocr_strengths)
    if name_score >= ingredient_score:
        return TextMatch(
            score=name_score,
            name_score=name_score,
            ingredient_score=ingredient_score,
            strength_conflict=conflict,
            source=source if name_score > 0 else "none",
        )
    return TextMatch(
        score=ingredient_score,
        name_score=name_score,
        ingredient_score=ingredient_score,
        strength_conflict=conflict,
        source="ingredient" if ingredient_score > 0 else "none",
    )


def normalize_barcode(value: str | None) -> str:
    return normalize_identifier(value)
