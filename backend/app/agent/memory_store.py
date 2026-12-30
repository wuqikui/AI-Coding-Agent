"""工程记忆独立于代码工作区，生成文件和终端工具不能通过项目文件接口改写记忆。"""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

from app.config import get_settings

CATEGORIES = {
    "architecture": "技术架构", "database": "数据库设计", "style": "编码规范",
    "requirements": "已确认的开发需求", "completed": "已完成的功能",
    "pending": "待处理的问题", "decisions": "历史架构决策", "repairs": "修复经验",
}
HISTORY_SIZE = 80


class MemoryStore:
    """每次操作使用独立连接。空项目号只用于账号偏好，项目记忆按账号与项目双重隔离。"""

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS notes (
                    user_id TEXT NOT NULL, project TEXT NOT NULL, category TEXT NOT NULL,
                    body TEXT NOT NULL, PRIMARY KEY(user_id, project, category)
                );
                CREATE TABLE IF NOT EXISTS summaries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL, project TEXT NOT NULL,
                    category TEXT NOT NULL, body TEXT NOT NULL,
                    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, project, category, body)
                );
                CREATE INDEX IF NOT EXISTS recent_summaries ON summaries(user_id, project, id);
            """)

    @contextmanager
    def connection(self):
        # sqlite3 的连接上下文负责提交与回滚，closing 负责释放文件句柄。
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def snapshot(self, uid: str, project: str) -> dict:
        """同一读事务取出偏好、人工记录与最近摘要，不读取其他项目。"""
        with self.connection() as db:
            db.execute("BEGIN")
            rows = db.execute(
                "SELECT category,body FROM notes WHERE user_id=? AND project IN ('',?)",
                (uid, project),
            )
            notes = {row["category"]: row["body"] for row in rows}
            history = db.execute(
                "SELECT id,category,body,created FROM summaries WHERE user_id=? AND project=? "
                "ORDER BY id DESC LIMIT ?", (uid, project, HISTORY_SIZE),
            )
            return {"preferences": notes.pop("preferences", ""), "notes": notes,
                    "history": [dict(row) for row in history]}

    def update(self, uid: str, project: str, changes: dict) -> None:
        """只更新显式提交的字段，空字符串表示删除。"""
        with self.connection() as db:
            for category, value in changes.items():
                key = (uid, "" if category == "preferences" else project, category)
                if value.strip():
                    db.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?)", (*key, value.strip()))
                else:
                    db.execute("DELETE FROM notes WHERE user_id=? AND project=? AND category=?", key)

    def remember(self, uid: str, project: str, items: list[tuple[str, str]]) -> None:
        """重复摘要刷新到最新位置，写入和淘汰在同一事务内完成。"""
        with self.connection() as db:
            db.executemany(
                "INSERT OR REPLACE INTO summaries(user_id,project,category,body) VALUES (?,?,?,?)",
                [(uid, project, category, body) for category, body in items],
            )
            db.execute(
                "DELETE FROM summaries WHERE id IN (SELECT id FROM summaries "
                "WHERE user_id=? AND project=? ORDER BY id DESC LIMIT -1 OFFSET ?)",
                (uid, project, HISTORY_SIZE),
            )

    def forget(self, uid: str, project: str, item_id: int | None = None) -> None:
        """清理项目时不删除账号偏好或项目文件。"""
        if not project:
            raise ValueError("清除记忆需要指定项目")
        with self.connection() as db:
            if item_id is not None:
                db.execute("DELETE FROM summaries WHERE user_id=? AND project=? AND id=?",
                           (uid, project, item_id))
            else:
                for table in ("notes", "summaries"):
                    db.execute(f"DELETE FROM {table} WHERE user_id=? AND project=?", (uid, project))


@lru_cache(maxsize=4)
def _store(path: str) -> MemoryStore:
    return MemoryStore(path)


def get_store() -> MemoryStore:
    return _store(get_settings().PROJECT_MEMORY_PATH)
