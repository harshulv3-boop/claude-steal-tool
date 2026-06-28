"""Deterministic tests for LLM error -> HTTP status mapping (no real AI calls)."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402
from llm_service import LLMConfigError, LLMBadInputError, LLMUnavailableError  # noqa: E402

client = TestClient(server.app)

VALID_IMG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA="


async def _raise(exc):
    raise exc


@pytest.mark.parametrize(
    "exc,expected",
    [
        (LLMConfigError("no key"), 400),
        (LLMBadInputError("bad image"), 422),
        (LLMUnavailableError("down"), 503),
        (RuntimeError("boom"), 500),
    ],
)
def test_generate_error_mapping(monkeypatch, exc, expected):
    async def fake(*a, **k):
        raise exc
    monkeypatch.setattr(server, "run_vision", fake)
    r = client.post("/api/projects", json={"name": "t", "image": VALID_IMG})
    assert r.status_code == expected


@pytest.mark.parametrize(
    "exc,expected",
    [
        (LLMConfigError("no key"), 400),
        (LLMBadInputError("bad"), 422),
        (LLMUnavailableError("down"), 503),
        (RuntimeError("boom"), 500),
    ],
)
def test_ai_edit_error_mapping(monkeypatch, exc, expected):
    async def fake(*a, **k):
        raise exc
    monkeypatch.setattr(server, "run_vision", fake)
    r = client.post("/api/ai/edit", json={"html": "<div>x</div>", "prompt": "make blue"})
    assert r.status_code == expected
