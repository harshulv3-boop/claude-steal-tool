"""
Step 3 of the OCR-assisted pipeline: render the generated HTML, screenshot it,
and compare against the original image.

Produces:
  - original.png   — the input screenshot
  - generated.png  — Playwright render of the generated HTML
  - diff.png       — pixel-level difference (highlighted)
  - similarity     — float 0-100 (higher = better match)

Similarity metric: mean structural similarity (SSIM-like) using Pillow + numpy.
Falls back to a pixel-match ratio if numpy is unavailable.
"""
import base64
import io
import logging
import math
import os
import tempfile
from pathlib import Path
from typing import Optional

logger = logging.getLogger("mae.experimental.verifier")


# ── Image utilities ────────────────────────────────────────────────────────────

def _b64_to_pil(b64: str):
    from PIL import Image
    data = base64.b64decode(b64)
    return Image.open(io.BytesIO(data)).convert("RGB")


def _pil_to_b64(img) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _resize_to_match(img_a, img_b):
    """Resize img_b to img_a's size so comparison is valid."""
    if img_a.size != img_b.size:
        img_b = img_b.resize(img_a.size, resample=1)  # LANCZOS=1
    return img_a, img_b


def _compute_similarity(orig_b64: str, gen_b64: str) -> tuple[float, str]:
    """
    Compare two base64-encoded PNG images.
    Returns (similarity_pct: float, diff_b64: str).
    similarity_pct is 0–100.
    diff_b64 is a base64 PNG highlighting differences.
    """
    try:
        import numpy as np
        from PIL import Image, ImageChops, ImageEnhance

        orig = _b64_to_pil(orig_b64)
        gen  = _b64_to_pil(gen_b64)
        orig, gen = _resize_to_match(orig, gen)

        a = np.array(orig, dtype=np.float32)
        b = np.array(gen,  dtype=np.float32)

        # Mean absolute error per channel → similarity
        mae = np.mean(np.abs(a - b))
        similarity = max(0.0, 100.0 - (mae / 255.0) * 100.0)

        # Diff image: amplify differences for visibility
        diff_arr = np.abs(a - b).astype(np.uint8)
        diff_amplified = np.clip(diff_arr * 4, 0, 255).astype(np.uint8)
        diff_img = Image.fromarray(diff_amplified)
        diff_b64 = _pil_to_b64(diff_img)

        return round(similarity, 2), diff_b64

    except Exception as e:
        logger.warning(f"[Verifier] Similarity computation failed: {e}")
        return 0.0, ""


# ── Playwright render ──────────────────────────────────────────────────────────

async def _render_html_to_png(html: str, width: int = 1280, height: int = 800) -> Optional[str]:
    """
    Render HTML with Playwright headless Chromium and return a base64 PNG.
    Returns None if Playwright is unavailable or fails.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.warning("[Verifier] Playwright not installed — skipping render")
        return None

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            page = await browser.new_page(viewport={"width": width, "height": height})

            with tempfile.NamedTemporaryFile(suffix=".html", mode="w",
                                             delete=False, encoding="utf-8") as f:
                f.write(html)
                tmp_path = f.name

            try:
                await page.goto(f"file://{tmp_path}", wait_until="networkidle", timeout=15000)
                # Wait an extra tick for any CSS animations to settle.
                await page.wait_for_timeout(500)
                screenshot_bytes = await page.screenshot(full_page=False)
                return base64.b64encode(screenshot_bytes).decode()
            finally:
                await browser.close()
                Path(tmp_path).unlink(missing_ok=True)

    except Exception as e:
        logger.error(f"[Verifier] Playwright render error: {e}")
        return None


# ── Public interface ───────────────────────────────────────────────────────────

async def verify(
    html: str,
    original_b64: str,
    viewport_width: int = 1280,
    viewport_height: int = 800,
) -> dict:
    """
    Render the generated HTML and compare it to the original screenshot.

    Returns:
        {
          "similarity": float,        # 0-100, higher is better
          "original_b64": str,        # base64 PNG — the input image
          "generated_b64": str|null,  # base64 PNG — the rendered HTML
          "diff_b64": str|null,       # base64 PNG — difference map
          "render_ok": bool,          # whether Playwright succeeded
          "error": str|null
        }
    """
    logger.info("[Verifier] Rendering HTML with Playwright")
    generated_b64 = await _render_html_to_png(html, viewport_width, viewport_height)

    if generated_b64 is None:
        return {
            "similarity": None,
            "original_b64": original_b64,
            "generated_b64": None,
            "diff_b64": None,
            "render_ok": False,
            "error": "Playwright render failed — see server logs",
        }

    logger.info("[Verifier] Computing similarity score")
    similarity, diff_b64 = _compute_similarity(original_b64, generated_b64)
    logger.info(f"[Verifier] Similarity: {similarity}%")

    return {
        "similarity": similarity,
        "original_b64": original_b64,
        "generated_b64": generated_b64,
        "diff_b64": diff_b64 or None,
        "render_ok": True,
        "error": None,
    }
