"""
Step 2 of the OCR-assisted pipeline — fully deterministic, no LLM.

Strategy:
  1. OCR text blocks → exact pixel positions (clean content, strip HTML/markdown)
  2. OpenCV contour detection → visual container regions (cards, panels)
  3. CROP each container from source image → embed as background-image data-URI
     (this preserves gradients, illustrations, shadows faithfully)
  4. Any OCR text block whose bbox is mostly INSIDE a container → suppressed
     (the background-image crop already shows that text pixel-perfectly)
  5. K-means color sampling → text color per remaining block from actual pixels
  6. Font-weight from ink density
"""
from __future__ import annotations
import io, base64, re, html as _html_module, logging
import numpy as np
import cv2
from PIL import Image

logger = logging.getLogger("mae.experimental.generator")

# ── content cleaning ──────────────────────────────────────────────────────────

_MD_PREFIXES = ("######", "#####", "####", "###", "##", "#", "-", "*", ">")

def _clean_content(text: str) -> str:
    """Strip markdown prefixes and HTML tags from OCR-extracted content."""
    t = text.strip()
    # Strip leading markdown prefix on each line
    lines = []
    for line in t.split("\n"):
        stripped = line.strip()
        for pfx in _MD_PREFIXES:
            if stripped.startswith(pfx + " "):
                stripped = stripped[len(pfx) + 1:].strip()
                break
        lines.append(stripped)
    t = "\n".join(lines).strip()
    # Strip HTML tags if any
    if "<" in t and ">" in t:
        t = re.sub(r"<[^>]+>", " ", t)
        t = _html_module.unescape(t)
        t = re.sub(r"\s+", " ", t).strip()
    return t


# ── geometry helpers ──────────────────────────────────────────────────────────

def _iou(a: list, b: list) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter == 0:
        return 0.0
    ua = (a[2]-a[0])*(a[3]-a[1])
    ub = (b[2]-b[0])*(b[3]-b[1])
    return inter / max(1, ua + ub - inter)

