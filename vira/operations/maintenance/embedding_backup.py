"""Audit, export and import derived embedding indexes.

The canonical memory/knowledge rows live in the normal database backup. Vector
tables are derived and rebuildable, but a restore should still be verified: rows
must exist, JSON must parse, and stored dimensions must match.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from vira.identity.auth import database
from vira.security.secrets import decrypt_text, encrypt_text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tables(conn) -> set:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] if hasattr(row, "keys") else row[0] for row in rows}


def _value(row, key, index):
    return row[key] if hasattr(row, "keys") else row[index]


def _vector_ok(value: Any, dims: Any) -> bool:
    try:
        vector = json.loads(value) if isinstance(value, str) else value
        return (isinstance(vector, list) and len(vector) > 0
                and int(dims) == len(vector)
                and all(isinstance(item, (int, float)) for item in vector[:8]))
    except (TypeError, ValueError):
        return False


def audit_connection(conn) -> Dict[str, Any]:
    tables = _tables(conn)
    result: Dict[str, Any] = {"checked_at": _now(), "tables": sorted(tables)}
    for prefix in ("memory_embeddings", "knowledge_chunks", "memories",
                   "knowledge_items"):
        if prefix not in tables:
            result[prefix] = 0
    if "memory_embeddings" in tables:
        rows = conn.execute(
            "SELECT model, dims, COUNT(*) AS c FROM memory_embeddings "
            "GROUP BY model, dims").fetchall()
        result["memory_models"] = [
            {"model": _value(row, "model", 0),
             "dims": _value(row, "dims", 1),
             "count": _value(row, "c", 2)} for row in rows]
        result["memory_vectors"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM memory_embeddings").fetchone()[0])
        result["memory_bad_vectors"] = sum(
            1 for row in conn.execute(
                "SELECT vector, dims FROM memory_embeddings").fetchall()
            if not _vector_ok(_value(row, "vector", 0),
                              _value(row, "dims", 1)))
        if "memories" in tables:
            result["memory_total"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM memories").fetchone()[0])
            result["memory_missing_vectors"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM memories m "
                "LEFT JOIN memory_embeddings e ON e.memory_id = m.id "
                "WHERE e.memory_id IS NULL").fetchone()[0])
            result["memory_orphans"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM memory_embeddings e "
                "LEFT JOIN memories m ON m.id = e.memory_id "
                "WHERE m.id IS NULL").fetchone()[0])
    if "knowledge_chunks" in tables:
        rows = conn.execute(
            "SELECT model, dims, COUNT(*) AS c FROM knowledge_chunks "
            "GROUP BY model, dims").fetchall()
        result["knowledge_models"] = [
            {"model": _value(row, "model", 0),
             "dims": _value(row, "dims", 1),
             "count": _value(row, "c", 2)} for row in rows]
        result["knowledge_chunks"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM knowledge_chunks").fetchone()[0])
        result["knowledge_bad_vectors"] = sum(
            1 for row in conn.execute(
                "SELECT vector, dims FROM knowledge_chunks").fetchall()
            if not _vector_ok(_value(row, "vector", 0),
                              _value(row, "dims", 1)))
        if "knowledge_items" in tables:
            result["knowledge_total"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_items").fetchone()[0])
            result["knowledge_missing_chunks"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_items i "
                "LEFT JOIN knowledge_chunks c ON c.item_id = i.id "
                "WHERE c.item_id IS NULL").fetchone()[0])
            result["knowledge_orphan_chunks"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_chunks c "
                "LEFT JOIN knowledge_items i ON i.id = c.item_id "
                "WHERE i.id IS NULL").fetchone()[0])
    result["ok"] = (
        result.get("memory_bad_vectors", 0) == 0
        and result.get("knowledge_bad_vectors", 0) == 0
        and result.get("memory_orphans", 0) == 0
        and result.get("knowledge_orphan_chunks", 0) == 0
    )
    return result


def audit_live() -> Dict[str, Any]:
    if database.is_postgres():
        with database.get_connection() as conn:
            return _audit_portable(conn)
    if not Path(database.DB_PATH).exists():
        return {"ok": False, "error": "database does not exist"}
    conn = sqlite3.connect(str(database.DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        return audit_connection(conn)
    finally:
        conn.close()


def _audit_portable(conn) -> Dict[str, Any]:
    result: Dict[str, Any] = {"checked_at": _now()}
    for table in ("memory_embeddings", "knowledge_chunks"):
        try:
            result[f"{table}_count"] = int(conn.execute(
                f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])
        except Exception:
            result[f"{table}_count"] = 0
    result["ok"] = True
    result["note"] = "portable audit counts only; run on SQLite for vector JSON validation"
    return result


def audit_file(path: str) -> Dict[str, Any]:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return audit_connection(conn)
    finally:
        conn.close()


def export_index(path: str, *, scope: str = "all",
                 encrypt: bool = True) -> Dict[str, Any]:
    if scope not in ("all", "memory", "knowledge"):
        raise ValueError("scope must be all, memory or knowledge")
    payload: Dict[str, Any] = {
        "format": "vira-embedding-index-v1",
        "exported_at": _now(),
        "scope": scope,
    }
    with database.get_connection() as conn:
        if scope in ("all", "memory"):
            payload["memory_embeddings"] = [
                dict(row) for row in conn.execute(
                    "SELECT * FROM memory_embeddings").fetchall()]
        if scope in ("all", "knowledge"):
            payload["knowledge_chunks"] = [
                dict(row) for row in conn.execute(
                    "SELECT * FROM knowledge_chunks").fetchall()]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, default=str)
    if encrypt:
        serialized = encrypt_text(serialized)
    target.write_text(serialized, encoding="utf-8")
    return {"path": str(target), "scope": scope,
            "encrypted": bool(encrypt),
            "memory": len(payload.get("memory_embeddings", [])),
            "knowledge": len(payload.get("knowledge_chunks", []))}


def _insert_embedding(conn, table: str, row: Dict[str, Any]) -> None:
    if table == "memory_embeddings":
        conn.execute(
            "INSERT INTO memory_embeddings (memory_id, user_id, model, dims, "
            "vector, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(memory_id) DO UPDATE SET user_id = excluded.user_id, "
            "model = excluded.model, dims = excluded.dims, "
            "vector = excluded.vector, updated_at = excluded.updated_at",
            (row["memory_id"], row.get("user_id"), row["model"],
             int(row["dims"]), row["vector"], row.get("updated_at") or _now()))
    else:
        conn.execute(
            "INSERT INTO knowledge_chunks (id, item_id, chunk_index, content, "
            "model, dims, vector, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET item_id = excluded.item_id, "
            "chunk_index = excluded.chunk_index, content = excluded.content, "
            "model = excluded.model, dims = excluded.dims, "
            "vector = excluded.vector",
            (row["id"], row["item_id"], int(row["chunk_index"]),
             row.get("content") or "", row["model"], int(row["dims"]),
             row["vector"], row.get("created_at") or _now()))


def import_index(path: str, *, replace: bool = False) -> Dict[str, Any]:
    raw = Path(path).read_text(encoding="utf-8")
    payload = json.loads(decrypt_text(raw))
    if payload.get("format") != "vira-embedding-index-v1":
        raise ValueError("unsupported embedding index format")
    memory_rows = payload.get("memory_embeddings") or []
    knowledge_rows = payload.get("knowledge_chunks") or []
    with database.transaction() as conn:
        if replace:
            if memory_rows:
                conn.execute("DELETE FROM memory_embeddings")
            if knowledge_rows:
                conn.execute("DELETE FROM knowledge_chunks")
        for row in memory_rows:
            _insert_embedding(conn, "memory_embeddings", row)
        for row in knowledge_rows:
            _insert_embedding(conn, "knowledge_chunks", row)
    return {"path": str(path), "memory": len(memory_rows),
            "knowledge": len(knowledge_rows), "replace": replace}


def main() -> None:
    parser = argparse.ArgumentParser(prog="vira-embedding-index")
    sub = parser.add_subparsers(dest="cmd", required=True)
    audit = sub.add_parser("audit")
    audit.add_argument("path", nargs="?")
    export = sub.add_parser("export")
    export.add_argument("path")
    export.add_argument("--scope", default="all")
    export.add_argument("--no-encrypt", action="store_false",
                        dest="encrypt", default=True)
    load = sub.add_parser("import")
    load.add_argument("path")
    load.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    if args.cmd == "audit":
        print(json.dumps(audit_file(args.path) if args.path else audit_live(),
                         indent=2, default=str))
    elif args.cmd == "export":
        print(json.dumps(export_index(
            args.path, scope=args.scope, encrypt=args.encrypt), indent=2))
    else:
        print(json.dumps(import_index(args.path, replace=args.replace),
                         indent=2))


if __name__ == "__main__":
    main()
