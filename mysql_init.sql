-- 先使用有权限创建数据库的 MySQL 账号执行本文件。
CREATE DATABASE IF NOT EXISTS kexu
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

-- 应用会在启动时通过 SQLAlchemy 自动创建表。
