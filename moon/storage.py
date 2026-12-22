import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .commands import Command, CommandError, normalize_phrase


def data_directory() -> Path:
    local_data = os.environ.get("LOCALAPPDATA")
    if not local_data:
        raise OSError("Windows не предоставила путь к папке LocalAppData.")
    return Path(local_data) / "Moon"


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys = ON")
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS commands (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('program','website','file','folder')),
                    target TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK (enabled IN (0,1)),
                    response TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS phrases (
                    normalized TEXT PRIMARY KEY NOT NULL,
                    command_id INTEGER NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
                    text TEXT NOT NULL,
                    position INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS phrases_command ON phrases(command_id, position);
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY NOT NULL,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS journal (
                    id INTEGER PRIMARY KEY,
                    occurred_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    text TEXT NOT NULL,
                    command_name TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    message TEXT NOT NULL
                );
            """)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                columns = self.db.execute("PRAGMA table_info(commands)")
                if all(column["name"] != "response" for column in columns):
                    self.db.execute("ALTER TABLE commands ADD COLUMN response TEXT NOT NULL DEFAULT ''")
        except sqlite3.Error:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def _command(self, row: sqlite3.Row) -> Command:
        phrases = self.db.execute(
            "SELECT text FROM phrases WHERE command_id = ? ORDER BY position", (row["id"],)
        )
        return Command(row["id"], row["name"], row["kind"], row["target"],
                       tuple(phrase["text"] for phrase in phrases), bool(row["enabled"]), row["response"])

    def commands(self) -> list[Command]:
        rows = self.db.execute("SELECT * FROM commands ORDER BY id DESC")
        return [self._command(row) for row in rows]

    def match(self, text: str) -> Command | None:
        row = self.db.execute("""
            SELECT commands.* FROM commands
            JOIN phrases ON phrases.command_id = commands.id
            WHERE phrases.normalized = ? AND commands.enabled = 1
        """, (normalize_phrase(text),)).fetchone()
        return self._command(row) if row else None

    def save(self, command: Command) -> int:
        values = (command.name, command.kind, command.target, int(command.enabled), command.response)
        with self.db:
            if command.id is None:
                command_id = self.db.execute(
                    "INSERT INTO commands (name, kind, target, enabled, response) VALUES (?, ?, ?, ?, ?)", values
                ).lastrowid
            else:
                command_id = command.id
                updated = self.db.execute(
                    "UPDATE commands SET name=?, kind=?, target=?, enabled=?, response=? WHERE id=?",
                    (*values, command_id),
                )
                if updated.rowcount == 0:
                    raise CommandError("Команда больше не существует.")
                self.db.execute("DELETE FROM phrases WHERE command_id=?", (command_id,))
            for index, phrase in enumerate(command.phrases):
                inserted = self.db.execute("""
                    INSERT INTO phrases (normalized, command_id, text, position) VALUES (?, ?, ?, ?)
                    ON CONFLICT(normalized) DO NOTHING
                """, (normalize_phrase(phrase), command_id, phrase, index))
                if inserted.rowcount == 0:
                    raise CommandError(f'Фраза «{phrase}» уже используется в другой команде.')
        return command_id

    def set_enabled(self, command_id: int, enabled: bool):
        with self.db:
            self.db.execute("UPDATE commands SET enabled=? WHERE id=?", (int(enabled), command_id))

    def delete(self, command_id: int):
        with self.db:
            self.db.execute("DELETE FROM commands WHERE id=?", (command_id,))

    def setting(self, key: str, default: str) -> str:
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        with self.db:
            self.db.execute("""
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """, (key, value))

    def log(self, source: str, text: str, command_name: str, outcome: str, message: str):
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.db:
            self.db.execute("""
                INSERT INTO journal (occurred_at, source, text, command_name, outcome, message)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (timestamp, source, text, command_name, outcome, message))

    def journal(self, limit: int = 100, before_id: int | None = None) -> list[dict]:
        rows = self.db.execute("""
            SELECT * FROM journal WHERE (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?
        """, (before_id, before_id, limit))
        return [dict(row) for row in rows]
