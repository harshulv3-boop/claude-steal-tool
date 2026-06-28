"""
Orchestrator for the OCR-assisted image → HTML experimental pipeline.

Flow:
  image_b64
    → Step 1: OCR extraction  (ZhipuAI GLM-4V)
    → Step 2: HTML generation (existing vision model + OCR context)
    → Step 3: Verification    (Playwright render + similarity score)
    → Result dict

Each step result is included so callers can inspect intermediate outputs.
"""
import logging
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from experimental.ocr_extractor import extract_ocr
from experimental.html_generator import generate_html
from experimental.verifier import verify

logger = logging.getLogger("mae.experimental.pipeline")


async def run_ocr_pipeline(
    image_b64: str,
    mime_type: str = "image/png",
    skip_verify: bool = False,
    viewport_width: int = 1280,
    viewport_height: int = 800,
) -> dict:
    """
    Run the full OCR-assisted image → HTML pipeline.

    Args:
        image_b64:       Base64 image WITHOUT the data: prefix.
        mime_type:       MIME type of the image (default: image/png).
        skip_verify:     Skip the Playwright render + similarity step.
        viewport_width:  Width for Playwright render.
        viewport_height: Height for Playwright render.

    Returns:
        {
          "ocr": dict,           # Structured extraction from GLM-4V
          "html": str,           # Generated HTML
          "verification": dict,  # Similarity + screenshots (or None if skipped)
          "steps_completed": int # 1, 2, or 3
          "error": str|null
        }
    """
    result = {
        "ocr": None,
        "html": None,
        "verification": None,
        "steps_completed": 0,
        "error": None,
    }

    # ── Step 1: OCR extraction ──────────────────────────────────────────────
    try:
        logger.info("[Pipeline] Step 1: OCR extraction")
        result["ocr"] = await extract_ocr(image_b64, mime_type)
        result["steps_completed"] = 1
    except Exception as e:
        logger.error(f"[Pipeline] Step 1 failed: {e}")
        result["error"] = f"OCR extraction failed: {e}"
        return result

    # ── Step 2: HTML generation ─────────────────────────────────────────────
    try:
        logger.info("[Pipeline] Step 2: HTML generation")
        result["html"] = await generate_html(image_b64, result["ocr"])
        result["steps_completed"] = 2
    except Exception as e:
        logger.error(f"[Pipeline] Step 2 failed: {e}")
        result["error"] = f"HTML generation failed: {e}"
        return result

    # ── Step 3: Verification ────────────────────────────────────────────────
    if not skip_verify:
        try:
            logger.info("[Pipeline] Step 3: Verification")
            result["verification"] = await verify(
                result["html"], image_b64, viewport_width, viewport_height
            )
            result["steps_completed"] = 3
        except Exception as e:
            logger.warning(f"[Pipeline] Step 3 failed (non-fatal): {e}")
            result["verification"] = {"error": str(e), "render_ok": False}
            result["steps_completed"] = 3  # Still count as attempted

    return result
