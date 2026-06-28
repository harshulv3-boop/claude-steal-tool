from fastapi import FastAPI, APIRouter, HTTPException, Request
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import certifi
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional
import uuid
from datetime import datetime, timezone

from llm_service import (
    run_vision,
    clean_html_output,
    LLMConfigError,
    LLMBadInputError,
    LLMUnavailableError,
)
from security import (
    rate_limit,
    validate_image_payload,
    validate_text,
    validate_public_url,
    MAX_HTML_CHARS,
    MAX_PROMPT_CHARS,
)

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url, tlsCAFile=certifi.where())
db = client[os.environ["DB_NAME"]]

app = FastAPI(title="Make Anything Editable")
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- Prompts
GENERATE_SYSTEM = (
    "You are a world-class front-end engineer specializing in pixel-perfect visual "
    "reconstruction. You convert UI screenshots into a single self-contained HTML "
    "fragment that is a 100% visually accurate replica of the image."
)

GENERATE_PROMPT = (
    "Convert the attached screenshot into a single self-contained HTML fragment that "
    "is a PIXEL-PERFECT visual replica.\n\n"
    "STRICT RULES:\n"
    "1. Use ONLY inline CSS via the style attribute on each element. NO <style> blocks, "
    "no external stylesheets, no Tailwind classes, no <script>, no <link>.\n"
    "2. Reproduce EXACT visual values: font-family, font-size (px), font-weight, "
    "line-height, letter-spacing, padding, margin, gap, border, border-radius, "
    "box-shadow, opacity, and text-align. Use exact 6-digit hex color codes "
    "(e.g. #1a2b3c) for every color — never CSS color names.\n"
    "3. Use flexbox or grid for layout. Avoid position:absolute unless the design has "
    "genuinely overlapping layers (overlays, tooltips, floating badges). Use semantic "
    "HTML: header, nav, main, section, footer, button, a, h1-h6, p, ul, li, span. "
    "Keep nesting depth minimal.\n"
    "4. The root element must be exactly ONE <div> with a fixed pixel width matching "
    "the design width and the exact background color.\n"
    "5. For photographs and large images you cannot recreate, use "
    "<img src=\"https://placehold.co/{W}x{H}\" "
    "style=\"width:{W}px;height:{H}px;object-fit:cover;display:block;\"> with the "
    "closest matching dimensions. For icons and logos use inline <svg> with exact "
    "matching shapes and colors. Never embed the original screenshot as an image.\n"
    "6. Reproduce ALL visible text verbatim — every heading, label, button caption, "
    "link text, badge, tag, form placeholder, footnote, and caption exactly as it "
    "appears. Do not paraphrase or omit any text.\n"
    "7. Reproduce EVERY visible UI element. If elements repeat (nav links, list items, "
    "grid cards, table rows), reproduce all of them — not just the first. Do not skip "
    "small details: dividers, avatars, status indicators, timestamps.\n"
    "8. Reproduce visual effects precisely: gradients via background:linear-gradient() "
    "or radial-gradient(); shadows via box-shadow with spread and color; blurred "
    "surfaces via backdrop-filter:blur(); every border with exact width, style, "
    "and color.\n"
    "9. Match visual hierarchy and spacing precisely so the render is indistinguishable "
    "from the screenshot.\n\n"
    "Output ONLY the raw HTML fragment starting with the root <div> tag. "
    "No markdown fences, no <!DOCTYPE>, no <html>/<head>/<body> wrappers, "
    "no explanation."
)

AI_EDIT_SYSTEM = (
    "You are an expert front-end engineer editing a single HTML element. You return only "
    "the modified element's outerHTML, preserving inline-style formatting conventions."
)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- Models
class ProjectCreate(BaseModel):
    name: str
    image: str  # data URL or base64
    provider: Optional[str] = None
    model: Optional[str] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    html: Optional[str] = None
    canvas_state: Optional[dict] = None


class AIEditRequest(BaseModel):
    html: str
    prompt: str
    provider: Optional[str] = None
    model: Optional[str] = None


class UrlCaptureRequest(BaseModel):
    name: Optional[str] = None
    url: str


def project_public(doc: dict, include_html: bool = True) -> dict:
    out = {
        "id": doc["id"],
        "name": doc.get("name", "Untitled"),
        "image": doc.get("image", ""),
        "canvas_state": doc.get("canvas_state", {}),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
    }
    if include_html:
        out["html"] = doc.get("html", "")
    return out


# ---------------------------------------------------------------- Routes
@api_router.get("/")
async def root():
    return {"message": "Make Anything Editable API"}


@api_router.get("/config")
async def get_provider_config():
    provider = os.environ.get("LLM_PROVIDER", "anthropic")
    keys = {
        "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
    }
    return {
        "provider": provider,
        "model": os.environ.get("LLM_MODEL", ""),
        "keys_configured": keys,
        "ready": keys.get(provider, False),
    }


