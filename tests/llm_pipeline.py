"""LLM structured-output and grounded pipeline tests without billable requests."""

from __future__ import annotations

import os
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path


PROJECT_DIR = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(PROJECT_DIR / "vendor"))
sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(PROJECT_DIR / ".venv" / "Lib" / "site-packages"))
TEST_DIR = Path(tempfile.mkdtemp(prefix="kexu-llm-test-"))
TEST_DB = TEST_DIR / "test.sqlite3"
os.environ["KEXU_DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from app.agent_pipeline import run_skill_pipeline  # noqa: E402
from app.database import SessionLocal, courses, init_schema, materials, tasks, users  # noqa: E402
from app.llm_service import LLMConfig, LLMService  # noqa: E402


VALID_RESULT = {
    "title": "工程伦理课堂笔记",
    "summary": "本节资料讨论工程活动中的公共安全责任、风险沟通要求，以及工程师在决策中应承担的专业义务。",
    "notes": [
        {"title": "公共安全责任", "content": "工程决策必须优先考虑公众的安全、健康与福祉。",
         "bullet_points": ["识别风险", "保护公众"], "source_ids": ["S0001"]},
        {"title": "风险沟通", "content": "发现重大风险时需要及时、准确地向相关方说明。",
         "bullet_points": ["及时说明", "信息准确"], "source_ids": ["S0001"]},
    ],
    "knowledge": [
        {"title": "公共安全", "summary": "工程决策必须优先考虑公众安全与健康。", "source_ids": ["S0001"]},
        {"title": "风险识别", "summary": "工程师需要识别项目可能产生的重大风险。", "source_ids": ["S0001"]},
        {"title": "风险沟通", "summary": "重大风险应及时并准确地向相关方说明。", "source_ids": ["S0001"]},
    ],
    "difficulty": [
        {"label": "重点 01", "title": "公共安全优先", "detail": "需要理解公共安全在工程决策中的优先位置。",
         "level": "高优先级", "source_ids": ["S0001"]},
        {"label": "难点 02", "title": "风险沟通边界", "detail": "需要判断何时以及如何向相关方说明重大风险。",
         "level": "中等难度", "source_ids": ["S0001"]},
    ],
    "outline": [
        {"title": "理解公共安全责任", "detail": "复述公共安全在工程决策中的位置。", "time": "8 分钟", "source_ids": ["S0001"]},
        {"title": "识别项目风险", "detail": "列出资料涉及的项目风险识别要求。", "time": "8 分钟", "source_ids": ["S0001"]},
        {"title": "练习风险沟通", "detail": "说明发现重大风险后的沟通步骤。", "time": "10 分钟", "source_ids": ["S0001"]},
    ],
    "exercises": [
        {"type": "简答题", "question": "工程决策为什么应优先考虑公共安全？", "options": [],
         "answer": "工程决策必须优先考虑公众安全、健康与福祉。",
         "explanation": "答案对应资料中的公共安全责任要求。", "source_ids": ["S0001"]},
        {"type": "简答题", "question": "工程师发现重大风险后应如何处理？", "options": [],
         "answer": "及时、准确地向相关方说明重大风险。",
         "explanation": "答案对应资料中的风险沟通要求。", "source_ids": ["S0001"]},
        {"type": "判断题", "question": "工程风险信息可以延迟向相关方说明，对吗？", "options": [],
         "answer": "不对",
         "explanation": "资料明确要求对重大风险进行及时沟通。", "source_ids": ["S0001"]},
    ],
}


class FakeResponse:
    def __init__(self, parsed):
        self.output_parsed = parsed


class FakeResponses:
    def __init__(self, parsed):
        self.parsed = parsed
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return FakeResponse(self.parsed)


class FakeClient:
    def __init__(self, parsed):
        self.responses = FakeResponses(parsed)


class FakeChatCompletions:
    def __init__(self, parsed):
        self.parsed = parsed
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = type("Message", (), {"content": json.dumps(self.parsed, ensure_ascii=False)})()
        choice = type("Choice", (), {"message": message})()
        return type("ChatResponse", (), {"choices": [choice]})()


class FakeChatClient:
    def __init__(self, parsed):
        completions = FakeChatCompletions(parsed)
        self.chat = type("Chat", (), {"completions": completions})()


def task_values(task_id: str, course_id: int, user_id: int) -> dict:
    return {"id": task_id, "course_id": course_id, "title": "课堂学习成果", "kind": "课堂笔记",
            "status": "running", "created_at": datetime.now(), "user_id": user_id}


def main() -> None:
    init_schema()
    config = LLMConfig("test-key", "https://api.openai.com/v1", "test-model", 30, 60000)
    fake_client = FakeClient(VALID_RESULT)
    service = LLMService(config=config, client=fake_client)
    chat_config = LLMConfig("test-key", "https://api.example.com/v1", "test-model", 30, 60000,
                            provider="custom", api_style="chat_completions")
    chat_client = FakeChatClient(VALID_RESULT)
    chat_result = LLMService(config=chat_config, client=chat_client).generate("[S0001] 工程伦理资料")
    assert chat_result.title == "工程伦理课堂笔记"
    assert chat_client.chat.completions.calls[0]["response_format"] == {"type": "json_object"}
    deepseek_config = LLMConfig("test-key", "https://api.deepseek.com", "deepseek-test", 30, 60000,
                                provider="deepseek", api_style="chat_completions")
    deepseek_client = FakeChatClient(VALID_RESULT)
    LLMService(config=deepseek_config, client=deepseek_client).generate("[S0001] 工程伦理资料")
    assert deepseek_client.chat.completions.calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}

    with SessionLocal() as db:
        user_id = int(db.execute(users.insert().values(
            username="llm_test", email="llm_test@example.com", password_hash="x", password_salt="y",
            display_name="LLM Test", created_at=datetime.now())).inserted_primary_key[0])
        course_id = int(db.execute(courses.insert().values(
            name="工程伦理", term="2026 秋", chapter_count=8, created_at=datetime.now(), user_id=user_id
        )).inserted_primary_key[0])
        text = "工程决策必须优先考虑公众的安全、健康与福祉。工程师需要识别项目的重大风险。发现重大风险时，应及时、准确地向相关方说明。"
        for name in ("工程伦理课堂.txt", "工程伦理课堂-重复.txt"):
            db.execute(materials.insert().values(course_id=course_id, name=name, material_type="text", size="1 KB",
                       tag="学生输入", path="", content=text, status="ready", created_at=datetime.now(), user_id=user_id))
        db.execute(materials.insert().values(course_id=course_id, name="OS-04 进程与线程.pdf", material_type="pdf",
                   size="3.8 MB", tag="课件", path="OS-04 进程与线程.pdf",
                   content="进程管理、进程控制块、线程模型、进程状态转换、调度算法和临界区。",
                   status="ready", created_at=datetime.now(), user_id=user_id))
        db.execute(tasks.insert().values(task_values("llm-success", course_id, user_id)))
        db.commit()

        result = run_skill_pipeline(db, "llm-success", course_id, user_id=user_id,
                                    title_hint="课堂学习成果", llm_service=service)
        prompt = fake_client.responses.calls[0]["input"]
        assert result["generation_mode"] == "llm"
        assert result["sources"] == 1, result["source_materials"]
        assert "工程伦理" in prompt and "进程管理" not in prompt
        assert result["knowledge"][0]["source"] == "工程伦理课堂-重复.txt"
        assert len(result["skill_executions"]) == 8
        assert "操作系统" not in str(result)

        malformed_client = FakeClient({"title": "字段不完整"})
        malformed_service = LLMService(config=config, client=malformed_client)
        db.execute(tasks.insert().values(task_values("llm-fallback", course_id, user_id)))
        db.commit()
        fallback = run_skill_pipeline(db, "llm-fallback", course_id, user_id=user_id,
                                      title_hint="课堂学习成果", llm_service=malformed_service)
        assert fallback["generation_mode"] == "local_fallback"
        assert fallback["llm"]["fallback_reason"] == "llm_request_failed"
        assert fallback["llm"]["fallback_code"] == "invalid_schema"
        assert "结构校验" in fallback["llm"]["fallback_detail"]
        assert len(malformed_client.responses.calls) == 2
        assert "操作系统" not in str(fallback)

    print("LLM_PIPELINE_OK", {"mode": result["generation_mode"], "sources": result["sources"],
                              "knowledge": len(result["knowledge"]), "fallback": fallback["generation_mode"]})
    shutil.rmtree(TEST_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
