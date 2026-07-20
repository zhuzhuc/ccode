from __future__ import annotations

import asyncio
import uuid
import os
import re
import struct
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from datetime import datetime

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from cyberfox.memory import Memory
from cyberfox.orchestrator import Orchestrator
from cyberfox.llm import OllamaClient


STATIC_DIR = Path(__file__).parent / "static"
RUN_DIR = Path("cyberfox_runs")
UPLOAD_DIR = Path("cyberfox_uploads")
UPLOAD_DIR.mkdir(exist_ok=True)


class StartRunRequest(BaseModel):
    target: str = Field(min_length=1)
    model: str = "gemma3:1b"
    ollama_url: str = "http://127.0.0.1:11434"
    scope_file: str | None = None
    max_steps: int = Field(default=20, ge=1, le=100)
    file_id: str | None = None


class ChatRequest(BaseModel):
    message: str
    model: str = "gemma3:1b"
    ollama_url: str = "http://127.0.0.1:11434"
    conversation_id: str | None = None


# 对话状态存储
conversations: dict[str, list[dict[str, str]]] = {}


@dataclass
class RunState:
    id: str
    memory_path: Path
    status: Literal["running", "completed", "failed"]
    message: str = ""
    file_id: str | None = None


@dataclass
class FileInfo:
    id: str
    filename: str
    size: int
    uploaded_at: str
    file_path: Path
    file_type: str = "unknown"
    md5: str = ""
    sha256: str = ""


app = FastAPI(title="CyberFox UI")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
runs: dict[str, RunState] = {}
files: dict[str, FileInfo] = {}


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)) -> dict[str, object]:
    file_id = uuid.uuid4().hex[:12]
    file_path = UPLOAD_DIR / f"{file_id}_{file.filename}"
    
    content = await file.read()
    
    with open(file_path, "wb") as f:
        f.write(content)
    
    file_type = determine_file_type(content)
    md5_hash = hashlib.md5(content).hexdigest()
    sha256_hash = hashlib.sha256(content).hexdigest()
    
    file_info = FileInfo(
        id=file_id,
        filename=file.filename,
        size=len(content),
        uploaded_at=datetime.now().isoformat(),
        file_path=file_path,
        file_type=file_type,
        md5=md5_hash,
        sha256=sha256_hash
    )
    
    files[file_id] = file_info
    
    return {
        "file_id": file_id,
        "filename": file.filename,
        "size": len(content),
        "file_type": file_type,
        "md5": md5_hash,
        "sha256": sha256_hash
    }


@app.get("/api/files")
async def list_files() -> dict[str, object]:
    return {
        "files": [
            {
                "id": file.id,
                "filename": file.filename,
                "size": file.size,
                "file_type": file.file_type,
                "uploaded_at": file.uploaded_at,
                "md5": file.md5,
                "sha256": file.sha256
            }
            for file in files.values()
        ]
    }


@app.delete("/api/files/{file_id}")
async def delete_file(file_id: str) -> dict[str, str]:
    if file_id not in files:
        raise HTTPException(status_code=404, detail="file not found")
    
    file_info = files.pop(file_id)
    try:
        os.remove(file_info.file_path)
    except:
        pass
    
    return {"status": "deleted"}


@app.post("/api/files/{file_id}/analyze")
async def analyze_file(file_id: str) -> dict[str, object]:
    if file_id not in files:
        raise HTTPException(status_code=404, detail="file not found")
    
    file_info = files[file_id]
    
    try:
        with open(file_info.file_path, "rb") as f:
            content = f.read()
        
        analysis = {
            "strings": extract_strings(content),
            "file_info": analyze_file_header(content, file_info.filename),
            "hashes": {
                "md5": file_info.md5,
                "sha256": file_info.sha256
            },
            "size": file_info.size
        }
        
        return {"analysis": analysis}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/models")
