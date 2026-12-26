"""CR-023:站内消息与系统公告(临时 sqlite,不依赖模型)。"""

import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plant_qa.auth import service as auth  # noqa: E402
from plant_qa.db import messages as msg_db  # noqa: E402
from plant_qa.services import messages as page  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402


class TestMessages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        init_mod.init_db(self.db, verbose=False, admin_password="admin-pw")
        self.admin = auth.login("admin", "admin-pw", db_path=self.db)
        auth.create_user("alice", "pw", db_path=self.db)
        auth.create_user("bob", "pw", db_path=self.db)
        self.alice = auth.login("alice", "pw", db_path=self.db)
        self.bob = auth.login("bob", "pw", db_path=self.db)
        self.alice_id = auth.get_user_by_token(self.alice, db_path=self.db)["id"]
        self.bob_id = auth.get_user_by_token(self.bob, db_path=self.db)["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_send_filter_and_read(self):
        mid = msg_db.send_message(self.alice_id, "标题A", "正文A", db_path=self.db)
        self.assertEqual(msg_db.unread_count(self.alice_id, db_path=self.db), 1)
        self.assertEqual(msg_db.unread_count(self.bob_id, db_path=self.db), 0)
        self.assertEqual(len(msg_db.list_messages(self.alice_id, db_path=self.db)), 1)
        self.assertEqual(len(msg_db.list_messages(self.bob_id, db_path=self.db)), 0)
        with self.assertRaises(ValueError):
            msg_db.mark_read(mid, self.bob_id, db_path=self.db)
        msg_db.mark_read(mid, self.alice_id, db_path=self.db)
        msgs = msg_db.list_messages(self.alice_id, db_path=self.db)
        self.assertEqual(msgs[0]["is_read"], 1)
        self.assertTrue(msgs[0]["read_at"])
        self.assertEqual(msg_db.unread_count(self.alice_id, db_path=self.db), 0)
        with self.assertRaises(ValueError):
            msg_db.send_message(self.alice_id, "", "x", db_path=self.db)
        with self.assertRaises(ValueError):
            msg_db.send_message(self.alice_id, "x", "y", kind="bad", db_path=self.db)
        with self.assertRaises(ValueError):
            msg_db.send_message(99999, "x", "y", db_path=self.db)

    def test_announcements(self):
        a1 = msg_db.save_announcement(title="公告1", body="内容1", published=1,
                                      created_by=1, db_path=self.db)
        a2 = msg_db.save_announcement(title="公告2", body="内容2", published=0,
                                      created_by=1, db_path=self.db)
        pub = msg_db.list_announcements(published_only=True, db_path=self.db)
        self.assertEqual([a["id"] for a in pub], [a1])
        all_ = msg_db.list_announcements(published_only=False, db_path=self.db)
        self.assertEqual({a["id"] for a in all_}, {a1, a2})
        msg_db.set_announcement_published(a2, True, db_path=self.db)
        latest = msg_db.latest_announcements(limit=3, db_path=self.db)
        self.assertEqual(len(latest), 2)
        self.assertEqual(latest[0]["id"], a2)
        msg_db.delete_announcement(a1, db_path=self.db)
        self.assertEqual(len(msg_db.list_announcements(False, db_path=self.db)), 1)

    def test_pages_and_permission(self):
        with self.assertRaises(PermissionError):
            page.admin_send_message(self.alice, self.bob_id, "x", "y", db_path=self.db)
        with self.assertRaises(PermissionError):
            page.admin_list_announcements(self.alice, db_path=self.db)
        page.admin_send_message(self.admin, self.alice_id, "系统消息", "你好",
                                db_path=self.db)
        msgs, unread = page.user_messages(self.alice, db_path=self.db)
        self.assertEqual(unread, 1)
        page.user_mark_read(self.alice, msgs[0]["id"], db_path=self.db)
        _, unread = page.user_messages(self.alice, db_path=self.db)
        self.assertEqual(unread, 0)
        aid = page.admin_save_announcement(self.admin, None, "系统公告", "欢迎使用",
                                           True, db_path=self.db)
        anns = page.user_announcements(self.alice, db_path=self.db)
        self.assertEqual(len(anns), 1)
        page.admin_delete_announcement(self.admin, aid, db_path=self.db)
        self.assertEqual(len(page.user_announcements(self.alice, db_path=self.db)), 0)


if __name__ == "__main__":
    unittest.main()
