"""CR-025:FastAPI 多页面路由冒烟测试(临时 sqlite,不依赖模型)。"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from auth import service as auth  # noqa: E402
from db import messages as msg_db  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402

_TMP = tempfile.mkdtemp()
_DB = os.path.join(_TMP, "app.db")
os.environ["APP_DB_PATH"] = _DB
init_mod.init_db(_DB, verbose=False, admin_password="adminpw")
auth.create_user("alice", "alicepw", role="user", db_path=_DB)
auth.create_user("bob", "bobpw", role="user", db_path=_DB)

from web.app import app  # noqa: E402

USER_PAGES = ["/", "/qa", "/diagnosis", "/history", "/messages", "/account"]


def tearDownModule():
    os.environ.pop("APP_DB_PATH", None)
    shutil.rmtree(_TMP, ignore_errors=True)


def _login(username, password, next_url="/"):
    client = TestClient(app)
    resp = client.post("/login",
                       data={"username": username, "password": password,
                             "next": next_url},
                       follow_redirects=False)
    return client, resp


class TestWebUserRoutes(unittest.TestCase):
    def test_login_required_redirect(self):
        client = TestClient(app)
        for path in USER_PAGES:
            resp = client.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, path)
            self.assertIn("/login?next=", resp.headers.get("location", ""), path)
        api = client.get("/api/history")
        self.assertEqual(api.status_code, 401)
        self.assertFalse(api.json()["ok"])

    def test_login_page_and_logout(self):
        client = TestClient(app)
        self.assertEqual(client.get("/login").status_code, 200)
        client, resp = _login("alice", "wrong")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("用户名或密码错误", resp.text)
        client, resp = _login("alice", "alicepw", "/qa")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["location"], "/qa")
        self.assertEqual(client.get("/qa").status_code, 200)
        out = client.post("/api/logout")
        self.assertTrue(out.json()["ok"])
        self.assertEqual(client.get("/qa", follow_redirects=False).status_code, 302)

    def test_pages_200_after_login(self):
        client, resp = _login("alice", "alicepw")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["location"], "/")
        for path in USER_PAGES:
            r = client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("<h1>", r.text, path)
        for path in ("/static/css/app.css", "/static/js/app.js"):
            self.assertEqual(client.get(path).status_code, 200, path)

    def test_qa_feedback_history_flow(self):
        client, _ = _login("alice", "alicepw")
        r = client.post("/api/qa", data={"route": "local", "question": "绿萝怎么养"})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"], data)
        self.assertIn("养护建议", data["markdown"])
        qa_id = data["qa_id"]
        self.assertIsNotNone(qa_id)

        fb = client.post("/api/feedback",
                         json={"qa_id": qa_id, "rating": 5, "comment": "有用"})
        self.assertTrue(fb.json()["ok"])
        rows = client.get("/api/history").json()["rows"]
        self.assertTrue(any(r["id"] == qa_id and r["rating"] == 5 for r in rows))

        empty = client.post("/api/qa", data={"route": "local", "question": ""})
        self.assertFalse(empty.json()["ok"])

    def test_messages_and_announcements(self):
        alice = auth.get_user_by_token(auth.login("alice", "alicepw", db_path=_DB),
                                       db_path=_DB)
        bob = auth.get_user_by_token(auth.login("bob", "bobpw", db_path=_DB),
                                     db_path=_DB)
        mid = msg_db.send_message(alice["id"], "通知", "请查看", db_path=_DB)
        aid = msg_db.save_announcement(title="系统公告", body="欢迎使用",
                                       published=1, created_by=1, db_path=_DB)
        client, _ = _login("alice", "alicepw")
        data = client.get("/api/messages").json()
        self.assertEqual(data["unread"], 1)
        self.assertTrue(any(m["id"] == mid for m in data["messages"]))
        anns = client.get("/api/announcements").json()["announcements"]
        self.assertTrue(any(a["id"] == aid for a in anns))
        self.assertIn("系统公告", client.get("/").text)

        # 普通用户不能标记他人消息
        bob_client, _ = _login("bob", "bobpw")
        bad = bob_client.post(f"/api/messages/{mid}/read")
        self.assertFalse(bad.json()["ok"])
        ok = client.post(f"/api/messages/{mid}/read")
        self.assertTrue(ok.json()["ok"])
        self.assertEqual(client.get("/api/messages").json()["unread"], 0)
        self.assertEqual(bob["username"], "bob")

    def test_change_password(self):
        client, _ = _login("bob", "bobpw")
        bad = client.post("/api/change-password",
                          json={"old_password": "x", "new_password": "new"})
        self.assertFalse(bad.json()["ok"])
        ok = client.post("/api/change-password",
                         json={"old_password": "bobpw", "new_password": "bobpw2"})
        self.assertTrue(ok.json()["ok"])
        auth.change_password(
            auth.get_user_by_token(auth.login("bob", "bobpw2", db_path=_DB),
                                   db_path=_DB)["id"], "bobpw2", "bobpw",
            db_path=_DB)


if __name__ == "__main__":
    unittest.main()
