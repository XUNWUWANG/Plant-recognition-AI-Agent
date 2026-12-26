"""导入基础数据(CR-024):植物(含别名)、病虫害、养护模板、数据字典。

用法:
    python scripts/import_data.py --what plants --file plants.json [--dry-run]
    python scripts/import_data.py --what templates --file templates.csv
业务键:plants=name;pests=name;templates=(plant_id, season, task_type, title);
dict=(dict_type, code)。单事务 upsert,失败整体回滚并报行号。
"""

import argparse
import csv
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from plant_qa.retrieval import settings as st  # noqa: E402


def _default_db():
    return os.environ.get("APP_DB_PATH") or st.DB_PATH


WHATS = ["plants", "pests", "templates", "dict"]
LATIN_RE = re.compile(r"^[A-Za-z][A-Za-z .]*$")
CSV_HEADERS = {
    "plants": ["name", "latin_name", "family", "genus", "description",
               "image_path", "aliases"],
    "pests": ["name", "category", "symptoms", "cause", "treatment",
              "prevention", "enabled", "plants"],
    "templates": ["plant_name", "season", "growth_stage", "task_type", "title",
                  "instruction", "interval_days", "enabled"],
    "dict": ["dict_type", "code", "label", "sort_order", "enabled"],
}


def _latin_type(alias):
    return "latin" if LATIN_RE.match(alias) else "alias"


def _to_int(v, default=None):
    if v in ("", None):
        return default
    return int(v)


def _to_bool(v, default=1):
    if v in ("", None):
        return default
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return 1 if v else 0
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "是"):
        return 1
    if s in ("0", "false", "no", "n", "否"):
        return 0
    raise ValueError(f"无法解析布尔值:{v}")


def read_rows(what, file_path):
    if what not in WHATS:
        raise ValueError(f"--what 只能是 {WHATS}")
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".json":
        with open(file_path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError("JSON 顶层必须是数组")
        return data
    if ext == ".csv":
        with open(file_path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            expected = CSV_HEADERS[what]
            missing = [h for h in expected if h not in (reader.fieldnames or [])]
            if missing:
                raise ValueError(f"CSV 缺少表头:{missing}")
            return list(reader)
    raise ValueError("仅支持 .json / .csv 文件")


def _split_pipe(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v if str(x).strip()]
    return [x.strip() for x in str(v).split("|") if x.strip()]


def _dict_codes(conn, dict_type, fallback):
    try:
        codes = [r[0] for r in conn.execute(
            "SELECT code FROM dict_item WHERE dict_type=? AND enabled=1", (dict_type,))]
    except sqlite3.Error:
        codes = []
    return codes or list(fallback)


def _import_plants(conn, rows):
    stats = {"added": 0, "updated": 0, "skipped": 0}
    aliases_by_plant = {r[1]: [a[0] for a in conn.execute(
        "SELECT alias FROM plant_alias WHERE plant_id=? ORDER BY id", (r[0],))]
        for r in conn.execute("SELECT id, name FROM plant")}
    for i, row in enumerate(rows, start=1):
        try:
            name = (row.get("name") or "").strip()
            if not name:
                raise ValueError("name 不能为空")
            latin = row.get("latin_name") or None
            family = row.get("family") or None
            genus = row.get("genus") or None
            desc = row.get("description") or None
            img = row.get("image_path") or None
            aliases = _split_pipe(row.get("aliases"))
            ex = conn.execute("SELECT * FROM plant WHERE name=?", (name,)).fetchone()
            if ex:
                old = (ex["latin_name"], ex["family"], ex["genus"], ex["description"],
                       ex["image_path"], aliases_by_plant.get(name, []))
                new = (latin, family, genus, desc, img, aliases)
                if old == new:
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    "UPDATE plant SET latin_name=?,family=?,genus=?,description=?,"
                    "image_path=? WHERE id=?", (latin, family, genus, desc, img, ex["id"]))
                conn.execute("DELETE FROM plant_alias WHERE plant_id=?", (ex["id"],))
                conn.executemany(
                    "INSERT OR IGNORE INTO plant_alias(plant_id, alias, alias_type) "
                    "VALUES (?,?,?)",
                    [(ex["id"], a, _latin_type(a)) for a in aliases])
                stats["updated"] += 1
            else:
                cur = conn.execute(
                    "INSERT INTO plant(name, latin_name, family, genus, description, "
                    "image_path) VALUES (?,?,?,?,?,?)",
                    (name, latin, family, genus, desc, img))
                conn.executemany(
                    "INSERT OR IGNORE INTO plant_alias(plant_id, alias, alias_type) "
                    "VALUES (?,?,?)", [(cur.lastrowid, a, _latin_type(a)) for a in aliases])
                stats["added"] += 1
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"第 {i} 行:{e}") from e
    return stats


