"""Tests for new /api/projects/from-url endpoint + regression on existing endpoints.

Does NOT trigger AI cost. Covers:
- /api/config returns provider=gemini, ready=true
- /api/projects/from-url happy path on https://example.com (and persistence)
- SSRF guard blocks 127.0.0.1, localhost, file://, missing scheme
- Regression: /api/projects list, /api/projects/{id} GET, PUT save html+canvas_state
- /api/ai/edit empty prompt -> 400 (still hardened)
"""
import os
import requests
import pytest

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


# --- /api/config
def test_config_reports_gemini_ready(s):
    r = s.get(f"{BASE_URL}/api/config", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "gemini"
    assert body["model"] == "gemini-3.1-flash-lite"
    assert body["ready"] is True


# --- /api/projects/from-url happy path
class TestUrlCaptureHappy:
    captured_id = None

    def test_capture_example_com(self, s):
        r = s.post(
            f"{BASE_URL}/api/projects/from-url",
            json={"url": "https://example.com"},
            timeout=90,
        )
        assert r.status_code == 200, f"got {r.status_code}: {r.text[:200]}"
        body = r.json()
        assert "id" in body and body["id"]
        assert body.get("name")
        html = body.get("html", "")
        assert html, "html should not be empty"
        assert html.lstrip().startswith("<div style="), f"html should start with <div style=, got: {html[:120]!r}"
        TestUrlCaptureHappy.captured_id = body["id"]

    def test_capture_persists(self, s):
        pid = TestUrlCaptureHappy.captured_id
        assert pid, "previous test must run first"
        r = s.get(f"{BASE_URL}/api/projects/{pid}", timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == pid
        assert body["html"].lstrip().startswith("<div style=")


# --- SSRF guard
@pytest.mark.parametrize("bad_url", [
    "http://127.0.0.1",
    "http://localhost",
    "http://127.0.0.1:8001/api/config",
    "file:///etc/passwd",
    "ftp://example.com",
    "not-a-url",
    "",
])
def test_ssrf_blocks_invalid(s, bad_url):
    r = s.post(
        f"{BASE_URL}/api/projects/from-url",
        json={"url": bad_url},
        timeout=15,
    )
    assert 400 <= r.status_code < 500, f"{bad_url!r} expected 4xx, got {r.status_code}: {r.text[:200]}"


# --- Regression: list / get / put on the seeded project
class TestProjectsRegression:
    def test_list_projects(self, s):
        r = s.get(f"{BASE_URL}/api/projects", timeout=15)
        assert r.status_code == 200
        items = r.json()
        assert isinstance(items, list)
        assert len(items) >= 1

    def test_get_sample(self, s):
        r = s.get(f"{BASE_URL}/api/projects", timeout=15)
        items = r.json()
        # pick the seeded sample if present, else the first
        sample = next((p for p in items if p["name"] == "Sample Landing Page"), items[0])
        pid = sample["id"]
        r2 = s.get(f"{BASE_URL}/api/projects/{pid}", timeout=15)
        assert r2.status_code == 200
        body = r2.json()
        assert body["id"] == pid
        assert "html" in body

    def test_put_save(self, s):
        r = s.get(f"{BASE_URL}/api/projects", timeout=15)
        items = r.json()
        sample = next((p for p in items if p["name"] == "Sample Landing Page"), items[0])
        pid = sample["id"]
        original = s.get(f"{BASE_URL}/api/projects/{pid}", timeout=15).json()
        new_html = (original.get("html") or "<div>x</div>")
        new_state = {"zoom": 0.85, "TEST_marker": True}
        r = s.put(
            f"{BASE_URL}/api/projects/{pid}",
            json={"html": new_html, "canvas_state": new_state},
            timeout=15,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["canvas_state"].get("TEST_marker") is True
        assert body["canvas_state"].get("zoom") == 0.85
        # verify persisted
        r2 = s.get(f"{BASE_URL}/api/projects/{pid}", timeout=15)
        assert r2.json()["canvas_state"].get("TEST_marker") is True


# --- /api/ai/edit validation (still 400 on empty)
def test_ai_edit_empty_prompt_400(s):
    r = s.post(
        f"{BASE_URL}/api/ai/edit",
        json={"html": "<div>x</div>", "prompt": ""},
        timeout=15,
    )
    assert r.status_code == 400
    assert "prompt" in r.json().get("detail", "").lower()
