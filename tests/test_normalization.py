"""Tests for value normalization edge cases."""
import pytest

from app.normalizer import (
    normalize_year,
    normalize_value,
    normalize_vin,
    normalize_plate,
    normalize_brand,
    normalize_use,
)


# --- Year normalization ---

def test_year_normal():
    assert normalize_year("2020") == (2020, [])


def test_year_float():
    assert normalize_year("2020.0") == (2020, [])


def test_year_date_format():
    year, warnings = normalize_year("2020-01-01")
    assert year == 2020
    assert "year_from_date" in warnings


def test_year_datetime_format():
    year, warnings = normalize_year("2020-01-01 00:00:00")
    assert year == 2020
    assert "year_from_date" in warnings


def test_year_2digit_apostrophe():
    year, warnings = normalize_year("'20")
    assert year == 2020
    assert "year_inferred_from_2digit" in warnings


def test_year_2digit_no_apostrophe():
    year, warnings = normalize_year("19")
    assert year == 2019
    assert "year_inferred_from_2digit" in warnings


def test_year_none():
    year, warnings = normalize_year(None)
    assert year is None
    assert "missing_year" in warnings


def test_year_empty_string():
    year, warnings = normalize_year("")
    assert year is None


def test_year_garbage():
    year, warnings = normalize_year("Year")
    assert year is None
    assert "unparseable_year" in warnings


# --- Value normalization ---

def test_value_plain_mxn():
    val, warnings = normalize_value("420000")
    assert val == pytest.approx(420000.0)
    assert warnings == []


def test_value_usd_with_dollar_sign():
    val, warnings = normalize_value("$28,000 USD")
    assert val == pytest.approx(28000 * 17.5)
    assert "usd_converted_to_mxn" in warnings


def test_value_usd_lowercase():
    val, warnings = normalize_value("15000 usd")
    assert val == pytest.approx(15000 * 17.5)
    assert "usd_converted_to_mxn" in warnings


def test_value_with_commas():
    val, warnings = normalize_value("1,200,000")
    assert val == pytest.approx(1200000.0)
    assert "usd_converted_to_mxn" not in warnings


def test_value_none():
    val, warnings = normalize_value(None)
    assert val is None
    assert "missing_value" in warnings


def test_value_garbage():
    val, warnings = normalize_value("N/A")
    assert val is None


# --- VIN normalization ---

def test_vin_valid():
    vin, warnings = normalize_vin("1HGBH41JXMN109186")
    assert vin == "1HGBH41JXMN109186"
    assert warnings == []


def test_vin_lowercase():
    vin, warnings = normalize_vin("1hgbh41jxmn109186")
    assert vin == "1HGBH41JXMN109186"


def test_vin_with_spaces():
    vin, warnings = normalize_vin("1HGBH41J XMN109186")
    assert " " not in vin


def test_vin_short():
    vin, warnings = normalize_vin("ABC123")
    assert "vin_invalid_length" in warnings


def test_vin_none():
    vin, warnings = normalize_vin(None)
    assert vin is None
    assert "missing_vin" in warnings


# --- Plate normalization ---

def test_plate_uppercase():
    plate, _ = normalize_plate("abc-123-a")
    assert plate == "ABC-123-A"


def test_plate_none():
    plate, warnings = normalize_plate(None)
    assert plate is None
    assert "missing_plate" in warnings


# --- Brand normalization ---

def test_brand_uppercase():
    brand, _ = normalize_brand("Toyota")
    assert brand == "TOYOTA"


# --- Use normalization ---

def test_use_particular():
    use, _ = normalize_use("Particular")
    assert use == "PARTICULAR"


def test_use_privado():
    use, _ = normalize_use("privado")
    assert use == "PARTICULAR"


def test_use_carga():
    use, _ = normalize_use("Carga")
    assert use == "CARGA"


def test_use_pasajeros():
    use, _ = normalize_use("pasajeros")
    assert use == "PASAJEROS"


def test_use_unknown():
    use, _ = normalize_use("MIXTO")
    assert use == "MIXTO"


# --- Integration: year out of range rejected ---

def test_year_out_of_range_returns_none_via_extractor():
    """Years outside 1980-2027 are flagged; extractor sets record to rejected."""
    from app.extractor import extract

    csv = (
        b"VIN,Plate,Brand,Model,Year,Insured Value (MXN),Use\n"
        b"1HGBH41JXMN109186,ABC-123-A,Toyota,Hilux,1950,420000,Particular\n"
    )
    result = extract(csv, "test.csv", openai_client=None)
    assert result.summary.total_rows == 1
    record = result.records[0]
    assert record.status == "rejected"
    assert record.data["year"] is None
