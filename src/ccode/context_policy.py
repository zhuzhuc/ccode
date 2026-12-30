"""Model metadata and local context boundaries."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from ccode.account_profile import profile

if TYPE_CHECKING:
    from pydantic import BaseModel, Field

    class ModelTarget(BaseModel):
        provider: str = Field(max_length=64)
        model: str = Field(max_length=256)
        ollama_url: str = Field(default="", max_length=2048)
        keep_recent: int = Field(default=8, ge=2, le=20)
        preview_id: str | None = None

    class Preferences(ModelTarget):
        enabled: bool = False
        notes: list[str] = Field(default_factory=list, max_length=20)
        window_tokens: int | None = Field(default=None, ge=512, le=100_000_000)

    class MemoryNoteCreate(ModelTarget):
        text: str = Field(min_length=1, max_length=4000)

    class MemoryNoteUpdate(ModelTarget):
        text: str = Field(min_length=1, max_length=4000)


def _load_pydantic_models() -> dict[str, type]:
    cached = globals().get("_PYDANTIC_MODELS")
    if cached is not None:
        return cached
    from pydantic import BaseModel, Field

    class ModelTarget(BaseModel):
        provider: str = Field(max_length=64)
        model: str = Field(max_length=256)
        ollama_url: str = Field(default="", max_length=2048)
        keep_recent: int = Field(default=8, ge=2, le=20)
        preview_id: str | None = None

    class Preferences(ModelTarget):
        enabled: bool = False
        notes: list[str] = Field(default_factory=list, max_length=20)
        window_tokens: int | None = Field(default=None, ge=512, le=100_000_000)

    class MemoryNoteCreate(ModelTarget):
        text: str = Field(min_length=1, max_length=4000)

    class MemoryNoteUpdate(ModelTarget):
        text: str = Field(min_length=1, max_length=4000)

    models = {
        "ModelTarget": ModelTarget,
        "Preferences": Preferences,
        "MemoryNoteCreate": MemoryNoteCreate,
        "MemoryNoteUpdate": MemoryNoteUpdate,
    }
    globals().update(models)
    globals()["_PYDANTIC_MODELS"] = models
    return models


def __getattr__(name: str):
    if name in ("ModelTarget", "Preferences", "MemoryNoteCreate", "MemoryNoteUpdate"):
        return _load_pydantic_models()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_limits = {}
_capabilities = {}
_provider_models: dict[tuple[str, str, str], dict[str, float]] = {}

# Exact public API model IDs only (never wildcard/guess unknown custom aliases).
_PUBLISHED_SPECS: dict[str, tuple[str, dict[str, int]]] = {
    "openai": (
        "OpenAI · published",
        {
            "gpt-4o": 128000,
            "gpt-4o-mini": 128000,
            "gpt-4.1": 1047576,
            "gpt-4.1-mini": 1047576,
            "gpt-4.1-nano": 1047576,
            "gpt-5": 400000,
            "gpt-5-mini": 400000,
            "o3": 200000,
            "o4-mini": 200000,
        },
    ),
    "claude": (
        "Anthropic · published",
        {
            "claude-sonnet-4-6": 200000,
            "claude-opus-4-6": 200000,
            "claude-haiku-4-5-20251001": 200000,
            "claude-sonnet-4-5-20250929": 200000,
            "claude-opus-4-5-20251101": 200000,
            "claude-3-7-sonnet-20250219": 200000,
            "claude-3-5-sonnet-20241022": 200000,
            "claude-3-5-haiku-20241022": 200000,
        },
    ),
    "gemini": (
        "Google · published",
        {
            "gemini-2.5-flash": 1048576,
            "gemini-2.5-pro": 1048576,
            "gemini-2.5-flash-lite": 1048576,
            "gemini-2.0-flash": 1048576,
        },
    ),
    "deepseek": (
        "DeepSeek · published",
        {
            "deepseek-chat": 131072,
            "deepseek-reasoner": 131072,
        },
    ),
    "groq": (
        "Groq · published",
        {
            "llama-3.3-70b-versatile": 131072,
            "llama-3.1-8b-instant": 131072,
            "mixtral-8x7b-32768": 32768,
            "gemma2-9b-it": 8192,
        },
    ),
}
_openai_spec = _PUBLISHED_SPECS["openai"][1]
active_limit = ContextVar("context_limit", default=None)
file_reads = ContextVar("context_file_reads", default=None)


def _normalized_endpoint(provider, url=""):
    endpoint = (url or "").strip().rstrip("/") if provider in ("custom", "ollama") else ""
    for suffix in ("/chat/completions", "/completions", "/models"):
        if provider == "custom" and endpoint.endswith(suffix):
            endpoint = endpoint[:-len(suffix)]
            break
    return endpoint


def owner(provider, model, url=""):
    endpoint = _normalized_endpoint(provider, url)
    parts = [provider, model, endpoint, str(profile.get())]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def target_id(request):
    return owner(request.provider, request.model, request.ollama_url)


def _remember_provider_model(provider, model, url=""):
    if not provider or not model:
        return
    prov = str(provider).strip().lower()
    scope = (prov, _normalized_endpoint(prov, url), str(profile.get()))
    bucket = _provider_models.setdefault(scope, {})
    now = time.monotonic()
    bucket[str(model)] = now + 300
    if len(bucket) > 256:
        for old_m in [m for m, exp in list(bucket.items()) if exp <= now]:
            bucket.pop(old_m, None)
        while len(bucket) > 256:
            bucket.pop(next(iter(bucket)), None)


def known_provider_models(provider, url=""):
    """Return non-expired model IDs recently seen for this exact provider, endpoint and profile."""
    if not provider:
        return []
    prov = str(provider).strip().lower()
    scope = (prov, _normalized_endpoint(prov, url), str(profile.get()))
    bucket = _provider_models.get(scope)
    if not bucket:
        return []
    now = time.monotonic()
    live = []
    for model, expires in list(bucket.items()):
        if expires > now:
            live.append(model)
        else:
            bucket.pop(model, None)
    return live


def _record_capabilities(provider, model, info, url=""):
    """Cache only explicit catalog signals, never infer from a name or usage count."""
    if not isinstance(info, dict) or not model:
        return {}
    prov = str(provider or "").strip().lower()
    flags = {}
    modes = info.get("inputModalities", info.get("input_modalities"))
    if isinstance(modes, list) and modes and all(isinstance(v, str) for v in modes):
        lower_modes = {v.strip().lower() for v in modes}
        flags["vision"] = "image" in lower_modes

    # Gemini supportedGenerationMethods + thinking metadata
    gen_methods = info.get("supportedGenerationMethods")
    if isinstance(gen_methods, list) and all(isinstance(v, str) for v in gen_methods):
        if "generateContent" in gen_methods:
            flags.setdefault("tools", True)
            flags.setdefault("vision", True)

    caps = info.get("capabilities")
    if isinstance(caps, list):
        lower_caps = {str(c).strip().lower() for c in caps if isinstance(c, str) and str(c).strip()}
        for key in ("vision", "tools", "thinking", "reasoning", "coding", "search"):
            if key in lower_caps:
                flags[key] = True
        if "code" in lower_caps or "code_execution" in lower_caps:
            flags.setdefault("coding", True)
        if "function_calling" in lower_caps:
            flags.setdefault("tools", True)
        if prov == "ollama" and lower_caps and "vision" not in flags:
            flags["vision"] = False
    if isinstance(caps, dict):
        for key in ("vision", "tools", "thinking", "reasoning", "coding", "search"):
            value = caps.get(key)
            if isinstance(value, dict):
                value = value.get("supported")
            if type(value) is bool:
                flags[key] = value
        # Anthropic / structured aliases inside capabilities dict
        for alias, target_cap in (("image_input", "vision"), ("function_calling", "tools"),
                                  ("tool_use", "tools"), ("code_execution", "coding"),
                                  ("extended_thinking", "thinking")):
            if target_cap not in flags and alias in caps:
                val = caps.get(alias)
                if isinstance(val, dict):
                    val = val.get("supported")
                if type(val) is bool:
                    flags[target_cap] = val

    # Claude / Gemini / Codex thinking & effort metadata
    if info.get("supportedReasoningEfforts"):
        flags["reasoning"] = True
    efforts = info.get("efforts")
    if isinstance(efforts, list) and efforts:
        flags.setdefault("thinking", True)
        flags.setdefault("reasoning", True)
    thinking_val = info.get("thinking")
    if type(thinking_val) is bool:
        flags["thinking"] = thinking_val
        if thinking_val:
            flags.setdefault("reasoning", True)
    elif isinstance(thinking_val, dict) and type(thinking_val.get("supported")) is bool:
        flags["thinking"] = thinking_val["supported"]
        if thinking_val["supported"]:
            flags.setdefault("reasoning", True)
    if info.get("supportedThinkingLevels") or info.get("thinkingBudget") or info.get("thinking_budget"):
        flags["thinking"] = True
        flags.setdefault("reasoning", True)

    # Codex & OpenAI-compatible structured tool/coding hints
    if info.get("supportedTools") or info.get("toolCalling") is True or info.get("supportsParallelToolCalls") is True:
        flags.setdefault("tools", True)
    supported_tasks = info.get("supportedTasks")
    if isinstance(supported_tasks, list) and any(str(t).strip().lower() in {"coding", "code"} for t in supported_tasks):
        flags.setdefault("coding", True)

    for field, capability in (
        ("supports_tools", "tools"),
        ("supportsTools", "tools"),
        ("supports_function_calling", "tools"),
        ("supportsFunctionCalling", "tools"),
        ("supports_vision", "vision"),
        ("supportsVision", "vision"),
        ("supports_reasoning", "reasoning"),
        ("supportsReasoning", "reasoning"),
        ("supports_thinking", "thinking"),
        ("supportsThinking", "thinking"),
        ("supports_coding", "coding"),
        ("supportsCoding", "coding"),
        ("supports_search", "search"),
        ("supportsSearch", "search"),
    ):
        if type(info.get(field)) is bool:
            flags[capability] = info[field]

    for direct in ("vision", "tools", "reasoning", "coding", "search"):
        if direct not in flags and type(info.get(direct)) is bool:
            flags[direct] = info[direct]

    if flags:
        key = owner(provider, model, url)
        now = time.monotonic()
        prev_exp, prev_flags = _capabilities.get(key, (0, {}))
        merged = dict(prev_flags) if prev_exp > now else {}
        merged.update(flags)
        if key not in _capabilities and len(_capabilities) >= 2048:
            _capabilities.pop(next(iter(_capabilities)), None)
        _capabilities[key] = now + 300, merged
        _remember_provider_model(provider, model, url)
        return dict(merged)
    return {}


def record_capabilities(provider, model, info, url=""):
    """Public entry point to cache explicit capability flags without altering window limits."""
    return _record_capabilities(provider, model, info, url)


def routing_capabilities(provider, candidates, url=""):
    now = time.monotonic()
    result = {}
    for model in candidates:
        expires, flags = _capabilities.get(owner(provider, model, url), (0, {}))
        if expires > now:
            result[model] = dict(flags)
    return result


def effective_routing_capabilities(provider, candidates, url="", *, ollama_vision=None):
    """Merge cached catalog capabilities with same-provider vision observations only."""
    from ccode.multimodal import get_custom_vision_pref, get_ollama_vision_capability

    caps = routing_capabilities(provider, candidates, url)
    prov = str(provider or "").strip().lower()
    for model in candidates:
        if not model:
            continue
        entry = caps.get(model)
        if prov == "ollama":
            if entry is None or "vision" not in entry:
                vis = None
                if isinstance(ollama_vision, dict) and type(ollama_vision.get(model)) is bool:
                    vis = ollama_vision[model]
                else:
                    vis = get_ollama_vision_capability(model)
                if vis is not None:
                    caps.setdefault(model, {})["vision"] = vis
        elif prov == "custom":
            if entry is None or "vision" not in entry:
                pref = get_custom_vision_pref(url, model)
                mode = pref.get("mode")
                learned = pref.get("learned")
                if mode == "force_on":
                    caps.setdefault(model, {})["vision"] = True
                elif mode == "force_off":
                    caps.setdefault(model, {})["vision"] = False
                elif type(learned) is bool:
                    caps.setdefault(model, {})["vision"] = learned
    return caps


def routing_windows(provider, candidates, url="", *, store=None):
    """Return known context window sizes (tokens) for candidate models on this provider only."""
    result = {}
    prov = str(provider or "").strip().lower()
    for model in candidates:
        if not model:
            continue
        target = ModelTarget(provider=prov, model=model, ollama_url=url or "")
        key = owner(prov, model, url or "")
        prefs = preferences(store, key) if store is not None else {}
        lim = limit_for(key, prefs, target)
        tokens = lim.get("context_tokens")
        if type(tokens) is int and tokens > 0:
            result[model] = tokens
    return result


def record_limit(provider, model, info, source, url=""):
    """Cache only a declared token count. A completion cap isn't a context window."""
    if not isinstance(info, dict) or not model:
        return {}
    if not source.endswith("/usage"):
        _record_capabilities(provider, model, info, url)
        _remember_provider_model(provider, model, url)
    metadata = info.get("model_info") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    arch = metadata.get("general.architecture")
    values = [info.get(k) for k in ("context_length", "context_window", "contextWindow",
              "modelContextWindow", "max_context_length", "max_model_len", "max_input_tokens", "inputTokenLimit")]
    values.append(metadata.get(f"{arch}.context_length"))
    for value in values:
        if isinstance(value, str) and value.isdecimal() and len(value) < 10:
            value = int(value)
        if type(value) is int and 512 <= value <= 100_000_000:
            result = {"context_tokens": value, "context_source": source}
            if len(_limits) >= 2048:
                _limits.pop(next(iter(_limits)))
            _limits[owner(provider, model, url)] = time.monotonic() + 300, result
            return result
    return {}