def _overlap_fraction(inner: list, outer: list) -> float:
    """Fraction of `inner` area that is covered by `outer`."""
    ix1, iy1 = max(inner[0], outer[0]), max(inner[1], outer[1])
    ix2, iy2 = min(inner[2], outer[2]), min(inner[3], outer[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    inner_area = max(1, (inner[2]-inner[0])*(inner[3]-inner[1]))
    return inter / inner_area


# ── color helpers ─────────────────────────────────────────────────────────────

def _to_hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(int(rgb[0]), int(rgb[1]), int(rgb[2]))

def _dominant_color(pixels_rgb: np.ndarray):
    p = pixels_rgb.reshape(-1, 3).astype(np.float32)
    if len(p) == 0:
        return np.array([255, 255, 255])
    if len(p) > 4000:
        p = p[np.random.choice(len(p), 4000, replace=False)]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 8, 1.0)
    _, labels, centers = cv2.kmeans(p, 2, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.flatten())
    return centers[int(np.argmax(counts))]

def _text_color(pixels_rgb: np.ndarray, bg_rgb):
    p = pixels_rgb.reshape(-1, 3).astype(np.float32)
    if len(p) == 0:
        return np.array([17, 17, 17])
    if len(p) > 4000:
        p = p[np.random.choice(len(p), 4000, replace=False)]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 8, 1.0)
    _, _, centers = cv2.kmeans(p, 2, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    bg = np.array(bg_rgb, dtype=np.float32)
    ink_idx = int(np.argmax(np.linalg.norm(centers - bg, axis=1)))
    return centers[ink_idx]

def _ink_density(gray_crop: np.ndarray) -> float:
    if gray_crop.size == 0:
        return 0.0
    _, bw = cv2.threshold(gray_crop, 128, 255, cv2.THRESH_BINARY_INV)
    return float((bw > 0).mean())

def _border_radius(gray_crop: np.ndarray) -> int:
    h, w = gray_crop.shape
    if h < 16 or w < 16:
        return 0
    s = min(16, h // 4, w // 4)
    corners = [gray_crop[:s, :s], gray_crop[:s, -s:], gray_crop[-s:, :s], gray_crop[-s:, -s:]]
    center = gray_crop[h//2-4:h//2+4, w//2-4:w//2+4]
    if center.size == 0:
        return 0
    cv_val = float(center.mean())
    rounded = sum(1 for c in corners if abs(float(c.mean()) - cv_val) > 25)
    return min(28, s // 2 + 4) if rounded >= 3 else 0


# ── crop helper ───────────────────────────────────────────────────────────────

def _crop_data_uri(pil_img: Image.Image, bbox: list) -> str:
    x1, y1, x2, y2 = int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(pil_img.width, x2), min(pil_img.height, y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        return ""
    crop = pil_img.crop((x1, y1, x2, y2))
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


# ── non-text region detection ─────────────────────────────────────────────────

def _detect_visual_regions(arr: np.ndarray, ocr_bboxes: list) -> list[dict]:
    H, W = arr.shape[:2]
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 50, 150)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    min_area = max(64, (W * H) // 10000)
    regions = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w * h < min_area or w < 8 or h < 8:
            continue
        if w * h > 0.9 * W * H:
            continue
        bbox = [x, y, x + w, y + h]
        if any(_iou(bbox, ob) > 0.80 for ob in ocr_bboxes):
            continue
        aspect = w / max(1, h)
        kind = "icon" if max(w, h) <= 96 and 0.4 <= aspect <= 2.5 else "rect"
        regions.append({"kind": kind, "bbox": bbox, "area": w * h})

    regions.sort(key=lambda r: -r["area"])
    deduped: list[dict] = []
    for r in regions:
        if not any(_iou(r["bbox"], d["bbox"]) > 0.65 for d in deduped):
            deduped.append(r)
    return deduped


# ── font-size estimation ──────────────────────────────────────────────────────

def _font_size(bbox_h: int, n_lines: int) -> int:
    per_line = bbox_h / max(1, n_lines)
    return int(min(120, max(10, per_line * 0.72)))


# ── main ──────────────────────────────────────────────────────────────────────

async def generate_html(image_b64: str, ocr_result: dict) -> str:
    # Decode source image
    raw = base64.b64decode(image_b64)
    pil_img = Image.open(io.BytesIO(raw)).convert("RGB")
    arr = np.array(pil_img)
    W, H = pil_img.width, pil_img.height

    page_bg_rgb = _dominant_color(arr)
    page_bg_hex = _to_hex(page_bg_rgb)

    # ── 1. Parse + clean OCR blocks ───────────────────────────────────────────
    details = ocr_result.get("layout_details", [])
    all_els = [el for p in details for el in (p if isinstance(p, list) else [p])]

    text_blocks = []
    ocr_image_bboxes = []
    for el in all_els:
        bbox = el.get("bbox_2d", [])
        if not bbox or len(bbox) < 4:
            continue
        label = el.get("label", "text")
        raw_content = (el.get("content") or "").strip()

        if label == "image":
            ocr_image_bboxes.append(list(bbox))
            continue

        # Clean: strip markdown / HTML markup
        content = _clean_content(raw_content)
        if not content:
            continue

        text_blocks.append({"bbox": list(bbox), "label": label, "content": content})

    # ── 2. Detect visual regions (cards, panels, icons) ───────────────────────
    all_ocr_bboxes = [b["bbox"] for b in text_blocks] + ocr_image_bboxes
    visual_regions = _detect_visual_regions(arr, all_ocr_bboxes)
    container_bboxes = [r["bbox"] for r in visual_regions if r["kind"] == "rect"]
    logger.info(f"[Generator] text={len(text_blocks)} visual={len(visual_regions)} containers={len(container_bboxes)}")

    # ── 3. Suppress text blocks inside containers ─────────────────────────────
    # If > 60% of a text block's area falls inside any container, skip it —
    # the container's background-image crop already shows that content.
    def _is_inside_container(bbox: list) -> bool:
        return any(_overlap_fraction(bbox, cb) > 0.60 for cb in container_bboxes)

    parts: list[str] = []

    # ── 4. Render containers (background-image crops) — drawn first (z-order 0)
    for reg in visual_regions:
        x1, y1, x2, y2 = reg["bbox"]
        w_px, h_px = x2 - x1, y2 - y1
        crop_uri = _crop_data_uri(pil_img, reg["bbox"])
        if not crop_uri:
            continue

        if reg["kind"] == "icon":
            style = (
                f"position:absolute;left:{x1}px;top:{y1}px;"
                f"width:{w_px}px;height:{h_px}px;object-fit:contain;"
            )
            parts.append(f'<img src="{crop_uri}" style="{style}" alt=""/>')
        else:
            crop_arr = arr[y1:y2, x1:x2]
            crop_gray = cv2.cvtColor(crop_arr, cv2.COLOR_RGB2GRAY) if crop_arr.size else None
            radius = _border_radius(crop_gray) if crop_gray is not None else 0
            radius_css = f"border-radius:{radius}px;" if radius else ""
            style = (
                f"position:absolute;left:{x1}px;top:{y1}px;"
                f"width:{w_px}px;height:{h_px}px;"
                f"background-image:url({crop_uri});"
                f"background-size:100% 100%;background-repeat:no-repeat;"
                f"{radius_css}"
            )
            parts.append(f'<div style="{style}"></div>')

    # ── 5. GLM-OCR CDN image crops (illustrations already downloaded) ─────────
    for crop_info in ocr_result.get("image_crops", []):
        data_uri = crop_info.get("data_uri")
        bbox = crop_info.get("bbox_2d", [])
        if not data_uri or len(bbox) < 4:
            continue
        x1, y1, x2, y2 = bbox
        w_px, h_px = max(x2-x1, 1), max(y2-y1, 1)
        style = (
            f"position:absolute;left:{x1}px;top:{y1}px;"
            f"width:{w_px}px;height:{h_px}px;object-fit:cover;"
        )
        parts.append(f'<img src="{data_uri}" style="{style}" alt=""/>')

    # ── 6. Text elements (only those NOT inside a container) ──────────────────
    for blk in text_blocks:
        if _is_inside_container(blk["bbox"]):
            continue  # skip — container crop already shows this text

        x1, y1, x2, y2 = blk["bbox"]
        w_px, h_px = max(x2-x1, 1), max(y2-y1, 1)
        content = blk["content"]
        n_lines = max(1, content.count("\n") + 1)
        fs = _font_size(h_px, n_lines)

        crop_arr = arr[y1:y2, x1:x2]
        if crop_arr.size > 0:
            bg_rgb = _dominant_color(crop_arr)
            ink_rgb = _text_color(crop_arr, bg_rgb)
            color_hex = _to_hex(ink_rgb)
            gray_crop = cv2.cvtColor(crop_arr, cv2.COLOR_RGB2GRAY)
            fw = 700 if _ink_density(gray_crop) > 0.18 else 500 if _ink_density(gray_crop) > 0.10 else 400
        else:
            color_hex = "#111111"
            fw = 400

        inner = (content
                 .replace("&", "&amp;")
                 .replace("<", "&lt;")
                 .replace(">", "&gt;")
                 .replace("\n", "<br>"))
        style = (
            f"position:absolute;left:{x1}px;top:{y1}px;"
            f"width:{w_px}px;height:{h_px}px;"
            f"font-size:{fs}px;font-weight:{fw};color:{color_hex};"
            f"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Inter,Arial,sans-serif;"
            f"line-height:{fs + 2}px;margin:0;white-space:pre-wrap;overflow:hidden;"
        )
        parts.append(f'<div style="{style}">{inner}</div>')

    html = (
        f'<div style="position:relative;width:{W}px;height:{H}px;'
        f'background:{page_bg_hex};overflow:hidden;">\n'
        + "\n".join(parts)
        + "\n</div>"
    )
    logger.info(f"[Generator] Final: {len(html)} chars, {len(parts)} elements")
    return html
