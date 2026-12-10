"""课序 FastAPI 应用包。"""

import sys
from pathlib import Path


# 项目依赖优先安装在 vendor，规避部分 Windows 环境下虚拟环境目录只读。
VENDOR_DIR = Path(__file__).absolute().parents[1] / "vendor"
if VENDOR_DIR.exists() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))
