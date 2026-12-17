"""Shared fixtures for tests."""

from medassist.models import MedicationSnapshot


def sample_catalog() -> list[MedicationSnapshot]:
    return [
        MedicationSnapshot(
            id=1,
            name="Ağrıkes 500 mg Tablet",
            active_ingredient="Parasetamol",
            dosage_strength="500 mg",
            pharmaceutical_form="Tablet",
            aliases=("Parasetamol 500 mg",),
            barcodes=("8690000000001",),
        ),
        MedicationSnapshot(
            id=2,
            name="ŞekerDenge 10 mg Tablet",
            active_ingredient="Metformin",
            dosage_strength="10 mg",
            pharmaceutical_form="Tablet",
            aliases=("Metformin 10 mg",),
            barcodes=("8690000000002",),
        ),
        MedicationSnapshot(
            id=3,
            name="TansiyonKor 5 mg Film Tablet",
            active_ingredient="Amlodipin",
            dosage_strength="5 mg",
            pharmaceutical_form="Film Tablet",
            aliases=("Amlodipin 5 mg",),
            barcodes=("8690000000003",),
        ),
        MedicationSnapshot(
            id=4,
            name="ÖksürükŞurubu 100 ml Şurup",
            active_ingredient="Dekstrometorfan",
            dosage_strength="100 ml",
            pharmaceutical_form="Şurup",
            barcodes=("8690000000004",),
        ),
    ]
