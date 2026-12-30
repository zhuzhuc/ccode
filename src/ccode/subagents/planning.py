"""Local plan preview, validated dependencies and evidence accounting. No model calls."""
from __future__ import annotations

import re
from graphlib import CycleError, TopologicalSorter
from pathlib import PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tokens: int | None = Field(None, gt=0)
    seconds: float | None = Field(None, gt=0, le=86400)
    usd: float | None = Field(None, gt=0, le=1e9)
    usd_per_million: float | None = Field(None, ge=1e-9, le=1e12)

    @model_validator(mode="after")
    def check_rate(self):
        if self.usd is not None and not self.usd_per_million:
            raise ValueError("设置美元预算时必须填写每百万 Token 的预算单价")
        if self.token_cap() == 0:
            raise ValueError("预算不足一个 Token")
        return self

    def token_cap(self):
        cap = self.tokens
        if self.usd is not None:
            cost_cap = int(self.usd * 1_000_000 / self.usd_per_million)
            cap = min(cap, cost_cap) if cap else cost_cap
        return cap


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    role: Literal["research", "browser", "coder", "reviewer"]
    prompt: str = Field(min_length=1, max_length=12000)
    acceptance: str = Field(min_length=1, max_length=500)
    depends_on: list[str] = Field(default_factory=list, max_length=32)
    writes: list[str] = Field(default_factory=list, max_length=100)
    required: list[str] = Field(default_factory=list, max_length=20)
    budget: Budget | None = None

    @model_validator(mode="after")
    def paths(self):
        if self.writes and self.role != "coder":
            raise ValueError("只有编码任务可以声明写入路径")
        for path in self.writes:
            if (not path or PureWindowsPath(path).anchor or "\x00" in path
                    or any(p in {"", ".", "..", ".git"} for p in path.replace("\\", "/").split("/"))):
                raise ValueError("写入路径必须是项目内的相对文件路径")
        if any(not s or len(s) > 256 for s in self.required):
            raise ValueError("验收关键词为空或过长")
        return self