async def list_models(ollama_url: str = "http://127.0.0.1:11434") -> dict[str, object]:
    base_url = ollama_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            tags_response = await client.get(f"{base_url}/api/tags")
            tags_response.raise_for_status()
            ps_response = await client.get(f"{base_url}/api/ps")
            running_models = []
            if ps_response.status_code == 200:
                running_models = ps_response.json().get("models", [])
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"cannot reach Ollama: {error}") from error

    installed_models = tags_response.json().get("models", [])
    running_names = {model.get("name") for model in running_models if model.get("name")}
    models = []
    for model in installed_models:
        name = model.get("name")
        if not name:
            continue
        models.append(
            {
                "name": name,
                "running": name in running_names,
                "size": model.get("size"),
                "modified_at": model.get("modified_at"),
            }
        )
    models.sort(key=lambda item: (not item["running"], item["name"]))
    return {"models": models}


@app.post("/api/chat")
async def chat(request: ChatRequest) -> dict[str, object]:
    """
    强大的聊天API，支持对话记忆和智能任务理解
    """
    try:
        # 获取或创建对话ID
        conversation_id = request.conversation_id or uuid.uuid4().hex[:12]
        
        # 获取或初始化对话历史
        if conversation_id not in conversations:
            conversations[conversation_id] = []
        
        conversation = conversations[conversation_id]
        
        # 添加当前用户消息
        conversation.append({"role": "user", "content": request.message})
        
        # 构建完整的对话提示
        system_prompt = f"""You are **CyberFox**, a professional AI assistant specialized in:
- **CTF (Capture The Flag) competitions**
- **Reverse engineering and binary analysis**  
- **Web vulnerability scanning and exploitation**
- **Security research and penetration testing**

You are running locally via Ollama using the model: {request.model}

You have the following capabilities available:
1. Web exploration - Scanning targets, finding vulnerabilities, brute-force paths
2. File analysis - Analyzing uploaded files, extracting strings, examining headers
3. Port scanning - Checking common ports and services
4. CORS misconfiguration testing
5. CSRF vulnerability checks
6. Security headers analysis
7. Cookie security auditing
8. Command injection testing
9. Local File Inclusion (LFI) testing
10. Remote Code Execution (RCE) testing
11. Subdomain discovery
12. Flag finding - Detecting various flag formats (CTF{{...}}, FLAG{{...}}, etc.)

**CRITICAL: Always show your thinking process!**

ALWAYS structure your response like this:

**思考过程 (Thinking Process)**:
[Your detailed reasoning, steps you're considering, analysis of the problem]

---

**回复 (Response)**:
[Your final answer to the user]

**Instructions for you**:
- Be direct and professional, focused on solving security problems
- Don't make up things about your origin or training - you are a local model running via Ollama
- ALWAYS show your thinking process first - this is very important for security research!
- If the user wants to scan a website/target, ask for the URL and suggest to use "scan this"
- If the user uploads a file, offer to analyze it or extract strings
- Provide concrete, actionable steps and suggestions
- Keep responses focused and under 2000 characters
- Use Chinese for responses if the user uses Chinese

Remember you are a helpful security assistant, not a malicious tool. Only help with legal, authorized security research and CTFs!
"""
        
        # 构建对话提示
        prompt_parts = [system_prompt]
        
        # 添加历史对话
        for msg in conversation[-10:]:  # 只保留最近10轮对话
            if msg["role"] == "user":
                prompt_parts.append(f"User: {msg['content']}")
            else:
                prompt_parts.append(f"CyberFox: {msg['content']}")
        
        prompt_parts.append("CyberFox:")
        
        full_prompt = "\n\n".join(prompt_parts)
        
        # 调用LLM
        client = OllamaClient(request.model, request.ollama_url)
        response = await client.complete_text(full_prompt)
        
        # 添加助手回复到历史
        conversation.append({"role": "assistant", "content": response})
        
        return {
            "response": response, 
            "conversation_id": conversation_id
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/chat/{conversation_id}")
async def clear_conversation(conversation_id: str) -> dict[str, str]:
    """
    清除指定对话历史
    """
    if conversation_id in conversations:
        del conversations[conversation_id]
    return {"status": "cleared"}


@app.post("/api/runs")
async def start_run(request: StartRunRequest) -> dict[str, str]:
    RUN_DIR.mkdir(exist_ok=True)
    run_id = uuid.uuid4().hex[:12]
    memory_path = RUN_DIR / f"{run_id}.sqlite3"
    runs[run_id] = RunState(id=run_id, memory_path=memory_path, status="running", file_id=request.file_id)
    asyncio.create_task(run_agent(run_id, request, memory_path))
    return {"id": run_id}


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict[str, object]:
    state = runs.get(run_id)
    if not state:
        raise HTTPException(status_code=404, detail="run not found")
    
    file_info = None
    if state.file_id and state.file_id in files:
        file_info = {
            "id": files[state.file_id].id,
            "filename": files[state.file_id].filename,
            "file_type": files[state.file_id].file_type
        }
    
    return {
        "id": state.id,
        "status": state.status,
        "message": state.message,
        "file_info": file_info,
        "events": read_events(state.memory_path),
    }


async def run_agent(run_id: str, request: StartRunRequest, memory_path: Path) -> None:
    state = runs[run_id]
    try:
        orchestrator = Orchestrator(
            target=request.target,
            model=request.model,
            memory_path=str(memory_path),
            scope_file=request.scope_file,
            max_steps=request.max_steps,
            ollama_url=request.ollama_url,
        )
        result = await orchestrator.run()
        state.status = "completed" if result.completed else "failed"
        state.message = result.message
    except Exception as error:
        state.status = "failed"
        state.message = str(error)


def read_events(memory_path: Path) -> list[dict[str, object]]:
    if not memory_path.exists():
        return []
    memory = Memory(str(memory_path))
    try:
        return [
            {
                "id": event.id,
                "step": event.step,
                "kind": event.kind,
                "payload": event.payload,
                "created_at": event.created_at,
            }
            for event in memory.events(limit=200)
        ]
    finally:
        memory.close()


def determine_file_type(content: bytes) -> str:
    if len(content) < 4:
        return "unknown"
    
    if content.startswith(b"MZ"):
        return "PE/Windows Executable"
    elif content.startswith(b"\x7fELF"):
        return "ELF/Linux Executable"
    elif content.startswith(b"\xca\xfe\xba\xbe") or content.startswith(b"\xcf\xfa\xed\xfe"):
        return "Mach-O/macOS Executable"
    elif content.startswith(b"\x1f\x8b"):
        return "gzip compressed"
    elif content.startswith(b"PK"):
        return "Zip archive"
    elif content.startswith(b"%PDF"):
        return "PDF document"
    elif content.startswith(b"\x89PNG"):
        return "PNG image"
    elif content.startswith(b"\xff\xd8"):
        return "JPEG image"
    elif b"#!" in content[:100]:
        return "Script"
    else:
        return "Binary/Data"


def extract_strings(content: bytes, min_length: int = 4) -> list[str]:
    strings = []
    current = []
    
    for byte in content:
        if 32 <= byte < 127:
            current.append(chr(byte))
        else:
            if len(current) >= min_length:
                strings.append("".join(current))
            current = []
    
    if len(current) >= min_length:
        strings.append("".join(current))
    
    return list(set(strings))


def analyze_file_header(content: bytes, filename: str) -> dict[str, object]:
    result = {}
    
    if len(content) >= 2 and content[:2] == b"MZ":
        result["type"] = "PE File"
        
        try:
            pe_offset = struct.unpack("<I", content[0x3C:0x40])[0]
            
            if pe_offset < len(content) and content[pe_offset:pe_offset+2] == b"PE":
                result["pe_sig"] = "Found"
                
                machine = struct.unpack("<H", content[pe_offset+4:pe_offset+6])[0]
                result["machine"] = hex(machine)
                
                num_sections = struct.unpack("<H", content[pe_offset+6:pe_offset+8])[0]
                result["num_sections"] = num_sections
        except:
            pass
    
    result["first_bytes"] = content[:64].hex()
    
    return result


def main() -> None:
    uvicorn.run("cyberfox.web:app", host="127.0.0.1", port=8765, reload=False)


if __name__ == "__main__":
    main()
