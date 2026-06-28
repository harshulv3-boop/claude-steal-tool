"""
Extract visual assets (icons, illustrations) from the source image using
OpenCV, then inject them into the LLM-generated HTML.

Two mechanisms:
  1. build_asset_prompt(image_b64) → extra prompt lines listing data-URI assets
     so the LLM can embed them directly as <img src="data:..."> instead of
     placehold.co or approximate SVG recreations.
  2. replace_placeholders(html, image_b64) → post-generation pass that swaps
     any remaining placehold.co URLs with matched crops from the source image.
"""
from __future__ import annotations
import io, re, base64, logging
import numpy as np
import cv2
from PIL import Image

logger = logging.getLogger("mae.asset_injector")

_PLACEHOLDER_RE = re.compile(
    r'src=["\']https://placehold\.co/(\d+)[xX](\d+)[^"\']*["\']',
    re.IGNORECASE,
)


# ── image decoding ────────────────────────────────────────────────────────────

def _decode(image_b64: str) -> tuple[Image.Image, np.ndarray]:
    b64 = image_b64.split(",", 1)[1] if "," in image_b64 else image_b64
    raw = base64.b64decode(b64)
    pil = Image.open(io.BytesIO(raw)).convert("RGB")
    return pil, np.array(pil)


def _to_data_uri(pil_img: Image.Image, bbox: list) -> str:
    x1, y1, x2, y2 = [max(0, v) for v in bbox[:4]]
    x2 = min(pil_img.width, x2)
    y2 = min(pil_img.height, y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        return ""
    crop = pil_img.crop((x1, y1, x2, y2))
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


# ── region detection ──────────────────────────────────────────────────────────

def _iou(a: list, b: list) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter == 0:
        return 0.0
    ua = (a[2]-a[0])*(a[3]-a[1])
    ub = (b[2]-b[0])*(b[3]-b[1])
    return inter / max(1, ua + ub - inter)


def _detect_regions(arr: np.ndarray) -> list[dict]:
    H, W = arr.shape[:2]
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 40, 120)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    regions = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        area = w * h
        if area < 400 or area > 0.94 * W * H or w < 16 or h < 16:
            continue
        regions.append({
            "bbox": [x, y, x + w, y + h],
            "w": w, "h": h, "area": area,
            "aspect": w / max(1, h),
            "cx": (x + w / 2) / W,
            "cy": (y + h / 2) / H,
        })

    regions.sort(key=lambda r: -r["area"])
    deduped: list[dict] = []
    for r in regions:
        if not any(_iou(r["bbox"], d["bbox"]) > 0.55 for d in deduped):
            deduped.append(r)
    return deduped


# ── asset classification ──────────────────────────────────────────────────────

def _classify(region: dict, img_w: int, img_h: int) -> str:
    """Return 'icon', 'illustration', or 'panel'."""
    max_dim = max(region["w"], region["h"])
    area_frac = region["area"] / (img_w * img_h)
    if max_dim <= 80:
        return "icon"
    if area_frac > 0.04:
        return "illustration"
    return "panel"


def _position_desc(cx: float, cy: float) -> str:
    h = "left" if cx < 0.4 else "right" if cx > 0.6 else "center"
    v = "top" if cy < 0.35 else "bottom" if cy > 0.65 else "middle"
    return f"{v}-{h}"


# ── public API ────────────────────────────────────────────────────────────────

def build_asset_prompt(image_b64: str) -> str:
    """
    Detect visual assets in the source image and return a prompt block that
    lists each asset's data-URI so the LLM can embed them directly.
    Returns empty string if cv2 is unavailable or no assets found.
    """
    try:
        pil, arr = _decode(image_b64)
        W, H = pil.width, pil.height
        regions = _detect_regions(arr)
    except Exception as e:
        logger.warning(f"[AssetInjector] region detection failed: {e}")
        return ""

    assets = []
    for r in regions:
        kind = _classify(r, W, H)
        if kind == "panel":
            continue  # skip large background panels — LLM handles with gradients
        uri = _to_data_uri(pil, r["bbox"])
        if not uri:
            continue
        pos = _position_desc(r["cx"], r["cy"])
        assets.append({
            "kind": kind,
            "pos": pos,
            "w": r["w"],
            "h": r["h"],
            "uri": uri,
        })
        if len(assets) >= 12:
            break

    if not assets:
        return ""

    lines = [
        "\nVISUAL ASSETS — use these exact data-URI strings in your HTML:",
        "  • For each <img> or icon element, use the matching asset below instead of",
        "    placehold.co or an approximate SVG. Match by position and size.",
    ]
    for i, a in enumerate(assets, 1):
        lines.append(
            f"  Asset {i} [{a['kind']}, {a['pos']}, {a['w']}×{a['h']}px]:\n"
            f'    <img src="{a["uri"]}" style="width:{a["w"]}px;height:{a["h"]}px;'
            f'object-fit:cover;display:block;">'
        )
    lines.append(
        "  If an asset is an illustration inside a card, use it as the card's "
        "background-image or as a child <img> filling the card.\n"
    )
    return "\n".join(lines)


def replace_placeholders(html: str, image_b64: str) -> str:
    """
    Post-generation pass: swap any remaining placehold.co <img> src URLs with
    actual crops from the source image matched by aspect ratio.
    """
    if "placehold.co" not in html:
        return html

    try:
        pil, arr = _decode(image_b64)
        W, H = pil.width, pil.height
        regions = _detect_regions(arr)
    except Exception as e:
        logger.warning(f"[AssetInjector] placeholder replacement failed: {e}")
        return html

    if not regions:
        return html

    used: set[int] = set()

    def replacer(m: re.Match) -> str:
        pw, ph = int(m.group(1)), int(m.group(2))
        target_ar = pw / max(1, ph)
        candidates = [(i, r) for i, r in enumerate(regions) if i not in used]
        if not candidates:
            return m.group(0)
        # Score = aspect-ratio difference + size mismatch penalty
        def score(ir):
            _, r = ir
            ar_diff = abs(r["aspect"] - target_ar) / max(0.05, target_ar)
            size_ratio = max(r["w"] / max(1, pw), pw / max(1, r["w"]))
            return ar_diff + (size_ratio - 1) * 0.3
        best_i, best_r = min(candidates, key=score)
        if score((best_i, best_r)) > 2.5:
            return m.group(0)  # no good match
        used.add(best_i)
        uri = _to_data_uri(pil, best_r["bbox"])
        if not uri:
            return m.group(0)
        logger.info(
            f"[AssetInjector] replaced {pw}×{ph} placeholder "
            f"→ crop {best_r['w']}×{best_r['h']}"
        )
        return f'src="{uri}"'

    return _PLACEHOLDER_RE.sub(replacer, html)
