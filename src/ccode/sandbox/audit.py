"""S08 SQLite Sandbox Audit Log with sensitive redaction & S09 Pre-Write File Backup/Restore."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ccode.configuration import connect_sqlite, replace_file_atomic

# ─── S08: Sensitive Data Redaction ───────────────────────────────────────────

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # PEM private keys
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    # Authorization / Cookie headers
    (
        re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"',;]+"),
        r"\1[REDACTED_TOKEN]",
    ),
    (
        re.compile(r"(?i)((?:x-api-key|x-ccode-token|cookie|set-cookie)\s*[:=]\s*)[^\r\n;]+"),
        r"\1[REDACTED]",
    ),
    # Well-known API / OAuth key prefixes
    (
        re.compile(r"\b(?:sk-ant-[A-Za-z0-9_\-]{8,}|sk-proj-[A-Za-z0-9_\-]{8,}|sk-[A-Za-z0-9_\-]{12,})\b"),
        "[REDACTED_API_KEY]",
    ),
    (
        re.compile(r"\b(?:AIza[0-9A-Za-z_\-]{20,}|gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})\b"),
        "[REDACTED_SECRET]",
    ),
    # JWTs
    (
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{8,}\b"),
        "[REDACTED_JWT]",
    ),
    # Generic key=value / JSON secret fields
    (
        re.compile(
            r'(?i)("?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|secret|password|passwd|client[_-]?secret|session[_-]?token)"?\s*[:=]\s*"?)([^"\s,}&]+)'
        ),
        r"\1[REDACTED]",
    ),
)


def redact_sensitive(text: str) -> str:
    """Strip credentials, tokens, cookies, and private keys before logging or persistence."""
    if not text:
        return ""
    out = str(text)
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def redact_structure(value: Any) -> Any:
    """Recursively redact sensitive strings inside dicts/lists/tuples."""
    if isinstance(value, str):
        return redact_sensitive(value)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            kl = str(k).lower()
            if any(s in kl for s in ("api_key", "apikey", "password", "passwd", "secret", "refresh_token", "access_token", "authorization", "cookie")):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = redact_structure(v)
        return sanitized
    if isinstance(value, list):
        return [redact_structure(item) for item in value]
    if isinstance(value, tuple):
        return [redact_structure(item) for item in value]
    return value


# ─── S08: SQLite SandboxAuditStore ───────────────────────────────────────────

class SandboxAuditStore:
    """S08: Durable SQLite audit ledger for approvals, actual operations, and denials with redaction."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = connect_sqlite(self.db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sandbox_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    conversation_id TEXT NOT NULL,
                    task_id TEXT NOT NULL DEFAULT '',
                    event_type TEXT NOT NULL,
                    category TEXT NOT NULL,
                    action TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '',
                    details_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_sandbox_audit_cid_ts
                    ON sandbox_audit(conversation_id, ts DESC);
                CREATE INDEX IF NOT EXISTS idx_sandbox_audit_type_ts
                    ON sandbox_audit(event_type, ts DESC);
                """
            )
            conn.commit()
            self._initialized = True
        finally:
            conn.close()

    def _ensure(self) -> None:
        if not self._initialized or not self.db_path.exists():
            self.initialize()

    def record(
        self,
        *,
        conversation_id: str,
        event_type: str,
        category: str,
        action: str,
        decision: str,
        target: str = "",
        mode: str = "",
        reason: str = "",
        task_id: str = "",
        details: dict[str, Any] | None = None,
    ) -> int:
        self._ensure()
        clean_target = redact_sensitive(target)[:1024]
        clean_reason = redact_sensitive(reason)[:1024]
        clean_action = redact_sensitive(action)[:256]
        clean_details = json.dumps(redact_structure(details or {}), ensure_ascii=False)[:4000]
        conn = connect_sqlite(self.db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO sandbox_audit
                    (ts, conversation_id, task_id, event_type, category, action, decision, target, mode, reason, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    str(conversation_id or ""),
                    str(task_id or ""),
                    str(event_type),
                    str(category),
                    clean_action,
                    str(decision),
                    clean_target,
                    str(mode or ""),
                    clean_reason,
                    clean_details,
                ),
            )
            conn.commit()
            return int(cur.lastrowid or 0)
        finally:
            conn.close()

    def query(
        self,
        *,
        conversation_id: str | None = None,
        event_type: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        self._ensure()
        clauses: list[str] = []
        params: list[Any] = []
        if conversation_id:
            clauses.append("conversation_id = ?")
            params.append(conversation_id)
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(500, int(limit))))
        conn = connect_sqlite(self.db_path)
        try:
            rows = conn.execute(
                f"""
                SELECT id, ts, conversation_id, task_id, event_type, category, action, decision, target, mode, reason, details_json
                FROM sandbox_audit
                {where}
                ORDER BY id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        finally:
            conn.close()
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                details = json.loads(row[11]) if row[11] else {}
            except Exception:
                details = {}
            out.append(
                {
                    "id": row[0],
                    "ts": row[1],
                    "conversation_id": row[2],
                    "task_id": row[3],
                    "event_type": row[4],
                    "category": row[5],
                    "action": row[6],
                    "decision": row[7],
                    "target": row[8],
                    "mode": row[9],
                    "reason": row[10],
                    "details": details,
                }
            )
        return out


