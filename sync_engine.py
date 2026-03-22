import json
import os
import re
from typing import Any, Dict, List

from openai import OpenAI


def _extract_json(raw: str) -> Dict[str, Any]:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).strip()
        raw = re.sub(r"```$", "", raw).strip()

    try:
        return json.loads(raw)
    except Exception:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError("No valid JSON found in model response")
        return json.loads(match.group(0))


def build_prompt(schema: List[Dict[str, Any]], existing_rows: List[Dict[str, Any]], corpus: str) -> str:
    return f"""
You are a dataset synchronization engine.

OBJECTIVE:
- Use resource information to modify a structured dataset.
- You must decide operations to insert, update, or delete rows.

RULES:
1) If a resource matches an existing row: use "upsert" or "update".
2) If it doesn't exist: use "insert" or "upsert".
3) If the resource clearly indicates deletion/obsolete/invalid: use "delete".
4) For long text fields (description, steps, notes, etc), you can use append_fields to append.
5) DO NOT invent columns that don't exist in the schema.
6) Use a stable match field (ideally name/title/id).

STRICT OUTPUT (JSON):
{{
  "operations": [
    {{
      "action": "upsert|insert|update|delete",
      "match": {{"column": "column", "value": "value"}},
      "data": {{"column": "value"}},
      "append_fields": ["description", "steps"],
      "reason": "why"
    }}
  ]
}}

SCHEMA:
{json.dumps(schema, ensure_ascii=False, indent=2)}

EXISTING ROWS (sample):
{json.dumps(existing_rows, ensure_ascii=False, indent=2)}

RESOURCES:
{corpus}
""".strip()


def build_prompt_with_vector_context(
        schema: List[Dict[str, Any]],
        existing_rows: List[Dict[str, Any]],
        corpus: str,
        vector_report: Dict[str, Any],
) -> str:
        return f"""
You are a dataset synchronization engine with vector matching support.

OBJECTIVE:
- Use resource information to modify a structured dataset.
- You must decide operations to insert, update, or delete rows.

RULES:
1) If a resource matches an existing row: use "upsert" or "update".
2) If it doesn't exist: use "insert" or "upsert".
3) If there are potentially obsolete/leftover rows (according to context), you can use "delete" carefully.
4) For long text fields (description, steps, notes, etc), use append_fields if applicable.
5) DO NOT invent columns that don't exist in the schema.
6) Use stable match (name/title/id) and avoid duplicate changes.

STRICT OUTPUT (JSON):
{{
    "operations": [
        {{
            "action": "upsert|insert|update|delete",
            "match": {{"column": "column", "value": "value"}},
            "data": {{"column": "value"}},
            "append_fields": ["description", "steps"],
            "reason": "why"
        }}
    ]
}}

SCHEMA:
{json.dumps(schema, ensure_ascii=False, indent=2)}

EXISTING ROWS (sample):
{json.dumps(existing_rows, ensure_ascii=False, indent=2)}

VECTOR ANALYSIS (matches/non-matches/leftovers):
{json.dumps(vector_report, ensure_ascii=False, indent=2)}

RESOURCES:
{corpus}
""".strip()


def build_refine_prompt(
        schema: List[Dict[str, Any]],
        existing_rows: List[Dict[str, Any]],
        corpus: str,
        vector_report: Dict[str, Any],
        current_operations: List[Dict[str, Any]],
        user_feedback: str,
) -> str:
        return f"""
Refine synchronization operations according to user feedback.

You must return ONLY JSON with format:
{{
    "operations": [ ... ]
}}

RULES:
- Respect schema, don't invent columns.
- Adjust insertions/updates/deletions according to feedback.
- Avoid duplicates.
- If feedback asks to "delete more", evaluate possible leftovers from vector analysis.
- If feedback asks to "add more", leverage non-matches from vector analysis.

SCHEMA:
{json.dumps(schema, ensure_ascii=False, indent=2)}

EXISTING ROWS:
{json.dumps(existing_rows, ensure_ascii=False, indent=2)}

VECTOR ANALYSIS:
{json.dumps(vector_report, ensure_ascii=False, indent=2)}

CURRENT OPERATIONS:
{json.dumps(current_operations, ensure_ascii=False, indent=2)}

USER FEEDBACK:
{user_feedback}

RESOURCES:
{corpus}
""".strip()


def propose_operations_with_llm(
    schema: List[Dict[str, Any]],
    existing_rows: List[Dict[str, Any]],
    corpus: str,
    model: str = "gpt-4o-mini",
    temperature: float = 0.1,
) -> List[Dict[str, Any]]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Falta OPENAI_API_KEY en variables de entorno")

    client = OpenAI(api_key=api_key)
    prompt = build_prompt(schema=schema, existing_rows=existing_rows, corpus=corpus)

    completion = client.chat.completions.create(
        model=model,
        temperature=temperature,
        messages=[
            {
                "role": "system",
                "content": "Devuelve solo JSON válido. Sin markdown ni texto extra.",
            },
            {"role": "user", "content": prompt},
        ],
    )

    content = completion.choices[0].message.content or "{}"
    payload = _extract_json(content)
    operations = payload.get("operations") or []
    return operations