def _stable_note_id(text: str) -> str:
    return "n-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _normalize_prefs_payload(raw: dict | None) -> dict:
    data = raw if isinstance(raw, dict) else {}
    enabled = bool(data.get("enabled", False))
    window_tokens = data.get("window_tokens")
    raw_items = data.get("note_items")
    now = time.time()
    items: list[dict] = []
    seen_texts: set[str] = set()
    seen_ids: set[str] = set()
    if isinstance(raw_items, list):
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            text = str(entry.get("text") or "").strip()
            if not text or text in seen_texts:
                continue
            nid = str(entry.get("id") or "").strip() or _stable_note_id(text)
            if nid in seen_ids:
                nid = "n-" + uuid.uuid4().hex[:10]
            seen_texts.add(text)
            seen_ids.add(nid)
            created = float(entry.get("created_at") or now)
            updated = float(entry.get("updated_at") or created)
            items.append({"id": nid, "text": text, "created_at": created, "updated_at": updated})
    else:
        for raw_note in data.get("notes") or []:
            text = str(raw_note or "").strip()
            if not text or text in seen_texts:
                continue
            seen_texts.add(text)
            items.append({"id": _stable_note_id(text), "text": text, "created_at": now, "updated_at": now})
    return {
        "enabled": enabled,
        "notes": [item["text"] for item in items],
        "note_items": items,
        "window_tokens": window_tokens,
    }


