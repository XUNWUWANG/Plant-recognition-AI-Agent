"""从数据库导出检索缓存 models/cache/chunks.json(数据库是源,CR-015/022)。

只导出启用文档与启用片段;kb_hash 按导出内容计算,chunks.json 带
`source: db` 标记,rag 会以此为准(不再因 kb 文本文件变化而回退解析)。

用法(项目根目录):
    python scripts/export_chunks.py
    python scripts/export_chunks.py --db PATH --out PATH
"""

import argparse
import hashlib
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import settings as st  # noqa: E402


def _default_db():
    return os.environ.get("APP_DB_PATH") or st.DB_PATH



def content_hash(chunks):
    """按导出片段内容计算 hash(供 rag 判断缓存是否可复用)。"""
    h = hashlib.sha1()
    for c in chunks:
        h.update(c["id"].encode("utf-8"))
        h.update(b"\0")
        h.update(c["text"].encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()


def _ensure_columns(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(knowledge_chunk)")]
    if "doc_id" not in cols:
        conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN doc_id INTEGER "
                     "REFERENCES knowledge_doc(id)")
    if "is_enabled" not in cols:
        conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN is_enabled "
                     "INTEGER NOT NULL DEFAULT 1")


def export_chunks(db_path=None, out_path=None, kb_hash=None):
    """读取 app.db → 写 chunks.json(启用文档/片段);返回片段数。"""
    db_path = db_path or _default_db()
    out_path = out_path or st.CHUNKS_CACHE
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"数据库不存在:{db_path};请先运行 python scripts/init_db.py")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    _ensure_columns(conn)
    plants = {r["id"]: r for r in conn.execute("SELECT id, name FROM plant")}
    aliases = {}
    for r in conn.execute("SELECT plant_id, alias FROM plant_alias ORDER BY id"):
        aliases.setdefault(r["plant_id"], []).append(r["alias"])

    chunks = []
    for r in conn.execute(
            "SELECT c.chunk_id, c.plant_id, c.section, c.text, c.source "
            "FROM knowledge_chunk c LEFT JOIN knowledge_doc d ON d.id=c.doc_id "
            "WHERE (c.doc_id IS NULL OR d.status='enabled') "
            "AND (c.is_enabled IS NULL OR c.is_enabled=1) "
            "ORDER BY c.rowid"):
        p = plants.get(r["plant_id"])
        if not p:
            continue
        chunks.append({
            "id": r["chunk_id"],
            "plant": p["name"],
            "section": r["section"],
            "text": r["text"],
            "source": r["source"],
            "aliases": list(aliases.get(r["plant_id"], [])),
        })
    conn.close()

    data = {"kb_hash": kb_hash or content_hash(chunks), "source": "db",
            "chunks": chunks}
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return len(chunks)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    n = export_chunks(args.db, args.out)
    print(f"已导出 {n} 个启用片段 → {args.out or st.CHUNKS_CACHE}")


if __name__ == "__main__":
    main()
