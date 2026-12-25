"""AI analyzer engine: OCR/barcode input -> safe medication decision."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Sequence

from .. import ANALYZER_ENGINE_VERSION
from ..models import MedicationSnapshot
from .matching import (
    TextMatch,
    barcode_keys,
    match_medication,
    normalize_barcode,
    prepare_ocr,
    strengths_conflict,
)
from .models import AnalysisRequest, AnalysisResult, Candidate, Decision
from .normalizer import normalize_text
from .ocr import OcrEngine, OcrUnavailableError
from .quality import assess_image


@dataclass(frozen=True)
class AnalyzerConfig:
    approval_threshold: float = 0.85
    candidate_threshold: float = 0.55
    min_margin: float = 0.12
    ingredient_only_cap: float = 0.60
    strength_conflict_cap: float = 0.60
    variant_conflict_cap: float = 0.60
    min_ocr_confidence: float = 0.75
    low_ocr_cap: float = 0.80
    max_candidates: int = 5
    enable_image_quality_check: bool = True
    min_image_dimension: int = 320
    min_brightness: float = 15.0
    max_brightness: float = 245.0
    min_sharpness: float = 10.0


def _dedupe(items: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)


class MedicationAnalyzer:
    """Deterministic, offline-capable medication recognition and safety layer.

    The analyzer is pure with respect to the database: callers pass a catalog
    snapshot. OCR is pluggable; barcode/OCR text can also be supplied directly.
    """

    def __init__(
        self,
        config: AnalyzerConfig | None = None,
        ocr_engine: OcrEngine | None = None,
    ) -> None:
        self.config = config or AnalyzerConfig()
        self.ocr_engine = ocr_engine

    def analyze(
        self,
        request: AnalysisRequest,
        catalog: Sequence[MedicationSnapshot],
    ) -> AnalysisResult:
        cfg = self.config
        catalog = list(catalog)
        catalog_by_id = {med.id: med for med in catalog}

        expected_id = request.expected_medication_id
        if expected_id is not None and expected_id not in catalog_by_id:
            raise ValueError(f"Expected medication {expected_id} is not in the catalog")
        also_due_ids = frozenset(request.also_due_medication_ids)
        for due_id in sorted(also_due_ids):
            if due_id not in catalog_by_id:
                raise ValueError(f"Medication {due_id} is not in the catalog")

        ocr_text = request.ocr_text
        barcode = request.barcode
        ocr_confidence = request.ocr_confidence
        image_ref = request.image_path
        reasons: list[str] = []
        image_ok = True

        if request.image_path:
            if cfg.enable_image_quality_check:
                quality = assess_image(
                    request.image_path,
                    min_dimension=cfg.min_image_dimension,
                    min_brightness=cfg.min_brightness,
                    max_brightness=cfg.max_brightness,
                    min_sharpness=cfg.min_sharpness,
                )
                if not quality.ok:
                    image_ok = False
                    reasons.extend(quality.reasons)
            if not ocr_text:
                if self.ocr_engine is None:
                    raise OcrUnavailableError(
                        "An image_path was provided without ocr_text and no OCR "
                        "engine is configured."
                    )
                ocr_result = self.ocr_engine.extract(Path(request.image_path))
                ocr_text = ocr_result.text
                if ocr_confidence is None:
                    ocr_confidence = ocr_result.confidence
                if not barcode and ocr_result.barcode:
                    barcode = ocr_result.barcode

        if ocr_confidence is not None:
            ocr_confidence = float(ocr_confidence)
            if not math.isfinite(ocr_confidence):
                raise ValueError("ocr_confidence must be a finite number")
            ocr_confidence = max(0.0, min(1.0, ocr_confidence))

        ocr_norm = normalize_text(ocr_text)
        barcode_norm = normalize_barcode(barcode) if barcode else None
        low_ocr = (
            ocr_confidence is not None and ocr_confidence < cfg.min_ocr_confidence
        )

        if not image_ok:
            reasons.append("image_quality_low")
        if low_ocr:
            reasons.append("ocr_confidence_low")

        # --- Text candidates -------------------------------------------------
        text_candidates: list[Candidate] = []
        text_matches: dict[int, TextMatch] = {}
        if ocr_norm:
            prepared_ocr = prepare_ocr(ocr_norm)
            for med in catalog:
                match = match_medication(med, prepared_ocr)
                text_matches[med.id] = match
                if match.score <= 0.0:
                    continue
                final = match.score
                candidate_reasons: list[str] = []
                if match.source == "ingredient" and match.name_score < match.ingredient_score:
                    final = min(final, cfg.ingredient_only_cap)
                    candidate_reasons.append("ingredient_only_match")
                elif match.source in {"name", "alias"}:
                    candidate_reasons.append("name_match")
                if match.strength_conflict:
                    final = min(final, cfg.strength_conflict_cap)
                    candidate_reasons.append("strength_conflict")
                if match.variant_conflict:
                    final = min(final, cfg.variant_conflict_cap)
                    candidate_reasons.append("variant_conflict")
                if not match.strength_read:
                    candidate_reasons.append("strength_not_read")
                if ocr_confidence is not None:
                    final *= 0.5 + 0.5 * ocr_confidence
                    if low_ocr:
                        final = min(final, cfg.low_ocr_cap)
                        candidate_reasons.append("ocr_confidence_low")
                if not image_ok:
                    final = min(final, cfg.low_ocr_cap)
                    candidate_reasons.append("image_quality_low")
                final = round(max(0.0, min(1.0, final)), 4)
                if final <= 0.0:
                    continue
                text_candidates.append(
                    Candidate(
                        medication_id=med.id,
                        name=med.name,
                        score=final,
                        name_score=round(match.name_score, 4),
                        ingredient_score=round(match.ingredient_score, 4),
                        strength_conflict=match.strength_conflict,
                        reasons=_dedupe(candidate_reasons),
                    )
                )
            text_candidates.sort(key=lambda c: (-c.score, c.name))

        # --- Barcode / QR lookup --------------------------------------------
        barcode_medication: MedicationSnapshot | None = None
        if barcode_norm:
            code_index: dict[str, int] = {}
            for position, med in enumerate(catalog):
                for code in (*med.barcodes, *med.qr_codes):
                    for key in barcode_keys(code):
                        code_index.setdefault(key, position)
            positions = [
                code_index[key] for key in barcode_keys(barcode) if key in code_index
            ]
            if positions:
                barcode_medication = catalog[min(positions)]
            else:
                reasons.append("barcode_not_found")

        source = self._determine_source(request)

        if barcode_medication is not None:
            return self._result_from_barcode(
                barcode_medication=barcode_medication,
                barcode_norm=barcode_norm,
                text_candidates=text_candidates,
                text_matches=text_matches,
                also_due_ids=also_due_ids,
                ocr_norm=ocr_norm,
                image_ok=image_ok,
                low_ocr=low_ocr,
                expected_id=expected_id,
                reasons=reasons,
                request=request,
                ocr_text=ocr_text,
                ocr_confidence=ocr_confidence,
                source=source,
            )

        # --- No barcode: decide from text -----------------------------------
        top = text_candidates[0] if text_candidates else None
        candidates = tuple(text_candidates[: cfg.max_candidates])
        if top is not None:
            reasons.extend(top.reasons)

        if not ocr_norm:
            reasons.append("no_text_extracted")
            return self._result(
                decision=Decision.UNKNOWN,
                confidence=0.0,
                approval_allowed=False,
                matches_expected=None,
                best_candidate=None,
                candidates=(),
                expected_id=expected_id,
                reasons=reasons,
                ocr_norm=ocr_norm,
                barcode_norm=barcode_norm,
                request=request,
                ocr_text=ocr_text,
                ocr_confidence=ocr_confidence,
                source=source,
            )

        ambiguous = False
        if len(text_candidates) > 1:
            margin = text_candidates[0].score - text_candidates[1].score
            if margin < cfg.min_margin:
                ambiguous = True
                reasons.append("ambiguous_candidates")

        if top is None or top.score < cfg.candidate_threshold:
            reasons.append("below_candidate_threshold")
        elif top.score < cfg.approval_threshold:
            reasons.append("below_approval_threshold")

        clear = bool(
            top is not None
            and top.score >= cfg.approval_threshold
            and not ambiguous
            and not top.strength_conflict
            and not low_ocr
            and image_ok
            and "ingredient_only_match" not in top.reasons
            and "strength_not_read" not in top.reasons
        )

        best_candidate = (
            top
            if top is not None and top.score >= cfg.candidate_threshold
            else None
        )
        if expected_id is None:
            matches_expected: bool | None = None
        elif best_candidate is not None:
            matches_expected = best_candidate.medication_id == expected_id
        else:
            matches_expected = None

        decision: Decision
        approval_allowed: bool
        if expected_id is not None:
            if clear and top is not None and top.medication_id == expected_id:
                decision = Decision.MATCH
                approval_allowed = True
                reasons.append("expected_medication_matched")
            elif clear and top is not None and top.medication_id in also_due_ids:
                decision = Decision.MATCH
                approval_allowed = True
                reasons.append("also_due_medication")
            elif clear and top is not None:
                decision = Decision.MISMATCH
                approval_allowed = False
                reasons.append("expected_medication_mismatch")
            elif best_candidate is not None:
                decision = Decision.UNCERTAIN
                approval_allowed = False
                if best_candidate.medication_id == expected_id:
                    reasons.append("expected_medication_matched")
                elif best_candidate.medication_id in also_due_ids:
                    reasons.append("also_due_medication")
                else:
                    reasons.append("expected_medication_mismatch")
            else:
                decision = Decision.UNKNOWN
                approval_allowed = False
        else:
            if clear and top is not None:
                decision = Decision.MATCH
                approval_allowed = True
            elif best_candidate is not None:
                decision = Decision.UNCERTAIN
                approval_allowed = False
            else:
                decision = Decision.UNKNOWN
                approval_allowed = False

        return self._result(
            decision=decision,
            confidence=round(top.score if top is not None else 0.0, 4),
            approval_allowed=approval_allowed,
            matches_expected=matches_expected,
            best_candidate=best_candidate,
            candidates=candidates,
            expected_id=expected_id,
            reasons=reasons,
            ocr_norm=ocr_norm,
            barcode_norm=barcode_norm,
            request=request,
            ocr_text=ocr_text,
            ocr_confidence=ocr_confidence,
            source=source,
        )

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _determine_source(request: AnalysisRequest) -> str:
        has_text = bool(request.ocr_text) or request.image_path is not None
        if request.barcode and has_text:
            return "combined"
        if request.barcode:
            return "barcode"
        if request.image_path is not None:
            return "image"
        return "ocr_text"

    def _result_from_barcode(
        self,
        *,
        barcode_medication: MedicationSnapshot,
        barcode_norm: str | None,
        text_candidates: list[Candidate],
        text_matches: dict[int, TextMatch],
        also_due_ids: frozenset[int],
        ocr_norm: str,
        image_ok: bool,
        low_ocr: bool,
        expected_id: int | None,
        reasons: list[str],
        request: AnalysisRequest,
        ocr_text: str | None,
        ocr_confidence: float | None,
        source: str,
    ) -> AnalysisResult:
        cfg = self.config
        reasons.append("barcode_match")

        own_match = text_matches.get(barcode_medication.id)
        barcode_text_conflict = (
            own_match is not None and own_match.variant_conflict
        ) or any(
            medication_id != barcode_medication.id
            and match.name_score >= cfg.candidate_threshold
            and not match.strength_conflict
            and not match.variant_conflict
            for medication_id, match in text_matches.items()
        )
        barcode_strength_conflict = bool(
            ocr_norm and strengths_conflict(barcode_medication, ocr_norm)
        )
        if barcode_text_conflict:
            reasons.append("barcode_text_conflict")
        if barcode_strength_conflict:
            reasons.append("strength_conflict")
        is_due_medication = (
            barcode_medication.id in also_due_ids
            and barcode_medication.id != expected_id
        )
        if is_due_medication:
            reasons.append("also_due_medication")

        has_conflict = (
            barcode_text_conflict
            or barcode_strength_conflict
            or not image_ok
        )
        # Low OCR confidence alone is ignored when a barcode matched, because
        # the barcode is an independent identifier; conflicting text/strength
        # or bad image quality still blocks approval.
        candidate_reasons = ["barcode_match"]
        if barcode_text_conflict:
            candidate_reasons.append("barcode_text_conflict")
        if barcode_strength_conflict:
            candidate_reasons.append("strength_conflict")
        if not image_ok:
            candidate_reasons.append("image_quality_low")

        score = cfg.strength_conflict_cap if has_conflict else 1.0
        barcode_candidate = Candidate(
            medication_id=barcode_medication.id,
            name=barcode_medication.name,
            score=round(score, 4),
            name_score=1.0,
            ingredient_score=0.0,
            strength_conflict=barcode_strength_conflict,
            reasons=_dedupe(candidate_reasons),
        )
        other_candidates = [
            candidate
            for candidate in text_candidates
            if candidate.medication_id != barcode_medication.id
        ][: max(0, cfg.max_candidates - 1)]
        candidates = (barcode_candidate, *other_candidates)

        if has_conflict:
            decision = Decision.UNCERTAIN
            approval_allowed = False
            confidence = score
            matches_expected = (
                barcode_medication.id == expected_id if expected_id is not None else None
            )
            best_candidate = barcode_candidate
        else:
            confidence = 1.0
            best_candidate = barcode_candidate
            if expected_id is not None:
                matches_expected = barcode_medication.id == expected_id
                if matches_expected:
                    decision = Decision.MATCH
                    approval_allowed = True
                    reasons.append("expected_medication_matched")
                elif is_due_medication:
                    decision = Decision.MATCH
                    approval_allowed = True
                else:
                    decision = Decision.MISMATCH
                    approval_allowed = False
                    reasons.append("expected_medication_mismatch")
            else:
                decision = Decision.MATCH
                approval_allowed = True
                matches_expected = None

        return self._result(
            decision=decision,
            confidence=round(confidence, 4),
            approval_allowed=approval_allowed,
            matches_expected=matches_expected,
            best_candidate=best_candidate,
            candidates=candidates,
            expected_id=expected_id,
            reasons=reasons,
            ocr_norm=ocr_norm,
            barcode_norm=barcode_norm,
            request=request,
            ocr_text=ocr_text,
            ocr_confidence=ocr_confidence,
            source=source,
        )

    @staticmethod
    def _result(
        *,
        decision: Decision,
        confidence: float,
        approval_allowed: bool,
        matches_expected: bool | None,
        best_candidate: Candidate | None,
        candidates: Sequence[Candidate],
        expected_id: int | None,
        reasons: Sequence[str],
        ocr_norm: str,
        barcode_norm: str | None,
        request: AnalysisRequest,
        ocr_text: str | None,
        ocr_confidence: float | None,
        source: str,
    ) -> AnalysisResult:
        return AnalysisResult(
            decision=decision,
            confidence=round(confidence, 4),
            approval_allowed=approval_allowed,
            matches_expected=matches_expected,
            best_candidate=best_candidate,
            candidates=tuple(candidates),
            expected_medication_id=expected_id,
            reasons=_dedupe(reasons),
            normalized_ocr_text=ocr_norm,
            barcode=barcode_norm,
            ocr_text=ocr_text,
            ocr_confidence=ocr_confidence,
            image_ref=request.image_path,
            source=source,
            engine_version=ANALYZER_ENGINE_VERSION,
        )
