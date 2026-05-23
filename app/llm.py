import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

CANONICAL_FIELDS = {"vin", "plate", "brand", "model", "year", "value_mxn", "use"}

SYSTEM_PROMPT = """You are a data extraction assistant for vehicle fleet insurance spreadsheets.
Analyze the provided rows and identify:
1. Which row (0-indexed) is the column header row
2. How each header cell maps to a canonical field

Canonical fields and their common names (English / Spanish / bilingual):
- vin: VIN, NIV, "NIV / VIN", Numero de Identificacion Vehicular, Chasis
- plate: Plate, Placa, "Placa / Plate", Matricula, License Plate
- brand: Brand, Make, Marca, "Marca / Brand", Fabricante
- model: Model, Modelo, "Modelo / Model"
- year: Year, Año, Ano, "Año / Year", "Model Year", "Año Modelo"
- value_mxn: "Insured Value", "Valor Asegurado", "Suma Asegurada", "Valor Asegurado MXN", "Suma Asegurada (MXN)", Value, Valor, Monto
- use: Use, Uso, "Vehicle Use", "Tipo de Uso", "Uso / Use"

There may be junk rows above the real header (broker name, date, blank rows, request titles).
Return ONLY valid JSON, no markdown, no explanation."""

USER_PROMPT_TEMPLATE = """Here are the first rows of a spreadsheet (0-indexed):

{rows}

Return JSON exactly:
{{
  "header_row_index": <integer>,
  "column_mapping": {{"exact_header_cell_text": "canonical_field_name", ...}},
  "confidence": <float 0.0-1.0>
}}

Only include cells that map to a canonical field. Omit unmapped columns."""


def detect_header_llm(rows: list[list[str]], client) -> Optional[dict]:
    """Call GPT-4o-mini to detect header row and map columns. Returns None on any failure."""
    preview = rows[:20]
    rows_text = "\n".join(
        f"Row {i}: {list(r)}" for i, r in enumerate(preview)
    )
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": USER_PROMPT_TEMPLATE.format(rows=rows_text)},
            ],
            timeout=15,
        )
        raw = response.choices[0].message.content
        result = json.loads(raw)
    except Exception as exc:
        logger.warning("LLM call failed: %s", exc)
        return None

    return _validate_llm_result(result, rows)


def _validate_llm_result(result: dict, rows: list[list[str]]) -> Optional[dict]:
    """Validate LLM output shape and bounds. Returns None if result is unusable."""
    try:
        idx = int(result["header_row_index"])
        mapping = result["column_mapping"]
        confidence = float(result.get("confidence", 0.8))
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("LLM result malformed: %s", exc)
        return None

    if idx < 0 or idx >= len(rows):
        logger.warning("LLM header_row_index %d out of range (0-%d)", idx, len(rows) - 1)
        return None

    if not isinstance(mapping, dict) or not mapping:
        logger.warning("LLM column_mapping empty or wrong type")
        return None

    # Ensure all mapped values are valid canonical fields
    clean_mapping = {
        k: v for k, v in mapping.items() if v in CANONICAL_FIELDS
    }
    if not clean_mapping:
        logger.warning("LLM mapping has no valid canonical fields")
        return None

    return {
        "header_row_index": idx,
        "column_mapping": clean_mapping,
        "confidence": max(0.0, min(1.0, confidence)),
    }


# ---------------------------------------------------------------------------
# Fallback: keyword-based heuristic
# ---------------------------------------------------------------------------

_KEYWORDS: dict[str, list[str]] = {
    "vin": ["vin", "niv", "numero de identificacion", "vehicle identification", "chasis", "chassis"],
    "plate": ["plate", "placa", "matricula", "patente", "license plate"],
    "brand": ["brand", "make", "marca", "fabricante", "manufacturer"],
    "model": ["model", "modelo"],
    "year": ["year", "año", "ano", "model year", "año modelo"],
    "value_mxn": ["insured value", "valor asegurado", "suma asegurada", "value", "valor", "monto", "suma"],
    "use": ["vehicle use", "tipo de uso", "uso / use", "use", "uso"],
}


def _cell_to_canonical(cell: str) -> Optional[str]:
    """Return the canonical field name if the cell text matches a keyword, else None."""
    lower = cell.strip().lower()
    for field, keywords in _KEYWORDS.items():
        for kw in keywords:
            if kw in lower:
                return field
    return None


def detect_header_fallback(rows: list[list[str]]) -> dict:
    """Score each row by keyword matches; highest score = header row."""
    best_idx = 0
    best_score = -1
    best_mapping: dict[str, str] = {}

    for i, row in enumerate(rows[:30]):
        mapping: dict[str, str] = {}
        seen_fields: set[str] = set()
        for cell in row:
            field = _cell_to_canonical(str(cell))
            if field and field not in seen_fields:
                mapping[str(cell)] = field
                seen_fields.add(field)

        score = len(mapping)
        if score > best_score:
            best_score = score
            best_idx = i
            best_mapping = mapping

    total_canonical = len(CANONICAL_FIELDS)
    confidence = round(best_score / total_canonical, 2) if total_canonical else 0.0

    return {
        "header_row_index": best_idx,
        "column_mapping": best_mapping,
        "confidence": confidence,
        "method": "fallback",
    }
