import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from db import (
    apply_operations,
    connect_db,
    ensure_default_table,
    fetch_rows,
    get_schema,
    pick_match_column,
)


def _normalize_schema_from_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    keys: List[str] = []
    for row in rows:
        for key in row.keys():
            if key not in keys:
                keys.append(key)

    if "name" in keys:
        keys = ["name"] + [k for k in keys if k != "name"]

    schema = []
    for index, key in enumerate(keys):
        schema.append(
            {
                "cid": index,
                "name": key,
                "type": "TEXT",
                "notnull": 0,
                "dflt_value": None,
                "pk": 1 if key == "id" else 0,
            }
        )

    return schema


def _row_exists(rows: List[Dict[str, Any]], match_column: str, match_value: Any) -> Optional[Dict[str, Any]]:
    for row in rows:
        if row.get(match_column) == match_value:
            return row
    return None


def _normalize_row(data: Dict[str, Any], valid_columns: List[str]) -> Dict[str, Any]:
    cleaned: Dict[str, Any] = {}
    for key, value in data.items():
        if key in valid_columns:
            cleaned[key] = value
    return cleaned


def apply_operations_on_rows(
    rows: List[Dict[str, Any]],
    schema: List[Dict[str, Any]],
    operations: List[Dict[str, Any]],
    dry_run: bool = True,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    valid_columns = [col["name"] for col in schema]
    default_match = pick_match_column(schema)

    working = [dict(r) for r in rows]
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

        existing = _row_exists(working, match_column, match_value)
        payload = _normalize_row(data, valid_columns)

        if action == "upsert":
            if existing:
                for field in append_fields:
                    if field in payload and existing.get(field):
                        old_value = str(existing.get(field, "")).strip()
                        new_value = str(payload[field]).strip()
                        if new_value and new_value not in old_value:
                            payload[field] = f"{old_value}\n\n{new_value}"
                        else:
                            payload[field] = old_value

                if not dry_run:
                    existing.update(payload)
                logs.append({"status": "ok", "action": "update", "match": f"{match_column}={match_value}", "reason": reason})
            else:
                insert_payload = dict(payload)
                if match_column not in insert_payload:
                    insert_payload[match_column] = match_value
                if not dry_run:
                    working.append(insert_payload)
                logs.append({"status": "ok", "action": "insert", "match": f"{match_column}={match_value}", "reason": reason})

        elif action == "insert":
            if existing:
                logs.append({"status": "skipped", "action": "insert", "match": f"{match_column}={match_value}", "reason": "ya existe"})
            else:
                insert_payload = dict(payload)
                if match_column not in insert_payload:
                    insert_payload[match_column] = match_value
                if not dry_run:
                    working.append(insert_payload)
                logs.append({"status": "ok", "action": "insert", "match": f"{match_column}={match_value}", "reason": reason})

        elif action == "update":
            if not existing:
                logs.append({"status": "skipped", "action": "update", "match": f"{match_column}={match_value}", "reason": "no existe"})
            else:
                for field in append_fields:
                    if field in payload and existing.get(field):
                        old_value = str(existing.get(field, "")).strip()
                        new_value = str(payload[field]).strip()
                        if new_value and new_value not in old_value:
                            payload[field] = f"{old_value}\n\n{new_value}"
                        else:
                            payload[field] = old_value
                if not dry_run:
                    existing.update(payload)
                logs.append({"status": "ok", "action": "update", "match": f"{match_column}={match_value}", "reason": reason})

        elif action == "delete":
            if not existing:
                logs.append({"status": "skipped", "action": "delete", "match": f"{match_column}={match_value}", "reason": "no existe"})
            else:
                if not dry_run:
                    working = [row for row in working if row.get(match_column) != match_value]
                logs.append({"status": "ok", "action": "delete", "match": f"{match_column}={match_value}", "reason": reason})

        else:
            logs.append({"status": "skipped", "action": action, "reason": "acción no soportada", "op": op})

    return working, logs


def _detect_kind(path: Path, kind: str) -> str:
    if kind != "auto":
        return kind

    suffix = path.suffix.lower()
    if suffix in {".db", ".sqlite", ".sqlite3"}:
        return "sqlite"
    if suffix == ".json":
        return "json"
    if suffix in {".sql", ".seed"}:
        return "supabase_seed_sql"

    return "json"


def _parse_sql_value(token: str) -> Any:
    value = token.strip()
    if not value:
        return ""

    cast_match = re.match(r"^(.*?)(::[a-zA-Z_][a-zA-Z0-9_\[\]]*)+$", value, flags=re.DOTALL)
    if cast_match:
        value = cast_match.group(1).strip()

    upper = value.upper()
    if upper == "NULL":
        return None
    if upper == "TRUE":
        return True
    if upper == "FALSE":
        return False

    if value.startswith("'") and value.endswith("'"):
        inner = value[1:-1]
        return inner.replace("''", "'")

    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)

    if value.upper().startswith("ARRAY[") and value.endswith("]"):
        inner = value[6:-1]
        parts = _split_sql_csv(inner)
        return [_parse_sql_value(part) for part in parts]

    if value.startswith("[") and value.endswith("]"):
        try:
            return json.loads(value)
        except Exception:
            return value

    return value


