
import asyncio
import httpx
import json


async def run_model_probe():
    # 构建一个简单的提示词来测试
    prompt = """You are CCode, a scoped CTF/lab assistant.
Operate only on the provided authorized target. Use the available tools exactly as described.

Return ONLY a single JSON object matching this schema, with no additional text, markdown, or explanations:
{
  "tool": "http_request",
  "reason": "test",
  "path": "/",
  "method": "GET"
}

Target: http://127.0.0.1:8080
Step: 1 of 20
Choose the next single action.
"""

    payload = {
        "model": "fredrezones55/Qwen3.6-35B-A3B-Uncensored-HauhauCS-Aggressive:IQ2_M",
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.2},
    }
    
    print("Testing model response...")
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post("http://127.0.0.1:11434/api/generate", json=payload)
            response.raise_for_status()
        result = response.json()
        raw = result.get("response", "")
        print(f"\nModel returned raw response:\n--- START ---\n{repr(raw)}\n--- END ---\n")
        
        # 尝试解析
        try:
            parsed = json.loads(raw)
            print(f"Successfully parsed as JSON: {parsed}")
        except json.JSONDecodeError as e:
            print(f"JSON decode error: {e}")
            
            # 尝试提取JSON
            import re
            json_match = re.search(r'\{[\s\S]*\}', raw)
            if json_match:
                json_str = json_match.group(0)
                print(f"Extracted JSON: {json_str}")
                try:
                    parsed = json.loads(json_str)
                    print(f"Successfully parsed extracted JSON: {parsed}")
                except json.JSONDecodeError as e2:
                    print(f"Still failed: {e2}")
    except Exception as e:
        print(f"Error: {e}")


if __name__ == "__main__":
    asyncio.run(run_model_probe())
