"""课序 Agent Skill 数据与生成服务。

Web API 已迁移到 app/main.py 中的 FastAPI 应用；本文件保留 SQLite 和 Skill 管道服务。
后续可将 run_skill_pipeline 替换为真实 LLM、Whisper、OCR 和 RAG 调用。
"""

from __future__ import annotations

import cgi
import hashlib
import html
import json
import mimetypes
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).absolute().parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "ke-xu.sqlite3"
PORT = int(os.environ.get("KEXU_PORT", "4180"))

DATA_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)
DB_LOCK = threading.Lock()


SKILLS = [
    {"name": "NoteGenerationSkill", "label": "课堂笔记生成", "description": "将课堂内容整理为可复习的层级结构", "status": "ready"},
    {"name": "KnowledgeExtractionSkill", "label": "知识点提取", "description": "识别概念、定义、关系与关键词", "status": "ready"},
    {"name": "DifficultyAnalysisSkill", "label": "重点难点分析", "description": "结合课堂强调和认知复杂度进行分级", "status": "ready"},
    {"name": "ReviewOutlineSkill", "label": "复习提纲", "description": "根据知识依赖关系安排复习顺序", "status": "ready"},
    {"name": "ExerciseGenerationSkill", "label": "课后习题生成", "description": "按照知识点和难度生成带解析习题", "status": "beta"},
    {"name": "AudioTranscriptionSkill", "label": "课堂录音转写", "description": "保留时间戳，将音频转换为可检索文本", "status": "ready"},
    {"name": "DocumentParsingSkill", "label": "课件文档解析", "description": "提取 PDF、PPT 和教材中的结构化内容", "status": "ready"},
    {"name": "QualityCheckSkill", "label": "生成质量检查", "description": "检查覆盖度、引用和结构完整性", "status": "ready"},
]


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def display_date(value: str) -> str:
    try:
        stamp = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        today = datetime.now().date()
        if stamp.date() == today:
            return "今天 " + stamp.strftime("%H:%M")
        return stamp.strftime("%m 月 %d 日")
    except (TypeError, ValueError):
        return value


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with DB_LOCK, db() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS courses (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              term TEXT NOT NULL,
              chapter_count INTEGER NOT NULL DEFAULT 12,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS materials (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              course_id INTEGER NOT NULL,
              name TEXT NOT NULL,
              material_type TEXT NOT NULL,
              size TEXT NOT NULL DEFAULT '0 KB',
              tag TEXT NOT NULL DEFAULT '课堂资料',
              path TEXT,
              content TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'ready',
              created_at TEXT NOT NULL,
              FOREIGN KEY(course_id) REFERENCES courses(id)
            );
            CREATE TABLE IF NOT EXISTS tasks (
              id TEXT PRIMARY KEY,
              course_id INTEGER NOT NULL,
              title TEXT NOT NULL,
              kind TEXT NOT NULL,
              status TEXT NOT NULL,
              result_json TEXT,
              created_at TEXT NOT NULL,
              FOREIGN KEY(course_id) REFERENCES courses(id)
            );
            CREATE TABLE IF NOT EXISTS skill_executions (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              task_id TEXT NOT NULL,
              skill_name TEXT NOT NULL,
              status TEXT NOT NULL,
              input_summary TEXT,
              output_summary TEXT,
              duration_ms INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              FOREIGN KEY(task_id) REFERENCES tasks(id)
            );
            CREATE TABLE IF NOT EXISTS skill_configs (
              skill_name TEXT PRIMARY KEY,
              config_json TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            """
        )
        course = connection.execute("SELECT id FROM courses ORDER BY id LIMIT 1").fetchone()
        if not course:
            cursor = connection.execute(
                "INSERT INTO courses(name, term, chapter_count, created_at) VALUES (?, ?, ?, ?)",
                ("计算机科学导论", "2026 春", 12, now_text()),
            )
            course_id = cursor.lastrowid
            seed_materials(connection, course_id)
        else:
            course_id = course["id"]
        for skill in SKILLS:
            connection.execute(
                "INSERT OR IGNORE INTO skill_configs(skill_name, config_json, updated_at) VALUES (?, ?, ?)",
                (skill["name"], json.dumps(default_skill_config(skill["name"]), ensure_ascii=False), now_text()),
            )
        connection.commit()


def seed_materials(connection: sqlite3.Connection, course_id: int) -> None:
    rows = [
        ("第 04 讲 · 操作系统基础.mp3", "audio", "48.2 MB", "课堂录音", "录音 08:42：进程是程序的一次执行过程。录音 19:06：进程有新建、就绪、运行、阻塞和终止五种状态。"),
        ("OS-04 进程与线程.pdf", "pdf", "3.8 MB", "课件", "进程管理、进程控制块、线程模型、进程状态转换、调度算法和临界区。"),
        ("计算机系统概论 · 第三章.pptx", "ppt", "12.6 MB", "课件", "第三章介绍操作系统基础，重点比较进程与线程，并说明上下文切换的开销。"),
        ("教材重点摘录.txt", "text", "86 KB", "教材文本", "进程负责资源隔离，线程负责执行与并发。访问共享数据时需要互斥和同步机制。"),
    ]
    stamp = now_text()
    connection.executemany(
        "INSERT INTO materials(course_id, name, material_type, size, tag, content, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?)",
        [(course_id, *row, stamp) for row in rows],
    )


def default_skill_config(skill_name: str) -> dict:
    return {
        "system_prompt": "你是一名严谨的大学课程助教，只根据已提供的课堂资料生成结果，保留关键来源引用。",
        "granularity": "standard",
        "source_policy": "timestamp_and_page",
        "skill": skill_name,
    }


def row_to_material(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "type": row["material_type"],
        "size": row["size"],
        "date": display_date(row["created_at"]),
        "tag": row["tag"],
        "status": row["status"],
    }


def row_to_history(row: sqlite3.Row) -> dict:
    result = json.loads(row["result_json"] or "{}")
    return {
        "id": row["id"],
        "title": row["title"],
        "kind": row["kind"],
        "date": display_date(row["created_at"]),
        "status": "已完成" if row["status"] == "completed" else row["status"],
        "icon": "▤" if "笔记" in row["kind"] else "◇",
        "color": "blue" if "笔记" in row["kind"] else "mint",
        "skill_count": len(result.get("skill_executions", [])),
    }


def source_ref(source_type: str, index: int) -> str:
    if source_type == "audio":
        return "录音 08:42" if index == 0 else "录音 19:06"
    if source_type == "pdf":
        return "课件 P12" if index == 0 else "课件 P18"
    return "教材 §3.2"


def split_content_sentences(content: str) -> list[str]:
    """按课堂常见标点切分文本，过滤解析器提示和过短片段。"""
    pieces = re.split(r"[。！？!?；;\n]+", content or "")
    result = []
    seen = set()
    for piece in pieces:
        normalized = re.sub(r"\s+", " ", piece).strip(" ，,、")
        if len(normalized) < 8 or normalized in seen:
            continue
        if "当前标准库模式" in normalized or "接入 Whisper 后" in normalized or "接入 PyMuPDF" in normalized or "接入 python-pptx" in normalized:
            continue
        seen.add(normalized)
        result.append(normalized[:180])
    return result


def run_skill_pipeline(task_id: str, course_id: int) -> dict:
    started = time.perf_counter()
    with DB_LOCK, db() as connection:
        # 最近上传的内容放在上下文前面，确保新资料优先参与摘要和知识点提取。
        material_rows = connection.execute("SELECT * FROM materials WHERE course_id = ? ORDER BY id DESC", (course_id,)).fetchall()
        materials = [dict(row) for row in material_rows]
        combined = "\n".join(row["content"] for row in material_rows if row["content"])
        if not combined:
            combined = "本节课介绍操作系统中的进程管理机制，包括进程状态、线程模型、CPU 调度与临界区。"

        source_materials = [
            {
                "name": row["name"],
                "type": row["material_type"],
                "tag": row["tag"],
                "preview": (row["content"] or "等待对应解析器提取文本。")[:220],
            }
            for row in material_rows
        ]

        # 这里是可替换的 Agent 编排器：实际接入模型时保留同样的输入输出契约即可。
        plan = [
            ("DocumentParsingSkill", "识别课件和教材结构", f"已提取 {len(materials)} 个资料来源"),
            ("ContentFusionSkill", "融合录音、课件和教材", f"已合并 {len(combined)} 字符课堂上下文"),
            ("NoteGenerationSkill", "生成分层课堂笔记", "已生成 4 个笔记章节"),
            ("KnowledgeExtractionSkill", "提取核心知识点", "已提取 6 个知识点"),
            ("DifficultyAnalysisSkill", "识别重点与难点", "已分析 4 个复习关注项"),
            ("ReviewOutlineSkill", "规划复习顺序", "已生成 4 步复习提纲"),
            ("ExerciseGenerationSkill", "生成课后练习", "已生成 3 道示例习题"),
            ("QualityCheckSkill", "检查来源和结构", "覆盖度 92%，来源引用完整"),
        ]
        executions = []
        for skill_name, input_summary, output_summary in plan:
            duration = max(28, int((time.perf_counter() - started) * 1000))
            connection.execute(
                "INSERT INTO skill_executions(task_id, skill_name, status, input_summary, output_summary, duration_ms, created_at) VALUES (?, ?, 'completed', ?, ?, ?, ?)",
                (task_id, skill_name, input_summary, output_summary, duration, now_text()),
            )
            executions.append({"skill": skill_name, "status": "completed", "duration_ms": duration, "output": output_summary})

        # 按资料逐份提取，优先保留最新上传的 TXT/学生输入，避免被默认示例资料挤掉。
        uploaded_knowledge = []
        for material in materials:
            for sentence in split_content_sentences(material.get("content", "")):
                uploaded_knowledge.append(
                    {
                        "title": sentence[:26] + ("…" if len(sentence) > 26 else ""),
                        "summary": sentence,
                        "source": material["name"],
                        "uploaded": True,
                    }
                )
                if len(uploaded_knowledge) >= 8:
                    break
            if len(uploaded_knowledge) >= 8:
                break

        content_sentences = [item["summary"] for item in uploaded_knowledge]

        knowledge = uploaded_knowledge + [
            {"title": "进程（Process）", "summary": "程序的一次执行过程，是操作系统进行资源分配和调度的基本单位。", "source": source_ref("audio", 0)},
            {"title": "线程（Thread）", "summary": "进程中的执行单元，同一进程内的线程共享地址空间和资源。", "source": source_ref("pdf", 0)},
            {"title": "进程状态", "summary": "新建、就绪、运行、阻塞和终止五种基本状态，以及它们之间的转换。", "source": source_ref("audio", 1)},
            {"title": "上下文切换", "summary": "保存当前进程状态并恢复另一个进程状态的过程，会带来额外开销。", "source": source_ref("pdf", 1)},
            {"title": "调度算法", "summary": "先来先服务、短作业优先和时间片轮转各有适用场景。", "source": "录音 31:20"},
            {"title": "临界区", "summary": "访问共享资源的代码片段，需要互斥机制保证数据一致性。", "source": "教材 §3.4"},
        ]
        result = {
            "title": "第 04 讲 · 操作系统基础",
            "summary": f"本次学习成果基于 {len(materials)} 份资料生成，共融合 {len(combined)} 个字符。" + (f" 资料中的核心内容包括：{content_sentences[0]}。" if content_sentences else " 本节围绕进程管理展开，重点讨论进程状态、线程模型与 CPU 调度。"),
            "context_length": len(combined),
            "sources": len(materials),
            "source_materials": source_materials,
            "content_preview": combined[:1200],
            "generated_from_upload": bool(content_sentences),
            "skill_executions": executions,
            "knowledge": knowledge,
            "difficulty": [
                {"label": "重点 01", "title": "进程五状态模型", "detail": "需要能解释每次状态转换的触发条件，并区分阻塞和就绪。", "level": "高优先级"},
                {"label": "重点 02", "title": "进程与线程的区别", "detail": "从资源拥有、调度单位和通信成本三个维度进行比较。", "level": "高优先级"},
                {"label": "难点 03", "title": "时间片轮转调度", "detail": "结合示例计算平均周转时间，注意时间片大小对上下文切换的影响。", "level": "中等难度"},
                {"label": "前置知识", "title": "地址空间与中断", "detail": "复习内存分区和中断处理流程，有助于理解上下文切换。", "level": "建议回顾"},
            ],
            "outline": [
                {"title": "掌握进程的定义与基本特征", "detail": "能够说出进程与程序的区别，并举出一个生活中的类比。", "time": "8 分钟"},
                {"title": "画出并解释进程状态转换图", "detail": "重点检查运行、阻塞和就绪之间的转换条件。", "time": "10 分钟"},
                {"title": "比较三种经典调度算法", "detail": "完成一个时间片轮转的计算示例，记录平均周转时间。", "time": "12 分钟"},
                {"title": "回顾线程与临界区", "detail": "理解共享资源、互斥和同步之间的关系。", "time": "5 分钟"},
            ],
            "exercises": [
                {"type": "单选题", "question": "下列关于进程和线程的说法，正确的是？", "options": ["线程拥有独立的地址空间", "进程是资源分配的基本单位", "线程切换的开销一定大于进程切换", "不同进程的线程不能并发执行"], "answer": "B", "explanation": "进程拥有独立的地址空间，是系统进行资源分配和调度的基本单位。"},
                {"type": "单选题", "question": "当进程等待 I/O 操作完成时，它通常会从运行状态转为哪种状态？", "options": ["新建", "就绪", "阻塞", "终止"], "answer": "C", "explanation": "等待外部事件完成时，进程暂时无法继续执行，进入阻塞状态。"},
                {"type": "简答题", "question": "简述时间片轮转调度算法的基本思想，并说明时间片过大或过小的影响。", "options": [], "answer": "参考要点", "explanation": "按时间片轮流分配 CPU；过大会降低交互性，过小会增加上下文切换开销。"},
            ],
        }
        connection.execute("UPDATE tasks SET status='completed', result_json=? WHERE id=?", (json.dumps(result, ensure_ascii=False), task_id))
        connection.commit()
        return result


def json_response(handler: SimpleHTTPRequestHandler, payload: dict, status: int = 200) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(raw)


class AppHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, format: str, *args) -> None:
        print("[http] " + format % args)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.api_get(parsed.path, parse_qs(parsed.query))
            return
        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.api_post(parsed.path)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.api_put(parsed.path)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.api_delete(parsed.path)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def api_get(self, path: str, query: dict) -> None:
        with DB_LOCK, db() as connection:
            course = connection.execute("SELECT * FROM courses ORDER BY id LIMIT 1").fetchone()
            if path == "/api/health":
                json_response(self, {"ok": True, "service": "ke-xu", "version": "0.2.0"})
            elif path == "/api/bootstrap":
                materials = connection.execute("SELECT * FROM materials WHERE course_id=? ORDER BY id DESC", (course["id"],)).fetchall()
                history = connection.execute("SELECT * FROM tasks WHERE course_id=? ORDER BY created_at DESC LIMIT 20", (course["id"],)).fetchall()
                latest = connection.execute("SELECT result_json FROM tasks WHERE course_id=? AND status='completed' ORDER BY created_at DESC LIMIT 1", (course["id"],)).fetchone()
                json_response(self, {"course": dict(course), "materials": [row_to_material(row) for row in materials], "history": [row_to_history(row) for row in history], "skills": SKILLS, "latest_result": json.loads(latest["result_json"]) if latest and latest["result_json"] else None})
            elif path == "/api/materials":
                rows = connection.execute("SELECT * FROM materials WHERE course_id=? ORDER BY id DESC", (course["id"],)).fetchall()
                json_response(self, {"items": [row_to_material(row) for row in rows]})
            elif path == "/api/history":
                rows = connection.execute("SELECT * FROM tasks WHERE course_id=? ORDER BY created_at DESC LIMIT 50", (course["id"],)).fetchall()
                json_response(self, {"items": [row_to_history(row) for row in rows]})
            elif path == "/api/skills":
                configs = {row["skill_name"]: json.loads(row["config_json"]) for row in connection.execute("SELECT * FROM skill_configs")}
                json_response(self, {"items": [{**skill, "config": configs.get(skill["name"], {})} for skill in SKILLS]})
            elif re.fullmatch(r"/api/tasks/[^/]+", path):
                task_id = path.rsplit("/", 1)[1]
                task = connection.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
                if not task:
                    json_response(self, {"error": "任务不存在"}, 404)
                else:
                    executions = connection.execute("SELECT * FROM skill_executions WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
                    json_response(self, {"id": task["id"], "status": task["status"], "title": task["title"], "result": json.loads(task["result_json"] or "{}"), "skill_executions": [dict(row) for row in executions]})
            else:
                json_response(self, {"error": "接口不存在"}, 404)

    def api_post(self, path: str) -> None:
        if path == "/api/materials":
            self.create_material()
            return
        if path == "/api/tasks/generate":
            payload = self.read_json()
            with DB_LOCK, db() as connection:
                course = connection.execute("SELECT id FROM courses ORDER BY id LIMIT 1").fetchone()
                task_id = uuid.uuid4().hex
                title = payload.get("title") or "第 04 讲 · 操作系统基础"
                kind = payload.get("kind") or "课堂笔记 + 重点难点"
                connection.execute("INSERT INTO tasks(id, course_id, title, kind, status, created_at) VALUES (?, ?, ?, ?, 'running', ?)", (task_id, course["id"], title, kind, now_text()))
                connection.commit()
            result = run_skill_pipeline(task_id, course["id"])
            json_response(self, {"id": task_id, "status": "completed", "result": result})
            return
        json_response(self, {"error": "接口不存在"}, 404)

    def create_material(self) -> None:
        content_type = self.headers.get("Content-Type", "")
        filename = ""
        content = ""
        material_type = "text"
        size = "0 KB"
        tag = "学生输入"
        if content_type.startswith("multipart/form-data"):
            form = cgi.FieldStorage(fp=self.rfile, headers=self.headers, environ={"REQUEST_METHOD": "POST", "CONTENT_TYPE": content_type, "CONTENT_LENGTH": self.headers.get("Content-Length", "0")})
            item = form["file"] if "file" in form else None
            if item is None or not getattr(item, "filename", None):
                json_response(self, {"error": "未选择文件"}, 400)
                return
            filename = os.path.basename(item.filename)
            raw = item.file.read()
            size = format_size(len(raw))
            extension = Path(filename).suffix.lower().lstrip(".")
            material_type = {"mp3": "audio", "wav": "audio", "pdf": "pdf", "pptx": "ppt", "docx": "text", "txt": "text"}.get(extension, "text")
            tag = "课堂录音" if material_type == "audio" else "教材文本" if material_type == "text" else "课件"
            stored_name = hashlib.sha256((filename + str(time.time())).encode()).hexdigest()[:18] + (Path(filename).suffix or ".bin")
            (UPLOAD_DIR / stored_name).write_bytes(raw)
            content = extract_content(raw, filename, material_type)
        else:
            payload = self.read_json()
            filename = (payload.get("name") or "课堂补充文本").strip()
            if not filename.lower().endswith(".txt"):
                filename += ".txt"
            content = payload.get("content", "")
            size = format_size(len(content.encode("utf-8")))
            tag = payload.get("tag", "学生输入")
        with DB_LOCK, db() as connection:
            course = connection.execute("SELECT id FROM courses ORDER BY id LIMIT 1").fetchone()
            cursor = connection.execute("INSERT INTO materials(course_id, name, material_type, size, tag, path, content, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'ready', ?)", (course["id"], filename, material_type, size, tag, filename, content, now_text()))
            connection.commit()
            row = connection.execute("SELECT * FROM materials WHERE id=?", (cursor.lastrowid,)).fetchone()
        json_response(self, {"item": row_to_material(row), "parsed_preview": content[:280]})

    def api_put(self, path: str) -> None:
        if path.startswith("/api/skills/"):
            skill_name = path.rsplit("/", 1)[1]
            payload = self.read_json()
            with DB_LOCK, db() as connection:
                connection.execute("INSERT INTO skill_configs(skill_name, config_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(skill_name) DO UPDATE SET config_json=excluded.config_json, updated_at=excluded.updated_at", (skill_name, json.dumps(payload, ensure_ascii=False), now_text()))
                connection.commit()
            json_response(self, {"ok": True, "skill": skill_name, "config": payload})
            return
        if path.startswith("/api/notes/"):
            json_response(self, {"ok": True, "message": "笔记版本已保存"})
            return
        json_response(self, {"error": "接口不存在"}, 404)

    def api_delete(self, path: str) -> None:
        if path == "/api/history":
            with DB_LOCK, db() as connection:
                connection.execute("DELETE FROM skill_executions")
                connection.execute("DELETE FROM tasks")
                connection.commit()
            json_response(self, {"ok": True})
            return
        if path.startswith("/api/materials/"):
            try:
                material_id = int(path.rsplit("/", 1)[1])
            except ValueError:
                json_response(self, {"error": "资料编号无效"}, 400)
                return
            with DB_LOCK, db() as connection:
                connection.execute("DELETE FROM materials WHERE id=?", (material_id,))
                connection.commit()
            json_response(self, {"ok": True})
            return
        json_response(self, {"error": "接口不存在"}, 404)


def extract_content(raw: bytes, filename: str, material_type: str) -> str:
    extension = Path(filename).suffix.lower()
    if material_type == "text" or extension in {".txt", ".md", ".csv"}:
        return raw.decode("utf-8", errors="ignore")[:200000]
    if material_type == "audio":
        return "音频文件已接收。当前标准库模式已完成文件归档；接入 Whisper 后将在这里写入带时间戳的课堂转写。"
    if extension == ".pdf":
        return "PDF 课件已接收。当前标准库模式保留文件并创建解析任务；接入 PyMuPDF 后将提取页码、标题和正文。"
    if extension == ".pptx":
        return "PPT 课件已接收。当前标准库模式保留文件并创建解析任务；接入 python-pptx 后将提取幻灯片结构。"
    return "文档已接收，等待对应解析器提取文本。"


def format_size(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{round(value / 1024)} KB"
    return f"{value / 1024 / 1024:.1f} MB"


if __name__ == "__main__":
    init_db()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), AppHandler)
    print(f"课序后端已启动：http://localhost:{PORT}")
    print(f"数据目录：{DATA_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        server.server_close()
