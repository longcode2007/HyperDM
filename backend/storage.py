import sqlite3
import threading
from typing import Optional

from .config import DB_PATH, DEFAULT_DOWNLOAD_DIR
from .models import DownloadTask, SettingsModel


class Storage:
    def __init__(self, db_path=DB_PATH):
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_task(self, task: DownloadTask) -> None:
        payload = task.model_dump_json()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, data, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET data = excluded.data
                """,
                (task.id, payload, task.created_at),
            )
            conn.commit()

    def delete_task(self, task_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            conn.commit()

    def load_tasks(self) -> list[DownloadTask]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT data FROM tasks ORDER BY created_at DESC").fetchall()
        tasks: list[DownloadTask] = []
        for row in rows:
            try:
                tasks.append(DownloadTask.model_validate_json(row["data"]))
            except Exception:
                continue
        return tasks

    def load_settings(self) -> SettingsModel:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'app'").fetchone()
        if row:
            try:
                return SettingsModel.model_validate_json(row["value"])
            except Exception:
                pass
        return SettingsModel(download_dir=DEFAULT_DOWNLOAD_DIR)

    def save_settings(self, settings: SettingsModel) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES ('app', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (settings.model_dump_json(),),
            )
            conn.commit()

    def get_task(self, task_id: str) -> Optional[DownloadTask]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT data FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        return DownloadTask.model_validate_json(row["data"])