def _split_sql_csv(text: str) -> List[str]:
    items: List[str] = []
    current: List[str] = []
    in_string = False
    paren_depth = 0
    bracket_depth = 0
    i = 0

    while i < len(text):
        char = text[i]

        if char == "'":
            if in_string and i + 1 < len(text) and text[i + 1] == "'":
                current.append("''")
                i += 2
                continue
            in_string = not in_string
            current.append(char)
            i += 1
            continue

        if not in_string:
            if char == "(":
                paren_depth += 1
            elif char == ")":
                paren_depth = max(0, paren_depth - 1)
            elif char == "[":
                bracket_depth += 1
            elif char == "]":
                bracket_depth = max(0, bracket_depth - 1)

        if char == "," and not in_string and paren_depth == 0 and bracket_depth == 0:
            items.append("".join(current).strip())
            current = []
            i += 1
            continue

        current.append(char)
        i += 1

    if current:
        items.append("".join(current).strip())

    return items


def _split_sql_tuples(values_blob: str) -> List[str]:
    tuples: List[str] = []
    current: List[str] = []
    depth = 0
    in_string = False
    i = 0

    while i < len(values_blob):
        char = values_blob[i]

        if char == "'":
            if in_string and i + 1 < len(values_blob) and values_blob[i + 1] == "'":
                current.append("''")
                i += 2
                continue
            in_string = not in_string
            current.append(char)
            i += 1
            continue

        if not in_string:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1

        current.append(char)

        if depth == 0 and "".join(current).strip().endswith(")"):
            candidate = "".join(current).strip()
            if candidate and candidate != ",":
                tuples.append(candidate.rstrip(",").strip())
            current = []
            while i + 1 < len(values_blob) and values_blob[i + 1] in {",", " ", "\n", "\t", "\r"}:
                i += 1

        i += 1

    return [t for t in tuples if t.startswith("(") and t.endswith(")")]


def _find_insert_statement(content: str, table_name: str) -> Optional[re.Match[str]]:
    pattern = re.compile(
        rf"INSERT\s+INTO\s+(?:public\.)?\"?{re.escape(table_name)}\"?\s*\(.*?\)\s*VALUES\s*.*?;",
        flags=re.IGNORECASE | re.DOTALL,
    )
    return pattern.search(content)


