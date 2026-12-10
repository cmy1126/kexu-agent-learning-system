"""PDF、PPTX、DOCX 和纯文本文档解析器。"""

from __future__ import annotations

import io
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, List


# 兼容从旧 SQLite 迁移而来的 MySQL TEXT 列。后续 RAG 会将全文切块持久化，
# 当前阶段先为笔记生成保存最多约 60 KB 的 UTF-8 文本。
MAX_EXTRACTED_BYTES = 60_000
TRUNCATION_NOTICE = "\n\n[系统提示：文档内容过长，已按 60 KB 截断]"


class DocumentParseError(ValueError):
    """文件无法被安全、完整地解析。"""


@dataclass
class ParseResult:
    content: str
    parser: str
    unit_name: str
    unit_count: int
    extracted_units: int
    char_count: int
    warnings: List[str] = field(default_factory=list)

    def public_metadata(self) -> dict:
        payload = asdict(self)
        payload.pop("content")
        return payload


def _normalize_text(value: str) -> str:
    lines = []
    for line in (value or "").replace("\x00", "").splitlines():
        normalized = re.sub(r"[ \t\u00a0]+", " ", line).strip()
        if normalized:
            lines.append(normalized)
    return "\n".join(lines)


def _limit_utf8(content: str) -> tuple:
    encoded = content.encode("utf-8")
    if len(encoded) <= MAX_EXTRACTED_BYTES:
        return content, False
    notice = TRUNCATION_NOTICE.encode("utf-8")
    available = MAX_EXTRACTED_BYTES - len(notice)
    shortened = encoded[:available].decode("utf-8", errors="ignore").rstrip()
    return shortened + TRUNCATION_NOTICE, True


def _join_limited(parts: Iterable[str]) -> tuple:
    content = "\n\n".join(part for part in parts if part).strip()
    return _limit_utf8(content)


def _ensure_content(content: str, filename: str, kind: str) -> None:
    if content.strip():
        return
    if kind == "PDF":
        raise DocumentParseError(f"{filename} 未提取到文字，文件可能是扫描版 PDF；后续需要接入 OCR。")
    raise DocumentParseError(f"{filename} 未提取到可用文字，请检查文件内容是否为空。")


def parse_pdf(raw: bytes, filename: str) -> ParseResult:
    try:
        import fitz
    except ImportError as exc:
        raise DocumentParseError("服务器未安装 PyMuPDF，无法解析 PDF。") from exc

    try:
        document = fitz.open(stream=raw, filetype="pdf")
    except Exception as exc:
        raise DocumentParseError(f"{filename} 不是有效的 PDF 文件或文件已经损坏。") from exc

    try:
        if document.needs_pass:
            raise DocumentParseError(f"{filename} 是加密 PDF，请先移除密码后再上传。")
        parts: List[str] = []
        empty_pages: List[int] = []
        for index, page in enumerate(document, start=1):
            text = _normalize_text(page.get_text("text", sort=True))
            if not text:
                empty_pages.append(index)
                continue
            parts.append(f"[PDF 第 {index} 页]\n{text}")
        content, truncated = _join_limited(parts)
        _ensure_content(content, filename, "PDF")
        warnings = []
        if empty_pages:
            preview = "、".join(str(page) for page in empty_pages[:10])
            suffix = "等" if len(empty_pages) > 10 else ""
            warnings.append(f"第 {preview}{suffix} 页未检测到可提取文字")
        if truncated:
            warnings.append("提取结果超过字符上限，已截断")
        return ParseResult(content, "PyMuPDF", "页", document.page_count, len(parts), len(content), warnings)
    finally:
        document.close()


def _shape_text(shape) -> List[str]:
    texts: List[str] = []
    if getattr(shape, "shape_type", None) == 6 and hasattr(shape, "shapes"):
        for child in shape.shapes:
            texts.extend(_shape_text(child))
        return texts
    if getattr(shape, "has_text_frame", False):
        for paragraph in shape.text_frame.paragraphs:
            text = _normalize_text(paragraph.text)
            if text:
                texts.append(text)
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            cells = [_normalize_text(cell.text) for cell in row.cells]
            text = " | ".join(cell for cell in cells if cell)
            if text:
                texts.append(text)
    return texts


