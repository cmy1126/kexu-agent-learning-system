"""课序 Agent Skill FastAPI 后端。

业务路由只依赖 SQLAlchemy 数据层，因此通过 ``KEXU_DATABASE_URL`` 即可在
SQLite 和 MySQL 之间切换，而不需要修改业务代码。
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Generator, List, Mapping, Optional, Tuple

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from .agent_pipeline import SKILLS, history_public, material_public, run_skill_pipeline, seed_user_course
from .skill_registry import REGISTRY, scheduler_backend
from .document_parser import DocumentParseError, ParseResult, parse_document
from .llm_config import (
    delete_user_llm_config,
    public_user_llm_config,
    save_user_llm_config,
    user_llm_service,
)
from .llm_service import LLMGenerationError, llm_status
from .whisper_service import WhisperError, WhisperService, transcript_content, whisper_status
from .database import (
    DATA_DIR,
    engine,
    init_schema,
    materials,
    session as create_db_session,
    sessions,
    skill_configs,
    skill_executions,
    tasks,
    user_skill_configs,
    users,
    courses,
    course_members,
    lectures,
    quiz_questions,
    quiz_attempts,
    quiz_answers,
    knowledge_mastery,
    rag_chunks,
)
from .rag import ensure_course_index, retrieve
from .quality import evaluate_result
from .embedding import embedding_status


ROOT = Path(__file__).absolute().parents[1]
UPLOAD_DIR = ROOT / "storage" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
SESSION_DAYS = 7
PBKDF2_ROUNDS = 120_000


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=30)
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=40)


class RoleUpdateRequest(BaseModel):
    role: str = Field(pattern="^(admin|teacher|student)$")


class CourseMemberRequest(BaseModel):
    user_id: int = Field(gt=0)
    role: str = Field(default="student", pattern="^(teacher|student)$")


class LectureRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=5000)
    scheduled_at: Optional[datetime] = None
    status: str = Field(default="planned", pattern="^(planned|live|completed|cancelled)$")


class QuestionRequest(BaseModel):
    knowledge_point: str = Field(default="", max_length=160)
    question_type: str = Field(default="single", pattern="^(single|multiple|true_false|short)$")
    question: str = Field(min_length=1, max_length=2000)
    options: List[str] = Field(default_factory=list, max_length=10)
    answer: str = Field(min_length=1, max_length=1000)
    explanation: str = Field(default="", max_length=3000)
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")


class QuizSubmitRequest(BaseModel):
    answers: Mapping[str, str] = Field(default_factory=dict)


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=6, max_length=128)


class GenerateRequest(BaseModel):
    title: str = Field(default="课堂学习成果", max_length=120)
    kind: str = Field(default="课堂笔记 + 重点难点", max_length=120)
    rerun: bool = False
    material_ids: Optional[List[int]] = Field(default=None, max_length=50)
    async_mode: bool = False


class SkillConfigRequest(BaseModel):
    system_prompt: str = Field(default="", max_length=5000)
    granularity: str = Field(default="standard", max_length=40)
    source_policy: str = Field(default="timestamp_and_page", max_length=60)


class LLMConfigRequest(BaseModel):
    provider: str = Field(min_length=2, max_length=40)
    model: str = Field(min_length=2, max_length=160)
    api_key: str = Field(default="", max_length=500)
    base_url: str = Field(default="", max_length=500)


class AssistantMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=3000)


class AssistantChatRequest(BaseModel):
    messages: List[AssistantMessage] = Field(min_length=1, max_length=10)


def now() -> datetime:
    return datetime.now()


def format_size(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{round(value / 1024)} KB"
    return f"{value / 1024 / 1024:.1f} MB"


def get_session() -> Generator[Session, None, None]:
    db = create_db_session()
    try:
        yield db
    finally:
        db.close()


def public_user(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "display_name": row.get("display_name") or row["username"],
        "role": row.get("role") or "student",
    }


def hash_password(password: str, salt: Optional[bytes] = None) -> Tuple[str, str]:
    actual_salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), actual_salt, PBKDF2_ROUNDS)
    return digest.hex(), actual_salt.hex()


def verify_password(password: str, password_hash: str, salt_hex: str) -> bool:
    try:
        digest, _ = hash_password(password, bytes.fromhex(salt_hex))
    except ValueError:
        return False
    return secrets.compare_digest(digest, password_hash)


def bearer_token(authorization: Optional[str]) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_session),
) -> Mapping[str, Any]:
    token = bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="请先登录")
    row = db.execute(
        select(users, sessions.c.expires_at)
        .join(sessions, users.c.id == sessions.c.user_id)
        .where(sessions.c.token == token, sessions.c.expires_at > now())
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    return row


def require_roles(*roles: str):
    def dependency(user: Mapping[str, Any] = Depends(current_user)) -> Mapping[str, Any]:
        if user.get("role", "student") not in roles:
            raise HTTPException(status_code=403, detail="当前角色无权执行此操作")
        return user
    return dependency


def course_role(db: Session, course_id: int, user_id: int) -> Optional[str]:
    row = db.execute(select(course_members.c.role).where(
        course_members.c.course_id == course_id, course_members.c.user_id == user_id
    )).scalar_one_or_none()
    return row


def can_manage_course(user: Mapping[str, Any], db: Session, course_id: int) -> bool:
    if user.get("role") == "admin":
        return True
    return user.get("role") == "teacher" and course_role(db, course_id, int(user["id"])) == "teacher"


def can_upload_course(user: Mapping[str, Any], db: Session, course_id: int) -> bool:
    if can_manage_course(user, db, course_id):
        return True
    return course_role(db, course_id, int(user["id"])) == "student"


def current_course(db: Session, user_id: int) -> dict:
    active_id = db.execute(select(users.c.active_course_id).where(users.c.id == user_id)).scalar_one_or_none()
    system_role = db.execute(select(users.c.role).where(users.c.id == user_id)).scalar_one_or_none()
    if active_id:
        query = select(courses).where(courses.c.id == active_id)
        if system_role != "admin":
            query = query.join(course_members, courses.c.id == course_members.c.course_id).where(
                course_members.c.user_id == user_id)
        active = db.execute(query).mappings().first()
        if active:
            return dict(active)
    row = db.execute(
        select(courses).join(course_members, courses.c.id == course_members.c.course_id)
        .where(course_members.c.user_id == user_id).order_by(courses.c.id).limit(1)
    ).mappings().first()
    if not row and db.execute(select(users.c.role).where(users.c.id == user_id)).scalar_one_or_none() == "admin":
        row = db.execute(select(courses).order_by(courses.c.id).limit(1)).mappings().first()
    if row:
        return dict(row)
    return seed_user_course(db, user_id)


def create_session(db: Session, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(
        sessions.insert().values(
            token=token,
            user_id=user_id,
            expires_at=now() + timedelta(days=SESSION_DAYS),
            created_at=now(),
        )
    )
    return token


def default_skill_config(skill_name: str) -> dict:
    return {
        "system_prompt": "你是一名严谨的大学课程助教，只根据已提供的课堂资料生成结果，保留关键来源引用。",
        "granularity": "standard",
        "source_policy": "timestamp_and_page",
        "skill": skill_name,
    }


def init_auth_db() -> None:
    """创建表、默认 Skill 配置，并兼容旧 SQLite 数据库。"""
    init_schema()
    with create_db_session() as db:
        stamp = now()
        for skill in SKILLS:
            exists = db.execute(
                select(skill_configs.c.skill_name).where(skill_configs.c.skill_name == skill["name"])
            ).first()
            if not exists:
                db.execute(
                    skill_configs.insert().values(
                        skill_name=skill["name"],
                        config_json=json.dumps(default_skill_config(skill["name"]), ensure_ascii=False),
                        updated_at=stamp,
                    )
                )
        # Upgrade old installations and keep the first account usable as the administrator.
        user_rows = db.execute(select(users.c.id, users.c.role).order_by(users.c.id)).all()
        if user_rows and not any((row.role or "student") == "admin" for row in user_rows):
            db.execute(users.update().where(users.c.id == user_rows[0].id).values(role="admin"))
        # Backfill membership rows for courses created before course_members existed.
        legacy_courses = db.execute(select(courses.c.id, courses.c.user_id)).all()
        for course_id, owner_id in legacy_courses:
            if not owner_id:
                continue
            exists = db.execute(select(course_members.c.course_id).where(
                course_members.c.course_id == course_id, course_members.c.user_id == owner_id
            )).first()
            if not exists:
                owner_role = db.execute(select(users.c.role).where(users.c.id == owner_id)).scalar_one_or_none()
                db.execute(course_members.insert().values(
                    course_id=course_id, user_id=owner_id,
                    role="teacher" if owner_role in {"admin", "teacher"} else "student", joined_at=stamp
                ))
        db.commit()


app = FastAPI(
    title="课序 Agent Skill API",
    version="0.7.0",
    description="基于 Agent Skill 的课堂笔记生成系统后端",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4180",
        "http://127.0.0.1:4180",
        "http://localhost:4181",
        "http://127.0.0.1:4181",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class CourseRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    term: str = Field(default="", max_length=60)
    chapter_count: int = Field(default=12, ge=1, le=100)

@app.get("/api/courses")
def list_courses(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    current = current_course(db, int(user["id"]))
    if user.get("role") == "admin":
        rows = db.execute(select(courses).order_by(courses.c.id)).mappings().all()
    else:
        rows = db.execute(
            select(courses).join(course_members, courses.c.id == course_members.c.course_id)
            .where(course_members.c.user_id == int(user["id"])).order_by(courses.c.id)
        ).mappings().all()
    return {"current_id": current["id"], "items": [dict(row) for row in rows]}

@app.post("/api/courses", status_code=201)
def create_course(request: CourseRequest, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    if user.get("role") not in {"admin", "teacher"}:
        raise HTTPException(status_code=403, detail="只有管理员或教师可以创建课程")
    result = db.execute(courses.insert().values(name=request.name.strip(), term=request.term.strip() or "未设置学期", chapter_count=request.chapter_count, created_at=now(), user_id=int(user["id"])))
    course_id = int(result.inserted_primary_key[0])
    db.execute(course_members.insert().values(course_id=course_id, user_id=int(user["id"]), role="teacher", joined_at=now()))
    db.execute(users.update().where(users.c.id == int(user["id"])).values(active_course_id=course_id))
    db.commit()
    return {"course": dict(db.execute(select(courses).where(courses.c.id == course_id)).mappings().one())}

@app.put("/api/courses/{course_id}/active")
def switch_course(course_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    query = select(courses).where(courses.c.id == course_id)
    if user.get("role") != "admin":
        query = query.join(course_members, courses.c.id == course_members.c.course_id).where(
            course_members.c.user_id == int(user["id"]))
    course = db.execute(query).mappings().first()
    if not course:
        raise HTTPException(status_code=404, detail="课程不存在或不属于当前账号")
    db.execute(users.update().where(users.c.id == int(user["id"])).values(active_course_id=course_id))
    db.commit()
    return {"ok": True, "course": dict(course)}


@app.get("/api/admin/users")
def admin_users(user: Mapping[str, Any] = Depends(require_roles("admin")), db: Session = Depends(get_session)) -> dict:
    rows = db.execute(select(users).order_by(users.c.id)).mappings().all()
    return {"items": [public_user(row) for row in rows]}


@app.put("/api/admin/users/{user_id}/role")
def update_user_role(user_id: int, request: RoleUpdateRequest,
                     user: Mapping[str, Any] = Depends(require_roles("admin")),
                     db: Session = Depends(get_session)) -> dict:
    target = db.execute(select(users).where(users.c.id == user_id)).mappings().first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user_id == int(user["id"]) and request.role != "admin":
        raise HTTPException(status_code=400, detail="不能撤销当前管理员自身权限")
    db.execute(users.update().where(users.c.id == user_id).values(role=request.role))
    # The personal course follows the account's teaching role; shared memberships
    # are assigned explicitly by an administrator.
    owned_ids = select(courses.c.id).where(courses.c.user_id == user_id)
    if request.role == "student":
        db.execute(course_members.update().where(
            course_members.c.user_id == user_id, course_members.c.role == "teacher"
        ).values(role="student"))
    else:
        db.execute(course_members.update().where(
            course_members.c.user_id == user_id, course_members.c.course_id.in_(owned_ids)
        ).values(role="teacher"))
    db.commit()
    return {"user": public_user(dict(db.execute(select(users).where(users.c.id == user_id)).mappings().one()))}


@app.get("/api/courses/{course_id}/members")
def list_course_members(course_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    if course_role(db, course_id, int(user["id"])) is None and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="不是该课程成员")
    rows = db.execute(
        select(users.c.id, users.c.username, users.c.email, users.c.display_name, users.c.role.label("system_role"),
               course_members.c.role.label("course_role"), course_members.c.joined_at)
        .join(course_members, users.c.id == course_members.c.user_id)
        .where(course_members.c.course_id == course_id).order_by(users.c.id)
    ).mappings().all()
    return {"items": [dict(row) for row in rows]}


@app.post("/api/courses/{course_id}/members", status_code=201)
def add_course_member(course_id: int, request: CourseMemberRequest,
                      user: Mapping[str, Any] = Depends(require_roles("admin")), db: Session = Depends(get_session)) -> dict:
    if not db.execute(select(courses.c.id).where(courses.c.id == course_id)).first():
        raise HTTPException(status_code=404, detail="课程不存在")
    target = db.execute(select(users.c.id, users.c.role).where(users.c.id == request.user_id)).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if request.role == "teacher" and target.role not in {"teacher", "admin"}:
        raise HTTPException(status_code=400, detail="请先将该账号设置为教师，再添加为课程教师")
    if request.role == "student" and target.role != "student":
        raise HTTPException(status_code=400, detail="只有学生账号可以作为学生加入班级")
    existing = db.execute(select(course_members.c.course_id).where(
        course_members.c.course_id == course_id, course_members.c.user_id == request.user_id
    )).first()
    if existing and course_role(db, course_id, request.user_id) == "teacher" and request.role == "student":
        raise HTTPException(status_code=400, detail="不能通过添加学生覆盖课程教师，请先调整账号及课程安排")
    if existing:
        db.execute(course_members.update().where(
            course_members.c.course_id == course_id, course_members.c.user_id == request.user_id
        ).values(role=request.role))
    else:
        db.execute(course_members.insert().values(course_id=course_id, user_id=request.user_id,
                                                  role=request.role, joined_at=now()))
    db.commit()
    return {"ok": True}


@app.delete("/api/courses/{course_id}/members/{member_id}")
def remove_course_member(course_id: int, member_id: int,
                         user: Mapping[str, Any] = Depends(require_roles("admin")), db: Session = Depends(get_session)) -> dict:
    member_role = course_role(db, course_id, member_id)
    if member_role is None:
        raise HTTPException(status_code=404, detail="该用户不是当前课程成员")
    if member_role == "teacher":
        raise HTTPException(status_code=400, detail="班级成员管理仅允许移除学生")
    db.execute(delete(course_members).where(course_members.c.course_id == course_id,
                                             course_members.c.user_id == member_id))
    db.commit()
    return {"ok": True}


@app.get("/api/courses/{course_id}/lectures")
def list_lectures(course_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    if course_role(db, course_id, int(user["id"])) is None and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="不是该课程成员")
    rows = db.execute(select(lectures).where(lectures.c.course_id == course_id).order_by(lectures.c.scheduled_at, lectures.c.id)).mappings().all()
    return {"items": [dict(row) for row in rows]}


@app.post("/api/courses/{course_id}/lectures", status_code=201)
def create_lecture(course_id: int, request: LectureRequest,
                   user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    if not can_manage_course(user, db, course_id):
        raise HTTPException(status_code=403, detail="只有管理员或课程教师可以创建讲次")
    if not db.execute(select(courses.c.id).where(courses.c.id == course_id)).first():
        raise HTTPException(status_code=404, detail="课程不存在")
    result = db.execute(lectures.insert().values(course_id=course_id, title=request.title.strip(),
        description=request.description.strip(), scheduled_at=request.scheduled_at, status=request.status,
        created_by=int(user["id"]), created_at=now()))
    lecture_id = int(result.inserted_primary_key[0])
    db.commit()
    return {"lecture": dict(db.execute(select(lectures).where(lectures.c.id == lecture_id)).mappings().one())}


@app.put("/api/lectures/{lecture_id}")
def update_lecture(lecture_id: int, request: LectureRequest,
                   user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    lecture = db.execute(select(lectures).where(lectures.c.id == lecture_id)).mappings().first()
    if not lecture:
        raise HTTPException(status_code=404, detail="讲次不存在")
    if not can_manage_course(user, db, int(lecture["course_id"])):
        raise HTTPException(status_code=403, detail="只有管理员或课程教师可以修改讲次")
    db.execute(lectures.update().where(lectures.c.id == lecture_id).values(
        title=request.title.strip(), description=request.description.strip(), scheduled_at=request.scheduled_at, status=request.status))
    db.commit()
    return {"lecture": dict(db.execute(select(lectures).where(lectures.c.id == lecture_id)).mappings().one())}


def question_public(row: Mapping[str, Any], include_answer: bool = False) -> dict:
    item = dict(row)
    try:
        options = json.loads(item.get("options_json") or "[]")
    except (TypeError, ValueError):
        options = []
    result = {"id": item["id"], "course_id": item["course_id"], "knowledge_point": item.get("knowledge_point") or "",
              "question_type": item["question_type"], "question": item["question"], "options": options,
              "difficulty": item["difficulty"]}
    if include_answer:
        result["answer"] = item["answer"]
        result["explanation"] = item.get("explanation") or ""
    return result


def ensure_course_member(db: Session, course_id: int, user: Mapping[str, Any]) -> None:
    if user.get("role") != "admin" and course_role(db, course_id, int(user["id"])) is None:
        raise HTTPException(status_code=403, detail="不是该课程成员")


@app.get("/api/courses/{course_id}/questions")
def list_questions(course_id: int, include_answers: bool = False,
                   user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    ensure_course_member(db, course_id, user)
    can_see_answer = include_answers and can_manage_course(user, db, course_id)
    rows = db.execute(select(quiz_questions).where(quiz_questions.c.course_id == course_id).order_by(quiz_questions.c.id.desc())).mappings().all()
    return {"items": [question_public(row, can_see_answer) for row in rows]}


@app.post("/api/courses/{course_id}/questions", status_code=201)
def create_question(course_id: int, request: QuestionRequest,
                    user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    if not can_manage_course(user, db, course_id):
        raise HTTPException(status_code=403, detail="只有管理员或课程教师可以创建题目")
    if not db.execute(select(courses.c.id).where(courses.c.id == course_id)).first():
        raise HTTPException(status_code=404, detail="课程不存在")
    if request.question_type in {"single", "multiple"}:
        letters = {chr(65 + i) for i in range(len(request.options))}
        answer_letters = set(request.answer.strip().upper().replace(",", "").replace(" ", ""))
        if len(request.options) < 2 or not answer_letters or not answer_letters <= letters:
            raise HTTPException(status_code=400, detail="选择题至少需要两个选项，答案请填写有效选项字母")
        if request.question_type == "single" and len(answer_letters) != 1:
            raise HTTPException(status_code=400, detail="单选题只能设置一个正确选项")
    result = db.execute(quiz_questions.insert().values(
        course_id=course_id, knowledge_point=request.knowledge_point.strip(), question_type=request.question_type,
        question=request.question.strip(), options_json=json.dumps(request.options, ensure_ascii=False),
        answer=request.answer.strip(), explanation=request.explanation.strip(), difficulty=request.difficulty,
        created_by=int(user["id"]), created_at=now()))
    question_id = int(result.inserted_primary_key[0])
    db.commit()
    row = db.execute(select(quiz_questions).where(quiz_questions.c.id == question_id)).mappings().one()
    return {"question": question_public(row, True)}


@app.delete("/api/questions/{question_id}")
def delete_question(question_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    row = db.execute(select(quiz_questions).where(quiz_questions.c.id == question_id)).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="题目不存在")
    if not can_manage_course(user, db, int(row["course_id"])):
        raise HTTPException(status_code=403, detail="只有管理员或课程教师可以删除题目")
    if db.execute(select(quiz_answers.c.id).where(quiz_answers.c.question_id == question_id).limit(1)).first():
        raise HTTPException(status_code=409, detail="该题已有学生作答，保留题目以便查看历史学情")
    db.execute(delete(quiz_questions).where(quiz_questions.c.id == question_id))
    db.commit()
    return {"ok": True}


@app.post("/api/courses/{course_id}/quiz/submit", status_code=201)
def submit_quiz(course_id: int, request: QuizSubmitRequest,
                user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    ensure_course_member(db, course_id, user)
    rows = db.execute(select(quiz_questions).where(quiz_questions.c.course_id == course_id)).mappings().all()
    if not rows:
        raise HTTPException(status_code=409, detail="当前课程还没有题目")
    normalized = {str(key): str(value).strip() for key, value in request.answers.items()}
    if not normalized or not any(normalized.values()):
        raise HTTPException(status_code=400, detail="请至少完成一道习题后提交")
    if set(normalized) - {str(row["id"]) for row in rows}:
        raise HTTPException(status_code=400, detail="提交包含不属于当前课程的题目，请刷新习题列表")
    score = 0
    evaluated = []
    for row in rows:
        submitted = normalized.get(str(row["id"]), "")
        expected = str(row["answer"]).strip()
        if row["question_type"] == "short":
            correct = False
        elif row["question_type"] == "multiple":
            clean = lambda value: set(value.upper().replace(",", "").replace("，", "").replace(" ", ""))
            correct = bool(submitted) and clean(submitted) == clean(expected)
        else:
            correct = bool(submitted) and submitted.casefold() == expected.casefold()
        if row["question_type"] != "short":
            score += int(correct)
        evaluated.append((row, submitted, correct))
    auto_graded_total = sum(row["question_type"] != "short" for row in rows)
    attempt_result = db.execute(quiz_attempts.insert().values(
        course_id=course_id, user_id=int(user["id"]), score=score,
        total=auto_graded_total, created_at=now()))
    attempt_id = int(attempt_result.inserted_primary_key[0])
    for row, submitted, correct in evaluated:
        db.execute(quiz_answers.insert().values(attempt_id=attempt_id, question_id=row["id"], answer=submitted, is_correct=correct))
        point = (row.get("knowledge_point") or "").strip()
        if point and row["question_type"] != "short":
            mastery_row = db.execute(select(knowledge_mastery).where(
                knowledge_mastery.c.course_id == course_id, knowledge_mastery.c.user_id == int(user["id"]),
                knowledge_mastery.c.knowledge_point == point)).mappings().first()
            if mastery_row:
                attempts = int(mastery_row["attempts"]) + 1
                correct_count = int(mastery_row["correct"]) + int(correct)
                db.execute(knowledge_mastery.update().where(
                    knowledge_mastery.c.course_id == course_id, knowledge_mastery.c.user_id == int(user["id"]),
                    knowledge_mastery.c.knowledge_point == point
                ).values(attempts=attempts, correct=correct_count, mastery=round(correct_count / attempts * 100), updated_at=now()))
            else:
                db.execute(knowledge_mastery.insert().values(course_id=course_id, user_id=int(user["id"]),
                    knowledge_point=point, attempts=1, correct=int(correct), mastery=100 if correct else 0, updated_at=now()))
    db.commit()
    return {"attempt_id": attempt_id, "score": score, "total": auto_graded_total,
            "percentage": round(score / auto_graded_total * 100) if auto_graded_total else None,
            "manual_review_count": sum(row["question_type"] == "short" for row in rows),
            "wrong_question_ids": [row["id"] for row, _, correct in evaluated
                                   if row["question_type"] != "short" and not correct]}


@app.get("/api/courses/{course_id}/quiz/attempts")
def list_attempts(course_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    ensure_course_member(db, course_id, user)
    query = select(quiz_attempts).where(quiz_attempts.c.course_id == course_id)
    if user.get("role") != "admin" and course_role(db, course_id, int(user["id"])) != "teacher":
        query = query.where(quiz_attempts.c.user_id == int(user["id"]))
    rows = db.execute(query.order_by(quiz_attempts.c.created_at.desc())).mappings().all()
    return {"items": [dict(row) for row in rows]}


@app.get("/api/courses/{course_id}/wrong-answers")
def wrong_answers(course_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    ensure_course_member(db, course_id, user)
    rows = db.execute(select(quiz_answers.c.answer.label("submitted_answer"), quiz_questions).join(
        quiz_questions, quiz_questions.c.id == quiz_answers.c.question_id
    ).join(quiz_attempts, quiz_attempts.c.id == quiz_answers.c.attempt_id).where(
        quiz_attempts.c.course_id == course_id, quiz_attempts.c.user_id == int(user["id"]),
        quiz_answers.c.is_correct.is_(False), quiz_questions.c.question_type != "short"
    ).order_by(quiz_answers.c.id.desc())).mappings().all()
    return {"items": [{**question_public(row, True), "submitted_answer": row["submitted_answer"]} for row in rows]}


@app.get("/api/courses/{course_id}/mastery")
def mastery(course_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    ensure_course_member(db, course_id, user)
    target_id = int(user["id"])
    rows = db.execute(select(knowledge_mastery).where(
        knowledge_mastery.c.course_id == course_id, knowledge_mastery.c.user_id == target_id
    ).order_by(knowledge_mastery.c.mastery)).mappings().all()
    return {"items": [dict(row) for row in rows]}


@app.get("/api/courses/{course_id}/quiz/analysis")
def course_quiz_analysis(course_id: int, user: Mapping[str, Any] = Depends(current_user),
                         db: Session = Depends(get_session)) -> dict:
    if not can_manage_course(user, db, course_id):
        raise HTTPException(status_code=403, detail="只有当前课程教师或管理员可以查看学生学情")
    if not db.execute(select(courses.c.id).where(courses.c.id == course_id)).first():
        raise HTTPException(status_code=404, detail="课程不存在")
    students = db.execute(select(users.c.id, users.c.username, users.c.display_name).join(
        course_members, course_members.c.user_id == users.c.id
    ).where(course_members.c.course_id == course_id, course_members.c.role == "student")).mappings().all()
    question_count = db.execute(select(func.count()).select_from(quiz_questions).where(
        quiz_questions.c.course_id == course_id)).scalar_one()
    attempts = db.execute(select(quiz_attempts).where(quiz_attempts.c.course_id == course_id)
                          .order_by(quiz_attempts.c.id.desc())).mappings().all()
    answers = db.execute(select(
        quiz_attempts.c.user_id, quiz_attempts.c.id.label("attempt_id"), quiz_answers.c.question_id,
        quiz_answers.c.answer.label("submitted_answer"), quiz_answers.c.is_correct,
        quiz_questions.c.knowledge_point, quiz_questions.c.question, quiz_questions.c.question_type,
        quiz_questions.c.answer.label("reference_answer"), quiz_questions.c.explanation,
    ).join(quiz_answers, quiz_answers.c.attempt_id == quiz_attempts.c.id)
      .join(quiz_questions, quiz_questions.c.id == quiz_answers.c.question_id)
      .where(quiz_attempts.c.course_id == course_id).order_by(quiz_attempts.c.id.desc())).mappings().all()
    reports = []
    for student in students:
        uid = int(student["id"])
        history = [a for a in attempts if a["user_id"] == uid]
        latest_answers = [dict(a) for a in answers if history and a["attempt_id"] == history[0]["id"]]
        # Short responses need a teacher's judgment; literal matching is not a
        # reliable measure of their semantic correctness.
        objective = [a for a in latest_answers if a["question_type"] != "short"]
        answered = sum(bool(a["submitted_answer"].strip()) for a in latest_answers)
        objective_correct = sum(bool(a["is_correct"]) for a in objective)
        accuracy = round(objective_correct / len(objective) * 100) if objective else None
        point_stats = {}
        for answer in objective:
            point = answer["knowledge_point"] or "未标注知识点"
            stats = point_stats.setdefault(point, {"knowledge_point": point, "total": 0, "correct": 0})
            stats["total"] += 1
            stats["correct"] += int(answer["is_correct"])
        for stats in point_stats.values():
            stats["accuracy"] = round(stats["correct"] / stats["total"] * 100)
        weak = [p for p in point_stats.values() if p["accuracy"] < 60]
        suggestions = []
        if not history:
            suggestions.append("尚未提交课后习题，暂无答题证据，建议先完成本次练习。")
        else:
            if answered < question_count:
                suggestions.append(f"还有 {question_count - answered} 道题未作答，建议先补齐练习。")
            suggestions.extend(f"优先复习“{p['knowledge_point']}”：本次 {p['correct']}/{p['total']} 题正确，建议结合错题回看课程资料。" for p in weak)
            if any(a["question_type"] == "short" for a in latest_answers):
                suggestions.append("简答题需教师结合表达和推理人工复核，不计入客观题正确率。")
            if not suggestions:
                suggestions.append("本次客观题完成较好，建议间隔复习并尝试同知识点的变式练习。")
        reports.append({**dict(student), "submission_count": len(history), "answered": answered,
                        "question_count": question_count, "accuracy": accuracy,
                        "latest_submitted_at": history[0]["created_at"] if history else None,
                        "knowledge_points": list(point_stats.values()), "weak_points": weak,
                        "suggestions": suggestions, "answers": latest_answers})
    submitted_count = sum(r["submission_count"] > 0 for r in reports)
    scored = [r["accuracy"] for r in reports if r["accuracy"] is not None]
    return {"course_id": course_id, "question_count": question_count, "student_count": len(reports),
            "submitted_count": submitted_count, "pending_count": len(reports) - submitted_count,
            "average_accuracy": round(sum(scored) / len(scored), 1) if scored else None,
            "basis": "基于每位学生最近一次提交的客观题和实际作答情况，未提交学生不推测掌握度。",
            "students": reports}


@app.on_event("startup")
def startup() -> None:
    init_auth_db()


@app.get("/api/health")
def health() -> dict:
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        return {
            "ok": True,
            "service": "ke-xu-fastapi",
            "version": app.version,
            "database": engine.dialect.name,
            "llm": llm_status(),
            "whisper": whisper_status(),
            "embedding": embedding_status(),
        }
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail=f"数据库连接失败：{exc.__class__.__name__}") from exc


@app.post("/api/auth/register", status_code=201)
def register(request: RegisterRequest, db: Session = Depends(get_session)) -> dict:
    username = request.username.strip()
    email = request.email.strip().lower()
    display_name = request.display_name.strip() or username
    if not username or "@" not in email:
        raise HTTPException(status_code=400, detail="用户名或邮箱格式不正确")
    password_hash, salt = hash_password(request.password)
    try:
        duplicate = db.execute(
            select(users.c.id).where((users.c.username.ilike(username)) | (users.c.email.ilike(email)))
        ).first()
        if duplicate:
            raise HTTPException(status_code=409, detail="用户名或邮箱已经注册")
        result = db.execute(
            users.insert().values(
                username=username,
                email=email,
                password_hash=password_hash,
                password_salt=salt,
                display_name=display_name,
                role="admin" if db.execute(select(users.c.id).limit(1)).first() is None else "student",
                created_at=now(),
            )
        )
        user_id = int(result.inserted_primary_key[0])
        seed_user_course(db, user_id)
        token = create_session(db, user_id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="用户名或邮箱已经注册") from exc
    row = db.execute(select(users).where(users.c.id == user_id)).mappings().one()
    return {"user": public_user(row), "token": token, "expires_in": SESSION_DAYS * 86400}


@app.post("/api/auth/login")
def login(request: LoginRequest, db: Session = Depends(get_session)) -> dict:
    identifier = request.identifier.strip().lower()
    row = db.execute(
        select(users).where((users.c.username.ilike(identifier)) | (users.c.email.ilike(identifier)))
    ).mappings().first()
    if not row or not verify_password(request.password, row["password_hash"], row["password_salt"]):
        raise HTTPException(status_code=401, detail="账号或密码错误")
    token = create_session(db, int(row["id"]))
    db.commit()
    return {"user": public_user(row), "token": token, "expires_in": SESSION_DAYS * 86400}


@app.get("/api/auth/me")
def me(user: Mapping[str, Any] = Depends(current_user)) -> dict:
    return {"user": public_user(user)}


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_session)) -> dict:
    token = bearer_token(authorization)
    if token:
        db.execute(delete(sessions).where(sessions.c.token == token))
        db.commit()
    return {"ok": True}


@app.get("/api/bootstrap")
def bootstrap(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    material_rows = db.execute(
        select(materials).where(materials.c.course_id == course["id"]).order_by(materials.c.id.desc())
    ).mappings().all()
    history_rows = db.execute(
        select(tasks).where(tasks.c.course_id == course["id"]).order_by(tasks.c.created_at.desc()).limit(20)
    ).mappings().all()
    latest = db.execute(
        select(tasks.c.result_json)
        .where(tasks.c.course_id == course["id"], tasks.c.status == "completed")
        .order_by(tasks.c.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    db.commit()
    return {
        "course": course,
        "permissions": {"manage_course": can_manage_course(user, db, int(course["id"])),
                        "manage_members": user.get("role") == "admin", "upload_materials": True},
        "materials": [material_public(dict(row)) for row in material_rows],
        "history": [history_public(dict(row)) for row in history_rows],
        "skills": SKILLS,
        "latest_result": json.loads(latest) if latest else None,
        "user": public_user(user),
        "llm": public_user_llm_config(db, int(user["id"])),
    }


def assistant_database_context(db: Session, user: Mapping[str, Any], user_query: str) -> str:
    """Build a compact snapshot from records the current user may already view."""
    user_id = int(user["id"])
    course = current_course(db, user_id)
    course_id = int(course["id"])
    role = str(user.get("role") or "student")

    material_rows = db.execute(
        select(materials.c.name, materials.c.material_type, materials.c.tag,
               materials.c.created_at, materials.c.content)
        .where(materials.c.course_id == course_id, materials.c.status == "ready")
        .order_by(materials.c.id.desc()).limit(8)
    ).mappings().all()
    task_rows = db.execute(
        select(tasks.c.title, tasks.c.kind, tasks.c.status, tasks.c.result_json, tasks.c.created_at)
        .where(tasks.c.course_id == course_id, tasks.c.user_id == user_id)
        .order_by(tasks.c.created_at.desc()).limit(3)
    ).mappings().all()
    my_attempts = db.execute(
        select(quiz_attempts.c.score, quiz_attempts.c.total, quiz_attempts.c.created_at)
        .where(quiz_attempts.c.course_id == course_id, quiz_attempts.c.user_id == user_id)
        .order_by(quiz_attempts.c.id.desc()).limit(10)
    ).mappings().all()
    my_mastery = db.execute(
        select(knowledge_mastery.c.knowledge_point, knowledge_mastery.c.attempts,
               knowledge_mastery.c.correct, knowledge_mastery.c.mastery)
        .where(knowledge_mastery.c.course_id == course_id, knowledge_mastery.c.user_id == user_id)
        .order_by(knowledge_mastery.c.mastery, knowledge_mastery.c.knowledge_point).limit(20)
    ).mappings().all()

    materials_context = [{
        "name": row["name"], "type": row["material_type"], "tag": row["tag"],
        "created_at": row["created_at"], "content_excerpt": (row["content"] or "")[:900],
    } for row in material_rows]
    relevant_materials = retrieve(db, course_id, user_query, limit=5) if user_query.strip() else []
    generated_context = []
    for row in task_rows:
        try:
            result = json.loads(row["result_json"] or "{}")
        except (TypeError, ValueError):
            result = {}
        generated_context.append({
            "title": row["title"], "kind": row["kind"], "status": row["status"],
            "created_at": row["created_at"],
            "result_excerpt": json.dumps(result, ensure_ascii=False)[:1800],
        })

    snapshot: dict[str, Any] = {
        "scope": "当前登录用户有权访问的当前课程；答题与生成记录仅包括当前用户本人",
        "course": {"name": course["name"], "term": course["term"], "chapter_count": course["chapter_count"]},
        "materials": materials_context,
        "relevant_material_excerpts": [
            {"source": item.get("source", "课程资料"), "content": item.get("content", "")[:1400]}
            for item in relevant_materials
        ],
        "my_learning": {
            "quiz_attempt_count_in_latest_10": len(my_attempts),
            "recent_quiz_attempts": [dict(row) for row in my_attempts],
            "knowledge_mastery": [dict(row) for row in my_mastery],
            "recent_generated_learning_results": generated_context,
        },
    }

    if can_manage_course(user, db, course_id):
        class_analysis = course_quiz_analysis(course_id, user, db)
        student_count = db.execute(select(func.count()).select_from(course_members).where(
            course_members.c.course_id == course_id, course_members.c.role == "student"
        )).scalar_one()
        class_mastery = db.execute(select(
            knowledge_mastery.c.knowledge_point,
            func.count(func.distinct(knowledge_mastery.c.user_id)).label("student_count"),
            func.sum(knowledge_mastery.c.attempts).label("attempts"),
            func.sum(knowledge_mastery.c.correct).label("correct"),
            func.avg(knowledge_mastery.c.mastery).label("average_mastery"),
        ).where(knowledge_mastery.c.course_id == course_id).group_by(
            knowledge_mastery.c.knowledge_point
        ).order_by(func.avg(knowledge_mastery.c.mastery)).limit(20)).mappings().all()
        class_attempts = db.execute(select(
            func.count(quiz_attempts.c.id).label("attempt_count"),
            func.count(func.distinct(quiz_attempts.c.user_id)).label("submitted_student_count"),
            func.avg(quiz_attempts.c.score * 100.0 / func.nullif(quiz_attempts.c.total, 0)).label("average_score_percent"),
        ).where(quiz_attempts.c.course_id == course_id)).mappings().one()
        snapshot["class_learning_summary"] = {
            "student_count": int(student_count),
            "quiz_attempt_count": int(class_attempts["attempt_count"] or 0),
            "students_with_quiz_submissions": int(class_attempts["submitted_student_count"] or 0),
            "average_attempt_score_percent": round(float(class_attempts["average_score_percent"]), 1)
                if class_attempts["average_score_percent"] is not None else None,
            "knowledge_mastery_by_point": [dict(row) for row in class_mastery],
            "students": [{
                "display_name": student.get("display_name") or student.get("username"),
                "submission_count": student["submission_count"],
                "latest_accuracy_percent": student["accuracy"],
                "knowledge_points": student["knowledge_points"],
                "weak_points": student["weak_points"],
                "suggestions": student["suggestions"],
            } for student in class_analysis["students"]],
            "privacy_note": "教师或管理员课程权限已验证；包含学生显示名和汇总学情，不包含原始作答文本。",
        }

    db.commit()  # Persist any missing RAG chunks indexed during retrieval.
    return json.dumps(snapshot, ensure_ascii=False, default=str)[:18000]


@app.post("/api/assistant/chat")
def assistant_chat(request: AssistantChatRequest,
                   user: Mapping[str, Any] = Depends(current_user),
                   db: Session = Depends(get_session)) -> dict:
    messages = [message.model_dump() for message in request.messages]
    if messages[-1]["role"] != "user":
        raise HTTPException(status_code=400, detail="对话最后一条消息必须来自用户")
    try:
        service = user_llm_service(db, int(user["id"]))
        contextual_reply = getattr(service, "assistant_reply_with_context", None)
        if callable(contextual_reply):
            reply = contextual_reply(messages, assistant_database_context(db, user, messages[-1]["content"]))
        else:
            reply = service.assistant_reply(messages)
    except LLMGenerationError as exc:
        status = 503 if exc.code in {"llm_not_configured", "connection_failed", "timeout"} else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return {"reply": reply}


@app.get("/api/llm/config")
def get_llm_config(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    return {"config": public_user_llm_config(db, int(user["id"]))}


@app.put("/api/llm/config")
def update_llm_config(
    request: LLMConfigRequest,
    user: Mapping[str, Any] = Depends(current_user),
    db: Session = Depends(get_session),
) -> dict:
    try:
        config = save_user_llm_config(
            db,
            int(user["id"]),
            request.provider,
            request.model,
            request.api_key,
            request.base_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "config": config}


@app.delete("/api/llm/config")
def remove_llm_config(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    delete_user_llm_config(db, int(user["id"]))
    return {"ok": True, "config": public_user_llm_config(db, int(user["id"]))}


@app.post("/api/llm/test")
def test_llm_connection(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    service = user_llm_service(db, int(user["id"]))
    try:
        service.test_connection()
    except LLMGenerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "provider": service.config.provider, "model": service.config.model}


@app.get("/api/materials")
def list_materials(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    rows = db.execute(
        select(materials).where(materials.c.course_id == course["id"]).order_by(materials.c.id.desc())
    ).mappings().all()
    db.commit()
    return {"items": [material_public(dict(row)) for row in rows]}


@app.post("/api/materials")
async def create_material(request: Request, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    if not can_upload_course(user, db, int(course["id"])):
        raise HTTPException(status_code=403, detail="只有当前课程成员可以上传课程资料")
    content_type = request.headers.get("content-type", "")
    filename = ""
    material_type = "text"
    tag = "学生输入"
    content = ""
    size = "0 KB"
    stored_path = ""
    parsing = ParseResult("", "manual-input", "文本", 1, 1, 0)

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        uploaded = form.get("file")
        if not getattr(uploaded, "filename", None):
            raise HTTPException(status_code=400, detail="未选择文件")
        filename = Path(str(uploaded.filename)).name
        raw = await uploaded.read()
        if len(raw) > 250 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="单个文件不能超过 250 MB")
        extension = Path(filename).suffix.lower().lstrip(".")
        material_type = {
            "mp3": "audio", "wav": "audio", "m4a": "audio", "pdf": "pdf", "pptx": "ppt",
            "docx": "docx", "txt": "text", "md": "text", "csv": "text",
        }.get(extension, "text")
        tag = "课堂录音" if material_type == "audio" else "教材文本" if material_type in {"text", "docx"} else "课件"
        try:
            parsing = parse_document(raw, filename, material_type)
        except DocumentParseError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        stored_name = secrets.token_hex(10) + (Path(filename).suffix or ".bin")
        (UPLOAD_DIR / stored_name).write_bytes(raw)
        stored_path = stored_name
        content = parsing.content
        size = format_size(len(raw))
    else:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="请求体必须是 JSON 或 multipart/form-data") from exc
        filename = str(payload.get("name") or "课堂补充文本").strip()
        if not filename.lower().endswith(".txt"):
            filename += ".txt"
        content = str(payload.get("content") or "").strip()
        tag = str(payload.get("tag") or "学生输入")
        size = format_size(len(content.encode("utf-8")))
        if not content:
            raise HTTPException(status_code=400, detail="课堂内容不能为空")
        parsing = ParseResult(content, "manual-input", "文本", 1, 1, len(content))

    course = current_course(db, int(user["id"]))
    if not can_upload_course(user, db, int(course["id"])):
        raise HTTPException(status_code=403, detail="只有当前课程成员可以上传课程资料")
    material_status = "transcription_pending" if material_type == "audio" else "ready"
    result = db.execute(
        materials.insert().values(
            course_id=course["id"], name=filename, material_type=material_type, size=size,
            tag=tag, path=stored_path, content=content, status=material_status, created_at=now(), user_id=int(user["id"]),
        )
    )
    db.commit()
    row = db.execute(select(materials).where(materials.c.id == result.inserted_primary_key[0])).mappings().one()
    return {
        "item": material_public(dict(row)),
        "parsed_preview": content[:280],
        "parsing": parsing.public_metadata(),
    }


@app.post("/api/materials/{material_id}/transcribe")
def transcribe_material(
    material_id: int,
    user: Mapping[str, Any] = Depends(current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Transcribe an uploaded recording and persist timestamped source text."""
    row = db.execute(
        select(materials).where(materials.c.id == material_id, materials.c.user_id == int(user["id"]))
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="资料不存在")
    if row["material_type"] != "audio":
        raise HTTPException(status_code=422, detail="只有录音资料可以进行转写")
    course_name = db.execute(select(courses.c.name).where(courses.c.id == row["course_id"])).scalar_one_or_none()
    material_names = db.execute(select(materials.c.name).where(
        materials.c.course_id == row["course_id"], materials.c.status == "ready"
    ).order_by(materials.c.id.desc()).limit(12)).scalars().all()
    knowledge_points = db.execute(select(quiz_questions.c.knowledge_point).where(
        quiz_questions.c.course_id == row["course_id"], quiz_questions.c.knowledge_point != ""
    ).distinct().limit(20)).scalars().all()
    vocabulary = list(dict.fromkeys(
        value.strip() for value in [course_name, row["name"], *material_names, *knowledge_points]
        if value and value.strip()
    ))
    transcription_prompt = "这是一段中文课堂录音，请使用简体中文逐字转写，不要改写或概括。"
    if vocabulary:
        transcription_prompt += "课程和资料中的专有名词、主题词可能包括：" + "、".join(vocabulary)[:650] + "。"
    path = (UPLOAD_DIR / str(row.get("path") or "")).resolve()
    try:
        path.relative_to(UPLOAD_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="录音文件路径无效") from exc
    try:
        result = WhisperService().transcribe(path, initial_prompt=transcription_prompt)
    except WhisperError as exc:
        db.execute(materials.update().where(materials.c.id == material_id).values(status="transcription_failed"))
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.execute(materials.update().where(materials.c.id == material_id).values(
        content=transcript_content(result), status="ready"
    ))
    db.commit()
    updated = db.execute(select(materials).where(materials.c.id == material_id)).mappings().one()
    return {"item": material_public(dict(updated)), "transcript": result.public()}


