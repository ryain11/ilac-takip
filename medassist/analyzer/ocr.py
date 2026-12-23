"""Pluggable OCR engine interface and optional Tesseract adapter."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
import shutil
import subprocess


class OcrUnavailableError(RuntimeError):
    """Raised when an image needs OCR but no usable OCR engine is configured."""


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float | None = None
    barcode: str | None = None


class OcrEngine(Protocol):
    def extract(self, image_path: Path) -> OcrResult: ...


class TesseractOcrEngine:
    """Optional local OCR adapter using the ``tesseract`` CLI if installed.

    Tesseract is not bundled with this project. The future mobile app can
    instead extract text with Google ML Kit and send ``ocr_text`` directly.
    """

    def __init__(self, language: str = "tur+eng") -> None:
        self.language = language
        self._binary = shutil.which("tesseract")

    def available(self) -> bool:
        return self._binary is not None

    def extract(self, image_path: Path) -> OcrResult:
        if self._binary is None:
            raise OcrUnavailableError(
                "Tesseract is not installed. Pass ocr_text directly or install "
                "the tesseract binary (with Turkish language data) to use image files."
            )
        try:
            completed = subprocess.run(
                [
                    self._binary,
                    str(image_path),
                    "stdout",
                    "-l",
                    self.language,
                    "--psm",
                    "6",
                    "tsv",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=True,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise OcrUnavailableError(f"Tesseract OCR failed: {exc}") from exc
        return parse_tesseract_tsv(completed.stdout)


def parse_tesseract_tsv(tsv: str) -> OcrResult:
    """Rebuild the text lines and average word confidence (0-1) from TSV output.

    The confidence is weighted by word length so stray one-character noise on a
    package has little influence.
    """
    lines: dict[tuple[str, ...], list[str]] = {}
    weighted = 0.0
    characters = 0
    for row in tsv.splitlines()[1:]:
        fields = row.split("\t")
        if len(fields) < 12 or fields[0] != "5":  # level 5 rows are words
            continue
        word = fields[11].strip()
        confidence = float(fields[10])
        if not word or confidence < 0:
            continue
        lines.setdefault(tuple(fields[1:5]), []).append(word)
        weighted += confidence * len(word)
        characters += len(word)
    return OcrResult(
        text="\n".join(" ".join(words) for words in lines.values()),
        confidence=weighted / characters / 100 if characters else 0.0,
    )
