"""把评测题与相关性标注从 jsonl 导入 app.db(eval_case / eval_relevance)。

用法(项目根目录,需先运行 scripts/init_db.py):
    python scripts/import_eval.py
    python scripts/import_eval.py --db PATH
"""

import argparse
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import settings as st  # noqa: E402

SCHEMA_PATH = os.path.join(ROOT, "data", "schema.sql")
FILES = [
    ("eval_queries.jsonl", "main"),
    ("blind_queries.jsonl", "blind"),
]


def _load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def import_eval(db_path=None, eval_dir=None, verbose=True):
    """导入主评测集与盲测集;返回 {(split): count}。"""
    db_path = db_path or st.DB_PATH
    eval_dir = eval_dir or st.EVAL_DIR
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"数据库不存在:{db_path};请先运行 python scripts/init_db.py")
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        conn.executescript(f.read())
    cur = conn.cursor()
    if cur.execute("SELECT COUNT(*) FROM knowledge_chunk").fetchone()[0] == 0:
        conn.close()
        raise RuntimeError("knowledge_chunk 为空,请先运行 python scripts/init_db.py")
    chunk_ids = {r[0] for r in cur.execute("SELECT chunk_id FROM knowledge_chunk")}

    stats = {}
    with conn:
        for filename, split in FILES:
            path = os.path.join(eval_dir, filename)
            if not os.path.exists(path):
                stats[split] = 0
                continue
            cases = _load_jsonl(path)
            for c in cases:
                cur.execute(
                    "INSERT OR REPLACE INTO eval_case"
                    "(id, query, type, difficulty, plant_hint, split, note) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (c["id"], c["query"], c.get("type"), c.get("difficulty"),
                     c.get("plant_hint"), split, c.get("note")))
                cur.execute("DELETE FROM eval_relevance WHERE case_id=?", (c["id"],))
                for cid in c.get("relevant", []):
                    if cid not in chunk_ids:
                        raise ValueError(f"{c['id']} 的相关片段不存在:{cid}")
                    cur.execute(
                        "INSERT OR IGNORE INTO eval_relevance(case_id, chunk_id, grade) "
                        "VALUES (?,?,?)", (c["id"], cid, 1))
            stats[split] = len(cases)
    if verbose:
        n_rel = cur.execute("SELECT COUNT(*) FROM eval_relevance").fetchone()[0]
        print(f"评测题已导入 {db_path}:主评测 {stats.get('main', 0)} / 盲测 {stats.get('blind', 0)}"
              f";相关性 {n_rel} 条")
    conn.close()
    return stats


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None)
    ap.add_argument("--eval-dir", default=None)
    args = ap.parse_args()
    import_eval(args.db, args.eval_dir)


if __name__ == "__main__":
    main()