def propose_operations_with_vector_llm(
    schema: List[Dict[str, Any]],
    existing_rows: List[Dict[str, Any]],
    corpus: str,
    vector_report: Dict[str, Any],
    model: str = "gpt-4o-mini",
    temperature: float = 0.1,
) -> List[Dict[str, Any]]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing OPENAI_API_KEY in environment variables")

    client = OpenAI(api_key=api_key)
    prompt = build_prompt_with_vector_context(
        schema=schema,
        existing_rows=existing_rows,
        corpus=corpus,
        vector_report=vector_report,
    )

    completion = client.chat.completions.create(
        model=model,
        temperature=temperature,
        messages=[
            {
                "role": "system",
                "content": "Return only valid JSON. No markdown or extra text.",
            },
            {"role": "user", "content": prompt},
        ],
    )

    content = completion.choices[0].message.content or "{}"
    payload = _extract_json(content)
    operations = payload.get("operations") or []
    return operations


def refine_operations_with_feedback(
    schema: List[Dict[str, Any]],
    existing_rows: List[Dict[str, Any]],
    corpus: str,
    vector_report: Dict[str, Any],
    current_operations: List[Dict[str, Any]],
    user_feedback: str,
    model: str = "gpt-4o-mini",
    temperature: float = 0.1,
) -> List[Dict[str, Any]]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing OPENAI_API_KEY in environment variables")

    client = OpenAI(api_key=api_key)
    prompt = build_refine_prompt(
        schema=schema,
        existing_rows=existing_rows,
        corpus=corpus,
        vector_report=vector_report,
        current_operations=current_operations,
        user_feedback=user_feedback,
    )

    completion = client.chat.completions.create(
        model=model,
        temperature=temperature,
        messages=[
            {
                "role": "system",
                "content": "Return only valid JSON. No markdown or extra text.",
            },
            {"role": "user", "content": prompt},
        ],
    )

    content = completion.choices[0].message.content or "{}"
    payload = _extract_json(content)
    operations = payload.get("operations") or []
    return operations


def fallback_heuristic_operations(schema: List[Dict[str, Any]], corpus: str) -> List[Dict[str, Any]]:
    col_names = [c["name"] for c in schema]
    match_col = "name" if "name" in col_names else ("title" if "title" in col_names else col_names[0])

    lines = [line.strip() for line in corpus.splitlines() if line.strip()]
    operations: List[Dict[str, Any]] = []

    name = None
    desc = []
    video_url = None
    steps = []

    for line in lines:
        lower = line.lower()
        if lower.startswith(("exercise:", "ejercicio:", "name:", "nombre:")):
            name = line.split(":", 1)[1].strip()
        elif "youtube.com" in line or "youtu.be" in line:
            video_url = line
        elif lower.startswith(("step", "paso")) or re.match(r"^\d+[\).\-]", line):
            steps.append(line)
        elif len(line) > 20:
            desc.append(line)

    if name:
        data: Dict[str, Any] = {}
        if "description" in col_names and desc:
            data["description"] = "\n".join(desc[:20])
        if "steps" in col_names and steps:
            data["steps"] = "\n".join(steps[:20])
        if "video_url" in col_names and video_url:
            data["video_url"] = video_url

        operations.append(
            {
                "action": "upsert",
                "match": {"column": match_col, "value": name},
                "data": data,
                "append_fields": [f for f in ["description", "steps"] if f in data],
                "reason": "Local heuristic without LLM",
            }
        )

    return operations


def vector_guided_heuristic_operations(
    schema: List[Dict[str, Any]],
    vector_report: Dict[str, Any],
) -> List[Dict[str, Any]]:
    col_names = [c["name"] for c in schema]
    match_col = "name" if "name" in col_names else ("title" if "title" in col_names else col_names[0])

    operations: List[Dict[str, Any]] = []

    for item in vector_report.get("matches", [])[:25]:
        chunk = str(item.get("chunk", "")).strip()
        if not chunk:
            continue

        candidate_name = None
        for pattern in [r"(?:exercise|ejercicio|name|nombre)\s*:\s*([^\n]+)", r"(?:title)\s*:\s*([^\n]+)"]:
            match = re.search(pattern, chunk, re.IGNORECASE)
            if match:
                candidate_name = match.group(1).strip()
                break

        if not candidate_name:
            candidate_name = item.get("best_match_excerpt", "")[:80].strip()

        data: Dict[str, Any] = {}
        if "description" in col_names:
            data["description"] = chunk[:500]

        operations.append(
            {
                "action": "update",
                "match": {"column": match_col, "value": candidate_name},
                "data": data,
                "append_fields": ["description"] if "description" in data else [],
                "reason": f"Vector match score={item.get('best_match_score')}",
            }
        )

    for item in vector_report.get("non_matches", [])[:25]:
        chunk = str(item.get("chunk", "")).strip()
        if not chunk:
            continue

        candidate_name = None
        for pattern in [r"(?:exercise|ejercicio|name|nombre)\s*:\s*([^\n]+)", r"(?:title)\s*:\s*([^\n]+)"]:
            match = re.search(pattern, chunk, re.IGNORECASE)
            if match:
                candidate_name = match.group(1).strip()
                break

        if not candidate_name:
            continue

        data = {}
        if "description" in col_names:
            data["description"] = chunk[:500]

        operations.append(
            {
                "action": "insert",
                "match": {"column": match_col, "value": candidate_name},
                "data": data,
                "reason": f"Vector non-match score={item.get('best_match_score')}",
            }
        )

    for item in vector_report.get("possible_obsolete_rows", [])[:10]:
        row = item.get("row") or {}
        match_value = row.get(match_col)
        if match_value in (None, ""):
            continue
        operations.append(
            {
                "action": "delete",
                "match": {"column": match_col, "value": match_value},
                "data": {},
                "reason": f"Possible leftover by vector score={item.get('best_score')}",
            }
        )

    return operations
