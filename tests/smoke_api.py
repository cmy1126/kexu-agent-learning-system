"""FastAPI + SQLAlchemy 核心接口冒烟测试。"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path


PROJECT_DIR = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(PROJECT_DIR / ".venv" / "Lib" / "site-packages"))

TEST_DIR = Path(tempfile.mkdtemp(prefix="kexu-sqlalchemy-test-"))
TEST_DB = TEST_DIR / "test.sqlite3"
os.environ["KEXU_DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.database import SessionLocal, engine, user_llm_configs  # noqa: E402


def main() -> None:
    username = "codex_smoke_user"
    email = "codex_smoke@example.com"
    with TestClient(app) as client:
        health = client.get("/api/health")
        register = client.post(
            "/api/auth/register",
            json={"username": username, "email": email, "password": "test123456", "display_name": "测试用户"},
        )
        token = register.json().get("token", "")
        headers = {"Authorization": "Bearer " + token}
        me = client.get("/api/auth/me", headers=headers)
        bootstrap = client.get("/api/bootstrap", headers=headers)
        text_material = client.post(
            "/api/materials",
            headers=headers,
            json={"name": "工程伦理测试课堂", "content": "工程决策需要优先保护公众安全。发现重大风险时必须及时沟通。", "tag": "测试"},
        )
        material_id = text_material.json().get("item", {}).get("id")
        generate = client.post("/api/tasks/generate", headers=headers, json={"material_ids": [material_id]})
        llm_before = client.get("/api/llm/config", headers=headers)
        fake_key = "test-api-key-not-real"
        llm_saved = client.put(
            "/api/llm/config",
            headers=headers,
            json={"provider": "openai", "model": "test-model", "api_key": fake_key},
        )
        llm_updated = client.put(
            "/api/llm/config",
            headers=headers,
            json={"provider": "openai", "model": "test-model-2", "api_key": ""},
        )
        provider_switch_without_key = client.put(
            "/api/llm/config",
            headers=headers,
            json={"provider": "deepseek", "model": "test-model", "api_key": ""},
        )
        invalid_custom = client.put(
            "/api/llm/config",
            headers=headers,
            json={"provider": "custom", "model": "test-model", "api_key": "", "base_url": "https://127.0.0.1/v1"},
        )
        with SessionLocal() as db:
            encrypted_key = db.execute(
                user_llm_configs.select().where(user_llm_configs.c.user_id == register.json()["user"]["id"])
            ).mappings().one()["encrypted_api_key"]
        llm_removed = client.delete("/api/llm/config", headers=headers)
        unauthenticated = client.get("/api/materials")
        wrong_login = client.post("/api/auth/login", json={"identifier": username, "password": "wrong-password"})
        login = client.post("/api/auth/login", json={"identifier": email, "password": "test123456"})
        docs = client.get("/docs")
        frontend = client.get("/")
        protected_file = client.get("/data/ke-xu.sqlite3")

        assert health.status_code == 200, health.text
        assert health.json()["database"] == "sqlite"
        assert register.status_code == 201, register.text
        assert me.status_code == 200
        assert bootstrap.status_code == 200
        assert len(bootstrap.json()["materials"]) == 4
        assert text_material.status_code == 200
        assert generate.status_code == 200
        generated_result = generate.json()["result"]
        assert len(generated_result["skill_executions"]) == 8
        assert generated_result["sources"] == 1
        assert all("工程伦理测试课堂" in item["source"] for item in generated_result["knowledge"])
        assert "操作系统" not in str(generated_result)
        assert llm_before.status_code == 200
        assert llm_saved.status_code == 200
        assert llm_saved.json()["config"]["has_api_key"] is True
        assert fake_key not in llm_saved.text and fake_key not in encrypted_key
        assert encrypted_key.startswith("gAAAA")
        assert llm_updated.status_code == 200 and llm_updated.json()["config"]["model"] == "test-model-2"
        assert provider_switch_without_key.status_code == 400
        assert invalid_custom.status_code == 400
        assert llm_removed.status_code == 200 and llm_removed.json()["config"]["source"] == "none"
        assert unauthenticated.status_code == 401
        assert wrong_login.status_code == 401
        assert login.status_code == 200
        assert docs.status_code == 200
        assert frontend.status_code == 200 and 'id="app"' in frontend.text
        script_asset = re.search(r'src="(\/assets\/[^"]+\.js)"', frontend.text)
        style_asset = re.search(r'href="(\/assets\/[^"]+\.css)"', frontend.text)
        if script_asset and style_asset:
            assert client.get(script_asset.group(1)).status_code == 200
            assert client.get(style_asset.group(1)).status_code == 200
        assert protected_file.status_code == 404

    engine.dispose()
    print("FASTAPI_SQLALCHEMY_SMOKE_OK", {"materials": 5, "skills": 8, "llm_key_encrypted": True, "unauthenticated": 401, "db_exposed": False})
    shutil.rmtree(TEST_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