# ─── S09: FileBackupManager ──────────────────────────────────────────────────

@dataclass(slots=True)
class BackupRecord:
    backup_id: str
    conversation_id: str
    task_id: str
    original_path: str
    existed: bool
    sha256_before: str
    size_bytes: int
    backup_file: str
    created_at: float
    restored_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FileBackupManager:
    """S09: Creates pre-modification snapshots and restores original file contents safely."""

    def __init__(self, backup_dir: Path, db_path: Path, audit: SandboxAuditStore) -> None:
        self.backup_dir = Path(backup_dir)
        self.db_path = Path(db_path)
        self._audit = audit
        self._initialized = False

    def initialize(self) -> None:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = connect_sqlite(self.db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sandbox_backups (
                    backup_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    task_id TEXT NOT NULL DEFAULT '',
                    original_path TEXT NOT NULL,
                    existed INTEGER NOT NULL,
                    sha256_before TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    backup_file TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    restored_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_sandbox_backups_cid_ts
                    ON sandbox_backups(conversation_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_sandbox_backups_path_ts
                    ON sandbox_backups(original_path, created_at DESC);
                """
            )
            conn.commit()
            self._initialized = True
        finally:
            conn.close()

    def _ensure(self) -> None:
        if not self._initialized or not self.db_path.exists():
            self.initialize()

    def snapshot_before_modify(
        self,
        target_path: Path,
        *,
        conversation_id: str,
        task_id: str = "",
    ) -> BackupRecord:
        self._ensure()
        resolved = Path(target_path).expanduser().resolve(strict=False)
        backup_id = uuid.uuid4().hex[:14]
        existed = resolved.is_file()
        sha_before = ""
        size_bytes = 0
        backup_file = ""

        if existed:
            raw = resolved.read_bytes()
            sha_before = hashlib.sha256(raw).hexdigest()
            size_bytes = len(raw)
            cid_safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", conversation_id or "global")[:64]
            folder = self.backup_dir / cid_safe
            folder.mkdir(parents=True, exist_ok=True)
            dst = folder / f"{backup_id}.bak"
            dst.write_bytes(raw)
            if os.name != "nt":
                try:
                    os.chmod(dst, 0o600)
                except OSError:
                    pass
            backup_file = str(dst)

        now = time.time()
        rec = BackupRecord(
            backup_id=backup_id,
            conversation_id=conversation_id or "",
            task_id=task_id or "",
            original_path=str(resolved),
            existed=existed,
            sha256_before=sha_before,
            size_bytes=size_bytes,
            backup_file=backup_file,
            created_at=now,
        )
        conn = connect_sqlite(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO sandbox_backups
                    (backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.backup_id,
                    rec.conversation_id,
                    rec.task_id,
                    rec.original_path,
                    1 if rec.existed else 0,
                    rec.sha256_before,
                    rec.size_bytes,
                    rec.backup_file,
                    rec.created_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        self._audit.record(
            conversation_id=conversation_id,
            task_id=task_id,
            event_type="operation",
            category="backup",
            action="backup_before_modify",
            decision="recorded",
            target=str(resolved),
            details={"backup_id": backup_id, "existed": existed, "size_bytes": size_bytes},
        )
        return rec

    def list_backups(self, conversation_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        self._ensure()
        conn = connect_sqlite(self.db_path)
        try:
            if conversation_id:
                rows = conn.execute(
                    """
                    SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                    FROM sandbox_backups
                    WHERE conversation_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (conversation_id, max(1, min(200, int(limit)))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                    FROM sandbox_backups
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (max(1, min(200, int(limit))),),
                ).fetchall()
        finally:
            conn.close()
        return [
            BackupRecord(
                backup_id=r[0],
                conversation_id=r[1],
                task_id=r[2],
                original_path=r[3],
                existed=bool(r[4]),
                sha256_before=r[5],
                size_bytes=int(r[6]),
                backup_file=r[7],
                created_at=float(r[8]),
                restored_at=float(r[9]) if r[9] is not None else None,
            ).to_dict()
            for r in rows
        ]

    def list_backups_for_path(
        self,
        target_path: str | Path,
        *,
        conversation_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        self._ensure()
        resolved = str(Path(target_path).expanduser().resolve(strict=False))
        bound = max(1, min(200, int(limit or 50)))
        conn = connect_sqlite(self.db_path)
        try:
            if os.name == "nt":
                if conversation_id:
                    rows = conn.execute(
                        """
                        SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                        FROM sandbox_backups
                        WHERE LOWER(original_path) = LOWER(?) AND (conversation_id = ? OR conversation_id = '')
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (resolved, conversation_id, bound),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                        FROM sandbox_backups
                        WHERE LOWER(original_path) = LOWER(?)
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (resolved, bound),
                    ).fetchall()
            else:
                if conversation_id:
                    rows = conn.execute(
                        """
                        SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                        FROM sandbox_backups
                        WHERE original_path = ? AND (conversation_id = ? OR conversation_id = '')
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (resolved, conversation_id, bound),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                        FROM sandbox_backups
                        WHERE original_path = ?
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (resolved, bound),
                    ).fetchall()
        finally:
            conn.close()
        return [
            BackupRecord(
                backup_id=r[0],
                conversation_id=r[1],
                task_id=r[2],
                original_path=r[3],
                existed=bool(r[4]),
                sha256_before=r[5],
                size_bytes=int(r[6]),
                backup_file=r[7],
                created_at=float(r[8]),
                restored_at=float(r[9]) if r[9] is not None else None,
            ).to_dict()
            for r in rows
        ]

    def read_backup_text(self, backup_id: str, *, max_bytes: int = 1024 * 1024) -> str | None:
        rec = self.get(backup_id)
        if rec is None:
            return None
        if not rec.existed:
            return ""
        bak = Path(rec.backup_file)
        if not bak.is_file() or bak.stat().st_size > max_bytes:
            return None
        raw = bak.read_bytes()
        if b"\x00" in raw[:4096]:
            return None
        return raw.decode("utf-8", errors="replace")

    def diff_backup_against_current(self, backup_id: str) -> str:
        rec = self.get(backup_id)
        if rec is None:
            return ""
        backup_text = self.read_backup_text(backup_id)
        if backup_text is None:
            return ""
        target = Path(rec.original_path)
        current_text = ""
        if target.is_file() and not target.is_symlink() and target.stat().st_size <= 1024 * 1024:
            raw = target.read_bytes()
            if b"\x00" not in raw[:4096]:
                current_text = raw.decode("utf-8", errors="replace")
        name = target.name or rec.original_path
        diff_lines = difflib.unified_diff(
            current_text.splitlines(True),
            backup_text.splitlines(True),
            fromfile=f"current/{name}",
            tofile=f"backup/{name}@{backup_id[:8]}",
        )
        return "".join(diff_lines)

    def get(self, backup_id: str) -> BackupRecord | None:
        self._ensure()
        conn = connect_sqlite(self.db_path)
        try:
            r = conn.execute(
                """
                SELECT backup_id, conversation_id, task_id, original_path, existed, sha256_before, size_bytes, backup_file, created_at, restored_at
                FROM sandbox_backups WHERE backup_id = ?
                """,
                (backup_id,),
            ).fetchone()
        finally:
            conn.close()
        if not r:
            return None
        return BackupRecord(
            backup_id=r[0],
            conversation_id=r[1],
            task_id=r[2],
            original_path=r[3],
            existed=bool(r[4]),
            sha256_before=r[5],
            size_bytes=int(r[6]),
            backup_file=r[7],
            created_at=float(r[8]),
            restored_at=float(r[9]) if r[9] is not None else None,
        )

    def restore(
        self,
        backup_id: str,
        *,
        conversation_id: str | None = None,
        create_pre_restore_backup: bool = False,
    ) -> dict[str, Any]:
        rec = self.get(backup_id)
        if rec is None:
            raise KeyError(f"备份记录 {backup_id} 不存在。")
        if conversation_id and rec.conversation_id and rec.conversation_id != conversation_id:
            raise PermissionError("不允许跨会话恢复其他会话的文件备份。")

        target = Path(rec.original_path)
        if target.is_symlink():
            raise PermissionError("目标路径为符号链接，已阻止恢复。")

        pre_backup_id = None
        if create_pre_restore_backup:
            try:
                pre_rec = self.snapshot_before_modify(
                    target,
                    conversation_id=conversation_id or rec.conversation_id,
                    task_id="pre-rollback",
                )
                pre_backup_id = pre_rec.backup_id
            except Exception:
                pass

        if rec.existed:
            bak_path = Path(rec.backup_file)
            if not bak_path.is_file():
                raise FileNotFoundError(f"备份文件已丢失：{backup_id}")
            data = bak_path.read_bytes()
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.parent / f".ccode-restore-{uuid.uuid4().hex[:8]}"
            try:
                tmp.write_bytes(data)
                replace_file_atomic(tmp, target)
            finally:
                if tmp.exists():
                    tmp.unlink(missing_ok=True)
            action = "restored_content"
        else:
            if target.exists() and target.is_file():
                target.unlink()
            action = "removed_newly_created_file"

        now = time.time()
        conn = connect_sqlite(self.db_path)
        try:
            conn.execute("UPDATE sandbox_backups SET restored_at = ? WHERE backup_id = ?", (now, backup_id))
            conn.commit()
        finally:
            conn.close()

        self._audit.record(
            conversation_id=rec.conversation_id,
            task_id=rec.task_id,
            event_type="operation",
            category="backup",
            action=action,
            decision="allowed",
            target=rec.original_path,
            details={"backup_id": backup_id, "pre_backup_id": pre_backup_id},
        )
        return {
            "ok": True,
            "backup_id": backup_id,
            "pre_backup_id": pre_backup_id,
            "original_path": rec.original_path,
            "action": action,
            "restored_at": now,
        }
