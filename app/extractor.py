import io
import logging
from typing import Optional

import chardet
import pandas as pd

from app.llm import detect_header_fallback, detect_header_llm
from app.models import ExtractionResponse, HeaderDetection, Summary, VehicleRecord
from app.normalizer import (
    YEAR_MIN,
    YEAR_MAX,
    normalize_brand,
    normalize_model,
    normalize_plate,
    normalize_use,
    normalize_value,
    normalize_vin,
    normalize_year,
)

logger = logging.getLogger(__name__)

CONFIDENCE_DEDUCTIONS = {
    "missing_vin": 0.05,
    "vin_invalid_length": 0.15,
    "missing_plate": 0.05,
    "usd_converted_to_mxn": 0.10,
    "year_from_date": 0.10,
    "year_inferred_from_2digit": 0.10,
    "unparseable_year": 0.25,
    "missing_year": 0.20,
    "missing_value": 0.10,
    "unparseable_value": 0.10,
}


def _read_file(file_bytes: bytes, filename: str) -> pd.DataFrame:
    """Read CSV or XLSX into a DataFrame with no assumed header row."""
    lower = filename.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xls"):
        return pd.read_excel(io.BytesIO(file_bytes), header=None, dtype=str)

    # CSV: detect encoding, try candidates in order
    detected = chardet.detect(file_bytes)
    encoding = detected.get("encoding") or "utf-8"
    text = None
    for enc in [encoding, "utf-8", "latin-1", "cp1252"]:
        try:
            text = file_bytes.decode(enc, errors="strict")
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        text = file_bytes.decode("utf-8", errors="replace")

    # Determine max column count so rows with fewer columns get padded
    lines = [l for l in text.splitlines() if l.strip()]
    max_cols = max(
        (len(l.split(",")) for l in lines),
        default=1,
    )
    col_names = list(range(max_cols))
    return pd.read_csv(
        io.StringIO(text),
        header=None,
        names=col_names,
        dtype=str,
        on_bad_lines="warn",
    )


def _df_to_rows(df: pd.DataFrame) -> list[list[str]]:
    """Convert DataFrame to list of string rows, preserving NaN as empty string."""
    return [
        [str(cell) if not pd.isna(cell) else "" for cell in row]
        for _, row in df.iterrows()
    ]


def _build_col_index_map(
    header_row: list[str], column_mapping: dict[str, str]
) -> dict[int, str]:
    """Map column index → canonical field name using the detected column_mapping."""
    # Normalize mapping keys for robust matching
    normalized_map = {k.strip().lower(): v for k, v in column_mapping.items()}
    result: dict[int, str] = {}
    for col_idx, cell in enumerate(header_row):
        canonical = normalized_map.get(cell.strip().lower())
        if canonical:
            result[col_idx] = canonical
    return result


def _compute_confidence(warnings: list[str]) -> float:
    deduction = sum(CONFIDENCE_DEDUCTIONS.get(w, 0.0) for w in warnings)
    return round(max(0.0, 1.0 - deduction), 2)


def _is_junk_row(raw: dict[str, Optional[str]]) -> bool:
    """True if the row cannot produce any useful vehicle record."""
    brand = raw.get("brand")
    plate = raw.get("plate")
    vin = raw.get("vin")
    return not brand and not plate and not vin


def _is_separator_row(raw_cells: list[str]) -> bool:
    """True if the row is a section divider with at most 1 non-empty cell."""
    return sum(1 for c in raw_cells if c.strip()) <= 1


