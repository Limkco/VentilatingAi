"""Local-only chunk result aggregation; optional synthesis is restricted to loopback Ollama."""
from __future__ import annotations

import json

from .model_adapter import OllamaAdapter


def _result_text(result) -> str:
    if isinstance(result, dict):
        for field in ("answer", "summary", "text", "output"):
            value = result.get(field)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return json.dumps(result, ensure_ascii=False, sort_keys=True)
    if isinstance(result, str):
        return result.strip()
    return json.dumps(result, ensure_ascii=False, sort_keys=True)


def merge_chunk_results(results: list, *, local_model: str | None = None,
                        local_model_url: str = "http://127.0.0.1:11434",
                        timeout: float = 120) -> dict:
    """Merge results in the client process; optionally ask a loopback-only local model.

    The deterministic fallback preserves input order and removes exact duplicate
    paragraphs; it does not invent cross-chunk facts or imply semantic verification.
    """
    if not isinstance(results, list) or not results:
        raise ValueError("at least one chunk result is required")
    texts = [_result_text(result) for result in results]
    ordered_paragraphs = []
    seen = set()
    for index, text in enumerate(texts, 1):
        for paragraph in text.splitlines() or [text]:
            paragraph = paragraph.strip()
            if paragraph and paragraph not in seen:
                seen.add(paragraph)
                ordered_paragraphs.append((index, paragraph))
    rule_answer = "\n\n".join(f"[片段 {index}] {paragraph}" for index, paragraph in ordered_paragraphs)
    if not local_model:
        return {"answer": rule_answer, "merge_method": "local-ordered-rules",
                "semantic_synthesis": False, "chunk_count": len(results)}
    prompt = (
        "仅根据下列按顺序排列的文本片段结果，合并成一份忠实、连贯的中文答复。"
        "不要补充片段中没有的事实；若片段矛盾请指出。此合并只在用户本机执行。\n\n"
        + "\n\n".join(f"片段 {index}:\n{text}" for index, text in enumerate(texts, 1))
    )
    try:
        merged = OllamaAdapter(local_model, local_model_url, timeout).generate(prompt)
        return {"answer": merged["answer"], "merge_method": "local-loopback-ollama",
                "semantic_synthesis": True, "model": local_model, "chunk_count": len(results)}
    except Exception:
        return {"answer": rule_answer, "merge_method": "local-ordered-rules",
                "semantic_synthesis": False, "merge_fallback": "local_model_unavailable",
                "chunk_count": len(results)}
