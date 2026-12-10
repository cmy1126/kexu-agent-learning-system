"""Small dependency-free RAG index used by the classroom pipeline.

It stores sentence windows in SQL and ranks them with a lexical BM25-like score.
This keeps the feature usable offline while leaving an embedding backend swappable.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from typing import Iterable, List, Optional, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .database import materials, rag_chunks
from .embedding import encode, embedding_status

TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]{2,}")

def _tokens(text: str) -> List[str]:
    tokens: List[str] = []
    for value in TOKEN_RE.findall(text or ""):
        value = value.lower()
        tokens.append(value)
        # Lightweight segmentation for Chinese text without pulling in jieba.
        if re.search(r"[\u4e00-\u9fff]", value):
            tokens.extend(value[index:index + 2] for index in range(len(value) - 1))
    return tokens

def _windows(text: str, size: int = 3, overlap: int = 1) -> Iterable[tuple[str, dict]]:
    sentences = [x.strip() for x in re.split(r"(?<=[。！？；.!?;])|\n+", text or "") if x.strip()]
    if not sentences:
        return
    step = max(1, size - overlap)
    for start in range(0, len(sentences), step):
        chunk = " ".join(sentences[start:start + size]).strip()
        if len(chunk) >= 8:
            yield chunk[:1800], {"sentence_start": start, "sentence_end": min(len(sentences), start + size)}
        if start + size >= len(sentences):
            break

def index_material(session: Session, material: dict) -> int:
    """Rebuild one material's chunks; idempotent on content hash."""
    content = str(material.get("content") or "")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    existing = session.execute(select(rag_chunks).where(
        rag_chunks.c.material_id == material["id"], rag_chunks.c.content_hash == digest
    )).mappings().first()
    if existing and (not embedding_status()["enabled"] or existing.get("embedding_json")):
        return 0
    if existing:
        session.execute(delete(rag_chunks).where(rag_chunks.c.material_id == material["id"]))
    count = 0
    metadata = {}
    for index, (chunk, window_meta) in enumerate(_windows(content)):
        marker = re.search(r"\[(?:PDF (?:第|绗?)\s*(\d+)\s*页|PPT (?:第|绗?)\s*(\d+)\s*页|Audio\s+(\d{2}):(\d{2}):(\d{2})\.(\d{3})\s*-\s*(\d{2}):(\d{2}):(\d{2})\.(\d{3}))\]", chunk)
        page = int(marker.group(1) or 0) if marker and marker.group(1) else None
        slide = int(marker.group(2) or 0) if marker and marker.group(2) else None
        start_ms = end_ms = None
        if marker and marker.group(3):
            start_ms = ((int(marker.group(3)) * 60 + int(marker.group(4))) * 60 + int(marker.group(5))) * 1000 + int(marker.group(6))
            end_ms = ((int(marker.group(7)) * 60 + int(marker.group(8))) * 60 + int(marker.group(9))) * 1000 + int(marker.group(10))
        metadata = {**window_meta, "name": material.get("name"), "type": material.get("material_type")}
        vector = encode(chunk)
        session.execute(rag_chunks.insert().values(
            material_id=material["id"], course_id=material["course_id"], chunk_index=index,
            content=chunk, content_hash=digest,
            metadata_json=json.dumps(metadata, ensure_ascii=False),
            page_number=page, slide_number=slide, start_ms=start_ms, end_ms=end_ms,
            section_title=None,
            embedding_json=json.dumps(vector) if vector else None,
            embedding_model=embedding_status().get("model"),
            created_at=datetime.now(),
        ))
        count += 1
    return count

def ensure_course_index(session: Session, course_id: int) -> int:
    rows = session.execute(select(materials).where(materials.c.course_id == course_id, materials.c.status == "ready")).mappings().all()
    count = sum(index_material(session, dict(row)) for row in rows)
    session.flush()
    return count

def retrieve(session: Session, course_id: int, query: str, limit: int = 8,
             material_ids: Optional[Sequence[int]] = None) -> List[dict]:
    ensure_course_index(session, course_id)
    statement = select(rag_chunks).where(rag_chunks.c.course_id == course_id)
    if material_ids:
        statement = statement.where(rag_chunks.c.material_id.in_(list(material_ids)))
    rows = session.execute(statement).mappings().all()
    query_terms = set(_tokens(query))
    if not query_terms:
        return [dict(row) for row in rows[:limit]]
    scored = []
    query_vector = encode(query)
    document_frequency = {term: sum(term in _tokens(row["content"]) for row in rows) for term in query_terms}
    total = max(1, len(rows))
    for row in rows:
        terms = _tokens(row["content"])
        tf = sum(terms.count(term) for term in query_terms)
        idf = sum(math.log(1 + (total - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5)) for term in query_terms)
        phrase_bonus = 1.0 if query.strip() and query.strip().lower() in row["content"].lower() else 0.0
        lexical = (tf / math.sqrt(max(1, len(terms)))) * idf + phrase_bonus
        semantic = 0.0
        if query_vector and row.get("embedding_json"):
            try:
                vector = json.loads(row["embedding_json"])
                semantic = sum(a * b for a, b in zip(query_vector, vector))
            except (TypeError, ValueError):
                semantic = 0.0
        score = 0.55 * lexical + 0.45 * semantic if query_vector else lexical
        if score:
            item = dict(row); item["score"] = round(score, 6)
            item["source"] = _source_label(item)
            scored.append(item)
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:limit]

def _source_label(row: dict) -> str:
    name = row.get("metadata_json")
    try:
        metadata = json.loads(name or "{}")
    except (TypeError, ValueError):
        metadata = {}
    label = str(metadata.get("name") or "课程资料")
    if row.get("page_number"):
        return f"{label} / 第 {row['page_number']} 页"
    if row.get("slide_number"):
        return f"{label} / 幻灯片 {row['slide_number']}"
    if row.get("start_ms") is not None and row.get("end_ms") is not None:
        return f"{label} / {row['start_ms'] / 1000:.3f}s-{row['end_ms'] / 1000:.3f}s"
    return label
