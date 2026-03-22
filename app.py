import json
import shutil
from datetime import datetime
from typing import Any, Dict, List, Tuple
from pathlib import Path

import gradio as gr
from dotenv import load_dotenv

from data_source import apply_and_persist, load_data_source
from parsers import collect_resource_corpus
from sync_engine import (
    fallback_heuristic_operations,
    propose_operations_with_llm,
    propose_operations_with_vector_llm,
    refine_operations_with_feedback,
    vector_guided_heuristic_operations,
)
from vector_store import build_vector_report, report_to_text

load_dotenv()


def summarize_logs(logs: List[Dict[str, Any]]) -> str:
    total = len(logs)
    ok = sum(1 for x in logs if x.get("status") == "ok")
    skipped = sum(1 for x in logs if x.get("status") == "skipped")

    lines = [
        f"- Total proposed operations: {total}",
        f"- Successfully executed: {ok}",
        f"- Skipped: {skipped}",
    ]

    for item in logs[:30]:
        action = item.get("action", "?")
        match = item.get("match", "")
        reason = item.get("reason", "")
        status = item.get("status", "")
        lines.append(f"  - [{status}] {action} {match} -> {reason}")

    return "\n".join(lines)


def _make_output_copy(input_path: Path) -> Path:
    output_dir = Path("./outputs").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{input_path.stem}_enriched{input_path.suffix}"

    if output_path.exists():
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = output_dir / f"{input_path.stem}_enriched_{timestamp}{input_path.suffix}"

    shutil.copy2(input_path, output_path)
    return output_path


def _parse_operations_json(raw_json: str) -> List[Dict[str, Any]]:
    parsed = json.loads(raw_json) if raw_json.strip() else []
    if isinstance(parsed, dict) and "operations" in parsed:
        parsed = parsed["operations"]
    if not isinstance(parsed, list):
        raise ValueError("Operations must be a JSON list")
    return parsed


def analyze_resources(
    base_dataset_file: Any,
    source_kind: str,
    table_name: str,
    files: List[Any],
    urls: str,
    free_text: str,
    use_llm: bool,
    model_name: str,
    temperature: float,
) -> Tuple[str, str, List[Dict[str, Any]], List[Dict[str, Any]], str, str, Dict[str, Any]]:
    if not base_dataset_file:
        return "", "", [], [], "[]", "You must upload a target base file (.json/.sql/.seed/.db)", {}

    input_path = Path(getattr(base_dataset_file, "name", str(base_dataset_file))).expanduser().resolve()
    if not input_path.exists():
        return "", "", [], [], "[]", "Target base file doesn't exist or is not accessible", {}

    kind, schema, existing_rows, source_context = load_data_source(
        target_path=str(input_path),
        source_kind=source_kind,
        table_name=table_name,
    )

    payload = collect_resource_corpus(files=files, raw_urls=urls, free_text=free_text)
    corpus = payload["corpus"]

    if not corpus.strip():
        return (
            json.dumps(schema, ensure_ascii=False, indent=2),
            "",
            [],
            existing_rows,
            "[]",
            "No useful content found in resources.",
            {},
        )

    vector_report = build_vector_report(existing_rows, corpus)
    vector_summary = report_to_text(vector_report)

    try:
        if use_llm:
            operations = propose_operations_with_vector_llm(
                schema=schema,
                existing_rows=existing_rows,
                corpus=corpus,
                vector_report=vector_report,
                model=model_name,
                temperature=temperature,
            )
        else:
            operations = vector_guided_heuristic_operations(schema=schema, vector_report=vector_report)
            if not operations:
                operations = fallback_heuristic_operations(schema=schema, corpus=corpus)
    except Exception as exc:
        return (
            json.dumps(schema, ensure_ascii=False, indent=2),
            vector_summary,
            [],
            existing_rows,
            "[]",
            f"Error generating operations: {exc}",
            {},
        )

    if not operations:
        return (
            json.dumps(schema, ensure_ascii=False, indent=2),
            vector_summary,
            [],
            existing_rows,
            "[]",
            "Analysis didn't generate operations.",
            {},
        )

    for op in operations:
        data = op.get("data")
        if isinstance(data, dict) and "source" in [c["name"] for c in schema]:
            data["source"] = payload["source_json"]

    summary = f"Proposal generated for '{kind}' - {datetime.now().isoformat(timespec='seconds')}\n"
    summary += f"- Proposed operations: {len(operations)}\n"
    summary += "- Review/edit operations JSON and apply changes to download final file."

    state = {
        "schema": schema,
        "existing_rows": existing_rows,
        "corpus": corpus,
        "vector_report": vector_report,
        "source_json": payload.get("source_json", "[]"),
    }

    return (
        json.dumps(schema, ensure_ascii=False, indent=2),
        vector_summary,
        vector_report.get("matches", []),
        vector_report.get("non_matches", []),
        json.dumps(operations, ensure_ascii=False, indent=2),
        summary,
        state,
    )