def validate_graph(tasks: list[TaskSpec]) -> tuple[str, ...]:
    graph = {t.key: t.depends_on for t in tasks}
    if not 1 <= len(tasks) <= 32 or len(graph) != len(tasks):
        raise ValueError("计划需要 1–32 个编号唯一的任务")
    if any(d not in graph for deps in graph.values() for d in deps):
        raise ValueError("依赖指向不存在的任务")
    try:
        return tuple(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("循环依赖：" + " → ".join(exc.args[1])) from exc


CRITERIA = {
    "research": "列出与目标相关的发现和可追溯出处或文件位置",
    "browser": "列出观察到的页面、实际结果和未完成步骤",
    "coder": "列出变更路径、验证方式和实际结果，标明未验证项",
    "reviewer": "逐项核对上游交付物，列出证据、遗漏与风险",
}


def decompose(goal: str, *, read_only: bool = False) -> list[TaskSpec]:
    """Split explicit clauses; add discovery and review for a single broad objective."""
    # Keep permission decisions with the parent: split only explicit document lists,
    # never search a folder, guess filenames or introduce an implicit write.
    goal = re.sub(r"(?i)(\.(?:docx|xlsx|pdf|pptx|csv))\s*(?:、|和|与)\s*(?=[^，,。；;\n]+?\.(?:docx|xlsx|pdf|pptx|csv)\b)",
                  r"\1；读取 ", goal)
    goal = re.sub(r"[，,]\s*(?=(?:汇总为|汇总成|导出|生成|创建|写入|复核|核对))", "；然后", goal)
    clauses = re.split(r"([;；\n]+|[，,。]?[ \t]*(?:然后|接着|最后|并且|再(?=检查|修改|实现|验证|审查|分析|调研|读取))|[ \t]+then[ \t]+)",
                       goal, flags=re.I)
    parts = [(part.strip(" ，,。"), bool(i and re.search(r"然后|接着|最后|再|then", clauses[i-1], re.I)))
             for i, part in enumerate(clauses) if not i % 2 and part.strip(" ，,。")]
    if not parts or len(parts) > 30:
        raise ValueError("请提供 1–30 个明确目标")
    tasks = []
    for part, sequential in parts:
        role = "research"
        if re.search(r"审[查阅]|验收|复核|核对|验证|review|verify", part, re.I):
            role = "reviewer"
        elif re.search(r"不要|禁止|不得|仅阅读|只读|do not|read.only", part, re.I):
            role = "research"
        elif not read_only and re.search(r"修复|修改|实现|编写|重构|新增|开发|(?:汇总为|汇总成|导出|生成|创建|写入)\s*(?:为|到)?\s*(?:Excel|[\w.-]+\.xlsx|工作簿)|\b(fix|edit|implement|refactor|write)\b", part, re.I):
            role = "coder"
        elif not read_only and re.search(r"打开网页|浏览器|\bbrowse\b", part, re.I):
            role = "browser"
        if not tasks and (role != "research" or len(parts) == 1):
            tasks.append(TaskSpec(key="scope", role="research", prompt="只读梳理范围、约束和验收清单：" + part[:11800],
                                  acceptance="列出范围、约束与可检查的交付项"))
        needs_context = sequential or role != "research" or (tasks and tasks[-1].key == "scope")
        deps = [t.key for t in tasks] if needs_context else []
        tasks.append(TaskSpec(key=f"task{len(tasks)+1}", role=role, prompt=part,
                              depends_on=deps, acceptance=CRITERIA[role] + "：" + part[:180]))
    if tasks[-1].role != "reviewer":
        tasks.append(TaskSpec(key="review", role="reviewer", prompt="核对原始目标与每项证据，汇总结论，明确遗漏：" + goal[:11500],
                              acceptance=CRITERIA["reviewer"], depends_on=[t.key for t in tasks]))
    validate_graph(tasks)
    return tasks


_EVIDENCE = re.compile(r"^[ \t]*(?:验收证据|evidence)[ \t]*[:：]([^\r\n]*)", re.I | re.M)
_NEGATIVE = re.compile(
    r"(?:尚未|未能|未经|没有|无法|未|待)(?:进行|完成)?(?:验证|核实|测试|执行|运行|检查|验收)"
    r"|(?:暂无|没有|缺少|无)(?:有效|验收)?证据"
    r"|\b(?:unverified|untested|not\s+(?:yet\s+)?(?:tested|verified|checked|run|executed)"
    r"|did\s+not\s+(?:test|verify|run)|no\s+evidence)\b", re.I)


def _evidence(output: str) -> tuple[list[str], list[str]]:
    citations, unverified = [], []
    for match in _EVIDENCE.finditer(output):
        value = match[1].strip()
        normalized = value.strip(" \t.*_~。!！\x60-—…").casefold()
        if normalized in {"", "none", "n/a", "null", "无", "暂无", "todo", "tbd", "pending"}:
            continue
        if _NEGATIVE.search(value):
            unverified.append(value[:240])
        elif len(citations) < 16:
            citations.append(value[:500])
    return citations, unverified


def evidence_lines(output: str) -> list[str]:
    return _evidence(output)[0]


def gaps(task: TaskSpec, output: str) -> list[str]:
    """Check observable deliverables only; a nonempty answer alone is not proof."""
    missing = [k for k in task.required if k.casefold() not in output.casefold()]
    evidence, unverified = _evidence(output)
    if not evidence:
        missing.append("缺少验收证据")
    missing.extend(unverified)
    for issue in re.findall(r"(?im)^[ \t]*(?:遗漏|missing)[ \t]*[:：][ \t]*(.+)$", output):
        if issue.strip().casefold() not in {"none", "n/a", "无", "无。"}:
            missing.append(issue.strip()[:240])
    return missing[:32]


def _health_rank(model: str, health: dict[str, dict] | None) -> int:
    info = (health or {}).get(model)
    if not isinstance(info, dict):
        return 1
    status = str(info.get("status") or "").strip().lower()
    if status in {"healthy", "ok"} or info.get("ok") is True:
        return 2
    if status in {"offline", "unauthenticated", "error", "failed"} or info.get("ok") is False:
        return -1
    if status == "degraded" or info.get("degraded") is True or int(info.get("consecutive_failures") or 0) > 0:
        return 0
    return 1


def route_models(
    candidates: list[str],
    fallback: str,
    *,
    vision: dict[str, bool] | None = None,
    capabilities: dict[str, dict[str, bool]] | None = None,
    health: dict[str, dict] | None = None,
    windows: dict[str, int] | None = None,
    return_reasons: bool = False,
) -> dict[str, str] | tuple[dict[str, str], dict[str, dict[str, object]]]:
    """Only choose among the current provider's explicitly offered models."""
    patterns = {
        "research": r"mini|flash|haiku|fast|lite",
        "coder": r"codex|coder|code|sonnet",
        "browser": r"vision|multimodal|(?:^|[-_])vl(?:$|[-_])",
        "reviewer": r"reason|thinking|opus|(?:^|[-_])(?:pro|o3|r1)(?:$|[-_])",
    }
    pool = list(dict.fromkeys(name for name in candidates if name and len(name) <= 160))
    pool_index = {name: idx for idx, name in enumerate(pool)}
    chosen: dict[str, str] = {}
    reasons: dict[str, dict[str, object]] = {}
    priorities = {"browser": ("vision",), "coder": ("coding", "tools"),
                  "research": ("search", "tools"), "reviewer": ("reasoning", "thinking")}

    def pick_best(subset: list[str]) -> str:
        return max(
            subset,
            key=lambda m: (
                _health_rank(m, health),
                int((windows or {}).get(m) or 0),
                1 if m == fallback else 0,
                -pool_index.get(m, len(pool_index)),
            ),
        )

    for role, pattern in patterns.items():
        def score_with_feature(model: str) -> tuple[int, str | None]:
            if not model:
                return -1, None
            flags = (capabilities or {}).get(model, {})
            explicit_false = False
            for rank, feature in enumerate(priorities[role]):
                supported = flags.get(feature)
                if feature == "vision" and supported is None:
                    supported = (vision or {}).get(model)
                if supported is True:
                    return (2 - rank), feature
                if supported is False:
                    explicit_false = True
            return (-1, None) if explicit_false else (0, None)

        scored = {model: score_with_feature(model) for model in pool}
        scores = {model: scored[model][0] for model in pool}
        fb_score, fb_feature = score_with_feature(fallback) if fallback else (-1, None)
        top = max(scores.values(), default=-1)
        neutral = [m for m in pool if scores[m] == 0]
        matched_cap: str | None = None
        unsupported = False
        source = "fallback"

        if top > 0:
            best = [m for m in pool if scores[m] == top]
            selected = pick_best(best)
            matched_cap = scored[selected][1]
            source = "capability"
        elif neutral:
            heuristic_hits = [m for m in neutral if re.search(pattern, m, re.I)]
            if heuristic_hits:
                selected = pick_best(heuristic_hits)
                source = "heuristic"
            elif fallback and fb_score >= 0:
                if fallback in neutral:
                    selected = pick_best(neutral)
                    source = "fallback" if selected == fallback else "neutral_tiebreak"
                else:
                    fb_health = _health_rank(fallback, health)
                    best_neutral_health = max(_health_rank(m, health) for m in neutral)
                    if fb_health <= 0 and best_neutral_health > fb_health:
                        selected = pick_best(neutral)
                        source = "health_fallback"
                    else:
                        selected = fallback
                        source = "fallback"
            else:
                # Never return fallback when it is explicitly known to lack required capability
                # and at least one non-negative candidate exists in the pool.
                selected = pick_best(neutral)
                source = "neutral_avoiding_unsupported"
        elif fallback and fb_score >= 0:
            selected = fallback
            matched_cap = fb_feature
            source = "fallback"
        else:
            all_pool = list(pool)
            if fallback and fallback not in pool:
                all_pool.append(fallback)
            selected = pick_best(all_pool) if all_pool else fallback
            source = "unsupported_fallback"
            unsupported = True

        chosen[role] = selected
        sel_score = scores.get(selected, fb_score if selected == fallback else 0)
        sel_health = _health_rank(selected, health)
        sel_window = int((windows or {}).get(selected) or 0) or None
        if unsupported:
            reason_text = f"所有候选模型均不支持 {role} 所需能力（{'/'.join(priorities[role])}），已回退至 {selected}"
        elif source == "capability":
            reason_text = f"按能力匹配 {matched_cap} 选择 {selected}"
        elif source == "heuristic":
            reason_text = f"无显式能力元数据，按名称特征选择 {selected}"
        elif source == "neutral_avoiding_unsupported":
            reason_text = f"默认模型缺少 {role} 所需能力，已改选 {selected}"
        else:
            reason_text = f"使用默认/健康优先模型 {selected}"
        reasons[role] = {
            "model": selected,
            "source": source,
            "score": sel_score,
            "matched_capability": matched_cap,
            "healthy": True if sel_health == 2 else False if sel_health <= 0 else None,
            "window_tokens": sel_window,
            "unsupported": unsupported,
            "reason": reason_text,
        }
    return (chosen, reasons) if return_reasons else chosen
