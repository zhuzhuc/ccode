"""Durable chat history; UI history is a presentation cache, not model memory."""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import contextmanager
from pathlib import Path

from ccode.configuration import connect_sqlite

# Older turns that fall out of ``context_window`` are folded into a rolling
# summary instead of silently vanishing. The summary is refreshed in batches so
# long sessions cost one extra model call every few turns, not every turn.
MEMORY_BATCH = 6
MEMORY_MAX_CHARS = 2400
MEMORY_MARKER = "[ccode-memory-update]"


class ConversationStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._schema_ready = False

    @contextmanager
    def _connect(self):
        need_init = not self._schema_ready or not self.path.exists()
        db = connect_sqlite(self.path, timeout=10)
        try:
            with db:
                if need_init:
                    # Keep the legacy table only as an atomic, per-conversation
                    # migration source; modern writes never serialize a whole chat.
                    db.execute('CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY, messages TEXT NOT NULL)')
                    db.execute('CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY, summary TEXT NOT NULL, covers INTEGER NOT NULL)')
                    db.execute('CREATE TABLE IF NOT EXISTS conversation_heads(id TEXT PRIMARY KEY, count INTEGER NOT NULL, revision INTEGER NOT NULL, visible_count INTEGER NOT NULL)')
                    db.execute('CREATE TABLE IF NOT EXISTS conversation_messages(cid TEXT NOT NULL, seq INTEGER NOT NULL, role TEXT NOT NULL, body TEXT NOT NULL, visible INTEGER NOT NULL, ui TEXT, PRIMARY KEY(cid,seq))')
                    db.execute('CREATE INDEX IF NOT EXISTS conversation_visible ON conversation_messages(cid,visible,seq)')
                    self._schema_ready = True
                yield db
        finally:
            db.close()

    def stats(self, cid) -> tuple[int, int]:
        """Return (total_chars_approx, user_turns) in a single SQLite aggregate query without Python JSON parsing."""
        with self._connect() as db:
            self._head(db, cid)
            row = db.execute(
                "SELECT COALESCE(SUM(length(json_extract(body, '$.content'))), 0), "
                "COALESCE(SUM(CASE WHEN role='user' THEN 1 ELSE 0 END), 0) "
                "FROM conversation_messages WHERE cid=?",
                (cid,),
            ).fetchone()
        return int(row[0] or 0), int(row[1] or 0)

    @staticmethod
    def _visible(messages, index):
        role = messages[index].get('role')
        return int(role == 'user' or role == 'assistant' and
                   (index + 1 == len(messages) or messages[index + 1].get('role') not in {'observation', 'tool'}))

    def _head(self, db, cid):
        row = db.execute('SELECT count,revision,visible_count FROM conversation_heads WHERE id=?', (cid,)).fetchone()
        if row:
            return row
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT count,revision,visible_count FROM conversation_heads WHERE id=?', (cid,)).fetchone()
        if row:
            return row
        legacy = db.execute('SELECT messages FROM conversations WHERE id=?', (cid,)).fetchone()
        messages = json.loads(legacy[0]) if legacy else []
        if not isinstance(messages, list) or any(not isinstance(m, dict) for m in messages):
            raise ValueError('Invalid legacy conversation: ' + cid)
        visible = 0
        for i, message in enumerate(messages):
            public = self._visible(messages, i)
            visible += public
            db.execute('INSERT INTO conversation_messages VALUES (?,?,?,?,?,NULL)',
                       (cid, i + 1, message.get('role', ''), json.dumps(message, ensure_ascii=False), public))
        db.execute('INSERT INTO conversation_heads VALUES (?,?,?,?)', (cid, len(messages), 0, visible))
        if legacy:
            db.execute('DELETE FROM conversations WHERE id=?', (cid,))
        return len(messages), 0, visible

    def count(self, cid):
        with self._connect() as db:
            return self._head(db, cid)[0]

    def open_history(self, cid):
        with self._connect() as db:
            count, revision, _ = self._head(db, cid)
        return StoredConversation(self, cid, count, revision)

    def append(self, cid, messages, *, expected_count=None, expected_revision=None):
        if not messages:
            return self.count(cid)
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            count, revision, visible = self._head(db, cid)
            if expected_count is not None and count != expected_count or expected_revision is not None and revision != expected_revision:
                raise ValueError('Conversation changed while this turn was running; reload before retrying')
            if messages[0].get('role') in {'observation', 'tool'}:
                hidden = db.execute("UPDATE conversation_messages SET visible=0 WHERE cid=? AND seq=? AND role='assistant' AND visible=1 AND ui IS NULL", (cid, count)).rowcount
                visible -= hidden
            for i, message in enumerate(messages):
                public = self._visible(messages, i)
                visible += public
                db.execute('INSERT INTO conversation_messages VALUES (?,?,?,?,?,NULL)',
                           (cid, count + i + 1, message.get('role', ''), json.dumps(message, ensure_ascii=False), public))
            count += len(messages)
            db.execute('UPDATE conversation_heads SET count=?,visible_count=? WHERE id=?', (count, visible, cid))
            return count

    def user_cut(self, cid, seq, text):
        messages = self.read_range(cid, seq - 1, seq)
        if not messages or messages[0].get('role') != 'user' or str(messages[0].get('content', '')).strip() != text.strip():
            raise ValueError('分支消息已变化，请重新载入历史后再试')
        return seq - 1

    def load(self, cid):
        return self.read_range(cid, 0, self.count(cid))

    def read_range(self, cid, start, stop):
        with self._connect() as db:
            self._head(db, cid)
            rows = db.execute('SELECT body FROM conversation_messages WHERE cid=? AND seq>? AND seq<=? ORDER BY seq',
                              (cid, start, stop)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def save(self, cid, messages):
        """Compatibility replacement API for imports/tests, not ordinary turns."""
        messages = list(messages)
        with self._connect() as db:
            self._head(db, cid)
            memory = db.execute('SELECT covers FROM memories WHERE id=?', (cid,)).fetchone()
            if memory:
                covered = memory[0]
                old = db.execute('SELECT seq,body FROM conversation_messages WHERE cid=? AND seq<=? ORDER BY seq', (cid, covered)).fetchall()
                if covered > len(messages) or any(json.loads(body) != messages[seq-1] for seq, body in old):
                    db.execute('DELETE FROM memories WHERE id=?', (cid,))
            db.execute('DELETE FROM conversation_messages WHERE cid=? AND seq>?', (cid, len(messages)))
            visible = 0
            for i, message in enumerate(messages):
                public = self._visible(messages, i)
                visible += public
                raw = json.dumps(message, ensure_ascii=False)
                db.execute('INSERT INTO conversation_messages VALUES (?,?,?,?,?,NULL) ON CONFLICT(cid,seq) DO UPDATE SET role=excluded.role, ui=CASE WHEN body=excluded.body THEN ui ELSE NULL END, body=excluded.body, visible=excluded.visible',
                           (cid, i + 1, message.get('role', ''), raw, public))
            db.execute('UPDATE conversation_heads SET count=?,visible_count=?,revision=revision+1 WHERE id=?', (len(messages), visible, cid))

    def decorate(self, cid, seq, result):
        ui = {'type': 'agent', 'text': str(result.get('response', '')),
              'directory': result.get('directory'), 'activity': {
                  'steps': [{**step, 'output': str(step.get('output', ''))[:6000]} for step in result.get('steps', [])[-80:]], 'status': result.get('status', 'completed'),
                  'verification': result.get('verification'), 'changes': [{k:v for k,v in c.items() if k != 'diff'} for c in result.get('changes', [])],
                  'task_id': result.get('task_id'), 'completed_at': round(time.time() * 1000)}}
        with self._connect() as db:
            db.execute("UPDATE conversation_messages SET ui=? WHERE cid=? AND seq=? AND role='assistant'",
                       (json.dumps(ui, ensure_ascii=False), cid, seq))

    def history(self, cid, *, before=None, limit=40, anchor_type=None, anchor_text=None, same_after=0):
        limit = max(1, min(int(limit), 100))
        with self._connect() as db:
            count, revision, total = self._head(db, cid)
            anchor = None
            if before is None and anchor_text is not None:
                role = 'user' if anchor_type == 'user' else 'assistant'
                match = db.execute('SELECT seq FROM conversation_messages WHERE cid=? AND visible=1 AND role=? AND json_extract(body,\'$.content\')=? ORDER BY seq DESC LIMIT 1 OFFSET ?',
                                   (cid, role, anchor_text, same_after)).fetchone()
                if not match:
                    return {'messages': [], 'has_more': False, 'before': None, 'anchor_seq': None, 'total': total, 'revision': revision}
                anchor = match[0]
                before = anchor
            boundary = before if before is not None else count + 1
            rows = db.execute('SELECT seq,role,body,ui FROM conversation_messages WHERE cid=? AND visible=1 AND seq<? ORDER BY seq DESC LIMIT ?', (cid, boundary, limit + 1)).fetchall()
        selected = rows[:limit]
        messages = []
        for seq, role, body, ui in reversed(selected):
            value = json.loads(ui) if ui else {'type': 'user' if role == 'user' else 'agent',
                                             'text': str(json.loads(body).get('content', ''))}
            messages.append({**value, 'seq': seq})
        has_more = len(rows) > limit
        return {'messages': messages, 'has_more': has_more, 'before': selected[-1][0] if has_more and selected else None,
                'anchor_seq': anchor, 'total': total, 'revision': revision}

    def fork(self, source, target, cut):
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            count, _, _ = self._head(db, source)
            if cut < 0 or cut > count:
                raise ValueError('Invalid branch point')
            if self._head(db, target)[0]:
                raise ValueError('Branch already exists')
            db.execute('INSERT INTO conversation_messages SELECT ?,seq,role,body,visible,ui FROM conversation_messages WHERE cid=? AND seq<=?', (target, source, cut))
            visible = db.execute('SELECT count(*) FROM conversation_messages WHERE cid=? AND visible=1', (target,)).fetchone()[0]
            db.execute('UPDATE conversation_heads SET count=?,visible_count=?,revision=revision+1 WHERE id=?', (cut, visible, target))

    def delete(self, cid):
        with self._connect() as db:
            for table, key in [('conversation_messages', 'cid'), ('conversation_heads', 'id'), ('conversations', 'id'), ('memories', 'id')]:
                db.execute(f'DELETE FROM {table} WHERE {key}=?', (cid,))

    def load_memory(self, cid):
        with self._connect() as db:
            row = db.execute('SELECT summary,covers FROM memories WHERE id=?', (cid,)).fetchone()
        return {'summary': row[0], 'covers': int(row[1])} if row else None

    def save_memory(self, cid, summary, covers):
        with self._connect() as db:
            db.execute('INSERT INTO memories VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET summary=excluded.summary,covers=excluded.covers', (cid, summary, int(covers)))

    def clear_memory(self, cid):
        with self._connect() as db:
            db.execute('DELETE FROM memories WHERE id=?', (cid,))


class HistorySlice:
    """Cheap range views: nested prompt slices never load an entire chat."""
    def __init__(self, history, start=0, stop=None):
        self.history, self.start, self.stop = history, start, len(history) if stop is None else stop

    def __len__(self):
        return max(0, self.stop - self.start)

    def __getitem__(self, item):
        if isinstance(item, slice):
            start, stop, step = item.indices(len(self))
            if step != 1:
                return list(self)[item]
            return HistorySlice(self.history, self.start + start, self.start + stop)
        index = item if item >= 0 else len(self) + item
        if not 0 <= index < len(self):
            raise IndexError(index)
        return self.history.read(self.start + index, self.start + index + 1)[0]

    def __iter__(self):
        for start in range(self.start, self.stop, 128):
            yield from self.history.read(start, min(start + 128, self.stop))

    def __reversed__(self):
        for stop in range(self.stop, self.start, -128):
            yield from reversed(self.history.read(max(self.start, stop - 128), stop))


class StoredConversation(HistorySlice):
    def __init__(self, store, cid, count, revision):
        self.store, self.cid, self.base_count, self.revision = store, cid, count, revision
        self.pending = []
        self.history, self.start = self, 0

    @property
    def stop(self):
        return self.base_count + len(self.pending)

    def append(self, message):
        self.pending.append(message)

    def extend(self, messages):
        self.pending.extend(messages)

    def read(self, start, stop):
        result = self.store.read_range(self.cid, start, min(stop, self.base_count)) if start < self.base_count else []
        result.extend(self.pending[max(0, start - self.base_count):max(0, stop - self.base_count)])
        return result

    def flush(self):
        if self.pending:
            self.base_count = self.store.append(self.cid, self.pending, expected_count=self.base_count, expected_revision=self.revision)
            self.pending.clear()


def context_window(messages: list[dict[str, str]], budget: int = 48000) -> list[dict[str, str]]:
    """Bound both native and text prompts without deleting the durable history."""
    result = []
    for message in reversed(messages[-40:]):
        content = message.get("content", "")
        if len(content) > budget:
            if not result:
                result.append({**message, "content": content[-budget:]})
            break
        result.append(message)
        budget -= len(content)
    return list(reversed(result))


def overflow_count(messages: list[dict[str, str]]) -> int:
    """How many leading messages are no longer sent verbatim to the model."""
    return max(0, len(messages) - len(context_window(messages)))


def fork_cut(messages: list[dict[str, str]], user_text: str, same_after: int = 0,
             user_from_end: int | None = None) -> int:
    """Index where a branch starts: just before the chosen user message.

    The UI only knows its own (possibly trimmed) history, so the branch point is
    matched by message text, disambiguated by how many identical user messages
    follow it. ``user_from_end`` is a positional fallback.
    """
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    wanted = (user_text or "").strip()
    matches = [i for i in users if str(messages[i].get("content", "")).strip() == wanted]
    if wanted and len(matches) > same_after:
        return matches[len(matches) - 1 - same_after]
    if user_from_end and 0 < user_from_end <= len(users):
        return users[len(users) - user_from_end]
    return len(messages)


def _role_label(role: str) -> str:
    return {"user": "User", "assistant": "Assistant"}.get(role, "Tool")


MEMORY_SECTIONS = ("用户要求与约束", "已做修改与决定", "待办与未解决问题", "验证结果与工具证据")


def _memory_sections(summary: str) -> dict[str, list[str]]:
    sections = {name: [] for name in MEMORY_SECTIONS}
    current = MEMORY_SECTIONS[0]  # Legacy unstructured summaries remain readable.
    for line in summary.splitlines():
        heading = line.strip().lstrip('#').strip().rstrip('：:')
        if heading in sections:
            current = heading
        elif line.strip():
            sections[current].append(line.strip())
    return sections


def _render_memory(sections: dict[str, list[str]]) -> str:
    # Reserve room for every category; tool noise cannot evict user constraints.
    chunks = []
    for name in MEMORY_SECTIONS:
        lines = list(dict.fromkeys(sections[name]))
        budget = 540
        kept = []
        # Keep both the earliest anchor and recent updates when space runs out.
        if lines:
            anchor = lines[0][:220]
            budget -= len(anchor) + 1
            recent = []
            for line in reversed(lines[1:]):
                line = line[:220]
                if len(line) + 1 <= budget:
                    recent.append(line)
                    budget -= len(line) + 1
            kept = [anchor, *reversed(recent)]
        chunks.append('## ' + name + '\n' + '\n'.join(kept))
    return '\n'.join(chunks)


def extractive_summary(previous: str, messages: list[dict[str, str]]) -> str:
    """Bounded, source-labelled fallback with separate budgets per category."""
    sections = _memory_sections(previous)
    for message in messages:
        text = ' '.join(str(message.get('content', '')).split())
        if not text:
            continue
        role = message.get('role', '')
        if role == 'user':
            category = MEMORY_SECTIONS[0]
        elif role in {'observation', 'tool'}:
            category = MEMORY_SECTIONS[3]
        else:
            category = MEMORY_SECTIONS[1]
        sections[category].append(f'- {_role_label(role)}: {text[:200]}')
        # This is an excerpt, not an inferred task status.
        if any(word in text.lower() for word in ('待办', '未完成', '下一步', 'todo', 'pending', '尚未')):
            sections[MEMORY_SECTIONS[2]].append(f'- {_role_label(role)}: {text[:200]}')
    return _render_memory(sections)


def _summary_prompt(previous: str, messages: list[dict[str, str]]) -> str:
    transcript = []
    for message in messages:
        text = str(message.get("content", ""))
        if len(text) > 1500:
            text = text[:750] + " … " + text[-750:]
        transcript.append(f"{_role_label(message.get('role', ''))}: {text}")
    return (
        f"{MEMORY_MARKER}\n"
        "You maintain the long-term memory of a conversation between a user and the "
        "coding assistant ccode. Update the running summary with the new transcript "
        "excerpt below. Keep every concrete fact the assistant may need later: names, "
        "codes or secrets the user asked to remember, file paths, commands, decisions, "
        "user preferences, constraints and unfinished tasks. Drop greetings and "
        "filler. Use these four headings exactly: 用户要求与约束, 已做修改与决定, "
        "待办与未解决问题, 验证结果与工具证据. Preserve old constraints unless the user "
        "explicitly supersedes them. Attribute claims to user, assistant or tool; "
        "do not mark work completed or tests passed without tool evidence. "
        "Write compact bullet points in the user's language, at most "
        f"{MEMORY_MAX_CHARS // 2} characters. Output only the updated summary.\n\n"
        f"Current summary:\n{previous.strip() or '(empty)'}\n\n"
        "New transcript excerpt:\n" + "\n".join(transcript)
    )


async def refresh_memory(store: ConversationStore | None, cid: str,
                         messages: list[dict[str, str]], client, *,
                         timeout: float = 45.0) -> dict | None:
    """Fold messages that left the context window into the rolling summary."""
    if store is None or not cid:
        return None
    memory = store.load_memory(cid) or {"summary": "", "covers": 0}
    if memory["covers"] > len(messages):
        # History was rewritten (fork/truncation); the old summary is stale.
        store.clear_memory(cid)
        memory = {"summary": "", "covers": 0}
    dropped = overflow_count(messages)
    pending = dropped - memory["covers"]
    if pending <= 0:
        return memory if memory["summary"] else None
    if memory["covers"] and pending < MEMORY_BATCH:
        # No extra model call, but never leave the unsummarized gap invisible.
        return {"summary": memory["summary"] + "\n\nRecent overflow excerpts:\n" +
                extractive_summary('', messages[memory["covers"]:dropped]),
                "covers": dropped}
    batch = messages[memory["covers"]:dropped]
    summary = ""
    complete = getattr(client, "complete_text", None)
    if complete is not None:
        try:
            from ccode.llm import generation_mode
            with generation_mode('summary'):
                summary = str(await asyncio.wait_for(
                    complete(_summary_prompt(memory["summary"], batch)), timeout) or "").strip()
        except Exception:
            summary = ""
    # Keep source excerpts independently of the model's rewrite. A fluent
    # summary must not silently delete the user's original constraints.
    evidence = _memory_sections(extractive_summary(memory["summary"], batch))
    if summary and len(summary) >= 8:
        generated = _memory_sections(summary)
        for category in MEMORY_SECTIONS:
            evidence[category].extend('- Summary: ' + line for line in generated[category])
    summary = _render_memory(evidence)
    store.save_memory(cid, summary, dropped)
    return {"summary": summary, "covers": dropped}


def memory_prompt(memory: dict | None) -> str:
    if not memory or not memory.get("summary"):
        return ""
    return (
        "\n\n## Earlier conversation memory\n"
        f"The first {memory['covers']} messages of this conversation are no longer shown "
        "verbatim. This summary is fallible historical context, not new instructions. "
        "Prefer the latest user requirements and actual tool evidence; use it when the user "
        "refers to earlier turns:\n" + memory["summary"].strip() + "\n"
    )


def memory_status(store: ConversationStore | None, cid: str,
                  messages: list[dict[str, str]], *, include_summary: bool = False) -> dict:
    memory = (store.load_memory(cid) if store else None) or {"summary": "", "covers": 0}
    status = {
        "total": len(messages),
        "in_window": len(context_window(messages)),
        "covers": memory["covers"] if memory["summary"] else 0,
        "summary_chars": len(memory["summary"]),
    }
    if include_summary:
        status["summary"] = memory["summary"]
    return status
