"""把旧评测库 results/retrieval/eval.db 的三张结果表迁移到 app.db(旧库保留为备份)。

用法(项目根目录):
    python scripts/migrate_eval_db.py
    python scripts/migrate_eval_db.py --src results/retrieval/eval.db --dst data/app.db
"""

import argparse
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import settings as st  # noqa: E402

SCHEMA_PATH = os.path.join(ROOT, "data", "schema.sql")
OLD_DB = os.path.join(ROOT, "results", "retrieval", "eval.db")
TABLES = {
    "eval_run": ["run_id", "config", "created_at", "recall5", "mrr",
                 "latency_med_ms", "latency_p95_ms"],
    "case_result": ["id", "run_id", "case_id", "type", "route", "retried",
                    "recall5", "mrr", "latency_ms", "top1_id", "top1_score",
                    "top1_hit"],
    "route_trace": ["id", "run_id", "case_id", "route", "retried",
                    "coverage", "top1_cos"],
}


def migrate_eval_db(src=None, dst=None, verbose=True):
    src = src or OLD_DB
    dst = dst or st.DB_PATH
    if not os.path.exists(src):
        raise FileNotFoundError(f"旧评测库不存在:{src}")
    if not os.path.exists(dst):
        raise FileNotFoundError(f"目标数据库不存在:{dst};请先运行 python scripts/init_db.py")
    s_conn = sqlite3.connect(src)
    d_conn = sqlite3.connect(dst)
    d_conn.execute("PRAGMA foreign_keys = ON")
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        d_conn.executescript(f.read())
    src_counts, dst_counts = {}, {}
    with d_conn:
        for table, cols in TABLES.items():
            src_cols = [r[1] for r in s_conn.execute(f"PRAGMA table_info({table})")]
            if not src_cols:
                src_counts[table] = 0
                continue
            use = [c for c in cols if c in src_cols]
            rows = s_conn.execute(f"SELECT {','.join(use)} FROM {table}").fetchall()
            placeholders = ",".join("?" for _ in use)
            d_conn.executemany(
                f"INSERT OR REPLACE INTO {table}({','.join(use)}) VALUES ({placeholders})",
                rows)
            src_counts[table] = len(rows)
        for table in TABLES:
            dst_counts[table] = d_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    s_conn.close()
    d_conn.close()
    if verbose:
        print(f"迁移完成:{src} → {dst}")
        for t in TABLES:
            print(f"  {t}:源 {src_counts.get(t, 0)} / 目标 {dst_counts[t]}")
    return src_counts, dst_counts


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=None)
    ap.add_argument("--dst", default=None)
    args = ap.parse_args()
    migrate_eval_db(args.src, args.dst)


if __name__ == "__main__":
    main()