def refine_with_feedback(
    operations_json: str,
    feedback: str,
    analysis_state: Dict[str, Any],
    use_llm: bool,
    model_name: str,
    temperature: float,
) -> Tuple[str, str]:
    if not feedback.strip():
        return operations_json, "No feedback sent; current operations are kept."

    if not analysis_state:
        return operations_json, "No previous analysis. Click '1) Analyze matches' first."

    try:
        current_operations = _parse_operations_json(operations_json)
    except Exception as exc:
        return operations_json, f"Invalid operations JSON: {exc}"

    if not use_llm:
        return operations_json, "Feedback refinement requires LLM enabled."

    try:
        refined = refine_operations_with_feedback(
            schema=analysis_state.get("schema", []),
            existing_rows=analysis_state.get("existing_rows", []),
            corpus=analysis_state.get("corpus", ""),
            vector_report=analysis_state.get("vector_report", {}),
            current_operations=current_operations,
            user_feedback=feedback,
            model=model_name,
            temperature=temperature,
        )
    except Exception as exc:
        return operations_json, f"Error refining with feedback: {exc}"

    summary = f"Refinement applied. Previous operations: {len(current_operations)} | new: {len(refined)}"
    return json.dumps(refined, ensure_ascii=False, indent=2), summary


def apply_final_changes(
    base_dataset_file: Any,
    source_kind: str,
    table_name: str,
    operations_json: str,
    analysis_state: Dict[str, Any],
) -> Tuple[str, List[Dict[str, Any]], str]:
    if not base_dataset_file:
        return "You must upload target base file.", [], ""

    input_path = Path(getattr(base_dataset_file, "name", str(base_dataset_file))).expanduser().resolve()
    if not input_path.exists():
        return "Target base file doesn't exist.", [], ""

    try:
        operations = _parse_operations_json(operations_json)
    except Exception as exc:
        return f"Invalid operations JSON: {exc}", [], ""

    output_path = _make_output_copy(input_path)
    kind, schema, existing_rows, source_context = load_data_source(
        target_path=str(output_path),
        source_kind=source_kind,
        table_name=table_name,
    )

    source_json = analysis_state.get("source_json") if analysis_state else None
    if source_json:
        for op in operations:
            data = op.get("data")
            if isinstance(data, dict) and "source" in [c["name"] for c in schema]:
                data["source"] = source_json

    logs, rows_after = apply_and_persist(
        source_context=source_context,
        source_kind=kind,
        schema=schema,
        operations=operations,
        rows=existing_rows,
        dry_run=False,
    )

    summary = f"Changes applied in '{kind}' - {datetime.now().isoformat(timespec='seconds')}\n"
    summary += summarize_logs(logs)
    summary += f"\n\nFile generated: {output_path}"

    return summary, rows_after, str(output_path)


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="DBEnrich - Resource Sync") as demo:
        gr.Markdown("""
# DBEnrich (Python + Gradio)
Upload the original database + new resources and work in 3 steps:
1) Detect matches/non-matches with vector search.
2) Review/edit operations or give LLM feedback to refine them.
3) Apply changes and download final file.
""")

        with gr.Row():
            with gr.Column():
                gr.Markdown("### Original DB")
                base_dataset_file = gr.File(label="File (.db/.json/.sql/.seed)", file_count="single")
                source_kind = gr.Dropdown(
                    choices=["auto", "sqlite", "json", "supabase_seed_sql"],
                    value="auto",
                    label="Source type",
                )
                table_name = gr.Textbox(value="exercises", label="Table")
            
            with gr.Column():
                gr.Markdown("### Resources")
                files = gr.File(label="Files", file_count="multiple")
                urls = gr.Textbox(label="URLs", lines=3)
                free_text = gr.Textbox(label="Text / tutorial / post", lines=6)

        with gr.Row():
            use_llm = gr.Checkbox(value=True, label="Use LLM (OpenAI)")
            model_name = gr.Textbox(value="gpt-4o-mini", label="Model")
            temperature = gr.Slider(minimum=0.0, maximum=1.0, value=0.1, step=0.05, label="Temperature")

        analyze_btn = gr.Button("1) Analyze matches", variant="primary")

        schema_out = gr.Code(label="Detected schema", language="json")
        vector_summary_out = gr.Textbox(label="Vector summary", lines=10)
        matches_out = gr.JSON(label="Detected matches")
        non_matches_out = gr.JSON(label="Detected non-matches")
        operations_editor = gr.Code(label="Proposed operations (editable JSON)", language="json", value="[]")
        summary_out = gr.Textbox(label="Summary", lines=12)

        with gr.Row():
            feedback_in = gr.Textbox(label="Feedback to refine operations", lines=3)
            refine_btn = gr.Button("2) Refine with feedback")
        refine_summary = gr.Textbox(label="Refinement summary", lines=3)

        apply_btn = gr.Button("3) Apply changes and generate file", variant="primary")
        table_out = gr.Dataframe(label="Rows after sync", wrap=True)
        output_file = gr.File(label="Download final file")

        analysis_state = gr.State(value={})

        analyze_btn.click(
            fn=analyze_resources,
            inputs=[base_dataset_file, source_kind, table_name, files, urls, free_text, use_llm, model_name, temperature],
            outputs=[schema_out, vector_summary_out, matches_out, non_matches_out, operations_editor, summary_out, analysis_state],
        )

        refine_btn.click(
            fn=refine_with_feedback,
            inputs=[operations_editor, feedback_in, analysis_state, use_llm, model_name, temperature],
            outputs=[operations_editor, refine_summary],
        )

        apply_btn.click(
            fn=apply_final_changes,
            inputs=[base_dataset_file, source_kind, table_name, operations_editor, analysis_state],
            outputs=[summary_out, table_out, output_file],
        )

    return demo


def main() -> None:
    app = build_ui()
    app.launch()


if __name__ == "__main__":
    main()