def parse_pptx(raw: bytes, filename: str) -> ParseResult:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise DocumentParseError("服务器未安装 python-pptx，无法解析 PPTX。") from exc

    try:
        presentation = Presentation(io.BytesIO(raw))
    except Exception as exc:
        raise DocumentParseError(f"{filename} 不是有效的 PPTX 文件或文件已经损坏。") from exc

    parts: List[str] = []
    empty_slides: List[int] = []
    for index, slide in enumerate(presentation.slides, start=1):
        texts: List[str] = []
        for shape in slide.shapes:
            texts.extend(_shape_text(shape))
        text = _normalize_text("\n".join(texts))
        if not text:
            empty_slides.append(index)
            continue
        title = _normalize_text(slide.shapes.title.text) if slide.shapes.title is not None else ""
        marker = f"[PPT 第 {index} 页" + (f"：{title[:80]}" if title else "") + "]"
        parts.append(f"{marker}\n{text}")

    content, truncated = _join_limited(parts)
    _ensure_content(content, filename, "PPTX")
    warnings = []
    if empty_slides:
        preview = "、".join(str(slide) for slide in empty_slides[:10])
        suffix = "等" if len(empty_slides) > 10 else ""
        warnings.append(f"第 {preview}{suffix} 页未检测到可提取文字")
    if truncated:
        warnings.append("提取结果超过字符上限，已截断")
    return ParseResult(content, "python-pptx", "幻灯片", len(presentation.slides), len(parts), len(content), warnings)


def _table_text(table) -> str:
    rows = []
    for row in table.rows:
        cells = [_normalize_text(cell.text) for cell in row.cells]
        value = " | ".join(cell for cell in cells if cell)
        if value:
            rows.append(value)
    return "\n".join(rows)


def parse_docx(raw: bytes, filename: str) -> ParseResult:
    try:
        from docx import Document
        from docx.table import Table
    except ImportError as exc:
        raise DocumentParseError("服务器未安装 python-docx，无法解析 DOCX。") from exc

    try:
        document = Document(io.BytesIO(raw))
    except Exception as exc:
        raise DocumentParseError(f"{filename} 不是有效的 DOCX 文件或文件已经损坏。") from exc

    parts: List[str] = []
    paragraph_number = 0
    table_number = 0
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            table_number += 1
            text = _table_text(block)
            if text:
                parts.append(f"[Word 表格 {table_number}]\n{text}")
            continue
        text = _normalize_text(block.text)
        if not text:
            continue
        paragraph_number += 1
        style_name = getattr(getattr(block, "style", None), "name", "") or ""
        label = "标题" if style_name.lower().startswith("heading") or style_name.startswith("标题") else "段落"
        parts.append(f"[Word {label} {paragraph_number}]\n{text}")

    content, truncated = _join_limited(parts)
    _ensure_content(content, filename, "DOCX")
    warnings = ["提取结果超过字符上限，已截断"] if truncated else []
    return ParseResult(content, "python-docx", "内容块", len(parts), len(parts), len(content), warnings)


def parse_text(raw: bytes, filename: str) -> ParseResult:
    encoding = "utf-8-sig"
    try:
        content = raw.decode(encoding)
    except UnicodeDecodeError:
        encoding = "gb18030"
        try:
            content = raw.decode(encoding)
        except UnicodeDecodeError:
            encoding = "utf-8"
            content = raw.decode(encoding, errors="replace")
    content = _normalize_text(content)
    _ensure_content(content, filename, "文本")
    content, truncated = _limit_utf8(content)
    warnings = ["提取结果超过字符上限，已截断"] if truncated else []
    return ParseResult(content, f"text/{encoding}", "文本", 1, 1, len(content), warnings)


def parse_document(raw: bytes, filename: str, material_type: str) -> ParseResult:
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        return parse_pdf(raw, filename)
    if extension == ".pptx":
        return parse_pptx(raw, filename)
    if extension == ".docx":
        return parse_docx(raw, filename)
    if extension in {".txt", ".md", ".csv"}:
        return parse_text(raw, filename)
    if material_type == "audio":
        content = "音频文件已接收。接入 Whisper 后将在这里写入带时间戳的课堂转写。"
        return ParseResult(content, "pending-whisper", "音频", 1, 0, len(content), ["尚未执行语音转写"])
    raise DocumentParseError(f"暂不支持解析 {extension or '无扩展名'} 文件。")
