"""SQLite memory: per-chat conversation history plus small key/value notes."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id   INTEGER NOT NULL,
    role      TEXT    NOT NULL,
    content   TEXT    NOT NULL,
    created   REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages (chat_id, id);

CREATE TABLE IF NOT EXISTS notes (
    chat_id   INTEGER NOT NULL,
    key       TEXT    NOT NULL,
    value     TEXT    NOT NULL,
    updated   REAL    NOT NULL,
    PRIMARY KEY (chat_id, key)
);

CREATE TABLE IF NOT EXISTS meta (
    key       TEXT PRIMARY KEY,
    value     TEXT NOT NULL
);
"""


class MemoryStore:
    """Thread-safe wrapper around a single SQLite file.

    Only final user and assistant text is stored. Tool chatter stays inside one
    turn, which keeps the history we replay to the model valid and small.
    """

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------- messages

    def add_message(self, chat_id: int, role: str, content: str) -> None:
        content = (content or "").strip()
        if not content:
            return
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (chat_id, role, content, created) VALUES (?, ?, ?, ?)",
                (chat_id, role, content, time.time()),
            )
            self._conn.commit()

    def history(self, chat_id: int, limit: int = 16, max_chars: int = 12000) -> list[dict]:
        """Recent messages, oldest first, trimmed to a character budget."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
                (chat_id, max(1, limit)),
            ).fetchall()
        picked: list[dict] = []
        total = 0
        for row in rows:
            content = row["content"]
            if picked and total + len(content) > max_chars:
                break
            picked.append({"role": row["role"], "content": content})
            total += len(content)
        picked.reverse()
        # A leading assistant message would confuse strict providers; drop it.
        while picked and picked[0]["role"] != "user":
            picked.pop(0)
        return picked

    def clear(self, chat_id: int) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
            self._conn.commit()
            return cur.rowcount

    def message_count(self, chat_id: int) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE chat_id = ?", (chat_id,)
            ).fetchone()
        return int(row["n"]) if row else 0

    # ---------------------------------------------------------------- notes

    def set_note(self, chat_id: int, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO notes (chat_id, key, value, updated) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(chat_id, key) DO UPDATE SET value = excluded.value, updated = excluded.updated",
                (chat_id, key.strip()[:120], value.strip()[:4000], time.time()),
            )
            self._conn.commit()

    def get_note(self, chat_id: int, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM notes WHERE chat_id = ? AND key = ?", (chat_id, key.strip()[:120])
            ).fetchone()
        return row["value"] if row else None

    def list_notes(self, chat_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, value, updated FROM notes WHERE chat_id = ? ORDER BY updated DESC", (chat_id,)
            ).fetchall()
        return [{"key": r["key"], "value": r["value"], "updated": r["updated"]} for r in rows]

    def delete_note(self, chat_id: int, key: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM notes WHERE chat_id = ? AND key = ?", (chat_id, key.strip()[:120])
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ----------------------------------------------------------------- meta

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
