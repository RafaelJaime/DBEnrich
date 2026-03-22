import json
import re
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader


def parse_pdf(file_path: str) -> str:
    reader = PdfReader(file_path)
    chunks = []
    for page in reader.pages:
        chunks.append(page.extract_text() or "")
    return "\n".join(chunks).strip()


def parse_tabular(file_path: str) -> str:
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix == ".csv":
        df = pd.read_csv(file_path)
    elif suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path)
    elif suffix == ".json":
        df = pd.DataFrame(pd.read_json(file_path))
    else:
        return ""

    return df.head(300).to_json(orient="records", force_ascii=False)


def parse_text_file(file_path: str) -> str:
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        return parse_pdf(file_path)
    if suffix in {".csv", ".xlsx", ".xls", ".json"}:
        return parse_tabular(file_path)

    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def scrape_url(url: str, timeout: int = 20) -> str:
    response = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.extract()

    text = " ".join(soup.get_text(separator=" ").split())
    return text[:40000]


def split_urls(raw_urls: str) -> List[str]:
    if not raw_urls:
        return []

    parts = re.split(r"[\n,;\s]+", raw_urls.strip())
    return [p for p in parts if p.startswith("http://") or p.startswith("https://")]


def collect_resource_corpus(files: List[Any], raw_urls: str, free_text: str) -> Dict[str, Any]:
    corpus_parts: List[str] = []
    source_list: List[str] = []

    for file_obj in files or []:
        file_path = getattr(file_obj, "name", None) or str(file_obj)
        parsed = parse_text_file(file_path)
        if parsed:
            corpus_parts.append(f"[FILE:{Path(file_path).name}]\n{parsed}")
            source_list.append(Path(file_path).name)

    for url in split_urls(raw_urls):
        try:
            body = scrape_url(url)
            corpus_parts.append(f"[URL:{url}]\n{body}")
            source_list.append(url)
        except Exception as exc:
            corpus_parts.append(f"[URL_ERROR:{url}] {exc}")

    if free_text and free_text.strip():
        corpus_parts.append(f"[TEXT]\n{free_text.strip()}")
        source_list.append("manual_text")

    merged = "\n\n".join(corpus_parts)
    if len(merged) > 120000:
        merged = merged[:120000]

    return {
        "corpus": merged,
        "sources": source_list,
        "source_json": json.dumps(source_list, ensure_ascii=False),
    }
