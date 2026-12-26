"""CR-021:管理端评测题管理与看板(临时 sqlite,不依赖模型)。"""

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
from plant_qa.services import eval as ae  # noqa: E402
from scripts import import_eval as import_mod  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402
from scripts import migrate_eval_db as migrate_mod  # noqa: E402


class TestAdminEval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        init_mod.init_db(self.db, verbose=False, admin_password="admin-pw")
        import_mod.import_eval(self.db, verbose=False)
        self.admin = auth.login("admin", "admin-pw", db_path=self.db)
        auth.create_user("normal", "pw", role="user", db_path=self.db)
        self.user = auth.login("normal", "pw", db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_permission(self):
        with self.assertRaises(PermissionError):
            ae.list_cases(self.user, db_path=self.db)
        with self.assertRaises(PermissionError):
            ae.dashboard(self.user, db_path=self.db)
        with self.assertRaises(PermissionError):
            ae.save_case(self.user, query="x", type="symptom",
                         relevant=["绿萝#浇水"], db_path=self.db)

    def test_list_and_filter(self):
        all_cases = ae.list_cases(self.admin, db_path=self.db)
        self.assertEqual(len(all_cases), 210)
        self.assertEqual(len(ae.list_cases(self.admin, split="main", db_path=self.db)), 120)
        self.assertEqual(len(ae.list_cases(self.admin, split="blind", db_path=self.db)), 90)
        green = ae.list_cases(self.admin, keyword="绿萝", db_path=self.db)
        self.assertTrue(green)
        self.assertTrue(all("绿萝" in c["query"] or "绿萝" in c["id"] for c in green))

    def test_case_crud_and_relevance(self):
        before = len(ae.list_cases(self.admin, db_path=self.db))
        cid = ae.save_case(self.admin, query="测试题目", type="symptom",
                           difficulty="easy", plant_hint="绿萝", split="main",
                           note="新增", relevant=["绿萝#浇水"], db_path=self.db)
        self.assertEqual(cid, "q121")
        c = ae.get_case(self.admin, cid, db_path=self.db)
        self.assertEqual(c["query"], "测试题目")
        self.assertEqual(c["relevant"], ["绿萝#浇水"])
        self.assertEqual(len(ae.list_cases(self.admin, db_path=self.db)), before + 1)

        ae.save_case(self.admin, case_id=cid, query="测试题目改", type="multi",
                     difficulty="hard", plant_hint="绿萝", split="main", note="改",
                     relevant=["绿萝#浇水", "绿萝#光照"], db_path=self.db)
        c = ae.get_case(self.admin, cid, db_path=self.db)
        self.assertEqual(c["query"], "测试题目改")
        self.assertEqual(sorted(c["relevant"]), ["绿萝#光照", "绿萝#浇水"])

        ae.delete_case(self.admin, cid, db_path=self.db)
        self.assertIsNone(ae.get_case(self.admin, cid, db_path=self.db))
        self.assertEqual(len(ae.list_cases(self.admin, db_path=self.db)), before)

    def test_validation(self):
        base = dict(query="校验", difficulty="easy", plant_hint=None, split="main",
                    note="", db_path=self.db)
        with self.assertRaises(ValueError):
            ae.save_case(self.admin, type="symptom", relevant=[], **base)
        with self.assertRaises(ValueError):
            ae.save_case(self.admin, type="unanswerable", relevant=["绿萝#浇水"], **base)
        with self.assertRaises(ValueError):
            ae.save_case(self.admin, type="symptom", relevant=["不存在#片段"], **base)
        with self.assertRaises(ValueError):
            ae.save_case(self.admin, type="unknown", relevant=["绿萝#浇水"], **base)
        with self.assertRaises(ValueError):
            ae.save_case(self.admin, type="symptom", relevant=["绿萝#浇水"],
                         **{**base, "split": "other"})
        with self.assertRaises(ValueError):
            ae.save_case(self.admin, query="", type="symptom",
                         relevant=["绿萝#浇水"], **{k: v for k, v in base.items() if k != "query"})
        n = len(ae.list_cases(self.admin, db_path=self.db))
        self.assertEqual(n, 210)

    def test_search_chunks(self):
        rows = ae.search_chunks(self.admin, "浇水", db_path=self.db)
        self.assertTrue(rows)
        self.assertTrue(all(r["chunk_id"] for r in rows))
        self.assertTrue(any("浇水" in r["chunk_id"] or "浇水" in r["text"] for r in rows))

    def test_dashboard_matches_eval_db(self):
        old = migrate_mod.OLD_DB
        if not os.path.exists(old):
            self.skipTest("旧 eval.db 不存在")
        migrate_mod.migrate_eval_db(src=old, dst=self.db, verbose=False)
        runs = ae.list_runs(self.admin, db_path=self.db)
        self.assertTrue(runs)
        rid = runs[0]["run_id"]
        d = ae.dashboard(self.admin, rid, db_path=self.db)
        s = d["summary"][0]
        conn = sqlite3.connect(self.db)
        row = conn.execute(
            "SELECT config, recall5, mrr, latency_med_ms FROM eval_run WHERE run_id=?",
            (rid,)).fetchone()
        top1 = conn.execute(
            "SELECT AVG(top1_hit) FROM case_result WHERE run_id=? AND top1_hit IS NOT NULL",
            (rid,)).fetchone()[0]
        n_fail = conn.execute(
            "SELECT COUNT(*) FROM case_result WHERE run_id=? AND recall5 IS NOT NULL AND recall5 < 1",
            (rid,)).fetchone()[0]
        conn.close()
        self.assertEqual(s["config"], row[0])
        self.assertAlmostEqual(s["recall5"], row[1])
        self.assertAlmostEqual(s["mrr"], row[2])
        self.assertAlmostEqual(s["latency_med_ms"], row[3])
        self.assertAlmostEqual(s["top1"], top1)
        self.assertEqual(len(d["failures"]), min(20, n_fail))
        self.assertTrue(d["by_type"])
        self.assertTrue(d["route_dist"])


if __name__ == "__main__":
    unittest.main()
