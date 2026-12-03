"""Small, SQLite-backed store for the Flutter family client contract."""
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from vira.identity.auth import database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_household(user_id: int, name: str = "My VIRA family") -> Dict[str, Any]:
    with database.transaction() as conn:
        row = conn.execute(
            """SELECT h.id, h.name, m.role FROM households h
               JOIN household_members m ON m.household_id=h.id
               WHERE m.user_id=? ORDER BY h.created_at LIMIT 1""", (user_id,)
        ).fetchone()
        if row:
            return {"id": row["id"], "name": row["name"], "my_role": row["role"]}
        household_id = str(uuid.uuid4())
        now = _now()
        conn.execute("INSERT INTO households VALUES (?, ?, ?)", (household_id, name, now))
        conn.execute("INSERT INTO household_members VALUES (?, ?, ?, ?)",
                     (household_id, user_id, "admin", now))
        conn.execute(
            "INSERT INTO notebooks VALUES (?, ?, ?, ?, 'household', 1, ?, ?, NULL)",
            (str(uuid.uuid4()), household_id, user_id, "Family", now, now),
        )
        return {"id": household_id, "name": name, "my_role": "admin"}


def list_households(user_id: int) -> List[Dict[str, Any]]:
    ensure_household(user_id)
    with database.get_connection() as conn:
        rows = conn.execute(
            """SELECT h.id, h.name, m.role AS my_role,
                      (SELECT COUNT(*) FROM household_members x WHERE x.household_id=h.id) member_count
               FROM households h JOIN household_members m ON m.household_id=h.id
               WHERE m.user_id=? ORDER BY h.created_at""", (user_id,)
        ).fetchall()
        return [dict(row) for row in rows]


def _member(conn, household_id: str, user_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM household_members WHERE household_id=? AND user_id=? AND role IS NOT NULL",
        (household_id, user_id)).fetchone() is not None


def add_member(actor_id: int, household_id: str, user_id: int, role: str = "adult") -> None:
    if role not in {"admin", "adult", "child", "guest"}:
        raise ValueError("Invalid household role")
    with database.transaction() as conn:
        actor = conn.execute(
            "SELECT role FROM household_members WHERE household_id=? AND user_id=?",
            (household_id, actor_id)).fetchone()
        if not actor or actor["role"] != "admin":
            raise PermissionError("Household administrator required")
        conn.execute(
            """INSERT INTO household_members(household_id,user_id,role,created_at)
               VALUES(?,?,?,?) ON CONFLICT(household_id,user_id)
               DO UPDATE SET role=excluded.role""",
            (household_id, user_id, role, _now()),
        )


def members(user_id: int, household_id: str) -> List[Dict[str, Any]]:
    with database.get_connection() as conn:
        if not _member(conn, household_id, user_id):
            raise PermissionError("Household membership required")
        rows = conn.execute(
            """SELECT u.public_id, u.username, m.role, m.created_at
               FROM household_members m JOIN users u ON u.id=m.user_id
               WHERE m.household_id=? ORDER BY m.created_at""", (household_id,)
        ).fetchall()
        return [dict(row) for row in rows]


def update_member(actor_id: int, household_id: str, member_public_id: str, role: str) -> None:
    if role not in {"admin", "adult", "child", "guest"}:
        raise ValueError("Invalid household role")
    with database.transaction() as conn:
        actor = conn.execute(
            "SELECT role FROM household_members WHERE household_id=? AND user_id=?",
            (household_id, actor_id),
        ).fetchone()
        member = conn.execute(
            """SELECT u.id FROM users u JOIN household_members m ON m.user_id=u.id
               WHERE m.household_id=? AND u.public_id=?""",
            (household_id, member_public_id),
        ).fetchone()
        if not actor or actor["role"] != "admin":
            raise PermissionError("Household administrator required")
        if not member:
            raise ValueError("Household member not found")
        if member["id"] == actor_id and role != "admin":
            raise ValueError("Household must retain an administrator")
        conn.execute(
            "UPDATE household_members SET role=? WHERE household_id=? AND user_id=?",
            (role, household_id, member["id"]),
        )


