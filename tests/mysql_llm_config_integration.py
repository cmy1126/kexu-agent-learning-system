"""Live MySQL test for per-user encrypted LLM configuration."""

from __future__ import annotations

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

import httpx  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from app.database import (  # noqa: E402
    SessionLocal,
    courses,
    materials,
    sessions,
    skill_executions,
    tasks,
    user_llm_configs,
    user_skill_configs,
    users,
)


def cleanup(user_id: int) -> None:
    with SessionLocal() as db:
        task_ids = db.execute(select(tasks.c.id).where(tasks.c.user_id == user_id)).scalars().all()
        if task_ids:
            db.execute(delete(skill_executions).where(skill_executions.c.task_id.in_(task_ids)))
        db.execute(delete(tasks).where(tasks.c.user_id == user_id))
        db.execute(delete(materials).where(materials.c.user_id == user_id))
        db.execute(delete(user_llm_configs).where(user_llm_configs.c.user_id == user_id))
        db.execute(delete(user_skill_configs).where(user_skill_configs.c.user_id == user_id))
        db.execute(delete(sessions).where(sessions.c.user_id == user_id))
        db.execute(delete(courses).where(courses.c.user_id == user_id))
        db.execute(delete(users).where(users.c.id == user_id))
        db.commit()


def main() -> None:
    username = "llm_live_" + secrets.token_hex(4)
    raw_key = "test-deepseek-key-not-real"
    user_id = None
    try:
        with httpx.Client(base_url="http://127.0.0.1:4181", timeout=20) as client:
            register = client.post("/api/auth/register", json={
                "username": username,
                "email": username + "@example.com",
                "password": "test123456",
            })
            register.raise_for_status()
            user_id = int(register.json()["user"]["id"])
            headers = {"Authorization": "Bearer " + register.json()["token"]}
            saved = client.put("/api/llm/config", headers=headers, json={
                "provider": "deepseek",
                "model": "test-model",
                "api_key": raw_key,
            })
            saved.raise_for_status()
            config = saved.json()["config"]
            assert config["configured"] is True and config["provider"] == "deepseek"
            assert raw_key not in saved.text

            with SessionLocal() as db:
                encrypted = db.execute(select(user_llm_configs.c.encrypted_api_key).where(
                    user_llm_configs.c.user_id == user_id
                )).scalar_one()
            assert encrypted.startswith("gAAAA") and raw_key not in encrypted

            bootstrap = client.get("/api/bootstrap", headers=headers)
            bootstrap.raise_for_status()
            assert bootstrap.json()["llm"]["provider"] == "deepseek"
            assert raw_key not in bootstrap.text

            removed = client.delete("/api/llm/config", headers=headers)
            removed.raise_for_status()
            assert removed.json()["config"]["source"] == "none"
            print("MYSQL_LLM_CONFIG_OK", {"provider": config["provider"], "encrypted": True, "key_returned": False})
    finally:
        if user_id is not None:
            cleanup(user_id)


if __name__ == "__main__":
    main()
