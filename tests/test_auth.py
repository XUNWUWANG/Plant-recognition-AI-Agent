"""CR-016:认证、角色、问答记录与反馈(临时 sqlite,不依赖模型)。"""

import os
import sqlite3
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plant_qa.auth import security  # noqa: E402
from plant_qa.auth import service as auth  # noqa: E402
from plant_qa.db import qa as qa_db  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402


class TestAuth(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        init_mod.init_db(self.db, verbose=False, admin_password="admin-pw-123")

    def tearDown(self):
        self.tmp.cleanup()

    def test_password_hash_not_plaintext(self):
        conn = sqlite3.connect(self.db)
        h = conn.execute("SELECT password_hash FROM user WHERE username='admin'").fetchone()[0]
        conn.close()
        self.assertTrue(h.startswith("pbkdf2_sha256$"))
        self.assertNotIn("admin-pw-123", h)
        self.assertTrue(security.verify_password("admin-pw-123", h))
        self.assertFalse(security.verify_password("wrong", h))

    def test_login_session_and_roles(self):
        admin_token = auth.login("admin", "admin-pw-123", db_path=self.db)
        self.assertTrue(admin_token)
        self.assertIsNone(auth.login("admin", "wrong", db_path=self.db))
        admin_user = auth.require_admin(admin_token, db_path=self.db)
        self.assertEqual(admin_user["role"], "admin")

        auth.create_user("alice", "alice-pw", role="user", db_path=self.db)
        with self.assertRaises(ValueError):
            auth.create_user("alice", "x", db_path=self.db)
        alice_token = auth.login("alice", "alice-pw", db_path=self.db)
        self.assertEqual(auth.require_login(alice_token, db_path=self.db)["username"], "alice")
        with self.assertRaises(PermissionError):
            auth.require_admin(alice_token, db_path=self.db)
        with self.assertRaises(PermissionError):
            auth.require_login(None, db_path=self.db)
        auth.logout(alice_token)
        self.assertIsNone(auth.get_user_by_token(alice_token, db_path=self.db))

    def test_qa_history_scope_and_feedback(self):
        auth.create_user("alice", "pw", db_path=self.db)
        auth.create_user("bob", "pw", db_path=self.db)
        alice = auth.get_user_by_token(auth.login("alice", "pw", db_path=self.db), db_path=self.db)
        bob = auth.get_user_by_token(auth.login("bob", "pw", db_path=self.db), db_path=self.db)
        qa_db.record_qa(alice["id"], question="绿萝怎么养", route="local",
                        answer_text="ans-a", evidence_ids=["绿萝#浇水"], db_path=self.db)
        qa_db.record_qa(bob["id"], question="吊兰怎么养", route="local",
                        answer_text="ans-b", db_path=self.db)

        alice_rows = qa_db.list_history(alice["id"], is_admin=False, db_path=self.db)
        self.assertEqual(len(alice_rows), 1)
        self.assertEqual(alice_rows[0]["question"], "绿萝怎么养")
        admin_rows = qa_db.list_history(None, is_admin=True, db_path=self.db)
        self.assertEqual(len(admin_rows), 2)

        with self.assertRaises(ValueError):
            qa_db.add_feedback(alice_rows[0]["id"], alice["id"], 9, db_path=self.db)
        qa_db.add_feedback(alice_rows[0]["id"], alice["id"], 5, "很有用", db_path=self.db)
        rows = qa_db.list_history(alice["id"], is_admin=False, db_path=self.db)
        self.assertEqual(rows[0]["rating"], 5)
        self.assertEqual(rows[0]["comment"], "很有用")

    def test_change_password(self):
        auth.create_user("carol", "old-pw", db_path=self.db)
        u = auth.get_user_by_token(auth.login("carol", "old-pw", db_path=self.db), db_path=self.db)
        with self.assertRaises(ValueError):
            auth.change_password(u["id"], "wrong", "new-pw", db_path=self.db)
        auth.change_password(u["id"], "old-pw", "new-pw", db_path=self.db)
        self.assertIsNotNone(auth.login("carol", "new-pw", db_path=self.db))
        self.assertIsNone(auth.login("carol", "old-pw", db_path=self.db))

    def test_ensure_admin_idempotent(self):
        self.assertIsNone(auth.ensure_admin(self.db, verbose=False))

    def test_ui_requires_login_and_records_history(self):
        from plant_qa.services import account as plant_ui

        out, qa_id = plant_ui.run_qa(None, "本地模型识别", "绿萝怎么养",
                                     token=None, db_path=self.db)
        self.assertIn("请先登录", out)
        self.assertIsNone(qa_id)

        auth.create_user("dave", "pw", db_path=self.db)
        token, msg, _label = plant_ui.login_fn("dave", "pw", db_path=self.db)
        self.assertTrue(token)
        self.assertIn("登录成功", msg)
        out, qa_id = plant_ui.run_qa(None, "本地模型识别", "绿萝怎么养",
                                     token=token, db_path=self.db)
        self.assertIsNotNone(qa_id)
        self.assertIn("养护建议", out)
        data, summary = plant_ui.history_rows(token, db_path=self.db)
        self.assertEqual(len(data), 1)
        self.assertIn("绿萝怎么养", data[0][2])
        fb = plant_ui.submit_feedback(token, qa_id, 4, "不错", db_path=self.db)
        self.assertIn("已提交", fb)
        data, _ = plant_ui.history_rows(token, db_path=self.db)
        self.assertEqual(data[0][6], 4)


if __name__ == "__main__":
    unittest.main()
