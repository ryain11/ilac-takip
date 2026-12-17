"""Shared domain models used by both the database and analyzer layers."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MedicationSnapshot:
    """Read-only view of a registered medication used by the analyzer."""

    id: int
    name: str
    active_ingredient: str = ""
    dosage_strength: str = ""
    pharmaceutical_form: str = ""
    manufacturer: str = ""
    usage_instructions_tr: str = ""
    aliases: tuple[str, ...] = field(default_factory=tuple)
    barcodes: tuple[str, ...] = field(default_factory=tuple)
    qr_codes: tuple[str, ...] = field(default_factory=tuple)
