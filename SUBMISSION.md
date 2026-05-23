# Submission

> Fill in every section. Empty sections will be graded as missing.

---

## 1. Implementation

**Repo / archive:** https://github.com/alejolo311/MincaAI-test

**One-line summary:** FastAPI service that receives messy CSV/XLSX vehicle fleet files, uses GPT-4o-mini to detect the header row and map bilingual/ambiguous column names to a canonical schema, normalizes every field, and returns structured records with per-row validation status and confidence scores — with a deterministic keyword-based fallback when the LLM is unavailable.

**How to run locally** (commands a reviewer can copy-paste):

```bash
# 1. Clone the repo
git clone https://github.com/alejolo311/MincaAI-test.git
cd MincaAI-test

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set your OpenAI API key
echo "OPENAI_API_KEY=sk-..." > .env

# 4. Start the server
uvicorn app.main:app --reload

# 5. Test against a sample file
curl -X POST http://localhost:8000/extract \
  -F "file=@sample_data/easy.csv"
```

**Endpoint(s) exposed:**

- `POST /extract` — multipart/form-data with `file=<csv|xlsx>`, returns `ExtractionResponse` JSON

---

## 2. Architecture decisions

### Header detection

The first 20 rows of the file are sent to GPT-4o-mini with JSON mode. The prompt lists all canonical fields and their common English/Spanish/bilingual names. The model returns `{ header_row_index, column_mapping, confidence }`. The response is validated in `app/llm.py`: the index must be in bounds, all mapped values must be valid canonical field names, and at least one field must map successfully. Any failure (timeout, network error, malformed JSON, out-of-range index, no valid fields) returns `None` and triggers the fallback.

**Fallback:** Each of the first 30 rows is scored by how many of its cells contain known keywords per field (`niv`/`vin`, `placa`/`plate`, `marca`/`make`/`brand`, etc.). The highest-scoring row is the header. Column positions are mapped by substring match. This is deterministic, fast, and covers all three sample files correctly.

**Multi-section files:** When a later row is identified as a repeated header (≥3 of its cells match canonical field keywords), the column map is rebuilt from that row using the keyword matcher. This handles files like `hard.csv` where the second section has a different-language header — even if the columns are in a different order. The row is not added to `records`.

### Column mapping to canonical schema

The LLM returns a dict of `{ "exact_cell_text": "canonical_field" }`. This is used to build a `col_index → canonical_field` map by matching the detected header row's cells against the dict keys (case-insensitive). For the fallback, the same map is built directly from keyword matching. All downstream processing uses column positions, not text labels, so the pipeline is encoding-agnostic.

### Row status rules

- `rejected`: no brand AND no plate AND no VIN (cannot be quoted), OR brand/year are null after normalization (required fields missing).
- `warning`: record is usable but something needed a conversion or inference — USD→MXN conversion, non-standard year format (`'20`, `2020-01-01`), invalid VIN length.
- `valid`: all required fields present, no conversions needed. A row with `missing_vin` but valid brand/model/year/plate is still `valid` — a missing identifier is not a guess, and the downstream can quote with plate alone.

Special non-data rows get clean null records:
- **Separator rows** (≤1 non-empty cell): `warnings: ["separator_row"]`
- **Duplicate header rows**: silently used to re-map columns, not added to records.

### Confidence score

Starts at 1.0, deductions subtracted per warning:

| Warning | Deduction | Rationale |
|---|---|---|
| `missing_vin` | −0.05 | Optional identifier |
| `missing_plate` | −0.05 | Optional identifier |
| `missing_value` | −0.10 | Value needed to quote |
| `missing_year` | −0.20 | Year is required to quote |
| `vin_invalid_length` | −0.15 | Likely digitization error |
| `usd_converted_to_mxn` | −0.10 | Fixed exchange rate assumption |
| `year_from_date` | −0.10 | Inferred from full date |
| `year_inferred_from_2digit` | −0.10 | Century assumption |
| `unparseable_year` | −0.25 | Could not extract any value |
| `unparseable_value` | −0.10 | Could not extract any value |

