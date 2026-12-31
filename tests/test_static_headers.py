"""Static asset delivery: compression + long-lived caching.

Locks in the performance optimization so a regression (dropping gzip or the
``Cache-Control: immutable`` header) fails the suite instead of silently
shipping to the Mac client and browser.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from ccode.web import app


def test_static_assets_are_gzipped_when_requested() -> None:
    with TestClient(app) as client:
        r = client.get("/static/app.js", headers={"Accept-Encoding": "gzip"})
        assert r.status_code == 200
        # TestClient uses ASGITransport, so the raw content-encoding is preserved.
        assert r.headers.get("content-encoding") == "gzip"


def test_static_assets_carry_immutable_cache_control() -> None:
    with TestClient(app) as client:
        r = client.get("/static/app.js")
        assert r.status_code == 200
        cache = r.headers.get("cache-control", "")
        assert "public" in cache
        assert "immutable" in cache


def test_index_and_core_static_load() -> None:
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/static/workspace.css").status_code == 200
        assert client.get("/static/workspace.js").status_code == 200
        assert client.get("/static/ui-components.js").status_code == 200
        assert client.get("/static/components.css").status_code == 200
        assert client.get("/static/modern-ui.css").status_code == 200
        assert client.get("/static/vendor/fonts/Geist-Variable.woff2").status_code == 200
        assert client.get("/static/vendor/fonts/GeistMono-Latin.woff2").status_code == 200


def test_index_assets_and_version_share_build_fingerprint():
    from ccode.build_info import BUILD_ID
    with TestClient(app) as client:
        version = client.get('/api/version').json()
        index = client.get('/')
        assert version['build_id'] == BUILD_ID
        assert 'followup_queue' in version['features']
        assert f'/static/markdown.js?v={BUILD_ID}' in index.text
        assert index.headers['cache-control'] == 'no-store'