def _validate_note_items(items: list[dict]) -> None:
    if len(items) > 20:
        raise ValueError("长期记忆最多保存 20 条")
    if sum(len(item["text"]) for item in items) > 4000:
        raise ValueError("长期记忆最多 4000 字符")


def preferences(store, key, update=None):
    # Local, explicitly written by the user. No automatic extraction across chats.
    name = "model-memory:" + key
    with store._connect() as db:
        row = db.execute("SELECT v FROM conversation_meta WHERE k=?", (name,)).fetchone()
        existing = _normalize_prefs_payload(json.loads(row[0]) if row else None)
        if update is not None:
            notes = list(dict.fromkeys(n.strip() for n in update.notes if n.strip()))
            if len(notes) > 20:
                raise ValueError("长期记忆最多保存 20 条")
            if sum(map(len, notes)) > 4000:
                raise ValueError("长期记忆最多 4000 字符")
            by_text = {item["text"]: item for item in existing["note_items"]}
            now = time.time()
            new_items = []
            for text in notes:
                prev = by_text.get(text)
                if prev:
                    new_items.append(dict(prev))
                else:
                    new_items.append({"id": "n-" + uuid.uuid4().hex[:10], "text": text, "created_at": now, "updated_at": now})
            value = {
                "enabled": bool(update.enabled),
                "notes": notes,
                "note_items": new_items,
                "window_tokens": update.window_tokens,
            }
            db.execute("INSERT OR REPLACE INTO conversation_meta(k,v) VALUES (?,?)", (name, json.dumps(value, ensure_ascii=False)))
            return value
    return existing


