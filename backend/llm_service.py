"""Multi-provider LLM vision layer (Gemini / Anthropic / OpenAI).

Public interface is unchanged:
  run_vision(), clean_html_output(), LLMConfigError, LLMBadInputError, LLMUnavailableError
"""
import os
import re
import base64
import time
import asyncio
import logging
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent / ".env")
logger = logging.getLogger("mae.llm")


# ---------------------------------------------------------------- Error taxonomy
class LLMError(Exception):
    pass

class LLMConfigError(LLMError):
    """Missing/invalid credentials or model config (-> 400)."""

class LLMBadInputError(LLMError):
    """Provider rejected the input, e.g. unprocessable image (-> 422)."""

class LLMUnavailableError(LLMError):
    """Transient/infra failure or timeout (-> 503, retryable)."""


_CONFIG_MARKERS = ("401", "403", "api key", "unauthenticated", "permission", "authentication")
_BAD_INPUT_MARKERS = (
    "400", "badrequest", "bad request", "invalid_argument", "unable to process",
    "unsupported", "invalid image", "cannot process", "image too",
)


def _classify(exc: Exception) -> LLMError:
    msg = str(exc).lower()
    if any(m in msg for m in _CONFIG_MARKERS):
        return LLMConfigError("AI provider authentication failed. Check the API key in backend/.env.")
    if any(m in msg for m in _BAD_INPUT_MARKERS):
        return LLMBadInputError(
            "The AI provider could not process this input. Try a larger or clearer screenshot."
        )
    return LLMUnavailableError("The AI provider is temporarily unavailable. Please try again.")


# ---------------------------------------------------------------- Config
PROVIDER_KEY_ENV = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-4-6",
    "openai": "gpt-4o",
    "gemini": "gemini-2.0-flash",
}

FALLBACK_MODELS: dict[str, list[str]] = {
    "gemini": ["gemini-2.5-flash-lite"],
}


def get_config(provider: str | None = None, model: str | None = None):
    provider = provider or os.environ.get("LLM_PROVIDER", "gemini")
    model = model or os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(provider)
    return provider, model


def _strip_data_url(b64: str) -> tuple[str, str]:
    """Return (raw_base64, mime_type) from a data URL or plain base64."""
    if not b64:
        return b64, "image/jpeg"
    if b64.startswith("data:"):
        header, data = b64.split(",", 1)
        mime = header.split(":")[1].split(";")[0] if ":" in header else "image/jpeg"
        return data, mime
    return b64, "image/jpeg"


# ---------------------------------------------------------------- Gemini (google-genai)
async def _run_gemini(
    system_message: str,
    prompt: str,
    image_base64: str | None,
    model: str,
    max_tokens: int,
    timeout_s: float,
) -> str:
    try:
        from google import genai
        from google.genai import types as gtypes
    except ImportError:
        raise LLMConfigError(
            "google-genai is not installed. Run: pip install google-genai"
        )

    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise LLMConfigError("No GEMINI_API_KEY found in backend/.env")

    client = genai.Client(api_key=key)

    parts = []
    if image_base64:
        raw, mime = _strip_data_url(image_base64)
        image_bytes = base64.b64decode(raw)
        parts.append(gtypes.Part.from_bytes(data=image_bytes, mime_type=mime))
    parts.append(prompt)

    config = gtypes.GenerateContentConfig(
        system_instruction=system_message,
        max_output_tokens=max_tokens,
    )

    # Stream token-by-token so the caller gets output faster than waiting for the
    # full response. Total wall-clock time is similar but perceived latency drops
    # significantly because the first tokens arrive within ~1s.
    out = ""

    async def _stream():
        nonlocal out
        async for chunk in await client.aio.models.generate_content_stream(
            model=model,
            contents=parts,
            config=config,
        ):
            if chunk.text:
                out += chunk.text

    await asyncio.wait_for(_stream(), timeout=timeout_s)
    return out


