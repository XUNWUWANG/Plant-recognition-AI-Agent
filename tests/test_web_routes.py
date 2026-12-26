"""CR-025:FastAPI 多页面路由冒烟测试(临时 sqlite,不依赖模型)。"""

import os
import shutil
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi.testclient import TestClient  # noqa: E402

from plant_qa.auth import service as auth  # noqa: E402
from plant_qa.db import messages as msg_db  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402

_TMP = tempfile.mkdtemp()
_DB = os.path.join(_TMP, "app.db")
os.environ["APP_DB_PATH"] = _DB
init_mod.init_db(_DB, verbose=False, admin_password="adminpw")
auth.create_user("alice", "alicepw", role="user", db_path=_DB)
auth.create_user("bob", "bobpw1", role="user", db_path=_DB)

from plant_qa.web.app import app  # noqa: E402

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
        bob = auth.get_user_by_token(auth.login("bob", "bobpw1", db_path=_DB),
                                     db_path=_DB)
        client, _ = _login("alice", "alicepw")
        before = client.get("/api/messages").json()["unread"]
        mid = msg_db.send_message(alice["id"], "通知", "请查看", db_path=_DB)
        aid = msg_db.save_announcement(title="系统公告", body="欢迎使用",
                                       published=1, created_by=1, db_path=_DB)
        data = client.get("/api/messages").json()
        self.assertEqual(data["unread"], before + 1)
        self.assertTrue(any(m["id"] == mid for m in data["messages"]))
        anns = client.get("/api/announcements").json()["announcements"]
        self.assertTrue(any(a["id"] == aid for a in anns))
        self.assertIn("系统公告", client.get("/").text)

        # 普通用户不能标记他人消息
        bob_client, _ = _login("bob", "bobpw1")
        bad = bob_client.post(f"/api/messages/{mid}/read")
        self.assertFalse(bad.json()["ok"])
        ok = client.post(f"/api/messages/{mid}/read")
        self.assertTrue(ok.json()["ok"])
        self.assertEqual(client.get("/api/messages").json()["unread"], before)
        self.assertEqual(bob["username"], "bob")

    def test_change_password(self):
        client, _ = _login("bob", "bobpw1")
        bad = client.post("/api/change-password",
                          json={"old_password": "x", "new_password": "new"})
        self.assertFalse(bad.json()["ok"])
        ok = client.post("/api/change-password",
                         json={"old_password": "bobpw1", "new_password": "bobpw2"})
        self.assertTrue(ok.json()["ok"])
        auth.change_password(
            auth.get_user_by_token(auth.login("bob", "bobpw2", db_path=_DB),
                                   db_path=_DB)["id"], "bobpw2", "bobpw1",
            db_path=_DB)


ADMIN_PAGES = ["/admin", "/admin/plants", "/admin/eval", "/admin/kb",
               "/admin/messages", "/admin/data"]


def _row(sql, params=()):
    from plant_qa.db.connection import query_one
    return query_one(sql, params, path=_DB)


