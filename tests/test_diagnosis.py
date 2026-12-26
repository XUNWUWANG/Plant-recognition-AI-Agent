"""CR-019:病虫害辅助诊断(临时 sqlite + mock 大模型,不调用 API)。"""

import json
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plant_qa.auth import service as auth  # noqa: E402
from plant_qa.services import diagnosis as page  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402
from plant_qa.vision import diagnosis as diag  # noqa: E402

IMG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "screenshots", "界面预览.png")


def _fake_client(content=None, exc=None):
    class _Completions:
        def create(self, **kwargs):
            if exc:
                raise exc
            msg = types.SimpleNamespace(content=content)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])
    return types.SimpleNamespace(chat=types.SimpleNamespace(completions=_Completions()))


class TestDiagnosis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        init_mod.init_db(self.db, verbose=False, admin_password="pw")

    def tearDown(self):
        self.tmp.cleanup()

    def test_normal_json(self):
        content = json.dumps({"suspected": ["叶斑病", "红蜘蛛"],
                              "advice": "剪除病叶并改善通风", "confidence": 0.6},
                             ensure_ascii=False)
        with patch.object(diag, "get_client", return_value=_fake_client(content)):
            r = diag.diagnose_plant(IMG, "叶面有褐色斑点")
        self.assertTrue(r["ok"])
        self.assertEqual(r["suspected"], ["叶斑病", "红蜘蛛"])
        self.assertEqual(r["advice"], "剪除病叶并改善通风")
        self.assertAlmostEqual(r["confidence"], 0.6)
        self.assertIn("不能替代专业诊断", r["disclaimer"])

    def test_non_json(self):
        with patch.object(diag, "get_client", return_value=_fake_client("这不是 JSON")):
            r = diag.diagnose_plant(IMG)
        self.assertFalse(r["ok"])
        self.assertEqual(r["suspected"], [])
        self.assertTrue(r["error"])

    def test_timeout_exception(self):
        with patch.object(diag, "get_client",
                          return_value=_fake_client(exc=TimeoutError("timeout"))):
            r = diag.diagnose_plant(IMG)
        self.assertFalse(r["ok"])
        self.assertIn("timeout", r["error"])

    def _login(self, username="alice"):
        auth.create_user(username, "pw", db_path=self.db)
        return auth.login(username, "pw", db_path=self.db)

    def test_save_and_recent_records(self):
        token = self._login()
        user = auth.get_user_by_token(token, db_path=self.db)
        result = {"ok": True, "suspected": ["叶斑病"], "advice": "剪除病叶",
                  "confidence": 0.7, "raw": "{}", "error": None}
        rec_id = page.save_diagnosis(user["id"], IMG, "绿萝", "叶子有斑",
                                     result, db_path=self.db)
        self.assertIsNotNone(rec_id)
        rows = page.recent_records(user["id"], db_path=self.db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["plant_name"], "绿萝")
        self.assertEqual(rows[0]["suspected_text"], "叶斑病")
        conn = sqlite3.connect(self.db)
        pid = conn.execute(
            "SELECT p.name FROM diagnosis_record d JOIN plant p ON p.id=d.plant_id "
            "WHERE d.id=?", (rec_id,)).fetchone()[0]
        conn.close()
        self.assertEqual(pid, "绿萝")

    def test_failed_result_not_saved(self):
        token = self._login("bob")
        user = auth.get_user_by_token(token, db_path=self.db)
        before = page.recent_records(user["id"], db_path=self.db)
        self.assertEqual(before, [])
        failed = {"ok": False, "suspected": [], "advice": "", "confidence": None,
                  "raw": "", "error": "缺少 DEEPSEEK_API_KEY", "disclaimer": "x"}
        with patch.object(page, "diagnose_plant", return_value=failed):
            out, data, msg = page.diagnose_for_ui(IMG, "", "", token, db_path=self.db)
        self.assertIn("诊断失败", out)
        self.assertIn("缺少 DEEPSEEK_API_KEY", out)
        self.assertEqual(data, [])
        self.assertEqual(page.recent_records(user["id"], db_path=self.db), [])

    def test_ui_requires_login(self):
        out, data, msg = page.diagnose_for_ui(IMG, "", "", None, db_path=self.db)
        self.assertIn("请先登录", out)
        self.assertEqual(data, [])

    def test_ui_success_saves_record(self):
        token = self._login("carol")
        ok = {"ok": True, "suspected": ["蚜虫"], "advice": "清水冲洗",
              "confidence": 0.5, "raw": "{}", "error": None}
        with patch.object(page, "diagnose_plant", return_value=ok):
            out, data, msg = page.diagnose_for_ui(IMG, "绿萝", "叶背有虫",
                                                  token, db_path=self.db)
        self.assertIn("辅助参考", out)
        self.assertIn("已保存", msg)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0][3], "蚜虫")


if __name__ == "__main__":
    unittest.main()