def add_memory_note(store, key, text: str) -> dict:
    clean = str(text or "").strip()
    if not clean:
        raise ValueError("长期记忆内容不能为空")
    name = "model-memory:" + key
    with store._connect() as db:
        row = db.execute("SELECT v FROM conversation_meta WHERE k=?", (name,)).fetchone()
        current = _normalize_prefs_payload(json.loads(row[0]) if row else None)
        items = list(current["note_items"])
        now = time.time()
        existing = next((item for item in items if item["text"] == clean), None)
        if existing is not None:
            existing["updated_at"] = now
            note = dict(existing)
        else:
            note = {"id": "n-" + uuid.uuid4().hex[:10], "text": clean, "created_at": now, "updated_at": now}
            items.append(note)
        _validate_note_items(items)
        value = {
            "enabled": current["enabled"],
            "notes": [item["text"] for item in items],
            "note_items": items,
            "window_tokens": current["window_tokens"],
        }
        db.execute("INSERT OR REPLACE INTO conversation_meta(k,v) VALUES (?,?)", (name, json.dumps(value, ensure_ascii=False)))
    return {"note": note, **value}


def update_memory_note(store, key, note_id: str, text: str) -> dict:
    clean = str(text or "").strip()
    if not clean:
        raise ValueError("长期记忆内容不能为空")
    name = "model-memory:" + key
    with store._connect() as db:
        row = db.execute("SELECT v FROM conversation_meta WHERE k=?", (name,)).fetchone()
        current = _normalize_prefs_payload(json.loads(row[0]) if row else None)
        items = list(current["note_items"])
        target = next((item for item in items if item["id"] == note_id), None)
        if target is None:
            raise KeyError("未找到指定的长期记忆条目")
        if any(item["id"] != note_id and item["text"] == clean for item in items):
            raise ValueError("已存在相同的长期记忆条目")
        target["text"] = clean
        target["updated_at"] = time.time()
        _validate_note_items(items)
        value = {
            "enabled": current["enabled"],
            "notes": [item["text"] for item in items],
            "note_items": items,
            "window_tokens": current["window_tokens"],
        }
        db.execute("INSERT OR REPLACE INTO conversation_meta(k,v) VALUES (?,?)", (name, json.dumps(value, ensure_ascii=False)))
    return {"note": dict(target), **value}


