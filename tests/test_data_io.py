"""CR-024:数据字典与导入导出(临时 sqlite,不依赖模型)。"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plant_qa.auth import service as auth  # noqa: E402
from scripts import export_data as ex  # noqa: E402
from scripts import import_data as im  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402


class TestDataIO(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db1 = os.path.join(self.tmp.name, "db1.db")
        self.db2 = os.path.join(self.tmp.name, "db2.db")
        init_mod.init_db(self.db1, verbose=False, admin_password="pw")
        init_mod.init_db(self.db2, verbose=False, admin_password="pw")

    def tearDown(self):
        self.tmp.cleanup()

    def _path(self, name):
        return os.path.join(self.tmp.name, name)

    def _add_sample_data(self, db):
        conn = sqlite3.connect(db)
        pid = conn.execute("SELECT id FROM plant WHERE name='绿萝'").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO pest_disease(name, category, symptoms, enabled) "
            "VALUES ('测试叶斑病', 'disease', '褐色斑点', 1)")
        pest_id = cur.lastrowid
        conn.execute("INSERT INTO pest_disease_plant(pest_id, plant_id) VALUES (?,?)",
                     (pest_id, pid))
        conn.execute(
            "INSERT INTO care_template(plant_id, season, task_type, title, interval_days, enabled) "
            "VALUES (?, 'spring', 'watering', '春季浇水', 7, 1)", (pid,))
        conn.commit()
        conn.close()

    def test_dict_presets(self):
        conn = sqlite3.connect(self.db1)
        counts = dict(conn.execute(
            "SELECT dict_type, COUNT(*) FROM dict_item GROUP BY dict_type").fetchall())
        conn.close()
        self.assertEqual(counts.get("task_type"), 6)
        self.assertEqual(counts.get("season"), 5)
        self.assertEqual(counts.get("growth_stage"), 4)
        self.assertEqual(counts.get("pest_category"), 2)

    def test_json_roundtrip_and_skip(self):
        self._add_sample_data(self.db1)
        for what in ex.WHATS:
            path = self._path(f"{what}.json")
            ex.export_data(what, "json", path, db_path=self.db1)
            s = im.import_data(what, path, db_path=self.db2)
        # DB2 已有 20 植物与字典预置,应跳过;病虫害与模板应新增
        for what in ("plants", "pests", "templates", "dict"):
            self.assertEqual(ex.export_rows(what, db_path=self.db1),
                             ex.export_rows(what, db_path=self.db2),
                             msg=what)
        s = im.import_data("plants", self._path("plants.json"), db_path=self.db2)
        self.assertEqual(s["added"], 0)
        self.assertEqual(s["updated"], 0)
        self.assertEqual(s["skipped"], 20)

    def test_csv_roundtrip_and_update(self):
        self._add_sample_data(self.db1)
        conn = sqlite3.connect(self.db1)
        conn.execute("UPDATE plant SET description='CSV描叙' WHERE name='绿萝'")
        conn.execute("INSERT OR IGNORE INTO plant_alias(plant_id, alias, alias_type) "
                     "SELECT id, 'CSV别名', 'alias' FROM plant WHERE name='绿萝'")
        conn.commit()
        conn.close()
        path = self._path("plants.csv")
        ex.export_data("plants", "csv", path, db_path=self.db1)
        s = im.import_data("plants", path, db_path=self.db2)
        self.assertEqual(s["updated"], 1)
        self.assertEqual(s["skipped"], 19)
        self.assertEqual(ex.export_rows("plants", db_path=self.db1),
                         ex.export_rows("plants", db_path=self.db2))

        for what in ("pests", "templates", "dict"):
            p = self._path(f"{what}.csv")
            ex.export_data(what, "csv", p, db_path=self.db1)
            im.import_data(what, p, db_path=self.db2)
            self.assertEqual(ex.export_rows(what, db_path=self.db1),
                             ex.export_rows(what, db_path=self.db2), msg=what)

    def test_dry_run_does_not_persist(self):
        rows = ex.export_rows("plants", db_path=self.db1)
        green = next(r for r in rows if r["name"] == "绿萝")
        green["description"] = "dry-run 修改"
        path = self._path("plants_mod.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        s = im.import_data("plants", path, dry_run=True, db_path=self.db1)
        self.assertEqual(s["updated"], 1)
        before = ex.export_rows("plants", db_path=self.db1)
        self.assertNotEqual(next(r for r in before if r["name"] == "绿萝")["description"],
                            "dry-run 修改")
        s2 = im.import_data("plants", path, db_path=self.db1)
        self.assertEqual(s2["updated"], 1)
        after = ex.export_rows("plants", db_path=self.db1)
        self.assertEqual(next(r for r in after if r["name"] == "绿萝")["description"],
                         "dry-run 修改")

    def test_invalid_row_rolls_back(self):
        path = self._path("templates_bad.json")
        rows = [
            {"plant_name": "绿萝", "season": "spring", "task_type": "watering",
             "title": "合法模板", "interval_days": 7, "enabled": 1},
            {"plant_name": "不存在的植物", "season": "spring",
             "task_type": "watering", "title": "非法模板", "enabled": 1},
        ]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        with self.assertRaises(ValueError) as ctx:
            im.import_data("templates", path, db_path=self.db1)
        self.assertIn("第 2 行", str(ctx.exception))
        self.assertEqual(ex.export_rows("templates", db_path=self.db1), [])

    def test_csv_header_validation(self):
        path = self._path("bad.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("name\nfoo\n")
        with self.assertRaises(ValueError):
            im.import_data("plants", path, db_path=self.db1)


if __name__ == "__main__":
    unittest.main()
