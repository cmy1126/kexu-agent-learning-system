"""Classroom material selection and LLM-backed Agent Skill pipeline."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .database import courses, materials, skill_executions, tasks, user_skill_configs, course_members, users
from .llm_service import LLMGenerationError, LLMService, LearningResult
from .skill_registry import REGISTRY, SkillRegistry, scheduler_backend
from .rag import ensure_course_index, retrieve
from .quality import evaluate_result


SKILLS = REGISTRY.public()

SEED_MATERIALS = [
    ("第 04 讲 · 操作系统基础.mp3", "audio", "48.2 MB", "课堂录音", "录音 08:42：进程是程序的一次执行过程。录音 19:06：进程有新建、就绪、运行、阻塞和终止五种状态。"),
    ("OS-04 进程与线程.pdf", "pdf", "3.8 MB", "课件", "进程管理、进程控制块、线程模型、进程状态转换、调度算法和临界区。"),
    ("计算机系统概论 · 第三章.pptx", "ppt", "12.6 MB", "课件", "第三章介绍操作系统基础，重点比较进程与线程，并说明上下文切换的开销。"),
    ("教材重点摘录.txt", "text", "86 KB", "教材文本", "进程负责资源隔离，线程负责执行与并发。访问共享数据时需要互斥和同步机制。"),
]
SEED_SIGNATURES = {(name, content) for name, _, _, _, content in SEED_MATERIALS}
SOURCE_MARKER = re.compile(r"^\[(PDF 第 \d+ 页|PPT 第 \d+ 页(?:：.*?)?|Word (?:标题|段落|表格) \d+|Audio 转写|Audio \d{2}:\d{2}:\d{2}\.\d{3} - \d{2}:\d{2}:\d{2}\.\d{3})\]$")
SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])|\n+")


def now() -> datetime:
    return datetime.now()


def seed_user_course(session: Session, user_id: int) -> dict:
    existing = session.execute(select(courses).where(courses.c.user_id == user_id).order_by(courses.c.id)).first()
    if existing:
        return dict(existing._mapping)
    course_result = session.execute(
        courses.insert().values(name="计算机科学导论", term="2026 春", chapter_count=12, created_at=now(), user_id=user_id)
    )
    course_id = course_result.inserted_primary_key[0]
    system_role = session.execute(select(users.c.role).where(users.c.id == user_id)).scalar_one_or_none()
    member_role = "teacher" if system_role in {"admin", "teacher"} else "student"
    session.execute(course_members.insert().values(course_id=course_id, user_id=user_id, role=member_role, joined_at=now()))
    session.execute(materials.insert(), [
        {"course_id": course_id, "name": name, "material_type": kind, "size": size, "tag": tag,
         "path": name, "content": content, "status": "ready", "created_at": now(), "user_id": user_id}
        for name, kind, size, tag, content in SEED_MATERIALS
    ])
    session.flush()
    return dict(session.execute(select(courses).where(courses.c.id == course_id)).first()._mapping)


def split_content_sentences(content: str) -> List[str]:
    result: List[str] = []
    seen = set()
    for piece in SENTENCE_SPLIT.split(content or ""):
        normalized = re.sub(r"\s+", " ", piece).strip(" ，,、。；;")
        if len(normalized) < 6 or normalized in seen:
            continue
        if any(message in normalized for message in ("当前标准库模式", "接入 Whisper 后", "等待对应解析器")):
            continue
        seen.add(normalized)
        result.append(normalized[:500])
    return result


def source_sentences(content: str, material_name: str) -> List[Tuple[str, str]]:
    """Read parser markers and attach a displayable citation to every sentence."""
    current_source = material_name
    result: List[Tuple[str, str]] = []
    for line in (content or "").splitlines():
        value = line.strip()
        marker = SOURCE_MARKER.match(value)
        if marker:
            if marker.group(1) == "Audio 转写":
                continue
            current_source = f"{material_name} · {marker.group(1)}"
            continue
        # Whisper often returns short utterances such as a single word or a
        # short phrase. Preserve those for audio sources instead of applying
        # the document-oriented six-character threshold.
        if material_name.lower().endswith((".mp3", ".wav", ".m4a")) and value:
            result.append((value, current_source))
        else:
            for sentence in split_content_sentences(value):
                result.append((sentence, current_source))
    return result


def material_public(row: dict) -> dict:
    created = row.get("created_at")
    if isinstance(created, datetime) and created.date() == datetime.now().date():
        date = created.strftime("今天 %H:%M")
    elif isinstance(created, datetime):
        date = created.strftime("%m 月 %d 日")
    else:
        date = str(created)
    content = (row.get("content") or "").strip()
    has_transcript = row.get("material_type") == "audio" and content and not content.startswith("音频文件已接收")
    return {"id": row["id"], "name": row["name"], "type": row["material_type"], "size": row["size"],
            "date": date, "tag": row["tag"], "status": row["status"], "has_transcript": bool(has_transcript)}


def history_public(row: dict) -> dict:
    created = row.get("created_at")
    if isinstance(created, datetime) and created.date() == datetime.now().date():
        date = created.strftime("今天 %H:%M")
    elif isinstance(created, datetime):
        date = created.strftime("%m 月 %d 日")
    else:
        date = str(created)
    kind = row["kind"]
    try:
        skill_count = len(json.loads(row.get("result_json") or "{}").get("skill_executions", []))
    except (TypeError, ValueError):
        skill_count = 0
    return {"id": row["id"], "title": row["title"], "kind": kind, "date": date,
            "status": "已完成" if row["status"] == "completed" else row["status"],
            "icon": "▤" if "笔记" in kind else "◇", "color": "blue" if "笔记" in kind else "mint",
            "skill_count": skill_count}


def _content_fingerprint(content: str) -> str:
    normalized = re.sub(r"\s+", "", content or "").lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def select_materials(session: Session, course_id: int, material_ids: Optional[Sequence[int]] = None) -> List[dict]:
    query = select(materials).where(materials.c.course_id == course_id, materials.c.status == "ready")
    if material_ids is not None:
        unique_ids = list(dict.fromkeys(int(value) for value in material_ids))
        if not unique_ids:
            raise ValueError("至少选择一份资料")
        query = query.where(materials.c.id.in_(unique_ids))
    rows = [dict(row._mapping) for row in session.execute(query.order_by(materials.c.id.desc())).all()]
    if material_ids is not None and len({row["id"] for row in rows}) != len(set(material_ids)):
        raise ValueError("部分资料不存在或不属于当前课程")

    deduplicated: List[dict] = []
    seen = set()
    for row in rows:
        content = (row.get("content") or "").strip()
        if not content:
            continue
        fingerprint = _content_fingerprint(content)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        deduplicated.append(row)
    if material_ids is None:
        real_materials = [row for row in deduplicated if (row.get("name"), (row.get("content") or "").strip()) not in SEED_SIGNATURES]
        if real_materials:
            deduplicated = real_materials
    return deduplicated


def build_source_context(rows: Sequence[dict], max_chars: int) -> Tuple[str, Dict[str, str], List[dict]]:
    """Build source chunks balanced across materials for reliable citations."""
    per_material: List[List[Tuple[str, str]]] = []
    source_materials = []
    for row in rows:
        per_material.append(source_sentences(row.get("content") or "", row["name"])[:80])
        source_materials.append({"id": row["id"], "name": row["name"], "type": row["material_type"],
                                 "tag": row["tag"], "preview": (row.get("content") or "")[:220]})
    lines: List[str] = []
    source_map: Dict[str, str] = {}
    used_chars = 0
    source_index = 1
    round_index = 0
    while any(round_index < len(chunks) for chunks in per_material):
        added = False
        for chunks in per_material:
            if round_index >= len(chunks):
                continue
            sentence, citation = chunks[round_index]
            source_id = f"S{source_index:04d}"
            line = f"[{source_id}] 来源：{citation}\n内容：{sentence}\n"
            if used_chars + len(line) > max_chars:
                return "\n".join(lines), source_map, source_materials
            lines.append(line)
            source_map[source_id] = citation
            used_chars += len(line)
            source_index += 1
            added = True
        if not added:
            break
        round_index += 1
    return "\n".join(lines), source_map, source_materials


def build_rag_context(session: Session, course_id: int, rows: Sequence[dict], query: str,
                      max_chars: int, material_ids: Optional[Sequence[int]] = None) -> Tuple[str, Dict[str, str]]:
    """Build a grounded prompt from ranked chunks while preserving stable citations."""
    allowed = set(material_ids or [row["id"] for row in rows])
    ranked = retrieve(session, course_id, query, limit=16, material_ids=list(allowed))
    # A generic title should not arbitrarily replace the balanced source context;
    # retrieval is used when the query has actual lexical evidence.
    if not ranked:
        return "", {}
    lines: List[str] = []
    source_map: Dict[str, str] = {}
    used = 0
    for index, chunk in enumerate(ranked, 1):
        source_id = f"S{index:04d}"
        citation = str(chunk.get("source") or chunk.get("metadata_json") or "课程资料")
        line = f"[{source_id}] 来源：{citation}\n内容：{chunk.get('content', '')}\n"
        if used + len(line) > max_chars:
            break
        lines.append(line)
        source_map[source_id] = citation
        used += len(line)
    return "\n".join(lines), source_map


def _source_text(source_ids: Iterable[str], source_map: Dict[str, str]) -> str:
    citations = []
    for source_id in source_ids:
        citation = source_map.get(source_id)
        if citation and citation not in citations:
            citations.append(citation)
    if not citations:
        raise LLMGenerationError("模型返回了不存在的资料来源")
    return "；".join(citations)


def _validate_llm_sources(generated: LearningResult, source_map: Dict[str, str]) -> None:
    groups = [generated.notes, generated.knowledge, generated.difficulty, generated.outline, generated.exercises]
    for group in groups:
        for item in group:
            if not item.source_ids or any(source_id not in source_map for source_id in item.source_ids):
                raise LLMGenerationError("模型返回了无效的资料引用")


def result_from_llm(generated: LearningResult, source_map: Dict[str, str]) -> dict:
    _validate_llm_sources(generated, source_map)
    return {
        "title": generated.title,
        "summary": generated.summary,
        "notes": [{"title": x.title, "content": x.content, "bullet_points": x.bullet_points,
                   "source": _source_text(x.source_ids, source_map)} for x in generated.notes],
        "knowledge": [{"title": x.title, "summary": x.summary, "source": _source_text(x.source_ids, source_map),
                       "uploaded": True} for x in generated.knowledge],
        "difficulty": [{"label": x.label, "title": x.title, "detail": x.detail, "level": x.level,
                        "source": _source_text(x.source_ids, source_map)} for x in generated.difficulty],
        "outline": [{"title": x.title, "detail": x.detail, "time": x.time,
                     "source": _source_text(x.source_ids, source_map)} for x in generated.outline],
        "exercises": [{"type": x.type, "question": x.question, "options": x.options, "answer": x.answer,
                       "explanation": x.explanation, "source": _source_text(x.source_ids, source_map)}
                      for x in generated.exercises],
    }


def _short_title(sentence: str) -> str:
    value = re.sub(r"^[一二三四五六七八九十0-9]+[、.．]\s*", "", sentence).strip()
    for separator in ("：", ":", "是", "指", "包括"):
        head = value.split(separator, 1)[0].strip()
        if 2 <= len(head) <= 30:
            return head
    return value[:26] + ("…" if len(value) > 26 else "")


def _filename_title(filename: str) -> str:
    return re.sub(r"\.(pdf|pptx|docx|txt|md|csv|mp3|wav|m4a)$", "", filename, flags=re.IGNORECASE).strip()[:120]


def local_fallback_result(rows: Sequence[dict], source_map: Dict[str, str], title_hint: str) -> dict:
    """Grounded extractive fallback for missing credentials or request failures."""
    if not source_map:
        raise ValueError("所选资料没有可生成的文本内容")
    citation_ids: Dict[str, List[str]] = {}
    for source_id, citation in source_map.items():
        citation_ids.setdefault(citation, []).append(source_id)
    sentences: List[Tuple[str, str, str]] = []
    seen = set()
    for row in rows:
        for sentence, citation in source_sentences(row.get("content") or "", row["name"]):
            key = re.sub(r"\s+", "", sentence).lower()
            if key in seen or citation not in citation_ids:
                continue
            seen.add(key)
            sentences.append((citation_ids[citation][0], sentence, citation))
            if len(sentences) >= 24:
                break
    if not sentences:
        raise ValueError("所选资料没有可生成的有效句子")

    ranked = sorted(sentences, key=lambda item: (
        sum(keyword in item[1] for keyword in ("重点", "核心", "必须", "需要", "关系", "区别", "过程", "原因")),
        len(item[1])), reverse=True)
    chosen = ranked[:min(8, len(ranked))]
    knowledge = [{"title": _short_title(sentence), "summary": sentence, "source": citation, "uploaded": True}
                 for _, sentence, citation in chosen]
    notes = []
    for row in rows[:6]:
        excerpts = source_sentences(row.get("content") or "", row["name"])[:3]
        if excerpts:
            notes.append({"title": _filename_title(row["name"]),
                          "content": "。".join(sentence.rstrip("。") for sentence, _ in excerpts) + "。",
                          "bullet_points": [sentence for sentence, _ in excerpts[1:]],
                          "source": "；".join(dict.fromkeys(citation for _, citation in excerpts))})
    if len(notes) == 1:
        notes.append({"title": "核心内容回顾",
                      "content": "。".join(item["summary"].rstrip("。") for item in knowledge[:3]) + "。",
                      "bullet_points": [], "source": "；".join(dict.fromkeys(x["source"] for x in knowledge[:3]))})
    difficulty = []
    for index, (_, sentence, citation) in enumerate(ranked[:min(4, len(ranked))], 1):
        explicit = any(keyword in sentence for keyword in ("重点", "核心", "必须", "需要"))
        difficulty.append({"label": f"重点 {index:02d}" if explicit else f"关注 {index:02d}",
                           "title": _short_title(sentence),
                           "detail": f"复习时应先准确复述，再说明它与上下文的关系：{sentence}",
                           "level": "高优先级" if explicit else "建议掌握", "source": citation})
    outline = [{"title": f"复习：{item['title']}",
                "detail": f"根据资料复述该知识点，并用自己的语言解释：{item['summary']}",
                "time": f"{6 + index * 2} 分钟", "source": item["source"]}
               for index, item in enumerate(knowledge[:5])]
    exercises = [{"type": "简答题", "question": f"根据课堂资料，简述“{item['title']}”的主要内容。",
                  "options": [], "answer": item["summary"],
                  "explanation": "答案直接来自对应资料；作答时应保留原文中的核心条件和关系。",
                  "source": item["source"]} for item in knowledge[:3]]
    first_title = _filename_title(rows[0]["name"]) if rows else "课堂学习成果"
    requested_title = title_hint.strip()
    title = requested_title if requested_title and requested_title != "第 04 讲 · 操作系统基础" else first_title
    return {"title": title,
            "summary": f"本次成果严格依据 {len(rows)} 份课堂资料整理，提取了 {len(knowledge)} 个可追溯知识点。当前为本地抽取式结果；配置大语言模型后将进一步完成语义归纳和跨资料关系分析。",
            "notes": notes, "knowledge": knowledge, "difficulty": difficulty,
            "outline": outline, "exercises": exercises}


def _skill_preferences(session: Session, user_id: int) -> str:
    if not user_id:
        return ""
    rows = session.execute(select(user_skill_configs.c.skill_name, user_skill_configs.c.config_json).where(
        user_skill_configs.c.user_id == user_id,
        user_skill_configs.c.skill_name.in_(["NoteGenerationSkill", "KnowledgeExtractionSkill",
                                             "DifficultyAnalysisSkill", "ReviewOutlineSkill",
                                             "ExerciseGenerationSkill"]))).all()
    preferences = []
    for skill_name, config_json in rows:
        try:
            config = json.loads(config_json or "{}")
        except (TypeError, ValueError):
            continue
        prompt = str(config.get("system_prompt") or "").strip()
        if prompt:
            preferences.append(f"{skill_name}：{prompt[:1000]}（粒度：{config.get('granularity', 'standard')}）")
    return "\n".join(preferences)


def _record_executions(session: Session, task_id: str, started: float, result: dict,
                       source_count: int, context_length: int, mode: str,
                       registry: SkillRegistry = REGISTRY) -> List[dict]:
    assessment = result.get("quality") or evaluate_result(result)
    quality = ("结构检查通过；事实仍需对照原文核验" if assessment.get("passed")
               else "结果待改进：" + "；".join(assessment.get("warnings") or ["请核查生成内容"]))
    outputs = {
        "DocumentParsingSkill": ("读取已解析课件和教材", f"已读取 {source_count} 个去重资料来源"),
        "ContentFusionSkill": ("筛选、去重并融合资料", f"已构建 {context_length} 字符可引用上下文"),
        "NoteGenerationSkill": ("生成结构化课堂笔记", f"已生成 {len(result['notes'])} 个笔记章节"),
        "KnowledgeExtractionSkill": ("提取概念、关系和条件", f"已提取 {len(result['knowledge'])} 个知识点"),
        "DifficultyAnalysisSkill": ("按依赖和认知复杂度分析", f"已分析 {len(result['difficulty'])} 个重点难点"),
        "ReviewOutlineSkill": ("按知识依赖规划复习", f"已生成 {len(result['outline'])} 步复习提纲"),
        "ExerciseGenerationSkill": ("根据资料生成带解析习题", f"已生成 {len(result['exercises'])} 道习题"),
        "QualityCheckSkill": ("检查来源与结构", quality),
    }
    # Execute the registered handlers through the same dependency graph used by
    # production scheduling.  The handlers here expose the completed pipeline
    # artifacts; future Skills can be registered without changing persistence.
    handlers = {
        name: (lambda state, skill=name: {"skill_outputs": {
            **state.get("skill_outputs", {}), skill: outputs[skill][1]}})
        for name in outputs
    }
    execution_state = registry.run({"result": result}, ["QualityCheckSkill"], handlers=handlers)
    plan = [(spec.name, outputs[spec.name][0], execution_state.get("skill_outputs", {}).get(spec.name, outputs[spec.name][1]))
            for spec in registry.plan(["QualityCheckSkill"])]
    duration = max(1, int((time.perf_counter() - started) * 1000))
    executions = []
    for skill_name, input_summary, output_summary in plan:
        session.execute(skill_executions.insert().values(task_id=task_id, skill_name=skill_name,
                        status="completed", input_summary=input_summary, output_summary=output_summary,
                        duration_ms=duration, created_at=now()))
        executions.append({"skill": skill_name, "status": "completed", "duration_ms": duration,
                           "output": output_summary})
    return executions


def run_skill_pipeline(session: Session, task_id: str, course_id: int, user_id: int = 0,
                       title_hint: str = "", material_ids: Optional[Sequence[int]] = None,
                       llm_service: Optional[LLMService] = None) -> dict:
    started = time.perf_counter()
    service = llm_service or LLMService()
    # Keep a durable lexical index in sync before constructing the grounded prompt.
    indexed_chunks = ensure_course_index(session, course_id)
    rows = select_materials(session, course_id, material_ids)
    # Whole-course notes need balanced coverage across selected materials;
    # title retrieval alone can discard most of the original evidence.
    context, source_map, _ = build_source_context(rows, service.config.max_input_chars)
    source_materials = [{"id": row["id"], "name": row["name"], "type": row["material_type"],
                        "tag": row["tag"], "preview": (row.get("content") or "")[:220],
                        "content": row.get("content") or ""} for row in rows]
    if not source_map:
        raise ValueError("没有可用于生成的资料文本，请先上传并解析资料")
    generation_mode = "local_fallback"
    fallback_reason = "llm_not_configured"
    fallback_code = "llm_not_configured"
    fallback_detail = "尚未配置可用的大语言模型"
    quality_attempts = 0
    if service.configured:
        try:
            preferences = _skill_preferences(session, user_id)
            generated = service.generate(context, title_hint, preferences)
            result = result_from_llm(generated, source_map)
            assessment = evaluate_result({**result, "sources": len(rows), "generation_mode": "llm"})
            if not assessment["passed"]:
                # Retry once using actionable feedback. A failed repair must not
                # discard a valid first response and replace it with extraction.
                quality_attempts = 1
                try:
                    corrected = service.generate(context, title_hint, preferences +
                        "\n上一次结果存在这些问题，请重新组织并修正：" + "；".join(assessment["warnings"]))
                    candidate = result_from_llm(corrected, source_map)
                    candidate_quality = evaluate_result({**candidate, "sources": len(rows), "generation_mode": "llm"})
                    if candidate_quality["score"] >= assessment["score"]:
                        result = candidate
                except LLMGenerationError:
                    pass
            generation_mode = "llm"
            fallback_reason = ""
            fallback_code = ""
            fallback_detail = ""
        except LLMGenerationError as exc:
            result = local_fallback_result(rows, source_map, title_hint)
            fallback_reason = "llm_request_failed"
            fallback_code = exc.code
            fallback_detail = str(exc)
    else:
        result = local_fallback_result(rows, source_map, title_hint)
    result.update({"context_length": len(context), "sources": len(rows), "source_materials": source_materials,
                   "content_preview": context[:1200],
                   "generated_from_upload": any((row.get("name"), (row.get("content") or "").strip()) not in SEED_SIGNATURES for row in rows),
                   "generation_mode": generation_mode,
                   "rag": {"indexed_chunks": indexed_chunks, "backend": "lexical"},
                   "scheduler": {"backend": scheduler_backend(), "plan": [spec.name for spec in REGISTRY.plan(["QualityCheckSkill"])]},
                   "llm": {**service.status(), "used": generation_mode == "llm",
                           "fallback_reason": fallback_reason, "fallback_code": fallback_code,
                           "fallback_detail": fallback_detail}})
    result["quality"] = evaluate_result(result)
    result["quality"]["repair_attempts"] = quality_attempts
    result["skill_executions"] = _record_executions(session, task_id, started, result, len(rows), len(context), generation_mode)
    session.execute(update(tasks).where(tasks.c.id == task_id).values(
        status="completed", title=result["title"], result_json=json.dumps(result, ensure_ascii=False)))
    session.commit()
    return result
