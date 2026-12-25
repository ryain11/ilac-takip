"""Data models for the medication analyzer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Decision(str, Enum):
    """Final analyzer decision for one recognition attempt."""

    MATCH = "match"
    MISMATCH = "mismatch"
    UNCERTAIN = "uncertain"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class AnalysisRequest:
    """Input for a single analysis run.

    ``ocr_text`` and ``barcode`` may be supplied directly by a client (for
    example the future Flutter app using ML Kit / Mobile Scanner). If
    ``image_path`` is given and ``ocr_text`` is absent, the configured OCR
    engine is invoked.
    """

    ocr_text: str | None = None
    barcode: str | None = None
    image_path: str | None = None
    ocr_confidence: float | None = None
    expected_medication_id: int | None = None
    also_due_medication_ids: tuple[int, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Candidate:
    medication_id: int
    name: str
    score: float
    name_score: float
    ingredient_score: float
    strength_conflict: bool = False
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "medication_id": self.medication_id,
            "name": self.name,
            "score": self.score,
            "name_score": self.name_score,
            "ingredient_score": self.ingredient_score,
            "strength_conflict": self.strength_conflict,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class AnalysisResult:
    decision: Decision
    confidence: float
    approval_allowed: bool
    matches_expected: bool | None
    best_candidate: Candidate | None
    candidates: tuple[Candidate, ...] = field(default_factory=tuple)
    expected_medication_id: int | None = None
    reasons: tuple[str, ...] = field(default_factory=tuple)
    normalized_ocr_text: str = ""
    barcode: str | None = None
    ocr_text: str | None = None
    ocr_confidence: float | None = None
    image_ref: str | None = None
    source: str = "ocr_text"
    engine_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.value,
            "confidence": self.confidence,
            "approval_allowed": self.approval_allowed,
            "matches_expected": self.matches_expected,
            "best_candidate": (
                self.best_candidate.to_dict() if self.best_candidate else None
            ),
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "expected_medication_id": self.expected_medication_id,
            "reasons": list(self.reasons),
            "normalized_ocr_text": self.normalized_ocr_text,
            "barcode": self.barcode,
            "ocr_text": self.ocr_text,
            "ocr_confidence": self.ocr_confidence,
            "image_ref": self.image_ref,
            "source": self.source,
            "engine_version": self.engine_version,
        }
