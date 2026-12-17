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
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise OcrUnavailableError(f"Tesseract OCR failed: {exc}") from exc
        return OcrResult(text=completed.stdout.strip(), confidence=None)
