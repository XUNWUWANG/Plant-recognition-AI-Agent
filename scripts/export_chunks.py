"""从数据库导出检索缓存 models/cache/chunks.json(数据库是源)。

用法(项目根目录):
    python scripts/export_chunks.py                    # 导出到默认缓存路径
    python scripts/export_chunks.py --db PATH --out PATH
"""

import argparse
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from retrieval import rag, settings as st  # noqa: E402


def export_chunks(db_path=None, out_path=None, kb_hash=None):
    """读取 app.db → 写 chunks.json(格式与 rag 期望一致);返回片段数。"""
    db_path = db_path or st.DB_PATH
    out_path = out_path or st.CHUNKS_CACHE
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"数据库不存在:{db_path};请先运行 python scripts/init_db.py")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    plants = {r["id"]: r for r in conn.execute("SELECT id, name FROM plant")}
    aliases = {}
    for r in conn.execute("SELECT plant_id, alias FROM plant_alias ORDER BY id"):
        aliases.setdefault(r["plant_id"], []).append(r["alias"])

    chunks = []
    for r in conn.execute(
            "SELECT chunk_id, plant_id, section, text, source "
            "FROM knowledge_chunk ORDER BY rowid"):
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

    data = {"kb_hash": kb_hash or rag._kb_hash(), "chunks": chunks}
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
    print(f"已导出 {n} 个片段 → {args.out or st.CHUNKS_CACHE}")


if __name__ == "__main__":
    main()
