import re
from typing import Optional

USD_TO_MXN = 17.5
YEAR_MIN, YEAR_MAX = 1980, 2027

USE_MAP: dict[str, str] = {
    "particular": "PARTICULAR",
    "privado": "PARTICULAR",
    "private": "PARTICULAR",
    "carga": "CARGA",
    "cargo": "CARGA",
    "freight": "CARGA",
    "pasajeros": "PASAJEROS",
    "passengers": "PASAJEROS",
    "publico": "PASAJEROS",
    "público": "PASAJEROS",
    "public": "PASAJEROS",
}


def _strip_control_chars(s: str) -> str:
    """Remove non-printable control characters (e.g. Latin-1 \x97 decoded as U+0097)."""
    return "".join(c for c in s if c.isprintable())


def _is_null(raw) -> bool:
    if raw is None:
        return True
    try:
        import math
        if isinstance(raw, float) and math.isnan(raw):
            return True
    except Exception:
        pass
    s = str(raw).strip()
    return s == "" or s.lower() in ("nan", "none", "null", "na", "n/a")


def normalize_vin(raw) -> tuple[Optional[str], list[str]]:
    if _is_null(raw):
        return None, ["missing_vin"]
    s = _strip_control_chars(str(raw)).strip().upper().replace(" ", "").replace("-", "")
    if not s:
        return None, ["missing_vin"]
    warnings = []
    if len(s) != 17:
        warnings.append("vin_invalid_length")
    return s, warnings


def normalize_plate(raw) -> tuple[Optional[str], list[str]]:
    if _is_null(raw):
        return None, ["missing_plate"]
    s = _strip_control_chars(str(raw)).strip().upper().replace(" ", "")
    if not s:
        return None, ["missing_plate"]
    return s, []


def normalize_brand(raw) -> tuple[Optional[str], list[str]]:
    if _is_null(raw):
        return None, ["missing_brand"]
    s = _strip_control_chars(str(raw)).strip().upper()
    if not s:
        return None, ["missing_brand"]
    return s, []


def normalize_model(raw) -> tuple[Optional[str], list[str]]:
    if _is_null(raw):
        return None, ["missing_model"]
    s = _strip_control_chars(str(raw)).strip()
    if not s:
        return None, ["missing_model"]
    return s, []


def normalize_year(raw) -> tuple[Optional[int], list[str]]:
    if _is_null(raw):
        return None, ["missing_year"]

    s = str(raw).strip()

    # Float like "2020.0"
    if re.match(r"^\d{4}\.0+$", s):
        return int(float(s)), []

    # Full datetime "2020-01-01 00:00:00" or just date "2020-01-01"
    m = re.match(r"^(\d{4})-\d{2}-\d{2}", s)
    if m:
        return int(m.group(1)), ["year_from_date"]

    # Normal 4-digit year
    if re.match(r"^\d{4}$", s):
        return int(s), []

    # 2-digit year with optional leading apostrophe: '20 or 20
    m = re.match(r"^'?(\d{2})$", s)
    if m:
        y = int(m.group(1))
        full = 2000 + y if y <= YEAR_MAX % 100 else 1900 + y
        return full, ["year_inferred_from_2digit"]

    return None, ["unparseable_year"]


def normalize_value(raw) -> tuple[Optional[float], list[str]]:
    if _is_null(raw):
        return None, ["missing_value"]

    s = str(raw).strip()
    warnings = []

    is_usd = "usd" in s.lower() or (
        "$" in s and "mxn" not in s.lower() and "pesos" not in s.lower()
    )

    # Strip everything except digits and decimal point
    clean = re.sub(r"[^\d.]", "", s)
    if not clean:
        return None, ["unparseable_value"]

    # Handle multiple dots (e.g. "1.000.000")
    parts = clean.split(".")
    if len(parts) > 2:
        clean = "".join(parts[:-1]) + "." + parts[-1]

    try:
        val = float(clean)
    except ValueError:
        return None, ["unparseable_value"]

    if is_usd:
        val = round(val * USD_TO_MXN, 2)
        warnings.append("usd_converted_to_mxn")

    return val, warnings


def normalize_use(raw) -> tuple[Optional[str], list[str]]:
    if _is_null(raw):
        return None, ["missing_use"]
    s = str(raw).strip()
    mapped = USE_MAP.get(s.lower())
    if mapped:
        return mapped, []
    # Return uppercased as-is if not in map
    return s.upper(), []
