"""Prepress QA Validator module (TIC <= 300%, Pure K:100 <18pt, Bleed, Crop Marks, Embedded Fonts)."""

from __future__ import annotations

from typing import Optional

from engine import PrintDesignEngine
from templates import PrepressValidationResponse


def validate_prepress(
    filename: str,
    expected_bleed_mm: float = 3.0,
    expected_width_mm: Optional[float] = None,
    expected_height_mm: Optional[float] = None,
) -> PrepressValidationResponse:
    """Validate a generated PDF against Maharashtra commercial prepress standards."""
    return PrintDesignEngine().validate_prepress(
        filename=filename,
        expected_bleed_mm=expected_bleed_mm,
        expected_width_mm=expected_width_mm,
        expected_height_mm=expected_height_mm,
    )
