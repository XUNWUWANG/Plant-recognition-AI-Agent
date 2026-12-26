"""SQLite 连接、事务与通用查询辅助。"""

import os
import sqlite3
from contextlib import contextmanager

from .. import config as _config
from ..retrieval import settings as st

SCHEMA_PATH = os.path.join(_config.BASE_DIR, "data", "schema.sql")


def db_path(path=None):
    return path or os.environ.get("APP_DB_PATH") or st.DB_PATH


def get_conn(path=None):
    conn = sqlite3.connect(db_path(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction(path=None):
    conn = get_conn(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(sql, params=(), path=None):
    conn = get_conn(path)
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def query_one(sql, params=(), path=None):
    rows = query_all(sql, params, path)
    return rows[0] if rows else None


def execute(sql, params=(), path=None):
    with transaction(path) as conn:
        cur = conn.execute(sql, params)
        return cur.lastrowid


def ensure_schema(path=None):
    """确保所有表存在(建表脚本幂等),并补齐旧库缺失列。"""
    conn = get_conn(path)
    try:
        with open(SCHEMA_PATH, encoding="utf-8") as f:
            conn.executescript(f.read())
        cols = [r[1] for r in conn.execute("PRAGMA table_info(knowledge_chunk)")]
        if "doc_id" not in cols:
            conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN doc_id INTEGER "
                         "REFERENCES knowledge_doc(id)")
        if "is_enabled" not in cols:
            conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN is_enabled "
                         "INTEGER NOT NULL DEFAULT 1")
        conn.commit()
    finally:
        conn.close()


def ensure_db(path=None):
    """数据库不存在时用 init_db 初始化(含知识库种子);存在时补齐新表。"""
    p = db_path(path)
    if not os.path.exists(p):
        from .._script_loader import load_script
        load_script("init_db").init_db(p, verbose=True, create_admin=False)
        return p
    ensure_schema(p)
    return p
