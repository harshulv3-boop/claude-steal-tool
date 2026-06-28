"""
Step 1 — Initial HTML generation.

Calls the vision model with the source image + s2c-style prompts.
Returns a full <!DOCTYPE html> document string.
"""
from __future__ import annotations
import sys, os, re, logging

_backend = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, _backend)

from llm_service import run_vision
from image_to_html_v2.prompts import SYSTEM_PROMPT, USER_PROMPT

logger = logging.getLogger("mae.v2.generator")

_FENCE_RE = re.compile(r"^```[a-z]*\n?", re.MULTILINE)


def _clean(raw: str) -> str:
    text = _FENCE_RE.sub("", raw.strip())
    text = re.sub(r"\n?```\s*$", "", text, flags=re.MULTILINE).strip()
    # Ensure it starts at <!DOCTYPE or <html
    match = re.search(r"(<!DOCTYPE\s+html|<html)", text, re.IGNORECASE)
    if match:
        text = text[match.start():]
    return text


async def generate_html(image_b64: str, mime_type: str = "image/png") -> str:
    """
    Send the source screenshot to the vision model and return raw HTML.
    Follows s2c's single-turn generation approach: one image → one HTML doc.
    """
    logger.info("[v2.generator] Calling vision model for initial generation")
    raw = await run_vision(
        system_message=SYSTEM_PROMPT,
        prompt=USER_PROMPT,
        image_base64=image_b64,
        max_tokens=8192,
    )
    html = _clean(raw)
    logger.info(f"[v2.generator] Generated {len(html)} chars of HTML")
    return html
