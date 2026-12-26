"""CR-020:管理端基础数据(临时 sqlite,不依赖模型)。"""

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
from plant_qa.services import base as ab  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402


class TestAdminBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        init_mod.init_db(self.db, verbose=False, admin_password="admin-pw")
        self.admin = auth.login("admin", "admin-pw", db_path=self.db)
        auth.create_user("normal", "pw", role="user", db_path=self.db)
        self.user = auth.login("normal", "pw", db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_permission(self):
        with self.assertRaises(PermissionError):
            ab.list_plants(self.user, db_path=self.db)
        with self.assertRaises(PermissionError):
            ab.save_pest(self.user, name="x", category="disease", db_path=self.db)
        with self.assertRaises(PermissionError):
            ab.list_templates(None, db_path=self.db)
        self.assertEqual(len(ab.list_plants(self.admin, db_path=self.db)), 20)

    def test_plant_edit_and_alias_crud(self):
        rows = ab.list_plants(self.admin, db_path=self.db)
        green = next(r for r in rows if r["name"] == "绿萝")
        self.assertEqual(green["chunk_count"], 7)
        ab.update_plant(self.admin, green["id"], latin_name="Epipremnum aureum",
                        family="天南星科", genus="麒麟叶属",
                        description="测试描述", image_path="x.png", db_path=self.db)
        again = next(r for r in ab.list_plants(self.admin, db_path=self.db)
                     if r["id"] == green["id"])
        self.assertEqual(again["description"], "测试描述")
        self.assertEqual(again["family"], "天南星科")
        with self.assertRaises(ValueError):
            ab.update_plant(self.admin, green["id"], name="改名", db_path=self.db)

        before = len(ab.list_aliases(self.admin, green["id"], db_path=self.db))
        ab.add_alias(self.admin, green["id"], "新别名", "alias", db_path=self.db)
        aliases = ab.list_aliases(self.admin, green["id"], db_path=self.db)
        self.assertEqual(len(aliases), before + 1)
        target = next(a for a in aliases if a["alias"] == "新别名")
        with self.assertRaises(ValueError):
            ab.add_alias(self.admin, green["id"], "新别名", db_path=self.db)
        ab.update_alias(self.admin, target["id"], "改后别名", "alias", db_path=self.db)
        self.assertTrue(any(a["alias"] == "改后别名"
                            for a in ab.list_aliases(self.admin, green["id"], db_path=self.db)))
        ab.delete_alias(self.admin, target["id"], db_path=self.db)
        self.assertEqual(len(ab.list_aliases(self.admin, green["id"], db_path=self.db)), before)
        self.assertEqual(len(ab.list_chunks_for_plant(self.admin, green["id"], db_path=self.db)), 7)

    def test_pest_crud_and_constraints(self):
        pid = ab.save_pest(self.admin, name="叶斑病", category="disease",
                           symptoms="褐色斑点", treatment="剪除病叶",
                           plant_ids=[1, 2], db_path=self.db)
        rows = ab.list_pests(self.admin, db_path=self.db)
        row = next(r for r in rows if r["id"] == pid)
        self.assertEqual(row["plant_ids"], [1, 2])
        self.assertTrue(row["plant_names"])
        ab.save_pest(self.admin, pest_id=pid, name="叶斑病", category="disease",
                     treatment="更新治疗", plant_ids=[1], db_path=self.db)
        row = next(r for r in ab.list_pests(self.admin, db_path=self.db) if r["id"] == pid)
        self.assertEqual(row["treatment"], "更新治疗")
        self.assertEqual(row["plant_ids"], [1])
        ab.set_pest_enabled(self.admin, pid, 0, db_path=self.db)
        row = next(r for r in ab.list_pests(self.admin, db_path=self.db) if r["id"] == pid)
        self.assertEqual(row["enabled"], 0)

        with self.assertRaises(ValueError):
            ab.save_pest(self.admin, name="坏类别", category="other", db_path=self.db)
        count_before = len(ab.list_pests(self.admin, db_path=self.db))
        with self.assertRaises(ValueError):
            ab.save_pest(self.admin, name="坏植物", category="disease",
                         plant_ids=[9999], db_path=self.db)
        self.assertEqual(len(ab.list_pests(self.admin, db_path=self.db)), count_before)
        ab.delete_pest(self.admin, pid, db_path=self.db)
        self.assertFalse(any(r["id"] == pid for r in ab.list_pests(self.admin, db_path=self.db)))

    def test_template_crud_and_enum(self):
        tid = ab.save_template(self.admin, plant_id=1, season="spring",
                               growth_stage="生长期", task_type="watering",
                               title="春季浇水", instruction="每周一次",
                               interval_days=7, db_path=self.db)
        rows = ab.list_templates(self.admin, db_path=self.db)
        row = next(r for r in rows if r["id"] == tid)
        self.assertEqual(row["plant_name"], "绿萝")
        self.assertEqual(row["interval_days"], 7)

        tid2 = ab.save_template(self.admin, plant_id=None, season="all",
                                task_type="other", title="通用任务", db_path=self.db)
        row2 = next(r for r in self.list_templates() if r["id"] == tid2)
        self.assertIsNone(row2["plant_id"])

        for bad in (
            dict(task_type="unknown", title="x"),
            dict(season="monsoon", title="x"),
            dict(plant_id=9999, title="x"),
            dict(interval_days=-1, title="x"),
            dict(title="  "),
        ):
            with self.assertRaises(ValueError):
                ab.save_template(self.admin, db_path=self.db, **bad)

        ab.save_template(self.admin, template_id=tid, plant_id=1, season="summer",
                         task_type="fertilizing", title="夏季施肥",
                         interval_days=14, enabled=0, db_path=self.db)
        row = next(r for r in self.list_templates() if r["id"] == tid)
        self.assertEqual(row["season"], "summer")
        self.assertEqual(row["enabled"], 0)
        ab.delete_template(self.admin, tid, db_path=self.db)
        self.assertFalse(any(r["id"] == tid for r in self.list_templates()))

    def list_templates(self):
        return ab.list_templates(self.admin, db_path=self.db)


if __name__ == "__main__":
    unittest.main()
