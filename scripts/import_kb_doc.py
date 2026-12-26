"""导入知识文档(txt/md)到数据库(CR-022)。

用法(项目根目录):
    python scripts/import_kb_doc.py --file PATH [--db PATH] [--title 标题]
    python scripts/import_kb_doc.py --text-file PATH --filename 名称.txt

规则:复用 ## 植物 / ### 小节 与别名解析;植物不存在则新建;片段按
chunk_id upsert,同一文档重复导入幂等,其他文档同名小节用 #2/#3。
"""

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import kb_parse, settings as st  # noqa: E402

ALLOWED_EXT = (".txt", ".md")
_LATIN_RE = re.compile(r"^[A-Za-z][A-Za-z .]*$")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _is_latin(alias):
    return bool(_LATIN_RE.match(alias))


def _ensure_columns(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(knowledge_chunk)")]
    if "doc_id" not in cols:
        conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN doc_id INTEGER "
                     "REFERENCES knowledge_doc(id)")
    if "is_enabled" not in cols:
        conn.execute("ALTER TABLE knowledge_chunk ADD COLUMN is_enabled "
                     "INTEGER NOT NULL DEFAULT 1")


def import_document(db_path, filename, content, title=None, imported_by=None):
    """解析并入库一份文档;返回 {doc_id, chunks, created}。"""
    filename = os.path.basename(filename or "未命名.txt")
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXT:
        raise ValueError("仅支持 .txt / .md 文档")
    parsed = kb_parse.parse_text(content, source=filename, min_len=st.CHUNK_MIN_LEN)
    if not parsed:
        raise ValueError("文档中没有可导入的 ## 植物 / ### 小节 片段")

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    _ensure_columns(conn)
    cur = conn.cursor()
    now = _now()
    with conn:
        doc = cur.execute(
            "SELECT id FROM knowledge_doc WHERE filename=? ORDER BY id LIMIT 1",
            (filename,)).fetchone()
        if doc:
            doc_id = doc[0]
            cur.execute(
                "UPDATE knowledge_doc SET title=?, status='enabled', updated_at=? "
                "WHERE id=?", (title or filename, now, doc_id))
        else:
            cur.execute(
                "INSERT INTO knowledge_doc(filename, title, status, chunk_count, "
                "imported_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (filename, title or filename, "enabled", 0, imported_by, now, now))
            doc_id = cur.lastrowid

        existing = {r[0]: r[1] for r in cur.execute(
            "SELECT chunk_id, doc_id FROM knowledge_chunk")}
        plants = {r[1]: r[0] for r in cur.execute("SELECT id, name FROM plant")}

        created = 0
        for c in parsed:
            pname = c["plant"]
            if pname not in plants:
                latin = next((a for a in c["aliases"] if _is_latin(a)), None)
                cur.execute(
                    "INSERT INTO plant(name, latin_name, created_at, updated_at) "
                    "VALUES (?,?,?,?)", (pname, latin, now, now))
                plants[pname] = cur.lastrowid
            pid = plants[pname]
            for a in c["aliases"]:
                cur.execute(
                    "INSERT OR IGNORE INTO plant_alias(plant_id, alias, alias_type) "
                    "VALUES (?,?,?)", (pid, a, "latin" if _is_latin(a) else "alias"))

            base = f"{pname}#{c['section']}"
            cid = base
            if cid in existing and existing[cid] != doc_id:
                n = 2
                while f"{base}#{n}" in existing and existing[f"{base}#{n}"] != doc_id:
                    n += 1
                cid = f"{base}#{n}"
            existed = cid in existing
            cur.execute(
                "INSERT INTO knowledge_chunk(chunk_id, plant_id, section, text, "
                "source, updated_at, doc_id, is_enabled) VALUES (?,?,?,?,?,?,?,1) "
                "ON CONFLICT(chunk_id) DO UPDATE SET plant_id=excluded.plant_id, "
                "section=excluded.section, text=excluded.text, source=excluded.source, "
                "updated_at=excluded.updated_at, doc_id=excluded.doc_id, is_enabled=1",
                (cid, pid, c["section"], c["text"], filename, now, doc_id))
            existing[cid] = doc_id
            if not existed:
                created += 1
        cur.execute(
            "UPDATE knowledge_doc SET chunk_count=("
            "SELECT COUNT(*) FROM knowledge_chunk WHERE doc_id=?), updated_at=? "
            "WHERE id=?", (doc_id, now, doc_id))
    conn.close()
    return {"doc_id": doc_id, "chunks": len(parsed), "created": created}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None, help="要导入的 txt/md 文件")
    ap.add_argument("--db", default=None)
    ap.add_argument("--title", default=None)
    ap.add_argument("--user-id", type=int, default=None)
    args = ap.parse_args()
    if not args.file:
        raise SystemExit("请用 --file 指定文档路径")
    if not os.path.exists(args.file):
        raise SystemExit(f"文件不存在:{args.file}")
    db = args.db or st.DB_PATH
    if not os.path.exists(db):
        raise SystemExit(f"数据库不存在:{db};请先运行 python scripts/init_db.py")
    with open(args.file, encoding="utf-8") as f:
        content = f.read()
    stats = import_document(db, os.path.basename(args.file), content,
                            title=args.title, imported_by=args.user_id)
    print(f"已导入文档 #{stats['doc_id']}:片段 {stats['chunks']}(新增 {stats['created']})")


if __name__ == "__main__":
    main()
