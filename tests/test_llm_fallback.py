"""Test that LLM failure triggers the deterministic fallback path."""
import pytest
from unittest.mock import MagicMock, patch

from app.extractor import extract


EASY_CSV_BYTES = (
    b"VIN,Plate,Brand,Model,Year,Insured Value (MXN),Use\n"
    b"1HGBH41JXMN109186,ABC-123-A,Toyota,Hilux,2020,420000,Particular\n"
    b"2T1BURHE0JC012345,DEF-456-B,Nissan,Versa,2019,210000,Particular\n"
)


def test_llm_failure_triggers_fallback():
    """When the OpenAI client raises an exception, extract() should fall back
    to the heuristic path and still return valid records."""
    broken_client = MagicMock()
    broken_client.chat.completions.create.side_effect = Exception("API timeout")

    result = extract(EASY_CSV_BYTES, "easy.csv", openai_client=broken_client)

    assert result.header_detection.method == "fallback"
    assert result.header_detection.row_index == 0
    assert len(result.records) == 2
    assert all(r.status in ("valid", "warning") for r in result.records)


def test_llm_returning_bad_json_triggers_fallback():
    """When the LLM returns malformed JSON, fallback is used."""
    bad_client = MagicMock()
    bad_response = MagicMock()
    bad_response.choices[0].message.content = "not json at all {{{"
    bad_client.chat.completions.create.return_value = bad_response

    result = extract(EASY_CSV_BYTES, "easy.csv", openai_client=bad_client)

    assert result.header_detection.method == "fallback"
    assert len(result.records) >= 1


def test_llm_out_of_range_index_triggers_fallback():
    """When the LLM returns a header_row_index out of range, fallback is used."""
    bad_client = MagicMock()
    bad_response = MagicMock()
    bad_response.choices[0].message.content = (
        '{"header_row_index": 999, "column_mapping": {"VIN": "vin"}, "confidence": 0.9}'
    )
    bad_client.chat.completions.create.return_value = bad_response

    result = extract(EASY_CSV_BYTES, "easy.csv", openai_client=bad_client)

    assert result.header_detection.method == "fallback"


def test_no_client_uses_fallback():
    """Without an OpenAI client the service still works via fallback."""
    result = extract(EASY_CSV_BYTES, "easy.csv", openai_client=None)

    assert result.header_detection.method == "fallback"
    assert result.summary.total_rows == 2


def test_multi_section_different_column_order():
    """When a file has two sections whose headers differ in column order,
    the second section is re-mapped correctly so data lands in the right fields."""
    csv = (
        b"VIN,Plate,Brand,Model,Year,Insured Value (MXN),Use\n"
        b"1HGBH41JXMN109186,ABC-123-A,Toyota,Hilux,2020,420000,Particular\n"
        # Second section: Brand and VIN columns are swapped
        b"Brand,VIN,Plate,Model,Year,Insured Value (MXN),Use\n"
        b"NISSAN,2T1BURHE0JC012345,DEF-456-B,Versa,2019,210000,Particular\n"
    )
    result = extract(csv, "test.csv", openai_client=None)

    data_records = [r for r in result.records if r.status != "rejected"]
    assert len(data_records) == 2

    nissan = next(r for r in data_records if r.data.get("brand") == "NISSAN")
    assert nissan.data["vin"] == "2T1BURHE0JC012345"
    assert nissan.data["plate"] == "DEF-456-B"
    assert nissan.data["brand"] == "NISSAN"
