"""End-to-end tests for true multimodal image & video support across OpenAI, Gemini, Ollama, Codex, Claude, and Custom API keys."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ccode.api_models import ChatRequest
from ccode.claude_provider import _build_anthropic_messages
from ccode.llm import GeminiProvider, OllamaProvider, OpenAICompatProvider, create_llm
from ccode.multimodal import (
    MediaBundle,
    PreparedVideo,
    extract_video_frames,
    prepare_image,
    supports_video,
    supports_vision,
)
from ccode.runtime.capabilities import CapabilityRegistry


def _make_png_bytes(width: int = 320, height: int = 200, color: tuple[int, int, int] = (37, 99, 235)) -> bytes:
    from PIL import Image
    im = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _make_tiny_mp4(dest: Path) -> bool:
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    proc = subprocess.run(
        [
            ff, "-y", "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=10",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", "1.5", str(dest),
        ],
        capture_output=True, timeout=20, check=False,
    )
    return proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 200


def test_multimodal_capability_matrix_across_providers() -> None:
    reg = CapabilityRegistry()

    # Google Gemini API Key: native image + native video+audio
    gem = reg.evaluate("gemini", "gemini-2.5-flash", authenticated=True)["capabilities"]
    assert gem["image_understanding"]["available"] is True
    assert gem["video_understanding"]["available"] is True
    assert "原生" in gem["video_understanding"]["reason"]

    # OpenAI API Key: native image + ffmpeg keyframe video
    oai = reg.evaluate("openai", "gpt-4o", authenticated=True)["capabilities"]
    assert oai["image_understanding"]["available"] is True
    assert oai["video_understanding"]["available"] is bool(shutil.which("ffmpeg"))

    # Custom OpenAI-compatible API Key: image_url vision enabled (unverified)
    cust = reg.evaluate("custom", "Qwen/Qwen2.5-VL-72B-Instruct", authenticated=True)["capabilities"]
    assert cust["image_understanding"]["available"] is True
    assert cust["image_understanding"]["verified"] is False

    # DeepSeek text-only: honestly False
    ds = reg.evaluate("deepseek", "deepseek-chat", authenticated=True)["capabilities"]
    assert ds["image_understanding"]["available"] is False
    assert ds["video_understanding"]["available"] is False

    # Ollama VL vs text-only
    ol_vl = reg.evaluate("ollama", "qwen2.5-vl:7b", authenticated=True)["capabilities"]
    ol_tx = reg.evaluate("ollama", "qwen2.5:7b", authenticated=True)["capabilities"]
    assert ol_vl["image_understanding"]["available"] is True
    assert ol_tx["image_understanding"]["available"] is False

    # Codex & Claude: native vision enabled
    for prov in ("codex", "claude"):
        c = reg.evaluate(prov, "default", authenticated=True)["capabilities"]
        assert c["image_understanding"]["available"] is True
    assert supports_vision("gemini", "gemini-2.5-pro")[0] is True
    assert supports_video("gemini", "gemini-2.5-pro")[0] is True


def test_provider_payload_shaping_openai_ollama_claude_and_gemini(tmp_path) -> None:
    img_path = tmp_path / "sample.png"
    img_path.write_bytes(_make_png_bytes(240, 160))
    prep = prepare_image(img_path, filename="sample.png", cache_dir=tmp_path / "cache")
    bundle = MediaBundle(images=[prep])

    # 1. OpenAI & Custom produce multimodal image_url content array
    oai = OpenAICompatProvider(model="gpt-4o", base_url="https://api.openai.com/v1", api_key="sk-x", provider_id="openai")
    msgs_oai = oai._normalize_openai_messages([{"role": "user", "content": "What color is this?", "_media_bundle": bundle}])
    assert isinstance(msgs_oai[0]["content"], list)
    assert msgs_oai[0]["content"][0] == {"type": "text", "text": "What color is this?"}
    assert msgs_oai[0]["content"][1]["type"] == "image_url"
    assert msgs_oai[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")

    # DeepSeek strips _media_bundle and keeps plain text
    ds = OpenAICompatProvider(model="deepseek-chat", base_url="https://api.deepseek.com/v1", api_key="sk-x", provider_id="deepseek")
    msgs_ds = ds._normalize_openai_messages([{"role": "user", "content": "OCR text", "_media_bundle": bundle}])
    assert isinstance(msgs_ds[0]["content"], str)
    assert "_media_bundle" not in msgs_ds[0]

    # 2. Ollama attaches native 'images' array for VL models, omits for text-only
    ol_vl = OllamaProvider(model="qwen2.5-vl:7b", base_url="http://127.0.0.1:11434")
    raw = {"role": "user", "content": "Describe", "_media_bundle": bundle,
           "_media_progress": lambda stage, pct: None}
    msgs_vl = ol_vl._normalize_ollama_messages([raw])
    assert json.loads(json.dumps(msgs_vl))[0].keys() == {"role", "content", "images"}
    assert callable(raw["_media_progress"])  # Gemini still needs the original callback
    assert msgs_vl[0]["images"] == [prep.b64]

    ol_txt = OllamaProvider(model="qwen2.5:7b", base_url="http://127.0.0.1:11434")
    msgs_txt = ol_txt._normalize_ollama_messages([{"role": "user", "content": "Describe", "_media_bundle": bundle}])
    assert "images" not in msgs_txt[0]

    # 3. Claude Messages API attaches native base64 image block before text
    anth = _build_anthropic_messages([], "Inspect screenshot", media_bundle=bundle)
    assert isinstance(anth[-1]["content"], list)
    assert anth[-1]["content"][0]["type"] == "image"
    assert anth[-1]["content"][0]["source"]["data"] == prep.b64
    assert anth[-1]["content"][1] == {"type": "text", "text": "Inspect screenshot"}

    # 4. Google Gemini native inline_data for images AND small video
    gem = create_llm(provider="gemini", model="gemini-2.5-flash", api_key="AIza-test")
    assert isinstance(gem, GeminiProvider)
    tiny_vid = tmp_path / "clip.mp4"
    tiny_vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    vid_bundle = MediaBundle(
        images=[prep],
        videos=[PreparedVideo(
            path=tiny_vid, filename="clip.mp4", mime_type="video/mp4",
            duration_s=1.5, width=320, height=240, fps=10.0, size_bytes=tiny_vid.stat().st_size,
        )],
    )
    gem_payload = asyncio.run(gem._build_gemini_payload([
        {"role": "system", "content": "You are ccode."},
        {"role": "user", "content": "Describe both image and video", "_media_bundle": vid_bundle},
    ]))
    parts = gem_payload["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/png"
    assert parts[1]["inline_data"]["mime_type"] == "video/mp4"
    assert base64.b64decode(parts[1]["inline_data"]["data"]).startswith(b"\x00\x00\x00\x18ftypmp42")
    assert parts[2] == {"text": "Describe both image and video"}


def test_upload_image_and_video_poster_plus_multimodal_chat_flow(tmp_path, monkeypatch) -> None:
    from ccode import web

    client = TestClient(web.app)
    created_ids: list[str] = []
    try:
        # 1. Upload PNG image -> returns width/height & media_kind='image'
        png_bytes = _make_png_bytes(400, 260)
        up_img = client.post("/api/upload", files={"file": ("ui_shot.png", png_bytes, "image/png")})
        assert up_img.status_code == 200
        img_data = up_img.json()
        assert img_data["media_kind"] == "image"
        assert img_data["width"] == 400 and img_data["height"] == 260
        img_id = img_data["file_id"]
        created_ids.append(img_id)

        # 2. Send image directly to vision model via web.chat -> MediaBundle arrives natively without local analyze_image loop
        seen_bundles: list[MediaBundle] = []

        class FakeVisionClient:
            async def chat_tools(self, messages, tools, **_kw):
                for m in messages:
                    if m.get("_media_bundle") is not None:
                        seen_bundles.append(m["_media_bundle"])
                assert tools == []  # pure multimodal Q&A skips unnecessary tool overhead
                return {"content": "这是一张 400x260 的蓝色图片。", "tool_calls": []}

        monkeypatch.setattr(web, "create_llm", lambda **kw: FakeVisionClient())
        res = asyncio.run(web.chat(ChatRequest(
            message="这张图片里有什么？",
            conversation_id="mm-img-test",
            provider="openai",
            model="gpt-4o",
            api_key="sk-test",
            media_ids=[img_id],
            use_tools=True,
            stream=False,
        )))
        assert "蓝色图片" in res["response"]
        assert len(seen_bundles) == 1 and len(seen_bundles[0].images) == 1
        assert seen_bundles[0].images[0].width == 400

        # 3. Real MP4 video upload + poster endpoint + ffmpeg keyframe extraction (when ffmpeg installed)
        mp4_path = tmp_path / "demo.mp4"
        if _make_tiny_mp4(mp4_path):
            up_vid = client.post("/api/upload", files={"file": ("demo.mp4", mp4_path.read_bytes(), "video/mp4")})
            assert up_vid.status_code == 200
            vid_data = up_vid.json()
            created_ids.append(vid_data["file_id"])
            assert vid_data["media_kind"] == "video"
            assert vid_data["duration_s"] > 0
            assert vid_data.get("poster_url", "").endswith("/poster")
            poster_resp = client.get(vid_data["poster_url"])
            assert poster_resp.status_code == 200
            assert poster_resp.headers["content-type"].startswith("image/jpeg")

            pv = extract_video_frames(mp4_path, tmp_path / "vcache", filename="demo.mp4", max_frames=4)
            assert len(pv.frames) >= 2
            assert all(f.source_kind == "video_frame" and f.b64 for f in pv.frames)
    finally:
        for fid in created_ids:
            client.delete(f"/api/files/{fid}")
        web._recent_turn_media.pop("mm-img-test", None)


def test_custom_openai_compat_vision_strips_detail_and_falls_back_when_rejected(tmp_path, monkeypatch) -> None:
    import httpx
    from ccode import llm

    img_path = tmp_path / "drop.png"
    img_path.write_bytes(_make_png_bytes(160, 120))
    bundle = MediaBundle(images=[prepare_image(img_path, filename="drop.png")])
    messages = [{"role": "user", "content": "图里是什么？", "_media_bundle": bundle}]

    # Case A: Custom gateway rejects `detail: "auto"` -> retry without `detail` succeeds natively
    seen_payloads_a: list[dict] = []

    class FakeStreamResponse:
        def __init__(self, status_code: int, body: bytes, content_type: str = "application/json"):
            self.status_code = status_code
            self._body = body
            self.headers = {"content-type": content_type}
            self.request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self) -> bytes:
            return self._body

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("bad", request=self.request, response=httpx.Response(self.status_code, content=self._body, request=self.request))

    class FakeClientA:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, json=None, **_kw):
            import copy
            seen_payloads_a.append(copy.deepcopy(json))
            if len(seen_payloads_a) == 1:
                return FakeStreamResponse(400, b'{"error":{"message":"invalid field detail in image_url"}}')
            return FakeStreamResponse(200, b'{"choices":[{"message":{"content":"vision ok without detail"}}]}')

    monkeypatch.setattr(llm, "client_session", lambda *a, **kw: FakeClientA())
    prov = llm.OpenAICompatProvider(model="glm5.3", base_url="https://api.example.com/v1", api_key="k", provider_id="custom")

    async def _collect():
        out = []
        async for ev in prov.stream_chat_tools(messages, []):
            out.append(ev)
        return out

    events_a = asyncio.run(_collect())
    assert len(seen_payloads_a) == 2
    assert "detail" in seen_payloads_a[0]["messages"][0]["content"][1]["image_url"]
    assert "detail" not in seen_payloads_a[1]["messages"][0]["content"][1]["image_url"]
    assert any("vision ok without detail" in ev.get("delta", "") for ev in events_a)

    # Case B: Text-only custom model rejects `image_url` altogether -> auto-flattens to local OCR/metadata fallback
    seen_payloads_b: list[dict] = []

    class FakeClientB(FakeClientA):
        def stream(self, method, url, json=None, **_kw):
            import copy
            seen_payloads_b.append(copy.deepcopy(json))
            if isinstance(json["messages"][0]["content"], list):
                return FakeStreamResponse(400, b'{"error":{"message":"glm5.3 does not support image_url multimodal input"}}')
            return FakeStreamResponse(200, b'{"choices":[{"message":{"content":"ocr fallback reply"}}]}')

    monkeypatch.setattr(llm, "client_session", lambda *a, **kw: FakeClientB())
    events_b = asyncio.run(_collect())
    assert len(seen_payloads_b) == 3  # 1: with detail, 2: without detail, 3: flattened OCR fallback
    assert isinstance(seen_payloads_b[-1]["messages"][0]["content"], str)
    assert "drop.png" in seen_payloads_b[-1]["messages"][0]["content"]
    assert any("ocr fallback reply" in ev.get("delta", "") for ev in events_b)

    # Reset learned vision preference after test so other tests aren't affected
    from ccode.multimodal import set_custom_vision_pref
    set_custom_vision_pref("https://api.example.com/v1", "glm5.3", "auto")


def test_m2_svg_gif_long_screenshot_slicing_and_tokens(tmp_path) -> None:
    from PIL import Image
    from ccode.multimodal import estimate_image_tokens, prepare_image, prepare_image_entries, probe_image_meta

    # 1. SVG rasterization via PyMuPDF
    svg_path = tmp_path / "diagram.svg"
    svg_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180">'
        '<rect width="320" height="180" fill="#1d4ed8"/><circle cx="160" cy="90" r="50" fill="#ffffff"/></svg>',
        encoding="utf-8",
    )
    meta = probe_image_meta(svg_path)
    assert meta["media_kind"] == "image" and meta["width"] > 0 and meta["height"] > 0
    prep_svg = prepare_image(svg_path, filename="diagram.svg", cache_dir=tmp_path / "cache")
    assert prep_svg.mime_type == "image/png" and prep_svg.b64

    # 2. Animated GIF keyframe extraction
    gif_path = tmp_path / "anim.gif"
    frames = [Image.new("RGB", (120, 90), color=(i * 40 % 255, 60, 200)) for i in range(6)]
    frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=100, loop=0)
    gif_entries = prepare_image_entries(gif_path, filename="anim.gif", cache_dir=tmp_path / "cache")
    assert 2 <= len(gif_entries) <= 4
    assert all(e.source_kind == "gif_frame" and "动图第" in e.label for e in gif_entries)

    # 3. Long vertical screenshot auto-slicing (auto/high -> multiple tiles; low -> single image)
    tall_path = tmp_path / "long_page.png"
    Image.new("RGB", (800, 3200), color=(240, 245, 255)).save(tall_path, format="PNG")
    tiles_auto = prepare_image_entries(tall_path, filename="long_page.png", detail="auto", cache_dir=tmp_path / "cache")
    assert len(tiles_auto) >= 2
    assert all(t.source_kind == "image_tile" and "长图切片" in t.label for t in tiles_auto)
    tiles_low = prepare_image_entries(tall_path, filename="long_page.png", detail="low", cache_dir=tmp_path / "cache")
    assert len(tiles_low) == 1
    assert estimate_image_tokens(1920, 1080, "low") == 85
    assert estimate_image_tokens(1920, 1080, "high") > 85


def test_m3_m4_audio_gemini_ollama_show_claude_pdf_and_pdf_visual(tmp_path, monkeypatch) -> None:
    import fitz
    from ccode import claude_provider, llm, web
    from ccode.multimodal import MediaBundle, PreparedAudio, set_custom_vision_pref, supports_vision

    # 1. Gemini native audio payload
    mp3_path = tmp_path / "voice.mp3"
    mp3_path.write_bytes(b"ID3" + b"\x00" * 64)
    aud_bundle = MediaBundle(audios=[PreparedAudio(path=mp3_path, filename="voice.mp3", mime_type="audio/mpeg", duration_s=4.5, size_bytes=67)])
    gem = llm.GeminiProvider(model="gemini-2.5-flash", api_key="test-key")
    gem_payload = asyncio.run(gem._build_gemini_payload([{"role": "user", "content": "总结语音", "_media_bundle": aud_bundle}]))
    assert gem_payload["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "audio/mpeg"

    # 2. Ollama /api/show real vision capability probe
    class FakeResp:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload
        def raise_for_status(self): pass
        def json(self): return self._payload

    class FakeOllamaClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **_kw):
            if url.endswith("/api/tags"):
                return FakeResp({"models": [{"name": "my-custom-vlm:latest"}, {"name": "my-plain-text:latest"}]})
            return FakeResp({"models": []})
        async def post(self, url, json=None, **_kw):
            name = (json or {}).get("name")
            if name == "my-custom-vlm:latest":
                return FakeResp({"capabilities": ["completion", "vision"]})
            return FakeResp({"capabilities": ["completion"]})

    monkeypatch.setattr(llm, "client_session", lambda *a, **kw: FakeOllamaClient())
    llm._OLLAMA_MODELS_CACHE.clear()
    ol = llm.OllamaProvider(model="my-custom-vlm:latest", base_url="http://127.0.0.1:11434")
    listed = asyncio.run(ol.list_models())
    by_name = {m["name"]: m["vision"] for m in listed}
    assert by_name["my-custom-vlm:latest"] is True
    assert by_name["my-plain-text:latest"] is False
    assert supports_vision("ollama", "my-custom-vlm:latest")[0] is True
    assert supports_vision("ollama", "my-plain-text:latest")[0] is False

    # 3. Claude native PDF document block
    pdf_path = tmp_path / "charts.pdf"
    doc = fitz.open()
    for i in range(2):
        page = doc.new_page(width=400, height=300)
        page.insert_text((40, 80), f"Chart Page {i + 1}")
    doc.save(str(pdf_path))
    doc.close()
    cl_msgs = claude_provider._build_anthropic_messages([], "Read charts", media_bundle=MediaBundle(pdf_paths=[(pdf_path, "charts.pdf")]))
    assert isinstance(cl_msgs[-1]["content"], list)
    assert cl_msgs[-1]["content"][0]["type"] == "document"
    assert cl_msgs[-1]["content"][0]["source"]["media_type"] == "application/pdf"

    # 4. Endpoints: PDF visual pages, image thumb, custom vision pref, and media cache clear
    client = TestClient(web.app)
    created_ids: list[str] = []
    try:
        up_pdf = client.post("/api/upload", files={"file": ("charts.pdf", pdf_path.read_bytes(), "application/pdf")})
        assert up_pdf.status_code == 200
        pdf_id = up_pdf.json()["file_id"]
        created_ids.append(pdf_id)
        vis_resp = client.post(f"/api/files/{pdf_id}/pdf-visual", json={"start_page": 0, "max_pages": 2, "dpi": 120})
        assert vis_resp.status_code == 200
        vis_data = vis_resp.json()
        assert vis_data["count"] == 2
        for p in vis_data["pages"]:
            created_ids.append(p["file_id"])
        first_png_id = vis_data["pages"][0]["file_id"]
        thumb_resp = client.get(f"/api/files/{first_png_id}/thumb")
        assert thumb_resp.status_code == 200 and thumb_resp.headers["content-type"].startswith("image/jpeg")

        pref_set = client.post("/api/media/vision-pref", json={"base_url": "https://api.example.com/v1", "model": "glm5.3", "mode": "force_off"})
        assert pref_set.status_code == 200 and pref_set.json()["effective"] is False
        pref_get = client.get("/api/media/vision-pref", params={"base_url": "https://api.example.com/v1", "model": "glm5.3"})
        assert pref_get.status_code == 200 and pref_get.json()["mode"] == "force_off"

        cache_stat = client.get("/api/media/cache")
        assert cache_stat.status_code == 200 and "files" in cache_stat.json()
        cache_del = client.delete("/api/media/cache")
        assert cache_del.status_code == 200 and cache_del.json()["remaining_files"] == 0
    finally:
        set_custom_vision_pref("https://api.example.com/v1", "glm5.3", "auto")
        for fid in created_ids:
            client.delete(f"/api/files/{fid}")


@pytest.mark.parametrize("reset", ["clear", "rewind"])
def test_m5_multiturn_vision_memory_carries_recent_image(monkeypatch, reset) -> None:
    from ccode import web

    client = TestClient(web.app)
    up_img = client.post("/api/upload", files={"file": ("err_shot.png", _make_png_bytes(320, 200), "image/png")})
    assert up_img.status_code == 200
    img_id = up_img.json()["file_id"]

    seen_turn_bundles: list[tuple[str, int, str]] = []

    class FakeVisionClient:
        async def chat_tools(self, messages, tools, **_kw):
            for m in messages:
                b = m.get("_media_bundle")
                if b is not None:
                    seen_turn_bundles.append((str(m.get("content") or ""), len(b.images), b.detail))
            return {"content": "已看清图片内容。", "tool_calls": []}

    monkeypatch.setattr(web, "create_llm", lambda **kw: FakeVisionClient())
    cid = "mm-memory-carry-test-" + reset
    client.delete(f"/api/chat/{cid}")
    try:
        # Turn 1: send image explicitly at high detail
        asyncio.run(web.chat(ChatRequest(
            message="请看下这张截图",
            conversation_id=cid,
            provider="openai",
            model="gpt-4o",
            api_key="sk-test",
            media_ids=[img_id],
            media_detail="high",
            use_tools=True,
            stream=False,
        )))
        # Turn 2: follow-up question WITHOUT re-uploading the image -> automatically carries recent image at low detail!
        asyncio.run(web.chat(ChatRequest(
            message="刚才那张图里第一行写的是什么？",
            conversation_id=cid,
            provider="openai",
            model="gpt-4o",
            api_key="sk-test",
            media_ids=[],
            use_tools=True,
            stream=False,
        )))
        assert web._recent_turn_media[cid]["history_len"] == 2
        if reset == "rewind":
            # Keeping the original upload should preserve visual follow-ups.
            result = client.post(f"/api/chat/{cid}/rewind", json={
                "user_seq": 3, "user_text": "刚才那张图里第一行写的是什么？"})
            assert result.status_code == 200 and result.json()["kept"] == 2
            assert cid in web._recent_turn_media
            result = client.post(f"/api/chat/{cid}/rewind", json={
                "user_seq": 1, "user_text": "请看下这张截图"})
        else:
            result = client.delete(f"/api/chat/{cid}")
        assert result.status_code == 200
        assert cid not in web._recent_turn_media
    finally:
        client.delete(f"/api/files/{img_id}")
        web._recent_turn_media.pop(cid, None)
    assert len(seen_turn_bundles) == 2
    assert seen_turn_bundles[0][1] == 1 and seen_turn_bundles[0][2] == "high"
    assert seen_turn_bundles[1][1] == 1 and seen_turn_bundles[1][2] == "low"


def test_ollama_new_transcription_is_scoped_but_followups_keep_history():
    from ccode.chat_agent import _standalone_visual_read
    from ccode.web import ChatRequest

    req = ChatRequest(provider="ollama", model="qwen3-vl:2b-instruct",
                      media_ids=["new-image"], message="读出图中的编号。只回答编号。")
    assert _standalone_visual_read(req)
    req.message = "读出图片中的编号，与上一次对比"
    assert not _standalone_visual_read(req)
    req.message = "Transcribe the attached picture"
    req.media_ids = []
    assert not _standalone_visual_read(req)
