"""Backend hardening tests: image validation, payload caps, rate-limit, ai_edit validation.

IMPORTANT (cost): None of these tests should trigger an actual AI call.
- /api/projects with invalid MIME / oversize image -> 4xx before AI
- /api/ai/edit with empty prompt -> 400 (after rate_limit but before AI)
- 41 empty-prompt /api/ai/edit requests -> 41st returns 429 (no AI calls)
"""
import os
import time
import base64
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SEED_ID = "c677b9a5-5d17-4f95-85eb-a41fd2958976"


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


# ---- image validation (no AI cost - 4xx before model)
class TestImageValidation:
    def test_unsupported_mime_gif_returns_400(self, s):
        r = s.post(
            f"{BASE_URL}/api/projects",
            json={"name": "TEST_gif", "image": "data:image/gif;base64,AAAA"},
            timeout=15,
        )
        assert r.status_code == 400, f"expected 400, got {r.status_code}: {r.text[:200]}"
        body = r.json()
        assert "gif" in body.get("detail", "").lower() or "unsupported" in body.get("detail", "").lower()

    def test_oversize_image_returns_413(self, s):
        # ~9MB of base64 'A' chars => approx_bytes = 9*1024*1024 * 3/4 ≈ 6.75MB (under 8MB).
        # We need approx_bytes > 8MB => len(b64) > 8*1024*1024 * 4/3 ≈ 11.18MB
        # Use 12MB of 'A' to be safe.
        big_b64 = "A" * (12 * 1024 * 1024)
        payload = {"name": "TEST_big", "image": f"data:image/png;base64,{big_b64}"}
        r = s.post(f"{BASE_URL}/api/projects", json=payload, timeout=60)
        assert r.status_code == 413, f"expected 413, got {r.status_code}: {r.text[:200]}"

    def test_missing_image_returns_400(self, s):
        r = s.post(f"{BASE_URL}/api/projects", json={"name": "TEST_noimg", "image": ""}, timeout=15)
        assert r.status_code == 400

    def test_malformed_data_url_returns_400(self, s):
        # 'data:' prefix without comma triggers ValueError -> 400 malformed
        r = s.post(
            f"{BASE_URL}/api/projects",
            json={"name": "TEST_malformed", "image": "data:image/png;base64"},
            timeout=15,
        )
        assert r.status_code == 400


# ---- /api/ai/edit validation (no AI cost - validate_text runs before AI call)
class TestAIEditValidation:
    def test_empty_prompt_returns_400(self, s):
        r = s.post(
            f"{BASE_URL}/api/ai/edit",
            json={"html": "<div>x</div>", "prompt": ""},
            timeout=15,
        )
        assert r.status_code == 400, f"expected 400, got {r.status_code}: {r.text[:200]}"
        assert "prompt" in r.json().get("detail", "").lower()

    def test_empty_html_returns_400(self, s):
        r = s.post(
            f"{BASE_URL}/api/ai/edit",
            json={"html": "", "prompt": "make it red"},
            timeout=15,
        )
        assert r.status_code == 400
        # Could be HTML missing
        assert "html" in r.json().get("detail", "").lower()


# ---- rate limit verification (no AI cost - empty prompt 400s after rate_limit)
# rate_limit runs BEFORE validate_text, so 41st empty-prompt request -> 429
class TestRateLimit:
    def test_ai_edit_rate_limit_429_after_40(self, s):
        # NOTE: This test depends on rate-limit window state. Run as standalone last test.
        # Use a UNIQUE session so previous tests' counts don't pollute (rate limit is per-IP,
        # so we can't actually avoid pollution; instead we send 45 quickly and look for 429).
        codes = []
        for _i in range(45):
            r = s.post(
                f"{BASE_URL}/api/ai/edit",
                json={"html": "<div>x</div>", "prompt": ""},
                timeout=15,
            )
            codes.append(r.status_code)
            if r.status_code == 429:
                break
        assert 429 in codes, f"Expected at least one 429 in 45 quick requests, got: {codes}"
        # All non-429 responses should be 400 (validation), not 500
        non_429 = [c for c in codes if c != 429]
        assert all(c == 400 for c in non_429), f"Non-429 codes should all be 400, got: {codes}"
        # Verify message says rate limit
        # Find the 429 response: re-issue once to grab body (counter is already at limit)
        # Note: many test runners share an IP with previous TestAIEditValidation, so the
        # 41st-position rule is approximate; what matters is 429 fires within 45.
        idx_429 = codes.index(429)
        # Should occur on or before request #41 (40 success + 1 over-limit)
        assert idx_429 <= 41, f"429 fired too late at index {idx_429}: {codes}"