class TestWebAdminRoutes(unittest.TestCase):
    def _admin(self):
        client, resp = _login("admin", "adminpw", "/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["location"], "/admin")
        return client

    def test_admin_pages_and_role_block(self):
        admin = self._admin()
        for path in ADMIN_PAGES:
            r = admin.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("<h1>", r.text, path)
        user, _ = _login("alice", "alicepw")
        for path in ADMIN_PAGES:
            self.assertEqual(user.get(path).status_code, 403, path)
        anon = TestClient(app)
        for path in ADMIN_PAGES:
            r = anon.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302, path)
            self.assertIn("/login?next=", r.headers["location"])

    def test_admin_plants_crud_routes(self):
        admin = self._admin()
        r = admin.post("/admin/plants/alias/add",
                       data={"plant_id": 1, "alias": "路由测试别名",
                             "alias_type": "alias"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("msg=", r.headers["location"])
        self.assertTrue(_row("SELECT id FROM plant_alias WHERE alias='路由测试别名'"))

        r = admin.post("/admin/pests/save", data={
            "pest_id": "", "name": "路由测试病", "category": "disease",
            "symptoms": "斑点", "cause": "", "treatment": "剪除",
            "prevention": "", "enabled": "1", "plant_ids": ["1", "2"]},
            follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        pest = _row("SELECT id FROM pest_disease WHERE name='路由测试病'")
        self.assertIsNotNone(pest)
        assoc = _row("SELECT COUNT(*) AS n FROM pest_disease_plant WHERE pest_id=?",
                     (pest["id"],))
        self.assertEqual(assoc["n"], 2)

        r = admin.post("/admin/templates/save", data={
            "template_id": "", "plant_id": "1", "season": "spring",
            "task_type": "watering", "growth_stage": "生长期",
            "title": "路由测试模板", "instruction": "每周浇水",
            "interval_days": "7", "enabled": "1"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIsNotNone(_row("SELECT id FROM care_template WHERE title='路由测试模板'"))

        bad = admin.post("/admin/templates/save", data={
            "template_id": "", "plant_id": "1", "season": "bad-season",
            "task_type": "watering", "title": "非法模板"},
            follow_redirects=False)
        self.assertIn("err=", bad.headers["location"])
        self.assertIsNone(_row("SELECT id FROM care_template WHERE title='非法模板'"))

    def test_admin_eval_case_routes(self):
        admin = self._admin()
        r = admin.post("/admin/eval/case/save", data={
            "case_id": "", "query": "路由测试题干", "type": "symptom",
            "split": "main", "difficulty": "easy", "plant_hint": "",
            "note": "route test",
            "relevant": ["绿萝#浇水", "绿萝#光照"]}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        case = _row("SELECT id FROM eval_case WHERE query='路由测试题干'")
        self.assertIsNotNone(case)
        rel = _row("SELECT COUNT(*) AS n FROM eval_relevance WHERE case_id=?",
                   (case["id"],))
        self.assertEqual(rel["n"], 2)

        bad = admin.post("/admin/eval/case/save", data={
            "case_id": "", "query": "非法题", "type": "unanswerable",
            "split": "main", "relevant": ["绿萝#浇水"]}, follow_redirects=False)
        self.assertIn("err=", bad.headers["location"])
        self.assertIsNone(_row("SELECT id FROM eval_case WHERE query='非法题'"))

        r = admin.post("/admin/eval/case/delete",
                       data={"case_id": case["id"]}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIsNone(_row("SELECT id FROM eval_case WHERE id=?", (case["id"],)))

    def test_admin_messages_kb_data_routes(self):
        admin = self._admin()
        r = admin.post("/admin/messages/announcement/save", data={
            "ann_id": "", "title": "路由测试公告", "body": "公告正文",
            "published": "1"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        ann = _row("SELECT id FROM announcement WHERE title='路由测试公告'")
        self.assertIsNotNone(ann)
        r = admin.post("/admin/messages/announcement/publish",
                       data={"ann_id": ann["id"], "published": "0"},
                       follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(_row("SELECT published FROM announcement WHERE id=?",
                              (ann["id"],))["published"], 0)
        r = admin.post("/admin/messages/send", data={
            "user_id": 2, "title": "路由消息", "body": "消息正文",
            "kind": "system"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIsNotNone(_row("SELECT id FROM message WHERE title='路由消息'"))

        doc = "## 路由测试植物\n### 特征\n别名/学名：路由别名；Webus testus。叶片圆形,用于测试网页上传导入流程的植物。\n"
        r = admin.post("/admin/kb/upload", files={
            "file": ("route_doc.txt", doc.encode("utf-8"), "text/plain")},
            follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIsNotNone(_row("SELECT id FROM knowledge_doc WHERE filename='route_doc.txt'"))
        self.assertIsNotNone(_row("SELECT chunk_id FROM knowledge_chunk WHERE chunk_id='路由测试植物#特征'"))

        r = admin.post("/admin/data/dict/save", data={
            "item_id": "", "dict_type": "season", "code": "route_season",
            "label": "路由季", "sort_order": "9", "enabled": "1"},
            follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIsNotNone(_row("SELECT id FROM dict_item WHERE code='route_season'"))

        r = admin.post("/admin/data/export", data={"what": "plants", "format": "json"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers.get("content-disposition", ""))
        self.assertIn("绿萝", r.content.decode("utf-8"))

        import json as _json
        payload = _json.dumps([{
            "name": "绿萝", "latin_name": "Epipremnum aureum", "family": None,
            "genus": None, "description": "dry", "image_path": None,
            "aliases": ["黄金葛", "魔鬼藤", "Epipremnum aureum"]}],
            ensure_ascii=False).encode("utf-8")
        r = admin.post("/admin/data/import", data={"what": "plants", "dry_run": "1"},
                       files={"file": ("plants.json", payload, "application/json")},
                       follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("dry-run", r.headers["location"])
        self.assertNotEqual(
            (_row("SELECT description FROM plant WHERE name='绿萝'") or {}).get("description"),
            "dry")


if __name__ == "__main__":
    unittest.main()