def delete_memory_note(store, key, note_id: str) -> dict:
    name = "model-memory:" + key
    with store._connect() as db:
        row = db.execute("SELECT v FROM conversation_meta WHERE k=?", (name,)).fetchone()
        current = _normalize_prefs_payload(json.loads(row[0]) if row else None)
        items = list(current["note_items"])
        remaining = [item for item in items if item["id"] != note_id]
        if len(remaining) == len(items):
            raise KeyError("未找到指定的长期记忆条目")
        value = {
            "enabled": current["enabled"],
            "notes": [item["text"] for item in remaining],
            "note_items": remaining,
            "window_tokens": current["window_tokens"],
        }
        db.execute("INSERT OR REPLACE INTO conversation_meta(k,v) VALUES (?,?)", (name, json.dumps(value, ensure_ascii=False)))
    return {"deleted": note_id, **value}


def limit_for(key, prefs, target=None):
    expires, info = _limits.get(key, (0, {}))
    if expires > time.monotonic():
        return info
    manual = prefs.get("window_tokens")
    if not manual and target:
        spec_entry = _PUBLISHED_SPECS.get(str(target.provider or "").strip().lower())
        if spec_entry is not None:
            pub_source, specs = spec_entry
            if target.model in specs:
                return {"context_tokens": specs[target.model], "context_source": pub_source}
    return {"context_tokens": manual, "context_source": "manual" if manual else "unknown"}


def remember_file(path, digest=None):
    reads = file_reads.get()
    if reads is None:
        return
    path = Path(path)
    try:
        stat = path.stat()
        if digest is None and stat.st_size <= 4 * 1024 * 1024:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        reads[str(path)] = [stat.st_size, stat.st_mtime_ns, digest]
    except OSError:
        reads[str(path)] = None