def _import_pests(conn, rows):
    stats = {"added": 0, "updated": 0, "skipped": 0}
    categories = _dict_codes(conn, "pest_category", ["disease", "pest"])
    plants = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM plant")}
    for i, row in enumerate(rows, start=1):
        try:
            name = (row.get("name") or "").strip()
            category = (row.get("category") or "").strip()
            if not name:
                raise ValueError("name 不能为空")
            if category not in categories:
                raise ValueError(f"category 不在允许枚举 {categories}")
            plant_names = _split_pipe(row.get("plants"))
            plant_ids = []
            for pn in plant_names:
                if pn not in plants:
                    raise ValueError(f"植物不存在:{pn}")
                plant_ids.append(plants[pn])
            enabled = _to_bool(row.get("enabled"), 1)
            vals = (category, row.get("symptoms") or None, row.get("cause") or None,
                    row.get("treatment") or None, row.get("prevention") or None, enabled)
            ex = conn.execute("SELECT * FROM pest_disease WHERE name=?", (name,)).fetchone()
            if ex:
                old_plants = sorted(r[0] for r in conn.execute(
                    "SELECT plant_id FROM pest_disease_plant WHERE pest_id=?", (ex["id"],)))
                old = (ex["category"], ex["symptoms"], ex["cause"], ex["treatment"],
                       ex["prevention"], ex["enabled"], old_plants)
                if old == vals + (sorted(plant_ids),):
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    "UPDATE pest_disease SET category=?,symptoms=?,cause=?,treatment=?,"
                    "prevention=?,enabled=? WHERE id=?", vals + (ex["id"],))
                conn.execute("DELETE FROM pest_disease_plant WHERE pest_id=?", (ex["id"],))
                conn.executemany(
                    "INSERT INTO pest_disease_plant(pest_id, plant_id) VALUES (?,?)",
                    [(ex["id"], pid) for pid in plant_ids])
                stats["updated"] += 1
            else:
                cur = conn.execute(
                    "INSERT INTO pest_disease(name, category, symptoms, cause, treatment, "
                    "prevention, enabled) VALUES (?,?,?,?,?,?,?)", (name,) + vals)
                conn.executemany(
                    "INSERT INTO pest_disease_plant(pest_id, plant_id) VALUES (?,?)",
                    [(cur.lastrowid, pid) for pid in plant_ids])
                stats["added"] += 1
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"第 {i} 行:{e}") from e
    return stats


