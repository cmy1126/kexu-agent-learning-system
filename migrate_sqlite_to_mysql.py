"""将课序 SQLite 数据库迁移到 MySQL。

示例：
    $env:KEXU_DATABASE_URL = "mysql+pymysql://root:密码@127.0.0.1:3306/kexu?charset=utf8mb4"
    python .\migrate_sqlite_to_mysql.py

目标库必须先能被当前账号连接。脚本会创建缺少的表、保留原始主键，并在
任意一张表失败时回滚整个迁移。默认不覆盖目标库已有数据，确需重做时使用
``--replace``。
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_DIR = Path(__file__).absolute().parent
DEFAULT_SOURCE = PROJECT_DIR / "data" / "ke-xu.sqlite3"
TABLE_NAMES = [
    "users",
    "sessions",
    "courses",
    "course_members",
    "lectures",
    "quiz_questions",
    "quiz_attempts",
    "quiz_answers",
    "knowledge_mastery",
    "materials",
    "tasks",
    "skill_executions",
    "skill_configs",
    "user_skill_configs",
    "user_llm_configs",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SQLite -> MySQL 数据迁移工具")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="SQLite 文件路径")
    parser.add_argument("--target", default=os.environ.get("KEXU_DATABASE_URL", ""), help="MySQL SQLAlchemy URL")
    parser.add_argument("--replace", action="store_true", help="清空目标表后重新导入")
    return parser.parse_args()


def parse_datetime(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return value


def main() -> int:
    args = parse_args()
    if not args.source.exists():
        print(f"源 SQLite 文件不存在：{args.source}", file=sys.stderr)
        return 2
    if not args.target or not args.target.startswith("mysql"):
        print("请通过 --target 或 KEXU_DATABASE_URL 提供 mysql+pymysql://... 连接串。", file=sys.stderr)
        return 2

    os.environ["KEXU_DATABASE_URL"] = args.target
    from sqlalchemy import delete
    from sqlalchemy.exc import SQLAlchemyError
    from app.database import TABLES, engine, metadata

    source = sqlite3.connect(str(args.source))
    source.row_factory = sqlite3.Row
    try:
        with engine.begin() as target:
            metadata.create_all(target)
            if args.replace:
                # 先删子表，再删父表，兼容 MySQL 外键约束。
                for table in reversed(TABLES):
                    target.execute(delete(table))

            counts: dict[str, int] = {}
            sqlite_tables = {
                row[0]
                for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for table in TABLE_NAMES:
                if table not in sqlite_tables:
                    counts[table] = 0
                    continue
                source_columns = {
                    row[1] for row in source.execute(f"PRAGMA table_info({table})").fetchall()
                }
                rows = source.execute(f"SELECT * FROM {table}").fetchall()
                target_table = next(item for item in TABLES if item.name == table)
                target_columns = {column.name for column in target_table.columns}
                payload = []
                for row in rows:
                    values = {key: row[key] for key in row.keys() if key in target_columns and key in source_columns}
                    for key in ("created_at", "updated_at", "expires_at"):
                        if key in values:
                            values[key] = parse_datetime(values[key])
                    if table in {"courses", "materials", "tasks"} and "user_id" not in values:
                        values["user_id"] = 0
                    payload.append(values)
                if payload:
                    target.execute(target_table.insert(), payload)
                counts[table] = len(payload)
        print("迁移完成：")
        for table in TABLE_NAMES:
            print(f"  {table}: {counts.get(table, 0)} 行")
        return 0
    except SQLAlchemyError as exc:
        print(f"迁移失败，已回滚：{exc}", file=sys.stderr)
        return 1
    finally:
        source.close()


if __name__ == "__main__":
    raise SystemExit(main())
