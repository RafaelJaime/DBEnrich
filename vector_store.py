from __future__ import annotations

import json
from typing import Any, Dict, List

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


def _row_to_text(row: Dict[str, Any]) -> str:
    parts: List[str] = []
    for key, value in row.items():
        if value is None:
            continue
        text = str(value).strip()
        if text:
            parts.append(f"{key}: {text}")
    return " | ".join(parts)


def split_corpus(corpus: str) -> List[str]:
    chunks = [part.strip() for part in corpus.split("\n\n") if part.strip()]
    clean = [c for c in chunks if len(c) >= 20]
    return clean[:300]


def build_vector_report(
    rows: List[Dict[str, Any]],
    corpus: str,
    similarity_threshold: float = 0.32,
    max_items: int = 40,
) -> Dict[str, Any]:
    row_texts = [_row_to_text(r) for r in rows]
    chunk_texts = split_corpus(corpus)

    if not row_texts or not chunk_texts:
        return {
            "matches": [],
            "non_matches": [{"chunk": c} for c in chunk_texts[:max_items]],
            "possible_obsolete_rows": rows[:max_items],
            "stats": {
                "rows": len(rows),
                "chunks": len(chunk_texts),
                "matches": 0,
                "non_matches": min(len(chunk_texts), max_items),
                "possible_obsolete_rows": min(len(rows), max_items),
            },
        }

    corpus_docs = row_texts + chunk_texts
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
    matrix = vectorizer.fit_transform(corpus_docs)

    row_matrix = matrix[: len(row_texts)]
    chunk_matrix = matrix[len(row_texts) :]

    scores = cosine_similarity(chunk_matrix, row_matrix)

    matches: List[Dict[str, Any]] = []
    non_matches: List[Dict[str, Any]] = []

    for chunk_index, row_scores in enumerate(scores):
        best_row_idx = int(row_scores.argmax())
        best_score = float(row_scores[best_row_idx])
        item = {
            "chunk": chunk_texts[chunk_index],
            "best_match_row_index": best_row_idx,
            "best_match_score": round(best_score, 4),
            "best_match_excerpt": row_texts[best_row_idx][:280],
        }
        if best_score >= similarity_threshold:
            matches.append(item)
        else:
            non_matches.append(item)

    row_max_scores = scores.max(axis=0)
    obsolete_candidates: List[Dict[str, Any]] = []
    for row_index, max_score in enumerate(row_max_scores):
        if float(max_score) < (similarity_threshold * 0.7):
            obsolete_candidates.append(
                {
                    "row_index": int(row_index),
                    "best_score": round(float(max_score), 4),
                    "row": rows[row_index],
                }
            )

    matches = sorted(matches, key=lambda x: x["best_match_score"], reverse=True)[:max_items]
    non_matches = sorted(non_matches, key=lambda x: x["best_match_score"])[:max_items]
    obsolete_candidates = sorted(obsolete_candidates, key=lambda x: x["best_score"])[:max_items]

    return {
        "matches": matches,
        "non_matches": non_matches,
        "possible_obsolete_rows": obsolete_candidates,
        "stats": {
            "rows": len(rows),
            "chunks": len(chunk_texts),
            "matches": len(matches),
            "non_matches": len(non_matches),
            "possible_obsolete_rows": len(obsolete_candidates),
        },
    }


def report_to_text(report: Dict[str, Any]) -> str:
    stats = report.get("stats", {})
    lines = [
        "Resumen vectorial:",
        f"- Filas existentes: {stats.get('rows', 0)}",
        f"- Fragmentos de recursos: {stats.get('chunks', 0)}",
        f"- Coincidencias detectadas: {stats.get('matches', 0)}",
        f"- No coincidencias detectadas: {stats.get('non_matches', 0)}",
        f"- Posibles filas sobrantes: {stats.get('possible_obsolete_rows', 0)}",
    ]

    for item in report.get("non_matches", [])[:5]:
        lines.append(f"  - [no_match score={item.get('best_match_score')}] {item.get('chunk', '')[:120]}")

    for item in report.get("possible_obsolete_rows", [])[:5]:
        row = item.get("row") or {}
        row_name = row.get("name") or row.get("title") or json.dumps(row, ensure_ascii=False)[:80]
        lines.append(f"  - [sobrante score={item.get('best_score')}] {row_name}")

    return "\n".join(lines)
