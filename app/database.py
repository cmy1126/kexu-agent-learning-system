"""SQLAlchemy 数据库层。

通过 KEXU_DATABASE_URL 切换数据库：
sqlite:///D:/毕业设计/data/ke-xu.sqlite3
mysql+pymysql://user:password@127.0.0.1:3306/kexu?charset=utf8mb4
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    inspect,
    select,
    Index,
)
from sqlalchemy.engine import Engine
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Session, sessionmaker


PROJECT_DIR = Path(__file__).absolute().parents[1]
DATA_DIR = PROJECT_DIR / "data"
DB_PATH = DATA_DIR / "ke-xu.sqlite3"
DATA_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.environ.get("KEXU_DATABASE_URL", "").strip() or f"sqlite:///{DB_PATH.as_posix()}"
IS_MYSQL = DATABASE_URL.startswith("mysql")

engine_kwargs: Dict[str, Any] = {"pool_pre_ping": True, "future": True}
if DATABASE_URL.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
if IS_MYSQL:
    engine_kwargs.update({"pool_recycle": 1800, "pool_size": 5, "max_overflow": 10})

engine: Engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
metadata = MetaData()
LONG_TEXT = Text().with_variant(LONGTEXT(), "mysql")

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(30), nullable=False, unique=True),
    Column("email", String(120), nullable=False, unique=True),
    Column("password_hash", String(128), nullable=False),
    Column("password_salt", String(64), nullable=False),
    Column("display_name", String(40), nullable=False, default=""),
    Column("role", String(20), nullable=False, default="student"),
    Column("active_course_id", Integer),
    Column("created_at", DateTime, nullable=False),
)
sessions = Table(
    "sessions", metadata,
    Column("token", String(128), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    Column("expires_at", DateTime, nullable=False),
    Column("created_at", DateTime, nullable=False),
)
courses = Table(
    "courses", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(120), nullable=False),
    Column("term", String(60), nullable=False),
    Column("chapter_count", Integer, nullable=False, default=12),
    Column("created_at", DateTime, nullable=False),
    Column("user_id", Integer, nullable=False, default=0),
)
course_members = Table(
    "course_members", metadata,
    Column("course_id", Integer, ForeignKey("courses.id"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("role", String(20), nullable=False, default="student"),
    Column("joined_at", DateTime, nullable=False),
)
lectures = Table(
    "lectures", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("title", String(160), nullable=False),
    Column("description", Text, nullable=False, default=""),
    Column("scheduled_at", DateTime),
    Column("started_at", DateTime),
    Column("ended_at", DateTime),
    Column("status", String(20), nullable=False, default="planned"),
    Column("created_by", Integer, ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime, nullable=False),
)
quiz_questions = Table(
    "quiz_questions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("knowledge_point", String(160), nullable=False, default=""),
    Column("question_type", String(20), nullable=False, default="single"),
    Column("question", Text, nullable=False),
    Column("options_json", Text, nullable=False, default="[]"),
    Column("answer", Text, nullable=False),
    Column("explanation", Text, nullable=False, default=""),
    Column("difficulty", String(20), nullable=False, default="medium"),
    Column("created_by", Integer, ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime, nullable=False),
)
quiz_attempts = Table(
    "quiz_attempts", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    Column("score", Integer, nullable=False, default=0),
    Column("total", Integer, nullable=False, default=0),
    Column("created_at", DateTime, nullable=False),
)
quiz_answers = Table(
    "quiz_answers", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("attempt_id", Integer, ForeignKey("quiz_attempts.id"), nullable=False),
    Column("question_id", Integer, ForeignKey("quiz_questions.id"), nullable=False),
    Column("answer", Text, nullable=False),
    Column("is_correct", Boolean, nullable=False, default=False),
)
knowledge_mastery = Table(
    "knowledge_mastery", metadata,
    Column("course_id", Integer, ForeignKey("courses.id"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("knowledge_point", String(160), primary_key=True),
    Column("attempts", Integer, nullable=False, default=0),
    Column("correct", Integer, nullable=False, default=0),
    Column("mastery", Integer, nullable=False, default=0),
    Column("updated_at", DateTime, nullable=False),
)
materials = Table(
    "materials", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("name", String(255), nullable=False),
    Column("material_type", String(20), nullable=False),
    Column("size", String(30), nullable=False, default="0 KB"),
    Column("tag", String(40), nullable=False, default="课堂资料"),
    Column("path", String(500)),
    Column("content", LONG_TEXT, nullable=False, default=""),
    Column("status", String(20), nullable=False, default="ready"),
    Column("created_at", DateTime, nullable=False),
    Column("user_id", Integer, nullable=False, default=0),
)
tasks = Table(
    "tasks", metadata,
    Column("id", String(64), primary_key=True),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("title", String(160), nullable=False),
    Column("kind", String(160), nullable=False),
    Column("status", String(30), nullable=False),
    Column("result_json", LONG_TEXT),
    Column("created_at", DateTime, nullable=False),
    Column("user_id", Integer, nullable=False, default=0),
)
skill_executions = Table(
    "skill_executions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("task_id", String(64), ForeignKey("tasks.id"), nullable=False),
    Column("skill_name", String(100), nullable=False),
    Column("status", String(30), nullable=False),
    Column("input_summary", String(500)),
    Column("output_summary", String(500)),
    Column("duration_ms", Integer, nullable=False, default=0),
    Column("created_at", DateTime, nullable=False),
)
skill_configs = Table(
    "skill_configs", metadata,
    Column("skill_name", String(100), primary_key=True),
    Column("config_json", Text, nullable=False),
    Column("updated_at", DateTime, nullable=False),
)
user_skill_configs = Table(
    "user_skill_configs", metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("skill_name", String(100), primary_key=True),
    Column("config_json", Text, nullable=False),
    Column("updated_at", DateTime, nullable=False),
)
user_llm_configs = Table(
    "user_llm_configs", metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("provider", String(40), nullable=False),
    Column("base_url", String(500), nullable=False),
    Column("model", String(160), nullable=False),
    Column("encrypted_api_key", Text, nullable=False),
    Column("updated_at", DateTime, nullable=False),
)
rag_chunks = Table(
    "rag_chunks", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("material_id", Integer, ForeignKey("materials.id"), nullable=False),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("chunk_index", Integer, nullable=False),
    Column("content", LONG_TEXT, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("metadata_json", Text, nullable=False, default="{}"),
    Column("page_number", Integer),
    Column("slide_number", Integer),
    Column("start_ms", Integer),
    Column("end_ms", Integer),
    Column("section_title", String(255)),
    Column("embedding_json", LONG_TEXT),
    Column("embedding_model", String(255)),
    Column("created_at", DateTime, nullable=False),
)
Index("ix_rag_chunks_course", rag_chunks.c.course_id)


TABLES = [
    users,
    sessions,
    courses,
    course_members,
    lectures,
    quiz_questions,
    quiz_attempts,
    quiz_answers,
    knowledge_mastery,
    materials,
    tasks,
    skill_executions,
    skill_configs,
    user_skill_configs,
    user_llm_configs,
    rag_chunks,
]


def ensure_legacy_columns() -> None:
    """补齐旧 SQLite 和 MySQL 数据库中的兼容字段。"""
    with engine.begin() as connection:
        inspector = inspect(connection)
        for table_name in ("users", "courses", "materials", "tasks", "rag_chunks"):
            if table_name not in inspector.get_table_names():
                continue
            columns = {column["name"] for column in inspector.get_columns(table_name)}
            if table_name == "users" and "active_course_id" not in columns:
                connection.exec_driver_sql("ALTER TABLE users ADD COLUMN active_course_id INTEGER")
            if table_name == "users" and "role" not in columns:
                connection.exec_driver_sql("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'student'")
            if table_name in ("courses", "materials", "tasks") and "user_id" not in columns and DATABASE_URL.startswith("sqlite"):
                connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
            if table_name == "rag_chunks" and DATABASE_URL.startswith("sqlite"):
                for column, definition in (("page_number", "INTEGER"), ("slide_number", "INTEGER"),
                                           ("start_ms", "INTEGER"), ("end_ms", "INTEGER"),
                                           ("section_title", "VARCHAR(255)"),
                                           ("embedding_json", "TEXT"), ("embedding_model", "VARCHAR(255)")):
                    if column not in columns:
                        connection.exec_driver_sql(f"ALTER TABLE rag_chunks ADD COLUMN {column} {definition}")


def init_schema() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    metadata.create_all(engine)
    ensure_legacy_columns()


def session() -> Session:
    return SessionLocal()


def row_dict(row: Any) -> dict:
    return dict(row._mapping) if hasattr(row, "_mapping") else dict(row)


def database_info() -> dict:
    return {
        "url": DATABASE_URL.split("@")[-1] if "@" in DATABASE_URL else DATABASE_URL,
        "dialect": engine.dialect.name,
        "mysql": IS_MYSQL,
    }
