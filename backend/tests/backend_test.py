"""Backend tests for Make Anything Editable.

Covers: /api/config, /api/projects CRUD, /api/ai/edit graceful-no-key behavior.
"""
import os
import uuid
import base64
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://html-maker-15.preview.emergentagent.com").rstrip("/")
SEED_ID = "f564f38d-143e-4416-8d75-4e218ee9c693"

# 1x1 png base64 (transparent) - safe payload, AI step will fail at key check first
TINY_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


# ---------------------------- /api/config
class TestConfig:
    def test_config_returns_ready_false(self, s):
        r = s.get(f"{BASE_URL}/api/config", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["provider"] == "anthropic"
        assert "keys_configured" in data
        assert data["keys_configured"]["anthropic"] is False
        assert data["ready"] is False


# ---------------------------- /api/projects list & get
class TestProjects:
    def test_list_includes_seed(self, s):
        r = s.get(f"{BASE_URL}/api/projects", timeout=15)
        assert r.status_code == 200
        projects = r.json()
        assert isinstance(projects, list)
        assert any(p["id"] == SEED_ID for p in projects)
        seed = next(p for p in projects if p["id"] == SEED_ID)
        # list endpoint excludes html
        assert "html" not in seed
        assert seed["name"] == "Sample Landing Page"

    def test_get_seed_has_html(self, s):
        r = s.get(f"{BASE_URL}/api/projects/{SEED_ID}", timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert d["id"] == SEED_ID
        assert "html" in d and isinstance(d["html"], str)
        assert len(d["html"]) > 100
        assert "Northwind" in d["html"]

    def test_get_unknown_returns_404(self, s):
        r = s.get(f"{BASE_URL}/api/projects/{uuid.uuid4()}", timeout=15)
        assert r.status_code == 404

    def test_update_html_and_persist(self, s):
        # GET current
        cur = s.get(f"{BASE_URL}/api/projects/{SEED_ID}", timeout=15).json()
        original_html = cur["html"]
        original_updated = cur["updated_at"]

        new_html = original_html + "<!--TEST_MARK-->"
        r = s.put(
            f"{BASE_URL}/api/projects/{SEED_ID}",
            json={"html": new_html, "name": "Sample Landing Page"},
            timeout=15,
        )
        assert r.status_code == 200
        updated = r.json()
        assert updated["html"] == new_html
        assert updated["updated_at"] != original_updated

        # Verify persistence via GET
        again = s.get(f"{BASE_URL}/api/projects/{SEED_ID}", timeout=15).json()
        assert again["html"] == new_html

        # restore
        restore = s.put(
            f"{BASE_URL}/api/projects/{SEED_ID}",
            json={"html": original_html},
            timeout=15,
        )
        assert restore.status_code == 200

    def test_update_empty_payload_400(self, s):
        r = s.put(f"{BASE_URL}/api/projects/{SEED_ID}", json={}, timeout=15)
        assert r.status_code == 400

    def test_delete_then_404(self, s):
        # Create a throwaway doc via direct insert is not possible without AI;
        # so we PUT-create-by-update? No - we need POST. POST requires AI key.
        # Instead test deletion on a non-existent id (should be 404)
        r = s.delete(f"{BASE_URL}/api/projects/{uuid.uuid4()}", timeout=15)
        assert r.status_code == 404


# ---------------------------- AI endpoints graceful 400 when no key
class TestAIGraceful:
    def test_create_project_no_key_returns_400(self, s):
        payload = {
            "name": "TEST_should_fail",
            "image": f"data:image/png;base64,{TINY_PNG}",
        }
        r = s.post(f"{BASE_URL}/api/projects", json=payload, timeout=30)
        assert r.status_code == 400, f"expected 400, got {r.status_code}: {r.text[:200]}"
        body = r.json()
        detail = body.get("detail", "")
        assert "API key" in detail or "api key" in detail.lower(), f"unexpected detail: {detail}"

    def test_ai_edit_no_key_returns_400(self, s):
        payload = {
            "html": "<div data-mae-id=\"x\">hi</div>",
            "prompt": "make it red",
        }
        r = s.post(f"{BASE_URL}/api/ai/edit", json=payload, timeout=30)
        assert r.status_code == 400, f"expected 400, got {r.status_code}: {r.text[:200]}"
        body = r.json()
        detail = body.get("detail", "")
        assert "API key" in detail or "api key" in detail.lower()