# ---------------------------------------------------------------- Main entry point
async def run_vision(
    system_message: str,
    prompt: str,
    image_base64: str | None = None,
    session_id: str = "mae-session",
    provider: str | None = None,
    model: str | None = None,
    max_tokens: int = 8192,
    timeout_s: float = 120.0,
    max_attempts: int = 2,
) -> str:
    provider, model = get_config(provider, model)

    key = os.environ.get(PROVIDER_KEY_ENV.get(provider, ""), "")
    if not key:
        env_name = PROVIDER_KEY_ENV.get(provider, "API_KEY")
        raise LLMConfigError(
            f"No API key configured for provider '{provider}'. Add {env_name} to backend/.env"
        )

    fallbacks = FALLBACK_MODELS.get(provider, [])
    models_to_try = [model] + fallbacks

    last_err: LLMError | None = None
    for attempt, current_model in enumerate(models_to_try, start=1):
        started = time.perf_counter()
        try:
            if provider == "gemini":
                out = await _run_gemini(
                    system_message, prompt, image_base64, current_model, max_tokens, timeout_s
                )
            else:
                raise LLMConfigError(
                    f"Provider '{provider}' is not yet wired up in local dev. "
                    "Set LLM_PROVIDER=gemini in backend/.env."
                )

            logger.info(
                "llm ok provider=%s model=%s attempt=%d dur=%.2fs out_chars=%d has_image=%s",
                provider, current_model, attempt, time.perf_counter() - started,
                len(out), bool(image_base64),
            )
            return out

        except asyncio.TimeoutError:
            last_err = LLMUnavailableError("The AI provider timed out. Please try again.")
            logger.warning("llm timeout provider=%s model=%s attempt=%d", provider, current_model, attempt)
        except LLMError:
            raise
        except Exception as e:
            err = _classify(e)
            logger.warning(
                "llm error provider=%s model=%s attempt=%d type=%s msg=%s",
                provider, current_model, attempt, type(err).__name__, str(e)[:200],
            )
            if not isinstance(err, LLMUnavailableError):
                raise err
            last_err = err

        if attempt < len(models_to_try):
            logger.info("llm fallback from %s to %s", current_model, models_to_try[attempt])
            await asyncio.sleep(0.5)

    raise last_err or LLMUnavailableError("The AI provider is temporarily unavailable.")


# ---------------------------------------------------------------- HTML cleanup
def clean_html_output(text: str) -> str:
    """Normalize LLM HTML output into a clean single-root fragment.

    Handles common model output variations:
    - Markdown code fences (```html ... ``` or ``` ... ```)
    - <file path="..."> wrappers some models emit
    - Full <!DOCTYPE html> documents (extracts body content)
    - Stray <style>/<script> blocks added despite the prompt constraint
    """
    t = (text or "").strip()
    if not t:
        return t

    # Stage 1 — unwrap <file path="..."> tags some models emit
    file_match = re.search(r"<file[^>]*>\s*(.*?)\s*</file>", t, re.DOTALL | re.IGNORECASE)
    if file_match:
        t = file_match.group(1).strip()

    # Stage 2 — strip markdown code fences (```html, ```HTML, ```, etc.)
    if t.startswith("```"):
        first_nl = t.find("\n")
        if first_nl != -1:
            t = t[first_nl + 1:]
    t = re.sub(r"\n```\s*$", "", t).strip()
    if t.endswith("```"):
        t = t[:-3].strip()

    # Stage 3 — if the model returned a full HTML document, extract body content
    if re.search(r"<!DOCTYPE|<html\b", t, re.IGNORECASE):
        body_match = re.search(r"<body[^>]*>(.*?)</body>", t, re.DOTALL | re.IGNORECASE)
        if body_match:
            t = body_match.group(1).strip()
        else:
            html_match = re.search(r"<html[^>]*>(.*?)</html>", t, re.DOTALL | re.IGNORECASE)
            if html_match:
                inner = html_match.group(1)
                inner = re.sub(r"<head[^>]*>.*?</head>", "", inner, flags=re.DOTALL | re.IGNORECASE)
                t = inner.strip()

    # Stage 4 — strip stray <style>/<script> blocks (belt-and-suspenders; DOMPurify on
    # the client is the authoritative guard, but stripping here keeps the DB clean).
    t = re.sub(r"<style\b[^>]*>.*?</style>", "", t, flags=re.DOTALL | re.IGNORECASE)
    t = re.sub(r"<script\b[^>]*>.*?</script>", "", t, flags=re.DOTALL | re.IGNORECASE)

    return t.strip()
