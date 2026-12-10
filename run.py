"""从项目目录安全加载虚拟环境依赖并启动 FastAPI。"""

import os
import sys
from pathlib import Path


PROJECT_DIR = Path(__file__).absolute().parent


def load_env_file() -> None:
    config_path = PROJECT_DIR / ".env"
    if not config_path.is_file():
        return
    for raw_line in config_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip().strip('"')
        if name and name.isupper() and name not in os.environ:
            os.environ[name] = value


load_env_file()
VENV_DIR = PROJECT_DIR / ".venv312"
if not (VENV_DIR / "Scripts" / "python.exe").exists():
    VENV_DIR = PROJECT_DIR / ".venv"
SITE_PACKAGES = VENV_DIR / "Lib" / "site-packages"
VENDOR_DIR = PROJECT_DIR / "vendor"

# The Python 3.12 environment must win over legacy vendored wheels built for
# Python 3.8 (notably pydantic-core). Keep vendor as a final compatibility path.
sys.path.insert(0, str(PROJECT_DIR))
if SITE_PACKAGES.exists():
    sys.path.insert(1, str(SITE_PACKAGES))
sys.path.append(str(VENDOR_DIR))

import uvicorn  # noqa: E402
from app.main import app  # noqa: E402
from app.database import database_info  # noqa: E402


if __name__ == "__main__":
    info = database_info()
    print(f"数据库类型：{info['dialect']}")
    uvicorn.run(app, host="127.0.0.1", port=4181, log_level="info")
