import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mixdown.config import Settings
from mixdown.demo import DemoSource
from mixdown.main import create_app

ORIGIN = "http://mixdown.localhost:8000"
VIDEO = "https://youtu.be/dQw4w9WgXcQ"
WEB = Path(__file__).parent.parent / "mixdown" / "web"
FROM_ANOTHER_SITE = {"Sec-Fetch-Site": "cross-site"}
AS_A_PAGE_VISIT = FROM_ANOTHER_SITE | {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
AS_AN_IMAGE = FROM_ANOTHER_SITE | {"Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
IN_A_FRAME = FROM_ANOTHER_SITE | {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}


@pytest.fixture
def app(tmp_path, fake_audio):
    settings = Settings(demo=True, downloads=tmp_path)
    return create_app(settings, source=DemoSource(), audio=fake_audio)


@pytest.fixture
def page(app):
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}, follow_redirects=False)


@pytest.fixture
def program(app):
    """Something that isn't a browser page: it sends no Origin at all."""
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


class TestWrites:
    def test_own_page_allowed(self, page):
        assert page.post("/api/jobs", json={"url": VIDEO}).status_code == 201

    def test_no_origin_refused(self, program):
        response = program.post("/api/jobs", json={"url": VIDEO})
        assert response.status_code == 403
        assert response.json() == {"detail": "Origin not allowed"}

    @pytest.mark.parametrize("method", ["post", "delete", "put", "patch"])
    def test_all_write_methods_need_origin(self, program, method):
        assert getattr(program, method)("/api/list").status_code == 403


class TestReads:
    @pytest.mark.parametrize("path", ["/api/list/events", "/api/list", "/api/config", "/app.js"])
    def test_cross_site_subresource_refused(self, page, path):
        response = page.get(path, headers=AS_AN_IMAGE)
        assert response.status_code == 403
        assert response.json() == {"detail": "Only the Mixdown page can use this"}

    @pytest.mark.parametrize("path", ["/api/config", "/api/list/zip", "/index.html"])
    def test_cross_site_link_refused(self, page, path):
        assert page.get(path, headers=AS_A_PAGE_VISIT).status_code == 403

    def test_iframe_refused(self, page):
        assert page.get("/", headers=IN_A_FRAME).status_code == 403

    def test_same_site_refused(self, page):
        assert page.get("/api/list", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403

    def test_link_to_front_page_works(self, page):
        assert page.get("/", headers=AS_A_PAGE_VISIT).status_code == 200

    @pytest.mark.parametrize("site", ["same-origin", "none"])
    def test_same_origin_allowed(self, page, site):
        assert page.get("/api/list", headers={"Sec-Fetch-Site": site}).status_code == 200


class TestHeaders:
    @pytest.fixture
    def headers(self, page):
        return page.get("/").headers

    def test_frame_options(self, headers):
        assert headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]

    def test_csp(self, headers):
        rules = headers["Content-Security-Policy"]
        assert "script-src 'self'" in rules
        assert "default-src 'self'" in rules
        assert "'unsafe-eval'" not in rules
        assert "script-src 'self' 'unsafe-inline'" not in rules

    def test_no_referrer(self, headers):
        assert headers["Referrer-Policy"] == "no-referrer"

    def test_nosniff(self, headers):
        assert headers["X-Content-Type-Options"] == "nosniff"

    def test_headers_on_refusals(self, page):
        assert page.get("/api/list", headers=AS_AN_IMAGE).headers["X-Frame-Options"] == "DENY"


class TestPageFiles:
    @pytest.mark.parametrize("name", ["index.html", "styles.css"])
    def test_no_external_urls(self, name):
        assert "//" not in (WEB / name).read_text(encoding="utf-8").replace("http://www.w3.org/", "")

    def test_no_inline_scripts(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        assert re.findall(r"<script(?![^>]*\bsrc=)", html) == []
        assert not re.search(r"\son[a-z]+\s*=", html)

    def test_no_inline_handlers(self):
        script = (WEB / "app.js").read_text(encoding="utf-8")
        assert not re.search(r"<[^>]*\son[a-z]+\s*=", script)


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_pages_off(page, path):
    assert page.get(path).status_code == 404