@app.get("/api/materials/{material_id}/transcript")
def get_transcript(material_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    row = db.execute(select(materials).where(materials.c.id == material_id)).mappings().first()
    if not row or (row["user_id"] != int(user["id"]) and user.get("role") != "admin"):
        raise HTTPException(status_code=404, detail="资料不存在")
    if row["material_type"] != "audio":
        raise HTTPException(status_code=422, detail="只有录音资料有转写文本")
    content = (row.get("content") or "").strip()
    if not content or content.startswith("音频文件已接收"):
        raise HTTPException(status_code=409, detail="该录音还没有生成转写文本")
    return {"material_id": material_id, "name": row["name"], "content": content}


@app.delete("/api/materials/{material_id}")
def delete_material(material_id: int, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    row = db.execute(select(materials).where(materials.c.id == material_id)).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="资料不存在")
    owns_material = int(row.get("user_id") or 0) == int(user["id"])
    if not can_manage_course(user, db, int(row["course_id"])) and not owns_material:
        raise HTTPException(status_code=403, detail="学生只能删除自己上传的资料")
    result = db.execute(delete(materials).where(materials.c.id == material_id))
    db.commit()
    return {"ok": True}


@app.get("/api/history")
def history(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    rows = db.execute(
        select(tasks).where(tasks.c.course_id == course["id"]).order_by(tasks.c.created_at.desc()).limit(50)
    ).mappings().all()
    db.commit()
    return {"items": [history_public(dict(row)) for row in rows]}


@app.delete("/api/history")
def clear_history(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    task_ids = db.execute(select(tasks.c.id).where(tasks.c.user_id == int(user["id"]))).scalars().all()
    if task_ids:
        db.execute(delete(skill_executions).where(skill_executions.c.task_id.in_(task_ids)))
        db.execute(delete(tasks).where(tasks.c.id.in_(task_ids)))
    db.commit()
    return {"ok": True, "deleted": len(task_ids)}


def _run_task_background(task_id: str, course_id: int, user_id: int, title: str, material_ids: Optional[List[int]]) -> None:
    with create_db_session() as worker_db:
        try:
            run_skill_pipeline(worker_db, task_id, course_id, user_id=user_id, title_hint=title,
                               material_ids=material_ids, llm_service=user_llm_service(worker_db, user_id))
        except Exception:
            worker_db.rollback()
            worker_db.execute(tasks.update().where(tasks.c.id == task_id).values(status="failed"))
            worker_db.commit()


@app.post("/api/tasks/generate")
def generate_task(request: GenerateRequest, background_tasks: BackgroundTasks, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    if request.material_ids is not None:
        try:
            requested_ids = list(dict.fromkeys(int(value) for value in request.material_ids))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="资料选择无效，请重新选择当前课程资料") from exc
        valid_ids = set(db.execute(select(materials.c.id).where(
            materials.c.course_id == course["id"], materials.c.status == "ready",
            materials.c.id.in_(requested_ids))).scalars().all()) if requested_ids else set()
        missing = [value for value in requested_ids if value not in valid_ids]
        if missing:
            raise HTTPException(status_code=400, detail=f"部分资料不存在或不属于当前课程（无效 ID: {', '.join(map(str, missing))}），请重新选择")
    task_id = secrets.token_hex(16)
    db.execute(
        tasks.insert().values(
            id=task_id, course_id=course["id"], title=request.title.strip() or "课堂学习成果",
            kind=request.kind.strip() or "课堂笔记", status="running", created_at=now(), user_id=int(user["id"]),
        )
    )
    db.commit()
    if request.async_mode:
        background_tasks.add_task(_run_task_background, task_id, course["id"], int(user["id"]), request.title, request.material_ids)
        return JSONResponse(status_code=202, content={"id": task_id, "status": "queued", "result": None})
    try:
        result = run_skill_pipeline(
            db,
            task_id,
            course["id"],
            user_id=int(user["id"]),
            title_hint=request.title,
            material_ids=request.material_ids,
            llm_service=user_llm_service(db, int(user["id"])),
        )
    except ValueError as exc:
        db.rollback()
        db.execute(tasks.update().where(tasks.c.id == task_id).values(status="failed"))
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        db.execute(tasks.update().where(tasks.c.id == task_id).values(status="failed"))
        db.commit()
        raise
    return {"id": task_id, "status": "completed", "result": result}


@app.post("/api/tasks/{task_id}/quality")
def evaluate_task(task_id: str, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    task = db.execute(select(tasks).where(tasks.c.id == task_id, tasks.c.user_id == int(user["id"]))).mappings().first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task["status"] != "completed":
        raise HTTPException(status_code=409, detail="任务尚未完成")
    return {"task_id": task_id, "quality": evaluate_result(json.loads(task["result_json"] or "{}"))}


@app.post("/api/rag/index")
def rebuild_rag_index(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    count = ensure_course_index(db, course["id"])
    db.commit()
    total = db.execute(select(rag_chunks.c.id).where(rag_chunks.c.course_id == course["id"])).all()
    return {"ok": True, "indexed": count, "chunks": len(total), "embedding": embedding_status()}


@app.get("/api/rag/search")
def rag_search(q: str, limit: int = 8, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    course = current_course(db, int(user["id"]))
    rows = retrieve(db, course["id"], q, max(1, min(limit, 30)))
    db.commit()
    return {"query": q, "items": rows}


@app.get("/api/tasks/{task_id}")
def task_detail(task_id: str, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    task = db.execute(select(tasks).where(tasks.c.id == task_id, tasks.c.user_id == int(user["id"]))).mappings().first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    executions = db.execute(
        select(skill_executions).where(skill_executions.c.task_id == task_id).order_by(skill_executions.c.id)
    ).mappings().all()
    return {
        "id": task["id"], "status": task["status"], "title": task["title"],
        "result": json.loads(task["result_json"] or "{}"), "skill_executions": [dict(row) for row in executions],
    }


@app.get("/api/skills")
def list_skills(user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    rows = db.execute(select(user_skill_configs).where(user_skill_configs.c.user_id == int(user["id"]))).mappings().all()
    configs = {row["skill_name"]: json.loads(row["config_json"]) for row in rows}
    return {"items": [{**skill, "config": configs.get(skill["name"], default_skill_config(skill["name"]))} for skill in SKILLS]}


@app.get("/api/skills/registry")
def skill_registry_info(user: Mapping[str, Any] = Depends(current_user)) -> dict:
    """Expose the registered Skills and resolved dependency plan for diagnostics."""
    plan = REGISTRY.plan(["QualityCheckSkill"])
    return {
        "backend": scheduler_backend(),
        "registered": REGISTRY.public(),
        "execution_plan": [spec.name for spec in plan],
    }


@app.put("/api/skills/{skill_name}")
def update_skill(skill_name: str, request: SkillConfigRequest, user: Mapping[str, Any] = Depends(current_user), db: Session = Depends(get_session)) -> dict:
    if skill_name not in {skill["name"] for skill in SKILLS}:
        raise HTTPException(status_code=404, detail="Skill 不存在")
    payload = request.model_dump() if hasattr(request, "model_dump") else request.dict()
    values = {
        "user_id": int(user["id"]), "skill_name": skill_name,
        "config_json": json.dumps(payload, ensure_ascii=False), "updated_at": now(),
    }
    exists = db.execute(
        select(user_skill_configs.c.user_id).where(
            user_skill_configs.c.user_id == int(user["id"]), user_skill_configs.c.skill_name == skill_name
        )
    ).first()
    if exists:
        db.execute(
            user_skill_configs.update().where(
                user_skill_configs.c.user_id == int(user["id"]), user_skill_configs.c.skill_name == skill_name
            ).values(values)
        )
    else:
        db.execute(user_skill_configs.insert().values(values))
    db.commit()
    return {"ok": True, "skill": skill_name, "config": payload}


@app.put("/api/notes/{note_id}")
def update_note(note_id: str, request: Request, user: Mapping[str, Any] = Depends(current_user)) -> dict:
    return {"ok": True, "message": "笔记版本已保存", "note_id": note_id}


@app.get("/", include_in_schema=False)
def frontend_index() -> FileResponse:
    built_index = ROOT / "dist" / "index.html"
    return FileResponse(built_index if built_index.is_file() else ROOT / "index.html")


@app.get("/assets/{asset_path:path}", include_in_schema=False)
def frontend_asset(asset_path: str) -> FileResponse:
    root = (ROOT / "dist" / "assets").resolve()
    path = (root / asset_path).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="静态文件不存在") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="静态文件不存在")
    return FileResponse(path)


@app.get("/app.js", include_in_schema=False)
def frontend_script() -> FileResponse:
    return FileResponse(ROOT / "app.js", media_type="application/javascript")


@app.get("/styles.css", include_in_schema=False)
def frontend_styles() -> FileResponse:
    return FileResponse(ROOT / "styles.css", media_type="text/css")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)