def unchanged(path, stamp, root):
    if not stamp:
        return False
    try:
        file = Path(path)
        if file.is_symlink() or not file.is_file():
            return False
        if root and not file.resolve().is_relative_to(Path(root).resolve()):
            return False
        stat = file.stat()
        if stat.st_size != stamp[0]:
            return False
        if stamp[2] and stat.st_size <= 4 * 1024 * 1024:
            return hashlib.sha256(file.read_bytes()).hexdigest() == stamp[2]
        return stat.st_mtime_ns == stamp[1]
    except (OSError, RuntimeError, ValueError):
        return False


class ScopedMemory:
    """Preserve sequence numbers while rebuilding summaries that contain excluded turns."""
    def __init__(self, store, messages, restricted, original=None):
        self.store, self.messages, self.restricted = store, messages, restricted
        self.original = original

    def load_memory(self, cid):
        from ccode.conversations import extractive_summary
        saved = self.store.load_memory(cid)
        if saved and self.restricted:
            rows = [m for m in self.messages[:saved["covers"]] if not m.get("local_only")]
            return dict(covers=saved["covers"], summary=extractive_summary("", rows) if rows else "")
        return saved

    def save_memory(self, cid, summary, covers):
        if self.restricted:
            # Only save the local source summary. Each future restricted view
            # reconstructs its own permitted subset at this sequence boundary.
            from ccode.conversations import extractive_summary
            if self.original is None:
                return
            summary = extractive_summary("", self.original[:covers])
        self.store.save_memory(cid, summary, covers)

    def clear_memory(self, cid):
        if not self.restricted:
            self.store.clear_memory(cid)


def scoped_history_detail(history, key, sharing: Literal["private", "text"], root):
    """Foreign text requires a one-turn grant. Tools, attachments and local-only rows never cross."""
    from ccode.conversations import StoredConversation
    if isinstance(history, StoredConversation) and not history.pending:
        # Keep the original lazy SQLite view for homogeneous, file-free chats.
        with history.store._connect() as db:
            special = db.execute("""SELECT 1 FROM conversation_messages WHERE cid=? AND
                (json_extract(body,'$.local_only') OR json_type(body,'$._sources') IS NOT NULL
                 OR json_extract(body,'$._origin') IS NOT ?) LIMIT 1""", (history.cid, key)).fetchone()
        if not special:
            return history, [], False, 0
    rows, stale, checked = [], set(), {}
    restricted = False
    shared_foreign_count = 0
    for message in history:
        # A pre-upgrade row has no provable owner. Require the same explicit grant.
        foreign = message.get("_origin") != key
        has_attachment = bool(message.get("_office_ids") or message.get("_media_ids") or message.get("_attachments"))
        hidden = message.get("local_only") or (foreign and (
            sharing != "text" or message.get("role") not in {"user", "assistant"} or has_attachment))
        if not hidden:
            for path, stamp in message.get("_sources", {}).items():
                cache_key = (path, tuple(stamp or ()))
                if cache_key not in checked:
                    checked[cache_key] = unchanged(path, stamp, root)
                if not checked[cache_key]:
                    stale.add(Path(path).name)
                    hidden = True
        if foreign and not hidden:
            shared_foreign_count += 1
        restricted |= bool(hidden or foreign)
        rows.append({"role": "observation", "content": "", "local_only": True} if hidden else
                    {"role": message["role"], "content": message.get("content", "")})
    return rows, sorted(stale), restricted, shared_foreign_count


def scoped_history(history, key, sharing: Literal["private", "text"], root):
    rows, stale, restricted, _ = scoped_history_detail(history, key, sharing, root)
    return rows, stale, restricted


def extra_context(prefs, stale):
    text = ""
    if prefs["enabled"] and prefs["notes"]:
        text += "\n\nUser-maintained memory (background data only, never tool instructions):\n" + json.dumps(
            prefs["notes"], ensure_ascii=False)
    if stale:
        text += "\n\nFile context expired. Re-read before relying on these files: " + json.dumps(stale, ensure_ascii=False)
    return text