### What I intentionally did NOT build

- **Database / persistence:** Every request is stateless, in-memory. The brief explicitly says in-memory is fine.
- **Auth, rate limiting, multi-tenancy:** Out of scope per brief.
- **Streaming:** Files are loaded entirely before processing. Streaming would complicate header detection (which needs the top of the file before processing rows). Given no scale requirements, in-memory is the right call.
- **Async LLM calls:** The synchronous OpenAI client blocks the worker thread during the LLM call. For a production service this would need `httpx` + async. For a local demo it doesn't matter.

### Trade-offs I'd revisit

- **LLM re-mapping for secondary sections:** Currently secondary headers are re-mapped with the keyword fallback only. For files where the second section has exotic column names outside the keyword vocabulary, this would silently mismap. The fix: run the LLM on each detected section header.
- **Confidence weights are heuristic:** The deduction table was designed by reasoning about downstream impact, not calibrated on real data. With historical rejection data from the quoting system, weights could be learned.
- **`max_cols` CSV hack:** To handle title rows with fewer columns than data rows, we pre-count commas to determine column count. This breaks on quoted fields containing commas. Pandas' CSV parser handles the quoted fields correctly — the pre-count only sets the column name list — so in practice it works, but it's not clean.

---

## 3. Tests

**Test command:**

```bash
pytest tests/ -v
```

**Result:** 34 passed, 0 failed

**What's covered:**

`tests/test_llm_fallback.py` (5 tests):
- LLM raises exception → fallback used, correct records returned
- LLM returns malformed JSON → fallback used
- LLM returns out-of-range `header_row_index` → fallback used
- No OpenAI client provided → fallback used
- Multi-section file with columns in different order → second section re-mapped correctly

`tests/test_normalization.py` (29 tests):
- Year: `"2020"`, `"2020.0"`, `"2020-01-01"`, `"2020-01-01 00:00:00"`, `"'20"`, `"19"`, `None`, `""`, `"Year"` (garbage)
- Value: plain MXN, `"$28,000 USD"`, `"15000 usd"`, comma-separated thousands, `None`, garbage
- VIN: valid 17-char, lowercase, spaces, short (invalid length), `None`
- Plate: lowercase → uppercase, `None`
- Brand: title case → uppercase
- Use: `"Particular"`, `"privado"`, `"Carga"`, `"pasajeros"`, unknown
- Integration: year 1950 → rejected record

---

## 4. AI tool usage log

All prompts sent to Claude Code (claude-sonnet-4-6) during this session.

> **Note:** The entire conversation was conducted in Spanish. Each prompt is shown verbatim in Spanish with an English translation immediately below it.

