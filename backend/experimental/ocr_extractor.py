"""
Step 1 of the OCR-assisted pipeline: extract structured content from an image
using ZhipuAI GLM-OCR via the /layout_parsing endpoint.

GLM-OCR returns:
  - md_results: markdown with image elements as CDN-hosted crop URLs
  - layout_details: per-element bbox_2d, label, content

We download the CDN image crops and attach them as base64 data URIs so the
downstream HTML generator can embed the actual artwork (logos, illustrations,
photos) instead of using colored placeholder boxes.
"""
import os
import re
import base64
import logging
import httpx

logger = logging.getLogger("mae.experimental.ocr")

ZHIPU_BASE_URL = os.environ.get("ZHIPU_BASE_URL", "https://api.z.ai/api/paas/v4")
DEFAULT_OCR_MODEL = "glm-ocr"

# Matches <img src="..."> in md_results (GLM-OCR CDN crop URLs)
_IMG_SRC_RE = re.compile(r'<img\s+src=[\'"]([^\'"]+)[\'"]', re.IGNORECASE)


async def _download_image_crops(md_results: str) -> list[dict]:
    """
    Find all img src URLs in md_results, download them, and return a list of
    {url, data_uri, mime} dicts in order of appearance.
    """
    urls = _IMG_SRC_RE.findall(md_results)
    crops = []
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        for url in urls:
            try:
                r = await client.get(url)
                if r.status_code == 200:
                    mime = r.headers.get("content-type", "image/png").split(";")[0].strip()
                    b64 = base64.b64encode(r.content).decode()
                    data_uri = f"data:{mime};base64,{b64}"
                    crops.append({"url": url, "data_uri": data_uri, "mime": mime})
                    logger.info(f"[OCR] Downloaded crop {len(crops)}: {len(r.content)} bytes")
                else:
                    logger.warning(f"[OCR] Crop download failed {r.status_code}: {url[:80]}")
                    crops.append({"url": url, "data_uri": None, "mime": "image/png"})
            except Exception as e:
                logger.warning(f"[OCR] Crop download error: {e}")
                crops.append({"url": url, "data_uri": None, "mime": "image/png"})
    return crops


async def extract_ocr(image_b64: str, mime_type: str = "image/png") -> dict:
    """
    Call ZhipuAI GLM-OCR to extract structured layout and text from the image,
    then download all image crops and embed them as base64 data URIs.

    Returns:
        {
          "md_results": str,         # full markdown (CDN URLs replaced with data URIs)
          "layout_details": list,    # per-element: label, bbox_2d, content
          "image_crops": list,       # [{data_uri, bbox_2d, index}] for image elements
          "data_info": dict,
          "usage": dict,
        }
    """
    api_key = os.environ.get("ZHIPU_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "ZHIPU_API_KEY not configured. Add it to backend/.env:\n"
            "  ZHIPU_API_KEY=your_key_from_z.ai"
        )

    model = os.environ.get("ZHIPU_OCR_MODEL", DEFAULT_OCR_MODEL)
    data_url = f"data:{mime_type};base64,{image_b64}"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    logger.info(f"[OCR] Calling GLM-OCR /layout_parsing (model={model})")

    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{ZHIPU_BASE_URL}/layout_parsing",
            json={"model": model, "file": data_url},
            headers=headers,
        )

    if resp.status_code != 200:
        logger.error(f"[OCR] API error {resp.status_code}: {resp.text[:400]}")
        raise RuntimeError(f"GLM-OCR API error {resp.status_code}: {resp.text[:200]}")

    body = resp.json()
    md_results = body.get("md_results", "")
    layout_details = body.get("layout_details", [])

    logger.info(
        f"[OCR] Got response — "
        f"elements: {sum(len(p) if isinstance(p, list) else 1 for p in layout_details)}, "
        f"md_results length: {len(md_results)}"
    )

    # Download image crops from md_results
    crops_raw = await _download_image_crops(md_results)
    logger.info(f"[OCR] Downloaded {len(crops_raw)} image crops")

    # Replace CDN URLs with data URIs in md_results so it's self-contained
    md_embedded = md_results
    for crop in crops_raw:
        if crop["data_uri"]:
            md_embedded = md_embedded.replace(crop["url"], crop["data_uri"])

    # Match image crops to image-labelled elements in layout_details (by order)
    all_elements = [el for page in layout_details for el in (page if isinstance(page, list) else [page])]
    image_elements = [el for el in all_elements if el.get("label") == "image"]

    image_crops = []
    for i, el in enumerate(image_elements):
        crop = crops_raw[i] if i < len(crops_raw) else None
        image_crops.append({
            "bbox_2d": el.get("bbox_2d", []),
            "index": el.get("index", i),
            "data_uri": crop["data_uri"] if crop else None,
        })

    return {
        "md_results": md_embedded,
        "layout_details": layout_details,
        "image_crops": image_crops,
        "data_info": body.get("data_info", {}),
        "usage": body.get("usage", {}),
    }


def format_ocr_for_prompt(ocr: dict) -> str:
    """Convert GLM-OCR output into a readable block for the HTML generator prompt."""
    lines = ["=== OCR EXTRACTION (GLM-OCR — ground truth for all content) ===\n"]

    md = ocr.get("md_results", "").strip()
    if md:
        lines.append("FULL STRUCTURED CONTENT (markdown, images embedded as data URIs):")
        lines.append(md)
        lines.append("")

    details = ocr.get("layout_details", [])
    if details:
        all_elements = [el for page in details for el in (page if isinstance(page, list) else [page])]
        by_type: dict[str, list] = {}
        for el in all_elements:
            by_type.setdefault(el.get("label", "text"), []).append(el)

        for label, elements in by_type.items():
            lines.append(f"{label.upper()} ELEMENTS ({len(elements)}) with pixel positions:")
            for el in elements:
                content = (el.get("content") or "").strip()
                bbox = el.get("bbox_2d", [])
                if content:
                    lines.append(f"  • [{label}] bbox={bbox}  {content[:120]}")
                else:
                    lines.append(f"  • [{label}] bbox={bbox}  (image/visual element)")
            lines.append("")

    crops = ocr.get("image_crops", [])
    if crops:
        lines.append(f"IMAGE CROPS: {len(crops)} image regions extracted and embedded.")
        lines.append("Use their data URIs (already in the scaffold) as <img src=...> elements.")
        lines.append("")

    data_info = ocr.get("data_info", {})
    if data_info:
        lines.append(f"DOCUMENT DIMENSIONS: {data_info}")

    lines.append("=== END OCR RESULTS ===")
    return "\n".join(lines)