def notebooks(user_id: int, household_id: str) -> List[Dict[str, Any]]:
    with database.get_connection() as conn:
        if not _member(conn, household_id, user_id):
            raise PermissionError("Household membership required")
        rows = conn.execute(
            """SELECT id, title, owner_user_id, visibility, version, created_at, updated_at
               FROM notebooks WHERE household_id=? AND deleted_at IS NULL
               ORDER BY created_at""",
            (household_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def push(user_id: int, household_id: str, ops: List[Dict[str, Any]]) -> Dict[str, Any]:
    with database.transaction() as conn:
        if not _member(conn, household_id, user_id):
            raise PermissionError("Household membership required")
        results = []
        for item in ops[:200]:
            op_id = str(item.get("op_id") or uuid.uuid4())
            receipt = conn.execute(
                "SELECT result_json FROM sync_op_receipts WHERE household_id=? AND user_id=? AND op_id=?",
                (household_id, user_id, op_id),
            ).fetchone()
            if receipt:
                results.append({**json.loads(receipt["result_json"]), "status": "duplicate"})
                continue
            entity_id = str(item.get("entity_id") or item.get("data", {}).get("id") or uuid.uuid4())
            payload = dict(item.get("data") or {})
            now = _now()
            entity_type = str(item.get("entity_type", "note"))
            table = {"note": "family_notes", "checklist_item": "checklist_items",
                     "reminder": "reminders"}.get(entity_type)
            if table is None:
                results.append({"op_id": op_id, "status": "rejected",
                                "error": {"code": "sync.unsupported_entity"}})
                continue
            row = conn.execute(f"SELECT version FROM {table} WHERE id=?", (entity_id,)).fetchone()
            if item.get("op", "upsert") == "delete":
                version = int(row["version"]) + 1 if row else 1
                conn.execute(f"UPDATE {table} SET deleted_at=?, version=?, updated_at=?, updated_by=? WHERE id=?",
                             (now, version, now, user_id, entity_id))
                data = {"id": entity_id, "deleted_at": now}
                op = "delete"
            else:
                base_version = int(item.get("base_version", 0))
                if row and base_version and base_version != int(row["version"]) and entity_type == "note":
                    current = conn.execute("SELECT * FROM family_notes WHERE id=?", (entity_id,)).fetchone()
                    result = {"op_id": op_id, "status": "conflict", "reason": "version_mismatch",
                              "server": {"version": current["version"],
                                         "data": {"id": current["id"], "title": current["title"],
                                                  "body_md": current["body_md"]}}}
                    results.append(result)
                    conn.execute(
                        "INSERT INTO sync_op_receipts VALUES(?,?,?,?,?,?,?)",
                        (household_id, user_id, op_id, "conflict", current["version"],
                         json.dumps(result), now),
                    )
                    continue
                version = int(row["version"]) + 1 if row else 1
                if entity_type == "note":
                    notebook_id = str(payload.get("notebook_id") or
                                      conn.execute("SELECT id FROM notebooks WHERE household_id=? LIMIT 1",
                                                   (household_id,)).fetchone()["id"])
                    conn.execute(
                        """INSERT INTO family_notes(id,household_id,notebook_id,author_user_id,kind,title,body_md,pinned,version,updated_at,updated_by,deleted_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)
                           ON CONFLICT(id) DO UPDATE SET title=excluded.title,body_md=excluded.body_md,
                           pinned=excluded.pinned,version=excluded.version,updated_at=excluded.updated_at,
                           updated_by=excluded.updated_by,deleted_at=NULL""",
                        (entity_id, household_id, notebook_id, user_id, payload.get("kind", "note"),
                         str(payload.get("title", ""))[:200], str(payload.get("body_md", ""))[:102400],
                         int(bool(payload.get("pinned", False))), version, now, user_id))
                elif entity_type == "checklist_item":
                    conn.execute(
                        """INSERT INTO checklist_items(id,household_id,note_id,text,done,position,assignee_user_id,version,updated_at,updated_by,deleted_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,NULL)
                           ON CONFLICT(id) DO UPDATE SET text=excluded.text,done=excluded.done,
                           position=excluded.position,assignee_user_id=excluded.assignee_user_id,
                           version=excluded.version,updated_at=excluded.updated_at,updated_by=excluded.updated_by,deleted_at=NULL""",
                        (entity_id, household_id, payload.get("note_id"), str(payload.get("text", ""))[:500],
                         int(bool(payload.get("done", False))), payload.get("position", "a0"),
                         payload.get("assignee_user_id"), version, now, user_id))
                else:
                    conn.execute(
                        """INSERT INTO reminders(id,household_id,created_by_user_id,title,body,due_at,timezone,rrule,urgent,note_id,item_id,status,version,updated_at,updated_by,deleted_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)
                           ON CONFLICT(id) DO UPDATE SET title=excluded.title,body=excluded.body,
                           due_at=excluded.due_at,timezone=excluded.timezone,rrule=excluded.rrule,
                           urgent=excluded.urgent,status=excluded.status,version=excluded.version,
                           updated_at=excluded.updated_at,updated_by=excluded.updated_by,deleted_at=NULL""",
                        (entity_id, household_id, user_id, str(payload.get("title", ""))[:200],
                         str(payload.get("body", "")), str(payload.get("due_at", now)),
                         str(payload.get("timezone", "UTC")), payload.get("rrule"),
                         int(bool(payload.get("urgent", False))), payload.get("note_id"),
                         payload.get("item_id"), payload.get("status", "active"), version, now, user_id))
                data = {"id": entity_id, "household_id": household_id, **payload, "updated_at": now}
                op = "upsert"
            conn.execute(
                "INSERT INTO family_changes(household_id,entity_type,entity_id,op,version,data,changed_at) VALUES(?,?,?,?,?,?,?)",
                (household_id, entity_type, entity_id, op, version, json.dumps(data), now))
            result = {"op_id": op_id, "entity_id": entity_id, "status": "applied", "version": version}
            conn.execute(
                "INSERT INTO sync_op_receipts VALUES(?,?,?,?,?,?,?)",
                (household_id, user_id, op_id, "applied", version, json.dumps(result), now),
            )
            results.append(result)
        latest = conn.execute("SELECT COALESCE(MAX(seq),0) AS seq FROM family_changes WHERE household_id=?",
                              (household_id,)).fetchone()["seq"]
        return {"results": results, "latest_seq": latest}


def changes(user_id: int, household_id: str, cursor: int, limit: int) -> Dict[str, Any]:
    with database.get_connection() as conn:
        if not _member(conn, household_id, user_id):
            raise PermissionError("Household membership required")
        rows = conn.execute(
            "SELECT seq,entity_type,entity_id,op,version,data,changed_at FROM family_changes "
            "WHERE household_id=? AND seq>? ORDER BY seq LIMIT ?",
            (household_id, cursor, min(max(limit, 1), 500))).fetchall()
        result = [{"seq": r["seq"], "entity_type": r["entity_type"], "entity_id": r["entity_id"],
                   "op": r["op"], "version": r["version"], "data": json.loads(r["data"]) if r["data"] else None,
                   "changed_at": r["changed_at"]} for r in rows]
        return {"household_id": household_id, "snapshot": cursor == 0,
                "changes": result, "next_cursor": result[-1]["seq"] if result else cursor,
                "has_more": len(result) == min(max(limit, 1), 500),
                "server_time": _now()}


def default_household(user_id: int) -> Dict[str, Any]:
    """Return the user's first household, creating one on first use."""
    households = list_households(user_id)
    return households[0] if households else ensure_household(user_id)


def household_snapshot(user_id: int, household_id: str) -> Dict[str, Any]:
    """Read-only, membership-checked household context for agents."""
    with database.get_connection() as conn:
        if not _member(conn, household_id, user_id):
            raise PermissionError("Household membership required")
        household = conn.execute(
            "SELECT id, name, created_at FROM households WHERE id = ?",
            (household_id,)).fetchone()
        if household is None:
            raise ValueError("Household not found")
        member_count = conn.execute(
            "SELECT COUNT(*) AS count FROM household_members WHERE household_id = ?",
            (household_id,)).fetchone()["count"]
        notes = conn.execute(
            """SELECT n.id, n.title, n.body_md, n.kind, n.pinned, n.updated_at,
                      nb.title AS notebook_title
               FROM family_notes n
               LEFT JOIN notebooks nb ON nb.id = n.notebook_id
               WHERE n.household_id = ? AND n.deleted_at IS NULL
               ORDER BY n.pinned DESC, n.updated_at DESC LIMIT 100""",
            (household_id,)).fetchall()
        reminders = conn.execute(
            """SELECT id, title, body, due_at, timezone, urgent, status,
                      assignee_user_id, note_id, item_id
               FROM reminders WHERE household_id = ? AND deleted_at IS NULL
               AND status = 'active' ORDER BY due_at LIMIT 100""",
            (household_id,)).fetchall()
        checklist = conn.execute(
            """SELECT c.id, c.note_id, c.text, c.done, c.position,
                      c.assignee_user_id, n.title AS note_title
               FROM checklist_items c
               JOIN family_notes n ON n.id = c.note_id
               WHERE c.household_id = ? AND c.deleted_at IS NULL
               AND n.deleted_at IS NULL
               ORDER BY c.position LIMIT 200""",
            (household_id,)).fetchall()
    return {
        "household": dict(household),
        "member_count": int(member_count or 0),
        "notes": [dict(row) for row in notes],
        "reminders": [dict(row) for row in reminders],
        "checklist": [dict(row) for row in checklist],
    }
