"""数据库访问层:连接、事务与通用查询(CR-016)。

默认使用 retrieval.settings.DB_PATH(data/app.db);测试可通过 db_path 参数
或环境变量 APP_DB_PATH 指向临时数据库。
"""

import os

from .connection import (  # noqa: F401
    db_path,
    ensure_db,
    ensure_schema,
    execute,
    get_conn,
    query_all,
    query_one,
    transaction,
)
