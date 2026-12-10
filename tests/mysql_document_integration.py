"""针对已运行的 MySQL + FastAPI 执行三格式在线集成测试。"""

from __future__ import annotations

import io
import os
import secrets
import sys
from pathlib import Path


PROJECT_DIR = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(PROJECT_DIR / "vendor"))
sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(PROJECT_DIR / ".venv" / "Lib" / "site-packages"))

for line in (PROJECT_DIR / ".env").read_text(encoding="utf-8").splitlines():
    if line.startswith("KEXU_DATABASE_URL="):
        os.environ["KEXU_DATABASE_URL"] = line.split("=", 1)[1]
        break

import fitz  # noqa: E402
import httpx  # noqa: E402
from docx import Document  # noqa: E402
from pptx import Presentation  # noqa: E402


def build_samples() -> list:
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "A process is the basic resource allocation unit.")
    page = pdf.new_page()
    page.insert_text((72, 72), "Round robin scheduling uses a configurable time slice.")
    pdf_payload = pdf.tobytes()
    pdf.close()

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Scheduling Concepts"
    slide.placeholders[1].text = "Ready queues hold runnable processes."
    ppt_stream = io.BytesIO()
    presentation.save(ppt_stream)

    word = Document()
    word.add_paragraph("A mutex provides mutual exclusion for a critical section.")
    word_stream = io.BytesIO()
    word.save(word_stream)

    return [
        ("live-lesson.pdf", pdf_payload, "application/pdf", "PyMuPDF", "[PDF 第 1 页]"),
        (
            "live-slides.pptx",
            ppt_stream.getvalue(),
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "python-pptx",
            "[PPT 第 1 页",
        ),
        (
            "live-chapter.docx",
            word_stream.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "python-docx",
            "[Word 段落 1]",
        ),
    ]


def cleanup(user_id: int) -> None:
    from sqlalchemy import delete, select
    from app.database import (
        SessionLocal,
        courses,
        materials,
        sessions,
        skill_executions,
        tasks,
        user_skill_configs,
        user_llm_configs,
        users,
    )

    with SessionLocal() as db:
        course_ids = db.execute(select(courses.c.id).where(courses.c.user_id == user_id)).scalars().all()
        material_rows = db.execute(select(materials.c.path).where(materials.c.user_id == user_id)).all()
        task_ids = db.execute(select(tasks.c.id).where(tasks.c.user_id == user_id)).scalars().all()
        if task_ids:
            db.execute(delete(skill_executions).where(skill_executions.c.task_id.in_(task_ids)))
            db.execute(delete(tasks).where(tasks.c.id.in_(task_ids)))
        db.execute(delete(materials).where(materials.c.user_id == user_id))
        if course_ids:
            db.execute(delete(courses).where(courses.c.id.in_(course_ids)))
        db.execute(delete(sessions).where(sessions.c.user_id == user_id))
        db.execute(delete(user_skill_configs).where(user_skill_configs.c.user_id == user_id))
        db.execute(delete(user_llm_configs).where(user_llm_configs.c.user_id == user_id))
        db.execute(delete(users).where(users.c.id == user_id))
        db.commit()

    for (stored_path,) in material_rows:
        path = PROJECT_DIR / "storage" / "uploads" / (stored_path or "")
        if stored_path and path.is_file():
            path.unlink()


def main() -> None:
    username = "doc_live_" + secrets.token_hex(4)
    user_id = None
    try:
        with httpx.Client(base_url="http://127.0.0.1:4181", timeout=30) as client:
            register = client.post(
                "/api/auth/register",
                json={"username": username, "email": username + "@example.com", "password": "test123456"},
            )
            register.raise_for_status()
            user_id = register.json()["user"]["id"]
            headers = {"Authorization": "Bearer " + register.json()["token"]}
            uploads = []
            for filename, payload, media_type, parser, marker in build_samples():
                response = client.post(
                    "/api/materials",
                    headers=headers,
                    files={"file": (filename, payload, media_type)},
                )
                response.raise_for_status()
                body = response.json()
                assert body["parsing"]["parser"] == parser, body
                assert marker in body["parsed_preview"], body
                uploads.append({"file": filename, "parser": parser, "chars": body["parsing"]["char_count"]})

            generate = client.post(
                "/api/tasks/generate",
                headers=headers,
                json={"title": "文档解析在线验证"},
            )
            generate.raise_for_status()
            result = generate.json()["result"]
            sources = [item.get("source", "") for item in result.get("knowledge", []) if item.get("uploaded")]
            assert any("PDF 第 1 页" in source for source in sources), sources
            assert any("PPT 第 1 页" in source for source in sources), sources
            assert any("Word 段落 1" in source for source in sources), sources
            assert len(result["skill_executions"]) == 8
            print("MYSQL_DOCUMENT_UPLOAD_OK", {"uploads": uploads, "citations": sources, "skills": 8})
    finally:
        if user_id is not None:
            cleanup(user_id)


if __name__ == "__main__":
    main()
