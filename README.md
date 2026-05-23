# Fleet Extraction Service

## How to run locally

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set your OpenAI API key in a .env file
echo "OPENAI_API_KEY=sk-..." > .env

# 3. Start the server
uvicorn app.main:app --reload

# 4. Test it
curl -X POST http://localhost:8000/extract \
  -F "file=@sample_data/easy.csv"
```

The service starts on `http://localhost:8000` by default.

## Endpoint

```
POST /extract
  Content-Type: multipart/form-data
  Body: file=<csv|xlsx>

  200 OK — ExtractionResponse JSON
  400   — unsupported file extension
  422   — empty file or unparseable content
```

## LLM provider and model

**Provider:** OpenAI  
**Model:** `gpt-4o-mini`

Used for two tasks:
1. Identifying which row in the spreadsheet is the actual column header (skipping broker metadata at the top)
2. Mapping the detected column names to the canonical field set (`vin`, `plate`, `brand`, `model`, `year`, `value_mxn`, `use`)

If the LLM call fails for any reason (timeout, network error, malformed JSON response, out-of-range row index, no valid canonical fields in the mapping), the service falls back to a deterministic heuristic described below.

## Architecture

### Pipeline

```
Upload file
  └─ _read_file()           detect encoding (chardet), read CSV or XLSX
        └─ detect_header_llm()   → GPT-4o-mini with JSON mode
             └─ on failure → detect_header_fallback()
        └─ _build_col_index_map()  map column positions to canonical fields
        └─ per-row loop:
             normalize_vin / plate / brand / model / year / value / use
             compute confidence score
             assign status: valid / warning / rejected
```

### Header detection

**LLM path (`app/llm.py`):** The first 20 rows are serialized as text and sent to GPT-4o-mini with a system prompt listing canonical fields and their common Spanish/English/bilingual names. The model returns `{ header_row_index, column_mapping, confidence }` as JSON. The response is validated: row index must be in bounds, `column_mapping` values must be valid canonical field names, and at least one field must map successfully.

**Fallback path:** Each row (up to row 30) is scored by counting how many of its cells contain known keywords for each canonical field (`niv`/`vin`, `placa`/`plate`, `marca`/`make`/`brand`, etc.). The row with the highest score is treated as the header. Column positions are mapped by substring match against the same keyword lists.

### Row status rules

| Status | Condition |
|---|---|
| `rejected` | No brand AND no plate AND no VIN — row cannot be quoted. Also: brand is missing or year is `null` after normalization. |
| `warning` | Record is usable but something needed a conversion or guess (USD→MXN, non-standard year format, invalid VIN length, etc.) |
| `valid` | All required fields present and no conversions needed. |

### Confidence formula

Per-row confidence starts at `1.0` and deductions are subtracted:

| Warning | Deduction |
|---|---|
| `missing_vin` | −0.05 |
| `missing_plate` | −0.05 |
| `missing_value` | −0.10 |
| `vin_invalid_length` | −0.15 |
| `usd_converted_to_mxn` | −0.10 |
| `year_from_date` | −0.10 |
| `year_inferred_from_2digit` | −0.10 |
| `missing_year` | −0.20 |
| `unparseable_year` | −0.25 |
| `unparseable_value` | −0.10 |

The rationale: each warning represents an assumption made by the pipeline on behalf of the downstream system. Missing identifiers reduce confidence moderately (the record still exists). Format conversions reduce more because the pipeline is inferring intent. Unparseable values reduce most because the pipeline had to give up.

### Encoding handling

For CSV files: `chardet` is used to detect encoding, then candidates `[detected, utf-8, latin-1, cp1252]` are tried in order until one succeeds. Final fallback: `utf-8` with `errors='replace'`. The column count is inferred from the maximum comma-count across all lines so that title rows with fewer commas don't break the parser.

## Three biggest trade-offs

**1. Per-section header re-mapping**  
`hard.csv` has two sections separated by a page break, each with its own header (Spanish then English). The pipeline detects the first header with the LLM and uses it as the primary column map. When a subsequent row is identified as a duplicate header (≥3 of its cells match canonical field keywords), the column map is rebuilt from that row using the same keyword matcher. This means a second section with columns in a different order is handled correctly without re-running the LLM. The trade-off: this re-mapping is heuristic-only (no LLM) — headers with very unusual column names in the second section could be missed.

**2. GPT-4o-mini over GPT-4o**  
For the header detection task the input is small (≤20 rows of text) and the output is a simple JSON object. GPT-4o-mini handles this reliably at roughly 10× lower cost and with lower latency. If accuracy degraded on genuinely ambiguous headers, switching to GPT-4o is a one-line change.

**3. In-memory processing, no streaming**  
Files are read into memory entirely before processing. For a service handling thousands of files a day this would be a bottleneck on large files. Streaming row-by-row processing would reduce peak memory but would complicate the header-detection step (which needs to see the top of the file before processing the rest). Given the brief's scope (no deployment, no scale requirements) the simple in-memory approach is the right call.

## What I'd build next

- **Batch endpoint:** `POST /extract-batch` accepting a zip of files, returning one result per file. Saves the round-trip overhead for bulk uploads.
- **LLM re-mapping for secondary sections:** Currently secondary headers are re-mapped with the keyword fallback. Running the LLM on each detected section header would handle exotic column names that the keyword list doesn't cover.
- **Async LLM calls with `httpx`:** Replace the synchronous OpenAI client with async calls so the FastAPI worker thread isn't blocked while waiting for the LLM.
- **Structured output via OpenAI's `response_format={"type": "json_schema", ...}`:** Enforce the exact JSON shape at the API level instead of validating after the fact, eliminating the post-parse validation step.

## Running tests

```bash
pytest tests/ -v
# 34 passed
```

Tests cover:
- LLM failure → fallback (5 tests: exception, malformed JSON, out-of-range index, no client, multi-section column re-ordering)
- Normalization edge cases (29 tests: year formats, USD conversion, VIN length, plate/brand/use casing, integration test for year-out-of-range → rejected)