@api_router.post("/projects")
async def create_project(payload: ProjectCreate, request: Request):
    # Treat as public: rate-limit + validate before spending an AI call.
    rate_limit(request, "generate", limit=20, window=60.0)
    validate_image_payload(payload.image)

    try:
        raw = await run_vision(
            GENERATE_SYSTEM,
            GENERATE_PROMPT,
            image_base64=payload.image,
            session_id=f"gen-{uuid.uuid4()}",
            provider=payload.provider,
            model=payload.model,
        )
    except LLMConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LLMBadInputError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except LLMUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("generation failed unexpectedly")
        raise HTTPException(status_code=500, detail="Unexpected error during generation.")

    html = clean_html_output(raw)
    doc = {
        "id": str(uuid.uuid4()),
        "name": payload.name or "Untitled",
        "image": payload.image,
        "html": html,
        "canvas_state": {},
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.projects.insert_one(doc)
    return project_public(doc)


class ProjectImportHtml(BaseModel):
    name: str
    image: str   # data URL — stored as the project thumbnail
    html: str    # pre-generated HTML (from experimental OCR pipeline)


@api_router.post("/projects/import-html")
async def import_project_html(payload: ProjectImportHtml):
    """Save a project whose HTML was already generated (e.g. by the OCR pipeline)."""
    html = clean_html_output(payload.html)
    doc = {
        "id": str(uuid.uuid4()),
        "name": payload.name or "Untitled",
        "image": payload.image,
        "html": html,
        "canvas_state": {},
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.projects.insert_one(doc)
    return project_public(doc)


@api_router.post("/projects/from-url")
async def create_from_url(payload: UrlCaptureRequest, request: Request):
    rate_limit(request, "capture", limit=10, window=60.0)
    url = validate_public_url(payload.url)
    try:
        from capture import capture_url
        html, screenshot_b64 = await capture_url(url)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("url capture failed")
        raise HTTPException(
            status_code=502,
            detail="Could not capture the page. It may block automated access or require login.",
        )

    from urllib.parse import urlparse
    name = payload.name or (urlparse(url).hostname or "Captured page")
    doc = {
        "id": str(uuid.uuid4()),
        "name": name,
        "image": f"data:image/png;base64,{screenshot_b64}",
        "source_url": url,
        "html": html,
        "canvas_state": {},
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.projects.insert_one(doc)
    return project_public(doc)


_FONTS_CACHE = {"data": None, "ts": 0.0}
_FALLBACK_FONTS = [
    "Inter", "Roboto", "Open Sans", "Lato", "Montserrat", "Poppins", "Raleway",
    "Nunito", "Playfair Display", "Merriweather", "Oswald", "Source Sans Pro",
    "Work Sans", "DM Sans", "Space Grotesk", "Manrope", "Rubik", "Karla",
    "Josefin Sans", "Quicksand", "Bebas Neue", "Archivo", "Sora", "Outfit",
]


@api_router.get("/fonts")
async def list_fonts():
    import time as _t
    if _FONTS_CACHE["data"] and _t.time() - _FONTS_CACHE["ts"] < 86400:
        return _FONTS_CACHE["data"]
    fonts = _FALLBACK_FONTS
    try:
        import httpx, json as _json
        async with httpx.AsyncClient(timeout=10.0) as c:
            r = await c.get("https://fonts.google.com/metadata/fonts")
            txt = r.text
            txt = txt[txt.find("{"):]
            data = _json.loads(txt)
            fams = [f["family"] for f in data.get("familyMetadataList", [])]
            if fams:
                fonts = fams
    except Exception:
        logger.warning("google fonts metadata fetch failed; using fallback list")
    out = {"fonts": fonts}
    _FONTS_CACHE["data"] = out
    _FONTS_CACHE["ts"] = _t.time()
    return out


@api_router.get("/projects")
async def list_projects():
    docs = await db.projects.find({}, {"_id": 0}).sort("updated_at", -1).to_list(500)
    return [project_public(d, include_html=False) for d in docs]


@api_router.get("/projects/{project_id}")
async def get_project(project_id: str):
    doc = await db.projects.find_one({"id": project_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Project not found")
    return project_public(doc)


@api_router.put("/projects/{project_id}")
async def update_project(project_id: str, payload: ProjectUpdate):
    update = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not update:
        raise HTTPException(status_code=400, detail="Nothing to update")
    update["updated_at"] = now_iso()
    res = await db.projects.update_one({"id": project_id}, {"$set": update})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    doc = await db.projects.find_one({"id": project_id}, {"_id": 0})
    return project_public(doc)


@api_router.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    res = await db.projects.delete_one({"id": project_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"ok": True}


@api_router.post("/ai/edit")
async def ai_edit(payload: AIEditRequest, request: Request):
    rate_limit(request, "ai_edit", limit=40, window=60.0)
    validate_text(payload.html, MAX_HTML_CHARS, "Element HTML")
    validate_text(payload.prompt, MAX_PROMPT_CHARS, "Prompt")
    prompt = (
        "Here is the current HTML element (with inline styles):\n\n"
        f"{payload.html}\n\n"
        f"Apply this change: {payload.prompt}\n\n"
        "RULES:\n"
        "- Return ONLY the modified element's outerHTML.\n"
        "- Keep using inline CSS via the style attribute (no <style>, no classes, no scripts).\n"
        "- Preserve every existing data-mae-id attribute exactly where present.\n"
        "- Keep it visually polished and consistent.\n"
        "- No markdown fences, no explanation."
    )
    try:
        raw = await run_vision(
            AI_EDIT_SYSTEM,
            prompt,
            image_base64=None,
            session_id=f"edit-{uuid.uuid4()}",
            provider=payload.provider,
            model=payload.model,
        )
    except LLMConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LLMBadInputError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except LLMUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("ai edit failed unexpectedly")
        raise HTTPException(status_code=500, detail="Unexpected error during AI edit.")

    return {"html": clean_html_output(raw)}


app.include_router(api_router)

# ── Experimental: OCR-assisted image → HTML pipeline ─────────────────────────
# Completely isolated — does NOT modify any production routes or logic.
try:
    from experimental.routes import router as experimental_router
    app.include_router(experimental_router, prefix="/api")
    logger.info("Experimental OCR pipeline mounted at /api/experimental")
except Exception as _exp_err:
    logger.warning(f"Experimental pipeline not loaded: {_exp_err}")

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