def _import_templates(conn, rows):
    stats = {"added": 0, "updated": 0, "skipped": 0}
    seasons = _dict_codes(conn, "season", ["spring", "summer", "autumn", "winter", "all"])
    tasks = _dict_codes(conn, "task_type",
                        ["watering", "fertilizing", "pruning", "repotting", "pest", "other"])
    plants = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM plant")}
    for i, row in enumerate(rows, start=1):
        try:
            title = (row.get("title") or "").strip()
            task = (row.get("task_type") or "").strip()
            season = (row.get("season") or "all").strip()
            if not title:
                raise ValueError("title 不能为空")
            if task not in tasks:
                raise ValueError(f"task_type 不在允许枚举 {tasks}")
            if season not in seasons:
                raise ValueError(f"season 不在允许枚举 {seasons}")
            pname = row.get("plant_name")
            if pname in ("", None):
                plant_id = None
            else:
                if pname not in plants:
                    raise ValueError(f"植物不存在:{pname}")
                plant_id = plants[pname]
            interval = _to_int(row.get("interval_days"), None)
            if interval is not None and interval < 0:
                raise ValueError("interval_days 不能为负")
            enabled = _to_bool(row.get("enabled"), 1)
            vals = (plant_id, season, row.get("growth_stage") or None,
                    task, title, row.get("instruction") or None, interval, enabled)
            ex = conn.execute(
                "SELECT * FROM care_template WHERE plant_id IS ? AND season=? "
                "AND task_type=? AND title=?",
                (plant_id, season, task, title)).fetchone()
            if ex:
                old = (ex["plant_id"], ex["season"], ex["growth_stage"], ex["task_type"],
                       ex["title"], ex["instruction"], ex["interval_days"], ex["enabled"])
                if old == vals:
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    "UPDATE care_template SET plant_id=?,season=?,growth_stage=?,"
                    "task_type=?,title=?,instruction=?,interval_days=?,enabled=? WHERE id=?",
                    vals + (ex["id"],))
                stats["updated"] += 1
            else:
                conn.execute(
                    "INSERT INTO care_template(plant_id, season, growth_stage, task_type, "
                    "title, instruction, interval_days, enabled) VALUES (?,?,?,?,?,?,?,?)",
                    vals)
                stats["added"] += 1
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"第 {i} 行:{e}") from e
    return stats


def _import_dict(conn, rows):
    stats = {"added": 0, "updated": 0, "skipped": 0}
    for i, row in enumerate(rows, start=1):
        try:
            dtype = (row.get("dict_type") or "").strip()
            code = (row.get("code") or "").strip()
            label = (row.get("label") or "").strip()
            if not dtype or not code or not label:
                raise ValueError("dict_type/code/label 不能为空")
            sort_order = _to_int(row.get("sort_order"), 0)
            enabled = _to_bool(row.get("enabled"), 1)
            ex = conn.execute(
                "SELECT * FROM dict_item WHERE dict_type=? AND code=?",
                (dtype, code)).fetchone()
            if ex:
                if (ex["label"], ex["sort_order"], ex["enabled"]) == (label, sort_order, enabled):
                    stats["skipped"] += 1
                    continue
                conn.execute(
                    "UPDATE dict_item SET label=?, sort_order=?, enabled=? WHERE id=?",
                    (label, sort_order, enabled, ex["id"]))
                stats["updated"] += 1
            else:
                conn.execute(
                    "INSERT INTO dict_item(dict_type, code, label, sort_order, enabled) "
                    "VALUES (?,?,?,?,?)", (dtype, code, label, sort_order, enabled))
                stats["added"] += 1
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"第 {i} 行:{e}") from e
    return stats


def import_data(what, file_path, dry_run=False, db_path=None):
    """导入并返回 {added, updated, skipped};失败回滚;dry_run 不落库。"""
    if what not in WHATS:
        raise ValueError(f"--what 只能是 {WHATS}")
    db_path = db_path or _default_db()
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"数据库不存在:{db_path};请先运行 python scripts/init_db.py")
    rows = read_rows(what, file_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    fn = {"plants": _import_plants, "pests": _import_pests,
          "templates": _import_templates, "dict": _import_dict}[what]
    try:
        stats = fn(conn, rows)
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
        return stats
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", choices=WHATS, required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--db", default=None)
    args = ap.parse_args()
    try:
        s = import_data(args.what, args.file, dry_run=args.dry_run, db_path=args.db)
    except Exception as e:  # noqa: BLE001
        print(f"导入失败(已回滚):{e}", file=sys.stderr)
        raise SystemExit(1)
    tag = "dry-run 预览" if args.dry_run else "已导入"
    print(f"{tag} {args.what}:新增 {s['added']} / 更新 {s['updated']} / 跳过 {s['skipped']}")


if __name__ == "__main__":
    main()
