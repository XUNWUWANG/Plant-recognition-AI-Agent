"""导出基础数据(CR-024):植物(含别名)、病虫害、养护模板、数据字典。

用法:
    python scripts/export_data.py --what plants --format json --out plants.json
    python scripts/export_data.py --what pests --format csv --out pests.csv
    python scripts/export_data.py --all --format json --out data/exports
"""

import argparse
import csv
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import settings as st  # noqa: E402


def _default_db():
    return os.environ.get("APP_DB_PATH") or st.DB_PATH


WHATS = ["plants", "pests", "templates", "dict"]
CSV_HEADERS = {
    "plants": ["name", "latin_name", "family", "genus", "description",
               "image_path", "aliases"],
    "pests": ["name", "category", "symptoms", "cause", "treatment",
              "prevention", "enabled", "plants"],
    "templates": ["plant_name", "season", "growth_stage", "task_type", "title",
                  "instruction", "interval_days", "enabled"],
    "dict": ["dict_type", "code", "label", "sort_order", "enabled"],
}


def export_rows(what, db_path=None):
    db_path = db_path or _default_db()
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"数据库不存在:{db_path};请先运行 python scripts/init_db.py")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        if what == "plants":
            rows = []
            for p in conn.execute("SELECT * FROM plant ORDER BY id"):
                aliases = [r[0] for r in conn.execute(
                    "SELECT alias FROM plant_alias WHERE plant_id=? ORDER BY id",
                    (p["id"],))]
                rows.append({
                    "name": p["name"], "latin_name": p["latin_name"],
                    "family": p["family"], "genus": p["genus"],
                    "description": p["description"], "image_path": p["image_path"],
                    "aliases": aliases})
            return rows
        if what == "pests":
            rows = []
            for p in conn.execute("SELECT * FROM pest_disease ORDER BY id"):
                plants = [r[0] for r in conn.execute(
                    "SELECT pl.name FROM pest_disease_plant pp "
                    "JOIN plant pl ON pl.id=pp.plant_id WHERE pp.pest_id=? "
                    "ORDER BY pl.id", (p["id"],))]
                rows.append({
                    "name": p["name"], "category": p["category"],
                    "symptoms": p["symptoms"], "cause": p["cause"],
                    "treatment": p["treatment"], "prevention": p["prevention"],
                    "enabled": p["enabled"], "plants": plants})
            return rows
        if what == "templates":
            rows = []
            for t in conn.execute(
                    "SELECT t.*, p.name AS plant_name FROM care_template t "
                    "LEFT JOIN plant p ON p.id=t.plant_id ORDER BY t.id"):
                rows.append({
                    "plant_name": t["plant_name"], "season": t["season"],
                    "growth_stage": t["growth_stage"], "task_type": t["task_type"],
                    "title": t["title"], "instruction": t["instruction"],
                    "interval_days": t["interval_days"], "enabled": t["enabled"]})
            return rows
        if what == "dict":
            return [{
                "dict_type": r["dict_type"], "code": r["code"], "label": r["label"],
                "sort_order": r["sort_order"], "enabled": r["enabled"],
            } for r in conn.execute(
                "SELECT * FROM dict_item ORDER BY dict_type, sort_order, id")]
    finally:
        conn.close()
    raise ValueError(f"未知导出类型:{what}")


def _csv_cell(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "|".join(str(x) for x in v)
    return v


def export_data(what, fmt="json", out_path=None, db_path=None):
    """导出某类数据到 PATH;返回输出路径。"""
    if what not in WHATS:
        raise ValueError(f"--what 只能是 {WHATS}")
    if fmt not in ("json", "csv"):
        raise ValueError("--format 只能是 json 或 csv")
    rows = export_rows(what, db_path=db_path)
    out_path = out_path or f"{what}.{fmt}"
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if fmt == "json":
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)
    else:
        headers = CSV_HEADERS[what]
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=headers)
            w.writeheader()
            for r in rows:
                w.writerow({h: _csv_cell(r.get(h)) for h in headers})
    return out_path


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", choices=WHATS, default=None)
    ap.add_argument("--all", action="store_true", help="导出四类;--out 视为目录")
    ap.add_argument("--format", choices=["json", "csv"], default="json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--db", default=None)
    args = ap.parse_args()
    if not args.all and not args.what:
        raise SystemExit("请指定 --what 或 --all")
    if args.all:
        out_dir = args.out or "data/exports"
        os.makedirs(out_dir, exist_ok=True)
        for what in WHATS:
            path = export_data(what, args.format,
                               os.path.join(out_dir, f"{what}.{args.format}"),
                               db_path=args.db)
            print(f"已导出 {what} → {path}")
    else:
        path = export_data(args.what, args.format, args.out, db_path=args.db)
        print(f"已导出 {args.what} → {path}")


if __name__ == "__main__":
    main()
