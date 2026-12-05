"""Lexical candidate generation for knowledge retrieval."""

from __future__ import annotations

from vira_server.knowledge.ranking import terms
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


def _query(text: str) -> str:
    values = sorted(terms(text))
    if not values:
        return ""
    return " OR ".join(f'"{value}"' for value in values)


class LexicalIndex:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.database = database
        self.backend = database.backend()
        self.scope = RepositoryScope(
            database, registry, "knowledge", ("knowledge_items",))
        if self.backend == "sqlite":
            self._ensure_sqlite()

    def _ensure_sqlite(self) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts "
                "USING fts5(item_id UNINDEXED, title, content, "
                "tokenize='porter unicode61')"
            )

    def upsert(self, item_id: str, title: str, content: str) -> None:
        if self.backend != "sqlite":
            return
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM knowledge_fts WHERE item_id = ?", (item_id,))
            connection.execute(
                "INSERT INTO knowledge_fts (item_id, title, content) VALUES (?, ?, ?)",
                (item_id, title or "", content or ""),
            )

    def delete_many(self, item_ids: list[str]) -> None:
        if self.backend != "sqlite" or not item_ids:
            return
        with self.scope.transaction() as connection:
            for item_id in item_ids:
                connection.execute(
                    "DELETE FROM knowledge_fts WHERE item_id = ?", (item_id,))

    def rebuild(self) -> int:
        if self.backend != "sqlite":
            return 0
        rows = self.scope.fetchall(
            "SELECT item_id, title, content FROM knowledge_items"
        )
        with self.scope.transaction() as connection:
            connection.execute("DELETE FROM knowledge_fts")
            connection.executemany(
                "INSERT INTO knowledge_fts (item_id, title, content) VALUES (?, ?, ?)",
                [
                    (row["item_id"], row["title"] or "", row["content"] or "")
                    for row in rows
                ],
            )
        return len(rows)

    def search(self, query: str, limit: int = 50) -> list[str]:
        match = _query(query)
        if not match:
            return []
        if self.backend == "sqlite":
            rows = self.scope.fetchall(
                "SELECT item_id FROM knowledge_fts "
                "WHERE knowledge_fts MATCH ? ORDER BY bm25(knowledge_fts) LIMIT ?",
                (match, max(1, min(int(limit), 200))),
            )
            return [row["item_id"] for row in rows]
        rows = self.scope.fetchall(
            "SELECT item_id FROM knowledge_items "
            "WHERE to_tsvector('simple', title || ' ' || content) "
            "@@ plainto_tsquery('simple', ?) "
            "ORDER BY ts_rank_cd(to_tsvector('simple', title || ' ' || content), "
            "plainto_tsquery('simple', ?)) DESC LIMIT ?",
            (query, query, max(1, min(int(limit), 200))),
        )
        return [row["item_id"] for row in rows]
