import os
import logging

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from openai import OpenAI

from app.extractor import extract
from app.models import ExtractionResponse

load_dotenv()
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="MincaAI Fleet Extractor")

ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}


def _get_openai_client() -> OpenAI | None:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return None
    return OpenAI(api_key=key)


@app.post("/extract", response_model=ExtractionResponse)
async def extract_fleet(file: UploadFile = File(...)) -> ExtractionResponse:
    # Validate extension
    filename = file.filename or ""
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Accepted: {sorted(ALLOWED_EXTENSIONS)}",
        )

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=422, detail="Uploaded file is empty")

    try:
        client = _get_openai_client()
        result = extract(file_bytes, filename, openai_client=client)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logging.exception("Unexpected error during extraction")
        raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}") from exc

    return result
