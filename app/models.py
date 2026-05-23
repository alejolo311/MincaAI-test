from typing import Any, Literal
from pydantic import BaseModel


class HeaderDetection(BaseModel):
    row_index: int
    method: Literal["llm", "fallback"]
    confidence: float


class VehicleRecord(BaseModel):
    row_index: int
    data: dict[str, Any]
    status: Literal["valid", "warning", "rejected"]
    warnings: list[str]
    confidence: float


class Summary(BaseModel):
    total_rows: int
    valid: int
    warning: int
    rejected: int


class ExtractionResponse(BaseModel):
    header_detection: HeaderDetection
    records: list[VehicleRecord]
    summary: Summary
