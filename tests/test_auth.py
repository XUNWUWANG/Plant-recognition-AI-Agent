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

    # ---------- CR-027:注册 / 首次设置 / 管理员用户操作 ----------

    def _fresh_db(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = os.path.join(tmp.name, "fresh.db")
        init_mod.init_db(db, verbose=False, create_admin=False)
        return db

    def test_init_without_admin_and_setup_admin_once(self):
        db = self._fresh_db()
        self.assertFalse(auth.has_users(db))
        with self.assertRaises(ValueError):
            auth.setup_admin("admin", "12345", db_path=db)  # 密码过短
        with self.assertRaises(ValueError):
            auth.setup_admin("ab", "secret1", db_path=db)  # 用户名过短
        uid = auth.setup_admin("boss", "secret1", db_path=db)
        user = auth.get_user(uid, db_path=db)
        self.assertEqual(user["role"], "admin")
        self.assertEqual(user["display_name"], "管理员")
        self.assertTrue(auth.has_users(db))
        with self.assertRaises(ValueError):
            auth.setup_admin("boss2", "secret1", db_path=db)
        self.assertIsNotNone(auth.login("boss", "secret1", db_path=db))

    def test_register_validation_and_login(self):
        uid = auth.register("new_user", "secret1", display_name=" 新人 ",
                            db_path=self.db)
        self.assertIsNotNone(uid)
        for bad in ("ab", "a" * 21, "中文名", "bad name", "bad-name"):
            with self.assertRaises(ValueError):
                auth.register(bad, "secret1", db_path=self.db)
        with self.assertRaises(ValueError):
            auth.register("new_user", "secret1", db_path=self.db)
        with self.assertRaises(ValueError):
            auth.register("other_user", "12345", db_path=self.db)
        token = auth.login("new_user", "secret1", db_path=self.db)
        user = auth.get_user_by_token(token, db_path=self.db)
        self.assertEqual(user["role"], "user")
        self.assertEqual(user["display_name"], "新人")

    def test_admin_create_reset_and_session_invalidation(self):
        auth.create_user("alice", "alice-pw", db_path=self.db)
        alice = auth.get_user_by_token(
            auth.login("alice", "alice-pw", db_path=self.db), db_path=self.db)
        with self.assertRaises(ValueError):
            auth.admin_create_user("x", "secret1", db_path=self.db)
        with self.assertRaises(ValueError):
            auth.admin_create_user("alice", "secret1", db_path=self.db)
        uid = auth.admin_create_user("carol", "secret1", role="admin",
                                     display_name="Carol", db_path=self.db)
        self.assertEqual(auth.get_user(uid, db_path=self.db)["role"], "admin")

        t1 = auth.login("alice", "alice-pw", db_path=self.db)
        t2 = auth.login("alice", "alice-pw", db_path=self.db)
        self.assertEqual(auth.set_password(alice["id"], "newpass1", db_path=self.db),
                         "alice")
        self.assertIsNone(auth.get_user_by_token(t1, db_path=self.db))
        self.assertIsNone(auth.get_user_by_token(t2, db_path=self.db))
        self.assertIsNone(auth.login("alice", "alice-pw", db_path=self.db))
        with self.assertRaises(ValueError):
            auth.set_password(alice["id"], "123", db_path=self.db)

        keep = auth.login("alice", "newpass1", db_path=self.db)
        other = auth.login("alice", "newpass1", db_path=self.db)
        self.assertEqual(auth.logout_other_sessions(alice["id"], keep), 1)
        self.assertIsNotNone(auth.get_user_by_token(keep, db_path=self.db))
        self.assertIsNone(auth.get_user_by_token(other, db_path=self.db))

        # 禁用立即踢掉会话且不能登录;重新启用后可登录
        auth.set_active(alice["id"], False, operator_id=1, db_path=self.db)
        self.assertIsNone(auth.get_user_by_token(keep, db_path=self.db))
        self.assertIsNone(auth.login("alice", "newpass1", db_path=self.db))
        auth.set_active(alice["id"], True, operator_id=1, db_path=self.db)
        self.assertIsNotNone(auth.login("alice", "newpass1", db_path=self.db))

    def test_admin_protection_rules(self):
        admin = auth.get_user(1, db_path=self.db)
        auth.create_user("alice", "alice-pw", db_path=self.db)
        alice = auth.get_user_by_token(
            auth.login("alice", "alice-pw", db_path=self.db), db_path=self.db)

        # 不能禁用/降级自己
        with self.assertRaises(ValueError):
            auth.set_active(admin["id"], False, operator_id=admin["id"], db_path=self.db)
        with self.assertRaises(ValueError):
            auth.set_role(admin["id"], "user", operator_id=admin["id"], db_path=self.db)
        # 不能禁用/降级最后一个启用的管理员
        with self.assertRaises(ValueError):
            auth.set_active(admin["id"], False, operator_id=alice["id"], db_path=self.db)
        with self.assertRaises(ValueError):
            auth.set_role(admin["id"], "user", operator_id=alice["id"], db_path=self.db)
        # 有第二个启用管理员后可以降级原管理员
        admin2 = auth.admin_create_user("admin2", "secret1", role="admin",
                                        db_path=self.db)
        auth.set_role(alice["id"], "admin", operator_id=admin["id"], db_path=self.db)
        auth.set_role(admin["id"], "user", operator_id=admin2, db_path=self.db)
        self.assertEqual(auth.get_user(admin["id"], db_path=self.db)["role"], "user")
        # 角色非法
        with self.assertRaises(ValueError):
            auth.set_role(alice["id"], "root", operator_id=admin2, db_path=self.db)

    def test_login_role_separation(self):
        token, err = auth.login_role("admin", "admin-pw-123", "user", db_path=self.db)
        self.assertIsNone(token)
        self.assertEqual(err, "role_mismatch")
        token, err = auth.login_role("admin", "wrong", "user", db_path=self.db)
        self.assertIsNone(token)
        self.assertEqual(err, "invalid")
        token, err = auth.login_role("admin", "admin-pw-123", "admin", db_path=self.db)
        self.assertTrue(token)
        self.assertIsNone(err)
        self.assertEqual(auth.require_admin(token, db_path=self.db)["username"], "admin")

        auth.create_user("u1", "secret1", db_path=self.db)
        token, err = auth.login_role("u1", "secret1", "user", db_path=self.db)
        self.assertTrue(token)
        self.assertIsNone(err)
        token, err = auth.login_role("u1", "secret1", "admin", db_path=self.db)
        self.assertIsNone(token)
        self.assertEqual(err, "role_mismatch")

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
