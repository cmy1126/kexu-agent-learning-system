"""Verify cloud bootstrapping, public routes and persistence with an isolated DB."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEMP = Path(tempfile.mkdtemp(prefix="kexu-cloud-test-"))
os.environ["KEXU_DATABASE_URL"] = f"sqlite:///{(TEMP / 'cloud.sqlite3').as_posix()}"
os.environ["KEXU_BOOTSTRAP_ADMIN_USERNAME"] = "owner_admin"
os.environ["KEXU_BOOTSTRAP_ADMIN_EMAIL"] = "owner@example.net"
os.environ["KEXU_BOOTSTRAP_ADMIN_PASSWORD"] = "local-test-password-2026"
os.environ["KEXU_WHISPER_BACKEND"] = "api"
os.environ["KEXU_WHISPER_MODEL"] = "whisper-1"

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.database import engine, session, users
from deploy.start import prepare_database


def run() -> None:
    assert (ROOT / "dist" / "index.html").is_file(), "Build the frontend first"
    password = os.environ.pop("KEXU_BOOTSTRAP_ADMIN_PASSWORD")
    try:
        prepare_database()
    except RuntimeError:
        pass
    else:
        raise AssertionError("Empty database must reject missing owner password")
    with session() as db:
        assert db.execute(select(func.count()).select_from(users)).scalar_one() == 0

    os.environ["KEXU_BOOTSTRAP_ADMIN_PASSWORD"] = password
    prepare_database()
    with TestClient(main.app) as client:
        login = client.post("/api/auth/login", json={"identifier": "owner_admin", "password": password})
        assert login.status_code == 200, login.text
        assert login.json()["user"]["role"] == "admin"
        headers = {"Authorization": "Bearer " + login.json()["token"]}
        material = client.post("/api/materials", headers=headers, json={
            "name": "cloud-persistence", "content": "Persistent deployment test material."})
        assert material.status_code == 200, material.text
        material_id = material.json()["item"]["id"]
        visitor = client.post("/api/auth/register", json={
            "username": "cloud_student", "email": "student@example.net", "password": "student-password"})
        assert visitor.status_code == 201, visitor.text
        assert visitor.json()["user"]["role"] == "student"
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code == 200
        assert client.get("/api/health").json()["whisper"]["configured"] is False
        html = client.get("/").text
        import re
        asset = re.search(r'src="(/assets/[^\"]+\.js)"', html)
        assert asset and client.get(asset.group(1)).status_code == 200

    # A fresh process must keep accounts and data, without resetting passwords.
    os.environ["KEXU_BOOTSTRAP_ADMIN_PASSWORD"] = "different-initial-password"
    subprocess.run([sys.executable, "-B", "-c",
                    "from deploy.start import prepare_database; prepare_database()"], cwd=ROOT, check=True)
    with TestClient(main.app) as client:
        login = client.post("/api/auth/login", json={"identifier": "owner_admin", "password": password})
        assert login.status_code == 200
        headers = {"Authorization": "Bearer " + login.json()["token"]}
        assert any(item["id"] == material_id for item in client.get("/api/materials", headers=headers).json()["items"])
        with session() as db:
            assert db.execute(select(func.count()).select_from(users)).scalar_one() == 2
    print("CLOUD_DEPLOY_OK: owner bootstrap, public health/static routes, student role, restart persistence")


if __name__ == "__main__":
    try:
        run()
    finally:
        engine.dispose()
        shutil.rmtree(TEMP, ignore_errors=True)