def _extract_values_and_tail(statement: str) -> Tuple[str, str]:
    values_pos = re.search(r"\bVALUES\b", statement, flags=re.IGNORECASE)
    if not values_pos:
        return "", ""

    body = statement[values_pos.end():].strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()

    in_string = False
    paren_depth = 0
    bracket_depth = 0
    i = 0

    while i < len(body):
        char = body[i]

        if char == "'":
            if in_string and i + 1 < len(body) and body[i + 1] == "'":
                i += 2
                continue
            in_string = not in_string
            i += 1
            continue

        if not in_string:
            if char == "(":
                paren_depth += 1
            elif char == ")":
                paren_depth = max(0, paren_depth - 1)
            elif char == "[":
                bracket_depth += 1
            elif char == "]":
                bracket_depth = max(0, bracket_depth - 1)

            if paren_depth == 0 and bracket_depth == 0:
                if body[i : i + 11].upper() == "ON CONFLICT":
                    return body[:i].rstrip(), body[i:].strip()
                if body[i : i + 9].upper() == "RETURNING":
                    return body[:i].rstrip(), body[i:].strip()

        i += 1

    return body.rstrip(), ""


def parse_supabase_seed_sql(content: str, table_name: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    match = _find_insert_statement(content, table_name)
    if not match:
        return rows

    statement = match.group(0)

    header_match = re.search(
        rf"INSERT\s+INTO\s+(?:public\.)?\"?{re.escape(table_name)}\"?\s*\((.*?)\)\s*VALUES",
        statement,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not header_match:
        return rows

    cols_raw = header_match.group(1)
    values_raw, _tail = _extract_values_and_tail(statement)

    columns = [c.strip().strip('"') for c in cols_raw.split(",")]
    tuples = _split_sql_tuples(values_raw)

    for tuple_raw in tuples:
        tuple_content = tuple_raw[1:-1]
        values = _split_sql_csv(tuple_content)
        row: Dict[str, Any] = {}
        for index, column in enumerate(columns):
            token = values[index] if index < len(values) else "NULL"
            row[column] = _parse_sql_value(token)
        rows.append(row)

    return rows


def _format_sql_value(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        if any(isinstance(item, (dict, list)) for item in value):
            text = json.dumps(value, ensure_ascii=False).replace("'", "''")
            return f"'{text}'::jsonb"
        items = ", ".join(_format_sql_value(item) for item in value)
        return f"ARRAY[{items}]"
    if isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False).replace("'", "''")
        return f"'{text}'::jsonb"

    text = str(value).replace("'", "''")
    return f"'{text}'"


def serialize_supabase_seed_sql(table_name: str, rows: List[Dict[str, Any]], schema_columns: List[str]) -> str:
    columns = [col for col in schema_columns if any(col in row for row in rows)]
    if not columns:
        columns = schema_columns

    if not rows:
        return f"-- Seed generated by DBEnrich for table {table_name}\n-- No rows\n"

    header = f"-- Seed generated by DBEnrich for table {table_name}\n"
    col_sql = ", ".join([f'"{col}"' for col in columns])

    tuple_lines = []
    for row in rows:
        values_sql = ", ".join(_format_sql_value(row.get(col)) for col in columns)
        tuple_lines.append(f"({values_sql})")

    body = ",\n  ".join(tuple_lines)
    return f"{header}INSERT INTO public.{table_name} ({col_sql}) VALUES\n  {body};\n"


def replace_table_insert_statement(
    original_content: str,
    table_name: str,
    rows: List[Dict[str, Any]],
    schema_columns: List[str],
) -> str:
    statement_match = _find_insert_statement(original_content, table_name)
    if not statement_match:
        return serialize_supabase_seed_sql(table_name, rows, schema_columns)

    statement = statement_match.group(0)
    header_match = re.search(
        rf"(INSERT\s+INTO\s+(?:public\.)?\"?{re.escape(table_name)}\"?\s*\((.*?)\)\s*VALUES)",
        statement,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not header_match:
        return original_content

    columns_from_statement = [c.strip().strip('"') for c in header_match.group(2).split(",")]
    columns = [col for col in columns_from_statement if any(col in row for row in rows)]
    if not columns:
        columns = [col for col in schema_columns if any(col in row for row in rows)] or columns_from_statement

    _values_blob, tail = _extract_values_and_tail(statement)
    col_sql = ", ".join([f'"{col}"' for col in columns])

    if rows:
        tuple_lines = []
        for row in rows:
            values_sql = ", ".join(_format_sql_value(row.get(col)) for col in columns)
            tuple_lines.append(f"({values_sql})")
        values_sql = ",\n".join(tuple_lines)
    else:
        values_sql = ""

    tail_sql = f"\n{tail}" if tail else ""
    new_statement = f'INSERT INTO "{table_name}" ({col_sql}) VALUES\n{values_sql}{tail_sql};'

    start, end = statement_match.span()
    return f"{original_content[:start]}{new_statement}{original_content[end:]}"


def load_data_source(
    target_path: str,
    source_kind: str,
    table_name: str,
) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    path = Path(target_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)

    kind = _detect_kind(path, source_kind)

    if kind == "sqlite":
        conn = connect_db(str(path))
        ensure_default_table(conn, table_name)
        schema = get_schema(conn, table_name)
        rows = fetch_rows(conn, table_name, limit=2000)
        return kind, schema, rows, {"conn": conn, "path": path, "table_name": table_name}

    if kind == "json":
        if path.exists():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                payload = []
        else:
            payload = []

        if isinstance(payload, dict):
            rows = payload.get(table_name)
            if not isinstance(rows, list):
                rows = []
        elif isinstance(payload, list):
            rows = payload
        else:
            rows = []

        rows = [dict(r) for r in rows if isinstance(r, dict)]
        schema = _normalize_schema_from_rows(rows)
        if not schema:
            schema = _normalize_schema_from_rows([
                {
                    "name": "",
                    "video_url": "",
                    "description": "",
                    "steps": "",
                    "tags": "",
                    "source": "",
                }
            ])

        return kind, schema, rows, {"path": path, "payload": payload, "table_name": table_name}

    if kind == "supabase_seed_sql":
        content = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
        rows = parse_supabase_seed_sql(content, table_name)
        schema = _normalize_schema_from_rows(rows)
        if not schema:
            schema = _normalize_schema_from_rows([
                {
                    "name": "",
                    "video_url": "",
                    "description": "",
                    "steps": "",
                    "tags": "",
                    "source": "",
                }
            ])

        return kind, schema, rows, {"path": path, "table_name": table_name, "content": content}

    raise ValueError(f"Source type not supported: {kind}")


def apply_and_persist(
    source_context: Dict[str, Any],
    source_kind: str,
    schema: List[Dict[str, Any]],
    operations: List[Dict[str, Any]],
    rows: List[Dict[str, Any]],
    dry_run: bool,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if source_kind == "sqlite":
        conn = source_context["conn"]
        table_name = source_context["table_name"]
        logs = apply_operations(
            conn=conn,
            table_name=table_name,
            schema=schema,
            operations=operations,
            dry_run=dry_run,
        )
        rows_after = fetch_rows(conn, table_name, limit=3000)
        conn.close()
        return logs, rows_after

    rows_after, logs = apply_operations_on_rows(rows, schema, operations, dry_run=dry_run)

    if dry_run:
        return logs, rows_after

    path: Path = source_context["path"]
    table_name = source_context["table_name"]

    if source_kind == "json":
        payload = source_context.get("payload")
        if isinstance(payload, dict):
            payload[table_name] = rows_after
            output = payload
        else:
            output = rows_after
        path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        return logs, rows_after

    if source_kind == "supabase_seed_sql":
        schema_columns = [c["name"] for c in schema]
        original_content = source_context.get("content", "")
        content = replace_table_insert_statement(original_content, table_name, rows_after, schema_columns)
        path.write_text(content, encoding="utf-8")
        return logs, rows_after

    raise ValueError(f"Source type not supported for persistence: {source_kind}")
