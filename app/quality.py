"""Deterministic structural checks for generated learning artifacts."""
from __future__ import annotations

import re
from typing import Any


GROUPS = {
    "notes": ("content", 24),
    "knowledge": ("summary", 18),
    "difficulty": ("detail", 24),
    "outline": ("detail", 20),
    "exercises": ("explanation", 18),
}


def evaluate_result(result: dict[str, Any]) -> dict[str, Any]:
    items = [item for group in GROUPS for item in (result.get(group) or []) if isinstance(item, dict)]
    cited = sum(bool(str(item.get("source") or "").strip()) for item in items)
    citation_coverage = cited / len(items) if items else 0.0
    completeness = sum(bool(result.get(group)) for group in GROUPS) / len(GROUPS)

    details = []
    distinct_text = []
    for group, (detail_key, minimum_length) in GROUPS.items():
        for item in (result.get(group) or []):
            if not isinstance(item, dict):
                continue
            detail = " ".join(str(item.get(key) or "").strip() for key in
                              ("content", "summary", "detail", "question", "answer", "explanation"))
            details.append(len(detail) >= minimum_length)
            distinct_text.append(re.sub(r"[\W_]+", "", str(item.get(detail_key) or "").lower()))
    detail_coverage = sum(details) / len(details) if details else 0.0
    useful_text = [value for value in distinct_text if value]
    diversity = len(set(useful_text)) / len(useful_text) if useful_text else 0.0

    source_count = int(result.get("sources") or 0)
    groundedness = min(1.0, citation_coverage) if source_count else 0.0
    generation_mode = result.get("generation_mode", "llm")
    used_model = generation_mode == "llm"
    score = round((citation_coverage * 0.30 + completeness * 0.20 + detail_coverage * 0.25
                   + diversity * 0.15 + float(used_model) * 0.10) * 100, 1)

    warnings = []
    if not all(bool(result.get(group)) for group in GROUPS):
        warnings.append("学习成果栏目不完整。")
    if citation_coverage < 1:
        warnings.append("部分内容缺少资料来源引用。")
    if detail_coverage < 0.8:
        warnings.append("部分内容过短，缺少可用于复习的解释。")
    if diversity < 0.8:
        warnings.append("栏目内容存在重复，建议减少重复表述。")
    if not used_model:
        reason = ((result.get("llm") or {}).get("fallback_detail") or
                  "模型未完成语义生成，当前内容来自本地原文抽取。")
        warnings.append(f"当前使用原文抽取结果，不能视为完整的语义整理：{reason}")

    passed = (score >= 75 and citation_coverage == 1 and detail_coverage >= 0.8
              and diversity >= 0.8 and used_model and completeness == 1)
    return {
        "score": score,
        "passed": passed,
        "citation_coverage": round(citation_coverage, 3),
        "completeness": round(completeness, 3),
        "detail_coverage": round(detail_coverage, 3),
        "diversity": round(diversity, 3),
        "groundedness": round(groundedness, 3),
        "item_count": len(items),
        "source_count": source_count,
        "warnings": warnings,
        "checks": {
            "has_title": bool(result.get("title")),
            "has_summary": bool(result.get("summary")),
            "all_items_cited": bool(items) and cited == len(items),
            "sufficient_detail": detail_coverage >= 0.8,
            "non_repetitive": diversity >= 0.8,
            "used_language_model": used_model,
            "heuristic_only": True,
        },
    }
