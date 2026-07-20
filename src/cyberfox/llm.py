from __future__ import annotations

import json
import re
from typing import Any

import httpx


class LlmError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, model: str, base_url: str = "http://127.0.0.1:11434") -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")

    async def complete_json(self, prompt: str) -> dict[str, Any]:
        # 不强制使用 json format，让模型自然返回
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.1},
        }
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(f"{self.base_url}/api/generate", json=payload)
            response.raise_for_status()
        raw = response.json().get("response", "")
        
        try:
            return self._extract_and_parse_json(raw)
        except json.JSONDecodeError as error:
            # 如果JSON解析失败，尝试创建一个默认的操作
            if not raw or raw.strip() == "":
                # 模型返回了空内容，使用默认的HTTP GET请求
                return {
                    "tool": "http_request",
                    "reason": "Default exploration action",
                    "path": "/",
                    "method": "GET"
                }
            raise LlmError(f"model returned invalid JSON: {raw[:400]}") from error

    def _extract_and_parse_json(self, text: str) -> dict[str, Any]:
        """
        Extract JSON object from text, even if it's wrapped in markdown or has extra text.
        """
        if not text or text.strip() == "":
            raise json.JSONDecodeError("Empty response", text, 0)
            
        # 尝试多种方法来找到和解析JSON
        # 方法1: 查找第一个 { ... } 块
        json_match = re.search(r'\{[\s\S]*\}', text)
        if json_match:
            json_str = json_match.group(0)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                pass
                
        # 方法2: 尝试查找单行的JSON
        lines = text.split('\n')
        for line in lines:
            line = line.strip()
            if line.startswith('{') and line.endswith('}'):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    pass
                    
        # 方法3: 尝试解析整个文本
        return json.loads(text)

    async def complete_text(self, prompt: str) -> str:
        """
        简单的文本完成功能，用于对话
        """
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.7},
        }
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(f"{self.base_url}/api/generate", json=payload)
            response.raise_for_status()
        raw = response.json().get("response", "")
        return raw.strip()

