"""MC-12: Natural-language multi-window parallel task decomposition & cluster orchestration.

Detects prompts requesting simultaneous desktop work across 2+ distinct apps/windows
(e.g. "同时在 Chrome 查资料、在 TextEdit 写总结" or "in Chrome search Q4 and in Notes draft summary"),
spawns isolated parallel CursorWorkers via ComputerWorkerPool, and aggregates results.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Callable

from .adapter import _APP_CATALOG, WindowInfo, resolve_app_spec, window_matches_app
from .worker_pool import ComputerWorkerPool, CursorWorker

_PARALLEL_HINT_RE = re.compile(
    r"(?:同时|并行|分别|一起|一边.+一边|多鼠标|多窗口|鼠标集群|simultaneous(?:ly)?|in\s+parallel|at\s+the\s+same\s+time)",
    re.IGNORECASE,
)

_SEQUENTIAL_TRANSFER_RE = re.compile(
    r"(?:切换到|切到|再切|粘贴到|复制到|然后(?:打开|切|粘贴|输入)|switch\s+to|then\s+(?:open|switch|paste|type))",
    re.IGNORECASE,
)

_CLAUSE_SPLIT_RE = re.compile(
    r"(?:\s*(?:[；;。！？!?\n]|、|，|,)\s*|\s+(?:并且|以及|同时|还有|另外|and\s+(?:also\s+)?|while\s+)\s*|(?:并且|以及|一边|另一边))",
    re.IGNORECASE,
)

_CODE_FILE_RE = re.compile(
    r"(?:^|[\s`'\"(])[\w./\\-]+\.(?:py|js|mjs|ts|tsx|jsx|rs|swift|json|yaml|yml|toml|md|css|html|sh|sql)(?:$|[\s`'\"),。；])",
    re.IGNORECASE,
)

_DESKTOP_ACTION_RE = re.compile(
    r"(?:打开|启动|截图|截屏|查看|点击|输入|搜索|查找|整理|核对|记录|写|复制|粘贴|滚动|播放|发送|对比|填写|"
    r"open|launch|click|type|search|find|check|write|draft|copy|paste|scroll|compare|fill|screenshot|capture)",
    re.IGNORECASE,
)

# Precompile sorted alias patterns (longest first) from the official desktop app catalog.
_CATALOG_ALIASES: list[tuple[str, dict[str, Any]]] = []
for _entry in _APP_CATALOG:
    _names = set(_entry.get("aliases", ())) | {_entry["label"].lower()}
    if _entry.get("mac_app"):
        _names.add(str(_entry["mac_app"]).lower())
    for _alias in _names:
        _clean = str(_alias or "").strip().lower()
        if len(_clean) >= 2:
            _CATALOG_ALIASES.append((_clean, _entry))
_CATALOG_ALIASES.sort(key=lambda item: -len(item[0]))


def _find_app_in_clause(clause: str, available_windows: list[WindowInfo]) -> tuple[str, int]:
    """Identify a catalogued desktop app or open window mentioned in `clause`.

    Returns `(app_label, matched_hwnd)` or `("", 0)` if none matched.
    """
    low = (clause or "").strip().lower()
    if not low:
        return "", 0

    # 1. Check currently open windows by title or app name first (allows targeting distinct windows!)
    for win in available_windows:
        if not win.hwnd or not win.app:
            continue
        title_l = (win.title or "").strip().lower()
        app_l = win.app.strip().lower().removesuffix(".exe")
        if len(title_l) >= 3 and title_l in low:
            return win.app, int(win.hwnd)
        if len(app_l) >= 3 and _contains_token(low, app_l):
            return win.app, int(win.hwnd)

    # 2. Match against official desktop app catalog (never invents uncatalogued apps from arbitrary words)
    for alias, entry in _CATALOG_ALIASES:
        if _contains_token(low, alias):
            spec = resolve_app_spec(entry["label"])
            matched_hwnd = 0
            for win in available_windows:
                if window_matches_app(win, spec):
                    matched_hwnd = int(win.hwnd)
                    break
            return str(spec.get("label") or entry["label"]), matched_hwnd

    return "", 0


def _contains_token(haystack: str, needle: str) -> bool:
    if not needle:
        return False
    # CJK aliases can appear without word boundaries; ASCII aliases require word boundaries
    if needle.isascii():
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", haystack, re.IGNORECASE))
    return needle in haystack


def detect_parallel_desktop_tasks(
    prompt: str,
    available_windows: list[WindowInfo] | Callable[[], list[WindowInfo]] | None = None,
    *,
    max_tasks: int = 6,
) -> list[dict[str, Any]]:
    """Split a natural-language multi-window desktop instruction into parallel CursorWorker tasks.

    Returns an empty list unless at least 2 distinct desktop apps/windows with actionable goals
    are identified, so single-window Computer Use and coding prompts remain completely unaffected.
    """
    raw = (prompt or "").strip()
    if not raw or len(raw) < 6:
        return []
    explicit_computer = bool(re.match(r"^@(?:computer|电脑操控)\b", raw, re.IGNORECASE))
    cleaned = re.sub(r"^@(?:computer|电脑操控)\s*", "", raw, flags=re.IGNORECASE).strip()
    if not cleaned:
        return []

    has_parallel_hint = bool(_PARALLEL_HINT_RE.search(cleaned))
    # Never split sequential cross-window transfers (e.g. "复制 A 切换到 B 粘贴") unless explicitly marked parallel
    if _SEQUENTIAL_TRANSFER_RE.search(cleaned) and not has_parallel_hint:
        return []
    # Avoid false positives on code/file editing prompts unless explicitly mentioning @computer + parallel
    if _CODE_FILE_RE.search(cleaned) and not (explicit_computer and has_parallel_hint):
        return []
    if not _DESKTOP_ACTION_RE.search(cleaned) and not explicit_computer:
        return []

    # Split into candidate clauses; also split "在 X ... 在 Y ..." or "in X ... in Y ..." patterns
    pre_split = re.sub(r"(?<=[^\s，,、；;])\s+(?=(?:在|用|打开|去|in\s+|on\s+|open\s+))", "；", cleaned, flags=re.IGNORECASE)
    # Also split compact Chinese "在Chrome查资料在TextEdit写总结"
    pre_split = re.sub(r"(?<=[\u4e00-\u9fffA-Za-z0-9])(?=在[\u4e00-\u9fffA-Za-z])", "；", pre_split)
    raw_clauses = [c.strip(" ，,、；;。！？!?") for c in _CLAUSE_SPLIT_RE.split(pre_split) if c and c.strip(" ，,、；;。！？!?")]
    # Also support "同时打开 Chrome 和 TextEdit 并截图" where two apps appear in one clause with parallel hint
    if len(raw_clauses) == 1 and has_parallel_hint:
        single = raw_clauses[0]
        parts = re.split(r"\s*(?:和|与|及|跟|\band\b|\+)\s*", single, flags=re.IGNORECASE)
        if len(parts) >= 2:
            raw_clauses = [p.strip() for p in parts if p.strip()]

    # Single-clause requests cannot spawn a cluster. Avoid an OS window
    # enumeration (and its associated permission checks) for these requests.
    if len(raw_clauses) < 2:
        return []
    wins = list((available_windows() if callable(available_windows) else available_windows) or [])

    tasks: list[dict[str, Any]] = []
    seen_targets: set[tuple[str, int]] = set()
    used_hwnds: set[int] = set()

    for clause in raw_clauses:
        app_name, hwnd = _find_app_in_clause(clause, wins)
        if not app_name:
            continue
        # If multiple open windows exist for the same app, assign next unused hwnd when title matched
        if hwnd and hwnd in used_hwnds:
            continue
        key = (app_name.lower(), hwnd)
        if any(k[0] == key[0] and (hwnd == 0 or k[1] == hwnd) for k in seen_targets):
            continue
        seen_targets.add(key)
        if hwnd:
            used_hwnds.add(hwnd)
        goal_text = clause if len(clause) >= 4 else cleaned
        short_goal = goal_text[:24] + ("…" if len(goal_text) > 24 else "")
        tasks.append({
            "app": app_name,
            "hwnd": hwnd,
            "goal": goal_text,
            "label": f"{app_name} · {short_goal}",
        })
        if len(tasks) >= max(2, int(max_tasks)):
            break

    # Require explicit parallel cue OR >= 2 distinct clauses with independent actions
    if len(tasks) < 2:
        return []
    if not has_parallel_hint and len(raw_clauses) < 2:
        return []
    return tasks


async def run_parallel_cluster_task(
    pool: ComputerWorkerPool,
    tasks: list[dict[str, Any]],
    *,
    provider: str = "openai",
    model: str = "gpt-4o",
    api_key: str = "",
    base_url: str = "",
    ollama_url: str = "",
    computer_images: bool = False,
    planner_factory: Callable[..., Any] | None = None,
    on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
    wait: bool = True,
    parent_cid: str = "",
) -> dict[str, Any]:
    """Spawn parallel CursorWorkers for each task, optionally wait for all to complete, and aggregate a report."""
    if not tasks:
        raise ValueError("并行任务列表不能为空。")

    started = time.monotonic()
    spawned: list[CursorWorker] = []
    errors: list[dict[str, Any]] = []

    for item in tasks:
        try:
            w = pool.spawn(
                goal=str(item.get("goal") or "").strip(),
                hwnd=int(item.get("hwnd") or 0),
                app=str(item.get("app") or "").strip(),
                provider=str(item.get("provider") or provider),
                model=str(item.get("model") or model),
                api_key=str(item.get("api_key") or api_key),
                base_url=str(item.get("base_url") or base_url),
                ollama_url=str(item.get("ollama_url") or ollama_url),
                computer_images=bool(item.get("computer_images", computer_images)),
                label=str(item.get("label") or ""),
                planner_factory=planner_factory,
                parent_cid=parent_cid,
            )
            spawned.append(w)
        except Exception as exc:
            errors.append({"app": item.get("app") or "", "goal": item.get("goal") or "", "error": str(exc)})

    if on_event:
        names = "、".join(w.label for w in spawned)
        on_event(
            "cluster_spawn",
            f"已同时启动 {len(spawned)} 路并行鼠标集群：{names}",
            {"worker_ids": [w.worker_id for w in spawned], "spawn_errors": errors},
        )

    if not wait:
        return {
            "ok": bool(spawned),
            "spawned": len(spawned),
            "workers": [w.to_dict(pool.ctrl) for w in spawned],
            "errors": errors,
        }

    # Wait for all spawned worker tasks to complete; cancel cleanly if caller cancels
    coros = [w.task for w in spawned if w.task is not None]
    try:
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)
    except asyncio.CancelledError:
        for w in spawned:
            try:
                pool.control(w.worker_id, "stop")
            except Exception:
                pass
        raise

    duration_ms = round((time.monotonic() - started) * 1000)
    results = [w.to_dict(pool.ctrl, include_steps=False) for w in spawned]
    completed_count = sum(1 for r in results if r["status"] == "completed")
    failed_count = len(results) - completed_count + len(errors)

    lines = [
        f"### 多鼠标集群并行任务汇总（{completed_count}/{len(results) + len(errors)} 完成 · 总耗时 {duration_ms} ms）",
        "",
    ]
    for r in results:
        icon = "✅" if r["status"] == "completed" else ("⏹" if r["status"] == "stopped" else "⚠️")
        target = r.get("target_app") or f"hwnd#{r.get('target_hwnd')}"
        outcome = (r.get("reply") or r.get("error") or r.get("summary") or r["status"]).strip()
        lines.append(
            f"- {icon} **{r['label']}**（`{target}` · {r.get('step_count', 0)} 步 · {r.get('duration_ms', 0)} ms）：{outcome[:240]}"
        )
    for err in errors:
        lines.append(f"- ⚠️ **{err['app'] or 'Worker'}**（启动失败）：{err['error']}")

    summary_md = "\n".join(lines)
    if on_event:
        on_event(
            "cluster_done",
            f"多鼠标集群并行执行结束：{completed_count} 路完成，{failed_count} 路未完成（{duration_ms} ms）",
            {"completed": completed_count, "failed": failed_count, "duration_ms": duration_ms},
        )

    return {
        "ok": failed_count == 0 and completed_count > 0,
        "completed": completed_count,
        "failed": failed_count,
        "duration_ms": duration_ms,
        "workers": results,
        "errors": errors,
        "summary": summary_md,
    }
