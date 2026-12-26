"""初始化应用数据库:建表并把 kb/*.txt 导入 plant / plant_alias / knowledge_chunk。

用法(项目根目录):
    python scripts/init_db.py            # 首次生成 data/app.db(已有数据则跳过)
    python scripts/init_db.py --force    # 清空知识库三表后重新从文本导入
    python scripts/init_db.py --db PATH  # 指定数据库文件
"""

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import rag, settings as st  # noqa: E402

SCHEMA_PATH = os.path.join(ROOT, "data", "schema.sql")
_LATIN_RE = re.compile(r"^[A-Za-z][A-Za-z .]*$")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _is_latin(alias):
    return bool(_LATIN_RE.match(alias))


DICT_PRESETS = [
    # (dict_type, code, label, sort_order)
    ("task_type", "watering", "浇水", 1),
    ("task_type", "fertilizing", "施肥", 2),
    ("task_type", "pruning", "修剪", 3),
    ("task_type", "repotting", "换盆", 4),
    ("task_type", "pest", "病虫害", 5),
    ("task_type", "other", "其他", 6),
    ("season", "spring", "春季", 1),
    ("season", "summer", "夏季", 2),
    ("season", "autumn", "秋季", 3),
    ("season", "winter", "冬季", 4),
    ("season", "all", "全年", 5),
    ("growth_stage", "seedling", "幼苗", 1),
    ("growth_stage", "growing", "生长期", 2),
    ("growth_stage", "flowering", "开花期", 3),
    ("growth_stage", "dormant", "休眠期", 4),
    ("pest_category", "disease", "病害", 1),
    ("pest_category", "pest", "虫害", 2),
]


def seed_dict(conn):
    """预置数据字典项(CR-024);幂等。"""
    conn.executemany(
        "INSERT OR IGNORE INTO dict_item(dict_type, code, label, sort_order, enabled) "
        "VALUES (?,?,?,?,1)", DICT_PRESETS)
    conn.commit()


def _ensure_kb_columns(conn):
    """旧库兼容:补齐 CR-022 新增的 knowledge_chunk.doc_id / is_enabled。"""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(knowledge_chunk)")]
    if "doc_id" not in cols:
        conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN doc_id INTEGER "
                     "REFERENCES knowledge_doc(id)")
    if "is_enabled" not in cols:
        conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN is_enabled "
                     "INTEGER NOT NULL DEFAULT 1")
    conn.commit()


def init_db(db_path=None, force=False, schema_path=SCHEMA_PATH, verbose=True,
            admin_password=None, create_admin=True):
    """建表并导入知识库;返回统计字典。可用 --force 重新从文本导入。

    create_admin=False 时不自动创建 admin(CR-027:Web 首次启动交给 /setup 引导)。
    """
    db_path = db_path or st.DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    with open(schema_path, encoding="utf-8") as f:
        conn.executescript(f.read())
    _ensure_kb_columns(conn)
    seed_dict(conn)
    cur = conn.cursor()

    existing = cur.execute("SELECT COUNT(*) FROM knowledge_chunk").fetchone()[0]
    if existing and not force:
        stats = {
            "plants": cur.execute("SELECT COUNT(*) FROM plant").fetchone()[0],
            "aliases": cur.execute("SELECT COUNT(*) FROM plant_alias").fetchone()[0],
            "chunks": existing,
            "seeded": False,
        }
        conn.close()
        if verbose:
            print(f"数据库已存在知识库数据,跳过导入:{db_path}")
            print(f"植物 {stats['plants']} / 别名 {stats['aliases']} / 片段 {stats['chunks']}")
        if create_admin:
            _ensure_admin(db_path, admin_password, verbose)
        return stats

    chunks = rag._parse_kb()
    with conn:
        if force:
            cur.execute("DELETE FROM knowledge_chunk")
            cur.execute("DELETE FROM plant_alias")
            cur.execute("DELETE FROM plant")
        plant_ids = {}
        now = _now()
        for c in chunks:
            name = c["plant"]
            if name not in plant_ids:
                latin = next((a for a in c.get("aliases", []) if _is_latin(a)), None)
                cur.execute(
                    "INSERT OR IGNORE INTO plant(name, latin_name, created_at, updated_at) "
                    "VALUES (?,?,?,?)", (name, latin, now, now))
                row = cur.execute("SELECT id FROM plant WHERE name=?", (name,)).fetchone()
                plant_ids[name] = row[0]
            pid = plant_ids[name]
            for a in c.get("aliases", []):
                cur.execute(
                    "INSERT OR IGNORE INTO plant_alias(plant_id, alias, alias_type) "
                    "VALUES (?,?,?)", (pid, a, "latin" if _is_latin(a) else "alias"))
            cur.execute(
                "INSERT OR REPLACE INTO knowledge_chunk"
                "(chunk_id, plant_id, section, text, source, updated_at) "
                "VALUES (?,?,?,?,?,?)",
                (c["id"], pid, c["section"], c["text"], c.get("source"), now))

    stats = {
        "plants": cur.execute("SELECT COUNT(*) FROM plant").fetchone()[0],
        "aliases": cur.execute("SELECT COUNT(*) FROM plant_alias").fetchone()[0],
        "chunks": cur.execute("SELECT COUNT(*) FROM knowledge_chunk").fetchone()[0],
        "seeded": True,
    }
    conn.close()
    if verbose:
        print(f"已初始化数据库:{db_path}")
        print(f"植物 {stats['plants']} / 别名 {stats['aliases']} / 片段 {stats['chunks']}")
    if create_admin:
        _ensure_admin(db_path, admin_password, verbose)
    return stats


def _ensure_admin(db_path, admin_password=None, verbose=True):
    """首次初始化时创建默认管理员并打印初始密码(CR-016)。"""
    from plant_qa.auth import service as auth_service
    auth_service.ensure_admin(db_path, password=admin_password, verbose=verbose)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--admin-password", default=None,
                    help="仅在首次创建 admin 时使用;不填则随机生成并打印")
    args = ap.parse_args()
    init_db(args.db, force=args.force, admin_password=args.admin_password)


if __name__ == "__main__":
    main()
