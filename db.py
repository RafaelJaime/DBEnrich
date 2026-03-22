import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple


def connect_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    query = "SELECT name FROM sqlite_master WHERE type='table' AND name = ?"
    return conn.execute(query, (table_name,)).fetchone() is not None


def ensure_default_table(conn: sqlite3.Connection, table_name: str) -> None:
    if table_exists(conn, table_name):
        return

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE,
            video_url TEXT,
            description TEXT,
            steps TEXT,
            tags TEXT,
            source TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()


def get_schema(conn: sqlite3.Connection, table_name: str) -> List[Dict[str, Any]]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return [dict(row) for row in rows]


def get_primary_key(schema: List[Dict[str, Any]]) -> Optional[str]:
    for column in schema:
        if column.get("pk") == 1:
            return column.get("name")
    return None


def pick_match_column(schema: List[Dict[str, Any]]) -> Optional[str]:
    names = [c["name"] for c in schema]
    preferred = ["name", "title", "slug", "id"]
    for field in preferred:
        if field in names:
            return field

    for col in schema:
        if col.get("pk") == 1:
            return col["name"]

    return names[0] if names else None


def fetch_rows(conn: sqlite3.Connection, table_name: str, limit: int = 200) -> List[Dict[str, Any]]:
    rows = conn.execute(f"SELECT * FROM {table_name} LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]


def _normalize_row(data: Dict[str, Any], valid_columns: List[str]) -> Dict[str, Any]:
    cleaned: Dict[str, Any] = {}
    for key, value in data.items():
        if key in valid_columns:
            if isinstance(value, (list, dict)):
                cleaned[key] = json.dumps(value, ensure_ascii=False)
            else:
                cleaned[key] = value
    return cleaned


def row_exists(conn: sqlite3.Connection, table_name: str, match_column: str, match_value: Any) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        f"SELECT * FROM {table_name} WHERE {match_column} = ? LIMIT 1", (match_value,)
    ).fetchone()
    return dict(row) if row else None


def insert_row(conn: sqlite3.Connection, table_name: str, data: Dict[str, Any], valid_columns: List[str]) -> None:
    payload = _normalize_row(data, valid_columns)
    if not payload:
        return

    cols = list(payload.keys())
    placeholders = ", ".join(["?"] * len(cols))
    query = f"INSERT INTO {table_name} ({', '.join(cols)}) VALUES ({placeholders})"
    conn.execute(query, tuple(payload[c] for c in cols))


def update_row(
    conn: sqlite3.Connection,
    table_name: str,
    data: Dict[str, Any],
    valid_columns: List[str],
    match_column: str,
    match_value: Any,
    append_fields: Optional[List[str]] = None,
) -> None:
    payload = _normalize_row(data, valid_columns)
    if not payload:
        return

    existing = row_exists(conn, table_name, match_column, match_value) or {}
    append_fields = append_fields or []

    for field in append_fields:
        if field in payload and field in existing and existing[field]:
            new_value = str(payload[field]).strip()
            old_value = str(existing[field]).strip()
            if new_value and new_value not in old_value:
                payload[field] = f"{old_value}\n\n{new_value}"
            else:
                payload[field] = old_value

    set_clause = ", ".join([f"{col} = ?" for col in payload.keys()])
    query = f"UPDATE {table_name} SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE {match_column} = ?"
    conn.execute(query, tuple(payload.values()) + (match_value,))


def delete_row(conn: sqlite3.Connection, table_name: str, match_column: str, match_value: Any) -> None:
    conn.execute(f"DELETE FROM {table_name} WHERE {match_column} = ?", (match_value,))


def apply_operations(
    conn: sqlite3.Connection,
    table_name: str,
    schema: List[Dict[str, Any]],
    operations: List[Dict[str, Any]],
    dry_run: bool = True,
) -> List[Dict[str, Any]]:
    valid_columns = [col["name"] for col in schema]
    default_match = pick_match_column(schema)

    logs: List[Dict[str, Any]] = []

    for op in operations:
        action = (op.get("action") or "").lower().strip()
        match = op.get("match") or {}
        data = op.get("data") or {}
        append_fields = op.get("append_fields") or []
        reason = op.get("reason", "")

        match_column = match.get("column") or default_match
        match_value = match.get("value")

        if not match_column or match_value in (None, ""):
            logs.append({"status": "skipped", "action": action, "reason": "match incompleto", "op": op})
            continue

        exists = row_exists(conn, table_name, match_column, match_value)

        if action == "upsert":
            if exists:
                if not dry_run:
                    update_row(
                        conn,
                        table_name,
                        data=data,
                        valid_columns=valid_columns,
                        match_column=match_column,
                        match_value=match_value,
                        append_fields=append_fields,
                    )
                logs.append({
                    "status": "ok",
                    "action": "update",
                    "match": f"{match_column}={match_value}",
                    "reason": reason,
                })
            else:
                insert_payload = dict(data)
                if match_column not in insert_payload:
                    insert_payload[match_column] = match_value
                if not dry_run:
                    insert_row(conn, table_name, insert_payload, valid_columns)
                logs.append({
                    "status": "ok",
                    "action": "insert",
                    "match": f"{match_column}={match_value}",
                    "reason": reason,
                })

        elif action == "insert":
            if not exists:
                insert_payload = dict(data)
                if match_column not in insert_payload:
                    insert_payload[match_column] = match_value
                if not dry_run:
                    insert_row(conn, table_name, insert_payload, valid_columns)
                logs.append({"status": "ok", "action": "insert", "match": f"{match_column}={match_value}", "reason": reason})
            else:
                logs.append({"status": "skipped", "action": "insert", "match": f"{match_column}={match_value}", "reason": "ya existe"})

        elif action == "update":
            if exists:
                if not dry_run:
                    update_row(
                        conn,
                        table_name,
                        data=data,
                        valid_columns=valid_columns,
                        match_column=match_column,
                        match_value=match_value,
                        append_fields=append_fields,
                    )
                logs.append({"status": "ok", "action": "update", "match": f"{match_column}={match_value}", "reason": reason})
            else:
                logs.append({"status": "skipped", "action": "update", "match": f"{match_column}={match_value}", "reason": "no existe"})

        elif action == "delete":
            if exists:
                if not dry_run:
                    delete_row(conn, table_name, match_column, match_value)
                logs.append({"status": "ok", "action": "delete", "match": f"{match_column}={match_value}", "reason": reason})
            else:
                logs.append({"status": "skipped", "action": "delete", "match": f"{match_column}={match_value}", "reason": "no existe"})

        else:
            logs.append({"status": "skipped", "action": action, "reason": "acción no soportada", "op": op})

    if not dry_run:
        conn.commit()

    return logs
