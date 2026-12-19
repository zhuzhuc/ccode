"""Opt-in Codex CLI round trip. Only loopback fixtures, no account or live model."""
import asyncio
import base64
import http.server
import json
import os
import threading

import fitz
import pytest

from ccode import codex_provider as codex
from ccode.api_models import ChatRequest
from ccode.computer_use.planner import DesktopPlanner


@pytest.mark.skipif(os.getenv("CCODE_TEST_CODEX_BRIDGE") != "1", reason="requires installed Codex CLI")
def test_local_image_via_real_cli(tmp_path, monkeypatch):
    received = []
    answer = '{"action":"done","summary":"fixture"}'

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(body)
            msg = {"type": "message", "id": "msg_1", "role": "assistant", "phase": "final_answer",
                   "content": [{"type": "output_text", "text": answer}]}
            events = [
                {"type": "response.created", "response": {"id": "resp_1"}},
                {"type": "response.output_item.added", "output_index": 0, "item": {**msg, "content": []}},
                {"type": "response.output_text.delta", "output_index": 0, "item_id": "msg_1", "delta": answer},
                {"type": "response.output_item.done", "output_index": 0, "item": msg},
                {"type": "response.completed", "response": {"id": "resp_1", "status": "completed", "output": [msg]}},
            ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

    async def account(*args, **kwargs):
        return {"type": "chatgpt"}

    async def catalog(*args, **kwargs):
        return [{"name": "gpt-5", "inputModalities": ["text", "image"], "efforts": []}]

    monkeypatch.setattr(codex, "account", account)
    monkeypatch.setattr(codex, "verified_models", catalog)
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    image = tmp_path / "test.png"
    with fitz.open() as doc:
        page = doc.new_page(width=320, height=160)
        page.insert_text((25, 100), "123456", fontsize=60)
        page.get_pixmap().save(str(image))

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(codex, "_HTTP_CONFIG",
            'model_providers.ccode_http={name="Fixture",wire_api="responses",supports_websockets=false,'
            f'base_url="http://127.0.0.1:{server.server_port}/v1"}}')
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            planner = DesktopPlanner(ChatRequest(message="test", model="gpt-5", provider="codex"))
            decision = asyncio.run(asyncio.wait_for(planner({"goal": "Describe the image"}, image), 25))
        finally:
            server.shutdown()
            worker.join()
    assert decision.summary == "fixture"
    images = [part["image_url"] for item in received[-1]["input"] for part in item.get("content", [])
              if isinstance(part, dict) and part.get("type") == "input_image"]
    assert len(images) == 1
    with fitz.open(stream=base64.b64decode(images[0].split(",")[1]), filetype="png") as doc:
        assert doc.page_count == 1
