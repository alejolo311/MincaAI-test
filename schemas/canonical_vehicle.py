"""
Canonical Vehicle schema — the target shape for every record your
extractor returns. The seven canonical fields mirror the table in the
brief; the two review fields (`needs_review`, `review_reason`) are how
you communicate uncertainty when a row parses but something looks off.

Required fields: `brand`, `model`, `year`, `needs_review`. Everything
else is optional — populate what you can confidently extract and leave
the rest as None.
"""

from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class CanonicalVehicle(BaseModel):
    """One vehicle row in canonical form."""

    vin: Optional[str] = Field(
        None, description="17-char VIN, uppercase, no spaces. May be missing."
    )
    plate: Optional[str] = Field(
        None, description="License plate, uppercase, no spaces. May be missing."
    )
    brand: str = Field(..., description='e.g. "TOYOTA", "NISSAN". Uppercase.')
    model: str = Field(..., description='e.g. "HILUX", "VERSA". Free text, trimmed.')
    year: int = Field(..., description="4-digit year. Reject anything outside 1980–2027.")
    value_mxn: Optional[float] = Field(
        None,
        description="Insured value in MXN. Convert from USD at 17.5 MXN/USD if needed and flag the conversion.",
    )
    use: Optional[str] = Field(
        None, description='e.g. "PARTICULAR", "CARGA", "PASAJEROS".'
    )

    needs_review: bool = Field(
        ...,
        description="True if a human should look at this row before it is used downstream.",
    )
    review_reason: Optional[str] = Field(
        None,
        description="Short, machine-readable reason this row needs review (e.g. 'missing_vin', 'usd_converted_to_mxn', 'year_inferred'). Required when needs_review is True.",
    )

    @field_validator("year")
    @classmethod
    def _validate_year(cls, v: int) -> int:
        if v < 1980 or v > 2027:
            raise ValueError(f"year out of range: {v}")
        return v

    @model_validator(mode="after")
    def _review_reason_required_when_flagged(self) -> "CanonicalVehicle":
        if self.needs_review and not self.review_reason:
            raise ValueError("review_reason is required when needs_review is True")
        return self
