"""三种课堂文档解析器的单元与上传接口测试。"""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
from pathlib import Path


PROJECT_DIR = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(PROJECT_DIR / "vendor"))
sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(PROJECT_DIR / ".venv" / "Lib" / "site-packages"))

TEST_DIR = Path(tempfile.mkdtemp(prefix="kexu-document-test-"))
TEST_DB = TEST_DIR / "test.sqlite3"
os.environ["KEXU_DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

import fitz  # noqa: E402
from docx import Document  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.util import Inches  # noqa: E402

from app.document_parser import DocumentParseError, parse_document  # noqa: E402
import app.main as main_module  # noqa: E402
from app.database import engine  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def pdf_bytes() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Process scheduling and context switching")
    page = document.new_page()
    page.insert_text((72, 72), "Round-robin uses a configurable time slice")
    payload = document.tobytes()
    document.close()
    return payload


def pptx_bytes() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Process states"
    slide.placeholders[1].text = "Ready\nRunning\nBlocked"
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Scheduling comparison"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
    table.cell(0, 0).text = "Algorithm"
    table.cell(0, 1).text = "Feature"
    table.cell(1, 0).text = "RR"
    table.cell(1, 1).text = "Time slice"
    stream = io.BytesIO()
    presentation.save(stream)
    return stream.getvalue()


def docx_bytes() -> bytes:
    document = Document()
    document.add_heading("Concurrency", level=1)
    document.add_paragraph("A critical section accesses shared state.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Concept"
    table.cell(0, 1).text = "Purpose"
    table.cell(1, 0).text = "Mutex"
    table.cell(1, 1).text = "Mutual exclusion"
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def test_parsers() -> None:
    pdf = parse_document(pdf_bytes(), "lesson.pdf", "pdf")
    assert pdf.parser == "PyMuPDF" and pdf.unit_count == 2
    assert "[PDF 第 1 页]" in pdf.content and "context switching" in pdf.content

    ppt = parse_document(pptx_bytes(), "slides.pptx", "ppt")
    assert ppt.parser == "python-pptx" and ppt.unit_count == 2
    assert "[PPT 第 1 页：Process states]" in ppt.content and "Time slice" in ppt.content

    word = parse_document(docx_bytes(), "chapter.docx", "docx")
    assert word.parser == "python-docx" and word.unit_count == 3
    assert "[Word 标题 1]" in word.content and "Mutual exclusion" in word.content

    long_text = parse_document(("课堂内容" * 20_000).encode("utf-8"), "long.txt", "text")
    assert len(long_text.content.encode("utf-8")) <= 60_000
    assert long_text.warnings == ["提取结果超过字符上限，已截断"]

    try:
        parse_document(b"not-a-pdf", "broken.pdf", "pdf")
    except DocumentParseError:
        pass
    else:
        raise AssertionError("损坏的 PDF 应返回解析错误")


def test_upload_api() -> None:
    main_module.UPLOAD_DIR = TEST_DIR / "uploads"
    main_module.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with TestClient(main_module.app) as client:
        register = client.post(
            "/api/auth/register",
            json={"username": "document_user", "email": "document@example.com", "password": "test123456"},
        )
        assert register.status_code == 201, register.text
        headers = {"Authorization": "Bearer " + register.json()["token"]}
        samples = [
            ("lesson.pdf", pdf_bytes(), "application/pdf", "PyMuPDF"),
            ("slides.pptx", pptx_bytes(), "application/vnd.openxmlformats-officedocument.presentationml.presentation", "python-pptx"),
            ("chapter.docx", docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "python-docx"),
        ]
        for filename, payload, media_type, parser in samples:
            response = client.post("/api/materials", headers=headers, files={"file": (filename, payload, media_type)})
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["parsing"]["parser"] == parser
            assert body["parsing"]["char_count"] > 0
            assert body["parsed_preview"].startswith("[")

        broken = client.post(
            "/api/materials",
            headers=headers,
            files={"file": ("broken.pdf", b"not-a-pdf", "application/pdf")},
        )
        assert broken.status_code == 422


def main() -> None:
    try:
        test_parsers()
        test_upload_api()
        print("DOCUMENT_PARSERS_OK", {"pdf": "PyMuPDF", "pptx": "python-pptx", "docx": "python-docx"})
    finally:
        engine.dispose()
        shutil.rmtree(TEST_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