def _is_duplicate_header_row(raw_cells: list[str], col_index_map: dict[int, str]) -> bool:
    """True if the row's values look like column header names rather than data."""
    from app.llm import _cell_to_canonical
    if not col_index_map:
        return False
    mapped_values = [raw_cells[i] for i in col_index_map if i < len(raw_cells)]
    if not mapped_values:
        return False
    matches = sum(1 for v in mapped_values if _cell_to_canonical(v) is not None)
    return matches >= max(3, len(mapped_values) // 2)


def _remap_columns_from_header(header_cells: list[str]) -> dict[int, str]:
    """Build a fresh col_index_map from a new header row using keyword matching."""
    from app.llm import _cell_to_canonical
    result: dict[int, str] = {}
    seen_fields: set[str] = set()
    for col_idx, cell in enumerate(header_cells):
        field = _cell_to_canonical(cell)
        if field and field not in seen_fields:
            result[col_idx] = field
            seen_fields.add(field)
    return result


def _make_rejected_record(df_idx: int, reason: str) -> VehicleRecord:
    """Create a clean rejected record with null data for non-data rows."""
    return VehicleRecord(
        row_index=df_idx,
        data={"vin": None, "plate": None, "brand": None,
              "model": None, "year": None, "value_mxn": None, "use": None},
        status="rejected",
        warnings=[reason],
        confidence=0.0,
    )


def _process_row(
    row_idx: int,
    raw_cells: list[str],
    col_index_map: dict[int, str],
    df_row_idx: int,
) -> VehicleRecord:
    # Extract raw values by canonical field
    raw: dict[str, str] = {}
    for col_idx, field in col_index_map.items():
        if col_idx < len(raw_cells):
            raw[field] = raw_cells[col_idx]

    all_warnings: list[str] = []
    data: dict = {}

    vin, w = normalize_vin(raw.get("vin"))
    all_warnings.extend(w)
    data["vin"] = vin

    plate, w = normalize_plate(raw.get("plate"))
    all_warnings.extend(w)
    data["plate"] = plate

    brand, w = normalize_brand(raw.get("brand"))
    all_warnings.extend(w)
    data["brand"] = brand

    model, w = normalize_model(raw.get("model"))
    all_warnings.extend(w)
    data["model"] = model

    year, w = normalize_year(raw.get("year"))
    all_warnings.extend(w)
    # Reject year outside valid range
    if year is not None and not (YEAR_MIN <= year <= YEAR_MAX):
        all_warnings.append("year_out_of_range")
        year = None
    data["year"] = year

    value_mxn, w = normalize_value(raw.get("value_mxn"))
    all_warnings.extend(w)
    data["value_mxn"] = value_mxn

    use, w = normalize_use(raw.get("use"))
    all_warnings.extend(w)
    data["use"] = use

    # Determine status
    if _is_junk_row({"brand": brand, "plate": plate, "vin": vin}):
        status = "rejected"
    elif all_warnings:
        # Only non-cosmetic warnings escalate to "warning"
        non_cosmetic = [
            w for w in all_warnings
            if w not in ("missing_vin", "missing_plate", "missing_use", "missing_value")
        ]
        status = "warning" if non_cosmetic or any(
            w in all_warnings for w in ("usd_converted_to_mxn", "year_from_date",
                                         "year_inferred_from_2digit", "year_out_of_range",
                                         "vin_invalid_length", "missing_brand", "missing_model",
                                         "missing_year", "unparseable_year", "unparseable_value")
        ) else "valid"
    else:
        status = "valid"

    # If brand or year are missing the record can't be quoted → rejected
    if not brand or year is None:
        status = "rejected"

    confidence = _compute_confidence(all_warnings)

    return VehicleRecord(
        row_index=df_row_idx,
        data=data,
        status=status,
        warnings=all_warnings,
        confidence=confidence,
    )


def extract(file_bytes: bytes, filename: str, openai_client=None) -> ExtractionResponse:
    if not file_bytes:
        raise ValueError("File is empty")

    df = _read_file(file_bytes, filename)
    rows = _df_to_rows(df)

    if not rows:
        return ExtractionResponse(
            header_detection=HeaderDetection(row_index=0, method="fallback", confidence=0.0),
            records=[],
            summary=Summary(total_rows=0, valid=0, warning=0, rejected=0),
        )

    # Header detection
    llm_result = None
    if openai_client is not None:
        llm_result = detect_header_llm(rows, openai_client)

    if llm_result is not None:
        header_idx = llm_result["header_row_index"]
        column_mapping = llm_result["column_mapping"]
        method = "llm"
        hdr_confidence = llm_result["confidence"]
    else:
        fallback = detect_header_fallback(rows)
        header_idx = fallback["header_row_index"]
        column_mapping = fallback["column_mapping"]
        method = "fallback"
        hdr_confidence = fallback["confidence"]

    header_detection = HeaderDetection(
        row_index=header_idx,
        method=method,
        confidence=hdr_confidence,
    )

    # Build column index → canonical field map
    header_row = rows[header_idx]
    col_index_map = _build_col_index_map(header_row, column_mapping)

    # Process data rows (everything after the header)
    records: list[VehicleRecord] = []
    for df_idx, raw_cells in enumerate(rows[header_idx + 1:], start=header_idx + 1):
        # Skip completely empty rows (don't count them)
        if all(c.strip() == "" for c in raw_cells):
            continue
        # Detect section separators (page breaks, dividers)
        if _is_separator_row(raw_cells):
            records.append(_make_rejected_record(df_idx, "separator_row"))
            continue
        # Detect repeated header rows from multi-section files — re-map columns
        if _is_duplicate_header_row(raw_cells, col_index_map):
            new_map = _remap_columns_from_header(raw_cells)
            if new_map:
                col_index_map = new_map
                logger.info("Re-mapped columns at row %d: %s", df_idx, new_map)
            continue
        record = _process_row(df_idx, raw_cells, col_index_map, df_idx)
        records.append(record)

    valid = sum(1 for r in records if r.status == "valid")
    warning = sum(1 for r in records if r.status == "warning")
    rejected = sum(1 for r in records if r.status == "rejected")

    return ExtractionResponse(
        header_detection=header_detection,
        records=records,
        summary=Summary(
            total_rows=len(records),
            valid=valid,
            warning=warning,
            rejected=rejected,
        ),
    )
