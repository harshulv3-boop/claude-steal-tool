"""
FastAPI routes for the experimental OCR-assisted pipeline.

Mounted at /api/experimental — completely separate from production routes.
"""
import base64
import logging
import os
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Optional

from experimental.pipeline import run_ocr_pipeline

logger = logging.getLogger("mae.experimental.routes")

router = APIRouter(prefix="/experimental", tags=["experimental"])


class OcrPipelineRequest(BaseModel):
    # Base64-encoded image. Accept either raw b64 or a data: URI.
    image_b64: str = Field(..., description="Base64 image (with or without data: prefix)")
    mime_type: str = Field("image/png", description="Image MIME type")
    skip_verify: bool = Field(False, description="Skip Playwright render + similarity step")
    viewport_width: int = Field(1280, ge=320, le=3840)
    viewport_height: int = Field(800, ge=200, le=2160)


class OcrPipelineResponse(BaseModel):
    ocr: Optional[dict] = None
    html: Optional[str] = None
    verification: Optional[dict] = None
    steps_completed: int = 0
    error: Optional[str] = None


@router.get("/status")
async def experimental_status():
    """Check if the experimental pipeline is reachable and configured."""
    zhipu_key = bool(os.environ.get("ZHIPU_API_KEY", "").strip())
    ocr_model = os.environ.get("ZHIPU_OCR_MODEL", "glm-ocr")
    return {
        "experimental": True,
        "pipeline": "ocr-assisted-image-to-html",
        "zhipu_api_configured": zhipu_key,
        "zhipu_ocr_model": ocr_model,
        "instructions": (
            "Add ZHIPU_API_KEY=<your_key> to backend/.env to enable OCR step."
            if not zhipu_key else "Ready."
        ),
    }


@router.post("/ocr-pipeline", response_model=OcrPipelineResponse)
async def ocr_pipeline(payload: OcrPipelineRequest):
    """
    Run the full OCR-assisted image → HTML pipeline.

    Steps:
      1. GLM-4V OCR extraction  → structured JSON
      2. Vision model HTML gen  → HTML with OCR as ground truth
      3. Playwright verification → similarity score + screenshots
    """
    # Strip data: URI prefix if present.
    b64 = payload.image_b64
    if b64.startswith("data:"):
        header, b64 = b64.split(",", 1)
        # Extract MIME from the data: header if not explicitly provided.
        if ";" in header:
            payload.mime_type = header.split(":")[1].split(";")[0]

    # Quick sanity check — don't send garbage to the API.
    try:
        base64.b64decode(b64, validate=True)
    except Exception:
        raise HTTPException(status_code=422, detail="image_b64 is not valid base64")

    logger.info(
        f"[Routes] /experimental/ocr-pipeline  "
        f"skip_verify={payload.skip_verify}  mime={payload.mime_type}"
    )

    result = await run_ocr_pipeline(
        image_b64=b64,
        mime_type=payload.mime_type,
        skip_verify=payload.skip_verify,
        viewport_width=payload.viewport_width,
        viewport_height=payload.viewport_height,
    )

    if result.get("error") and result["steps_completed"] == 0:
        raise HTTPException(status_code=500, detail=result["error"])

    return OcrPipelineResponse(**result)


@router.post("/ocr-only")
async def ocr_only(payload: OcrPipelineRequest):
    """
    Run ONLY the OCR extraction step — useful for debugging the GLM-4V output
    before wiring the full pipeline.
    """
    from experimental.ocr_extractor import extract_ocr

    b64 = payload.image_b64
    if b64.startswith("data:"):
        _, b64 = b64.split(",", 1)

    try:
        ocr = await extract_ocr(b64, payload.mime_type)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OCR failed: {e}")

    return {"ocr": ocr}