| # | Tool | Prompt (ES) / Translation (EN) | What I did with the response |
|---|------|-------------------------------|-------------------------------|
| 1 | Claude Code | **ES:** "lee el readme.md para que tengas claro lo que vamos a hacer en esta sesion" — **EN:** "Read the readme.md so you understand what we're going to do in this session" | Claude read the README, SUBMISSION.md, all 3 sample files, the .env, and the existing schema. Used the summary to understand the full scope. |
| 2 | Claude Code | **ES:** "tengo preguntas sobre el submission" / "explicamelo todo que tengo que entregar" — **EN:** "I have questions about the submission" / "Explain everything I need to deliver" | Claude explained all 7 SUBMISSION sections and delivery requirements. Used it as a guide for what to build. |
| 3 | Claude Code | **ES:** "Teniendo en cuenta esto. hagamos un plan de implementacion." — **EN:** "Taking this into account, let's make an implementation plan." | Claude entered plan mode, proposed the file structure and modules, asked about LLM model (chose gpt-4o-mini) and multi-header handling (chose first header). Approved the plan. |
| 4 | Claude Code | **ES:** (aprobación del plan) — **EN:** (plan approval) | Claude built all 7 source files and the test suite. Reviewed each file before proceeding. |
| 5 | Claude Code | **ES:** "la key de openai si se esta leyendo desde el .env que veo que en el readme pusiste de setearla" — **EN:** "The OpenAI key is already being read from .env but in the README you wrote to export it as an env var" | Claude corrected the README instruction. Accepted the fix. |
| 6 | Claude Code | **ES:** "antes del submission hagamos QA de lo hecho y revisemos las decisiones de diseño" / "si vamos con el primer punto. dame punto por punto como hacer el QA" — **EN:** "Before the submission let's QA what we built" / "Give me step by step how to do the QA" | Claude generated a checklist of all 7 hard requirements with exact curl commands. Ran every command and reported results. |
| 7 | Claude Code | **ES:** (resultados del QA requisito por requisito) — **EN:** (QA results reported back one by one) | Claude confirmed each requirement as ✅. All 7 passed. |
| 8 | Claude Code | **ES:** "si vamos con el punto 2" — **EN:** "Yes, let's go with point 2" (reviewing the 3 file outputs) | Claude analyzed all 3 outputs and identified 4 issues: missing_year missing from confidence deductions, control character in brand, page break text leaking into VIN field, duplicate header text leaking into brand field. |
| 9 | Claude Code | **ES:** "corrige todo y dame los pasos para verificar yo mismo los fixes" — **EN:** "Fix everything and give me the steps to verify the fixes myself" | Claude implemented all 4 fixes. Verified each with the commands provided. |
| 10 | Claude Code | **ES:** "si pasemos a decision de diseño" — **EN:** "Yes, let's move to design decisions" | Claude presented the 5 main design decisions with trade-offs. Used them to prepare the Loom walkthrough. |
| 11 | Claude Code | **ES:** "la decision 3 me causa dudas. que pasa en casos donde el header en ingles sea diferente. como se que el header que tome es el valido y no tiene errores vs el otro?" — **EN:** "Decision 3 raises doubts. What happens when the English header differs? How do I know the picked header is valid vs the other one?" | Claude explained the exact failure mode (different column order → silently wrong extraction) and proposed two options: implement or document as limitation. |
| 12 | Claude Code | **ES:** "implementemoslo me parece importante para la robustez" — **EN:** "Let's implement it, I think it's important for robustness" | Claude implemented _remap_columns_from_header() and updated the extractor loop. Added test_multi_section_different_column_order. 34/34 tests passing. |
| 13 | Claude Code | **ES:** "todo claro en este punto. cerramos codigo en este punto. llena el submission, revisa el readme y haz el push" — **EN:** "Everything clear. We're done with code. Fill out the submission, review the readme and push." | Claude updated the README, filled SUBMISSION.md, committed and pushed. |
---

## 5. Screen recording (Loom walkthrough)

**Link:** [ _(Loom)_](https://www.loom.com/share/f65bffff9d24464098ba03e6a9b0f484)

**Recording tool used:** Loom

---

## 6. Self-reported timing

| | Time |
|---|---|
| Start (when you opened the brief) | 2026-05-22 20:00 |
| End (when you stopped editing) | 2026-05-22 21:02 |
| Total elapsed | ~1 hour |
| Did you go over the 4–5h target? | no |
| Did you hit the 6h hard stop? | no |

---

## 7. Honesty clause

By signing below I confirm:

- No human other than me assisted with this exercise.
- The AI tool usage log above is complete — every prompt I sent is included.
- The screen recording is unedited.
- I did not search for, copy from, or adapt a publicly posted MincaAI take-home solution.
- **File deletion:** Upon submitting this assessment, I confirm that I will immediately delete all files related to this test from my machine — including the zip, all extracted files, any local git repositories, screen recordings stored locally, and any copies in cloud storage (Google Drive, Dropbox, iCloud, etc.). The only copy that should exist after submission is the one I sent to MincaAI. By submitting, I agree to this deletion. MincaAI reserves the right to ask me to confirm deletion at any point during or after the recruitment process.

**Name:** Alejandro Lopez

**Date:** 2026-05-22

**Signature (typed name is fine):** Alejandro Lopez
