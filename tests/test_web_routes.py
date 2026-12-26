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


def _login(username, password, next_url="/", portal="user"):
    client = TestClient(app)
    path = "/admin/login" if portal == "admin" else "/login"
    resp = client.post(path,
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
        other, _ = _login("bob", "bobpw1")
        bad = client.post("/api/change-password",
                          json={"old_password": "x", "new_password": "new"})
        self.assertFalse(bad.json()["ok"])
        ok = client.post("/api/change-password",
                         json={"old_password": "bobpw1", "new_password": "bobpw2"})
        self.assertTrue(ok.json()["ok"])
        # CR-027:保留当前会话,踢掉该用户其他会话
        self.assertEqual(client.get("/qa").status_code, 200)
        self.assertEqual(other.get("/qa", follow_redirects=False).status_code, 302)
        auth.change_password(
            auth.get_user_by_token(auth.login("bob", "bobpw2", db_path=_DB),
                                   db_path=_DB)["id"], "bobpw2", "bobpw1",
            db_path=_DB)


ADMIN_PAGES = ["/admin", "/admin/plants", "/admin/eval", "/admin/kb",
               "/admin/messages", "/admin/data", "/admin/users"]


def _row(sql, params=()):
    from plant_qa.db.connection import query_one
    return query_one(sql, params, path=_DB)


class TestWebAdminRoutes(unittest.TestCase):
    def _admin(self):
        client, resp = _login("admin", "adminpw", "/", portal="admin")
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
            self.assertIn("/admin/login?next=", r.headers["location"])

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


class TestWebSetupAndRegister(unittest.TestCase):
    """CR-027:/setup 首次设置、/register 自助注册与 /admin/users 用户管理。"""

    def _fresh_db(self, admin_password=None):
        from plant_qa.db.connection import query_one

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        db = os.path.join(tmp, "fresh.db")
        if admin_password:
            init_mod.init_db(db, verbose=False, admin_password=admin_password)
        else:
            init_mod.init_db(db, verbose=False, create_admin=False)
        old = os.environ.get("APP_DB_PATH")
        os.environ["APP_DB_PATH"] = db

        def _restore():
            if old is None:
                os.environ.pop("APP_DB_PATH", None)
            else:
                os.environ["APP_DB_PATH"] = old

        self.addCleanup(_restore)
        return db, query_one

    def test_first_run_setup_flow(self):
        db, query_one = self._fresh_db()
        client = TestClient(app)
        for path in ("/", "/login", "/register", "/admin"):
            r = client.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302, path)
            self.assertEqual(r.headers["location"], "/setup", path)
        r = client.get("/setup")
        self.assertEqual(r.status_code, 200)
        self.assertIn("首次设置管理员", r.text)
        # 静态资源在无用户时仍可访问
        self.assertEqual(client.get("/static/css/app.css").status_code, 200)

        r = client.post("/setup", data={"username": "admin", "password": "secret1",
                                        "password2": "secret2"},
                        follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("两次输入的密码不一致", r.text)
        r = client.post("/setup", data={"username": "ab", "password": "secret1",
                                        "password2": "secret1"},
                        follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        r = client.post("/setup", data={"username": "admin", "password": "123",
                                        "password2": "123"},
                        follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("密码至少 6 位", r.text)

        r = client.post("/setup", data={"username": "boss", "password": "secret1",
                                        "password2": "secret1"},
                        follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/admin")
        self.assertEqual(client.get("/admin").status_code, 200)
        row = query_one("SELECT role, display_name FROM user WHERE username='boss'",
                        path=db)
        self.assertEqual(row["role"], "admin")
        self.assertEqual(row["display_name"], "管理员")

        # 已有用户后 /setup 不再可用
        r = TestClient(app).get("/setup", follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/login")
        r = TestClient(app).post("/setup", data={
            "username": "boss2", "password": "secret1", "password2": "secret1"},
            follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/login")
        self.assertIsNone(query_one("SELECT id FROM user WHERE username='boss2'", path=db))

    def test_portal_login_separation(self):
        anon = TestClient(app)
        self.assertIn("/admin/login", anon.get("/login").text)
        r = anon.get("/admin/login")
        self.assertEqual(r.status_code, 200)
        self.assertIn("管理端登录", r.text)
        self.assertIn('href="/login"', r.text)

        # 跨端登录给出明确提示
        r = anon.post("/login", data={"username": "admin", "password": "adminpw",
                                      "next": "/"}, follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("管理员账号请从管理端入口登录", r.text)
        r = anon.post("/admin/login", data={"username": "alice", "password": "alicepw",
                                            "next": "/admin"},
                      follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("普通用户账号请从用户端入口登录", r.text)
        r = anon.post("/login", data={"username": "admin", "password": "wrong",
                                      "next": "/"}, follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("用户名或密码错误", r.text)

        # 管理端登录:next 只接受 /admin 或 /admin/*
        ac, resp = _login("admin", "adminpw", "/qa", portal="admin")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["location"], "/admin")
        ac2, resp = _login("admin", "adminpw", "/admin/users", portal="admin")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["location"], "/admin/users")

        # 管理员严格隔离:用户端页面 302 /admin,用户端 API 403
        for path in ("/", "/qa", "/diagnosis", "/history", "/messages", "/account"):
            r = ac.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302, path)
            self.assertEqual(r.headers["location"], "/admin", path)
        r = ac.get("/api/history")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(r.json()["ok"])
        for path in ("/login", "/admin/login"):
            r = ac.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertEqual(r.headers["location"], "/admin")

        # 用户端登录:next 指向 /admin 时回首页;已登录访问两端登录页都回首页
        uc, resp = _login("alice", "alicepw", "/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["location"], "/")
        for path in ("/admin/login", "/login"):
            r = uc.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertEqual(r.headers["location"], "/")

        # 退出按端跳回各自登录页
        out = ac.post("/api/logout")
        self.assertTrue(out.json()["ok"])
        self.assertEqual(out.json().get("redirect"), "/admin/login")
        out = uc.post("/api/logout")
        self.assertEqual(out.json().get("redirect"), "/login")
        ac3, _ = _login("admin", "adminpw", portal="admin")
        r = ac3.get("/logout", follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/admin/login")

    def test_register_flow(self):
        client = TestClient(app)
        self.assertIn("/register", client.get("/login").text)
        r = client.get("/register")
        self.assertEqual(r.status_code, 200)
        self.assertIn("注册账号", r.text)

        r = client.post("/register", data={
            "username": "reg_user", "password": "secret1", "password2": "secret2",
            "display_name": "注册用户"}, follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("两次输入的密码不一致", r.text)
        self.assertIn('value="reg_user"', r.text)
        r = client.post("/register", data={
            "username": "ab", "password": "secret1", "password2": "secret1"},
            follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        r = client.post("/register", data={
            "username": "reg_user", "password": "123", "password2": "123"},
            follow_redirects=False)
        self.assertEqual(r.status_code, 400)

        r = client.post("/register", data={
            "username": "reg_user", "password": "secret1", "password2": "secret1",
            "display_name": "注册用户"}, follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/")
        self.assertEqual(client.get("/").status_code, 200)
        row = _row("SELECT role, display_name FROM user WHERE username='reg_user'")
        self.assertEqual(row["role"], "user")
        self.assertEqual(row["display_name"], "注册用户")

        # 重名
        r = TestClient(app).post("/register", data={
            "username": "reg_user", "password": "secret1", "password2": "secret1"},
            follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("用户名已存在", r.text)
        # 已登录访问 /login /register /admin/login 跳回首页
        for path in ("/login", "/register", "/admin/login"):
            r = client.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302, path)
            self.assertEqual(r.headers["location"], "/", path)

    def test_admin_users_page_and_actions(self):
        db, query_one = self._fresh_db(admin_password="adminpw")
        target_id = auth.create_user("target", "targetpw", role="user",
                                     display_name="目标用户", db_path=db)
        admin, resp = _login("admin", "adminpw", portal="admin")
        self.assertEqual(resp.status_code, 302)
        r = admin.get("/admin/users")
        self.assertEqual(r.status_code, 200)
        self.assertIn("目标用户", r.text)
        self.assertIn("新建用户", r.text)

        # 新建用户
        r = admin.post("/admin/users/create", data={
            "username": "created", "password": "secret1", "role": "admin",
            "display_name": "新建管理员"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        created = query_one("SELECT role, display_name FROM user WHERE username='created'",
                            path=db)
        self.assertEqual(created["role"], "admin")
        self.assertEqual(created["display_name"], "新建管理员")
        r = admin.post("/admin/users/create", data={
            "username": "x", "password": "secret1"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("err=", r.headers["location"])

        # 重置密码:目标用户旧会话立即失效,旧密码不可登录,新密码可登录
        tclient, _ = _login("target", "targetpw")
        self.assertEqual(tclient.get("/qa").status_code, 200)
        r = admin.post("/admin/users/reset-password", data={
            "user_id": target_id, "new_password": "newpass1"},
            follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("msg=", r.headers["location"])
        self.assertEqual(tclient.get("/qa", follow_redirects=False).status_code, 302)
        old, resp = _login("target", "targetpw")
        self.assertEqual(resp.status_code, 400)
        tclient, resp = _login("target", "newpass1")
        self.assertEqual(resp.status_code, 302)

        # 禁用:踢掉会话且不能登录;启用后恢复
        r = admin.post("/admin/users/active", data={
            "user_id": target_id, "active": "0"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("msg=", r.headers["location"])
        self.assertEqual(tclient.get("/qa", follow_redirects=False).status_code, 302)
        _, resp = _login("target", "newpass1")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(query_one("SELECT is_active FROM user WHERE id=?",
                                   (target_id,), path=db)["is_active"], 0)
        r = admin.post("/admin/users/active", data={
            "user_id": target_id, "active": "1"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        _, resp = _login("target", "newpass1")
        self.assertEqual(resp.status_code, 302)

        # 改角色
        r = admin.post("/admin/users/role", data={
            "user_id": target_id, "role": "admin"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(query_one("SELECT role FROM user WHERE id=?",
                                   (target_id,), path=db)["role"], "admin")
        r = admin.post("/admin/users/role", data={
            "user_id": target_id, "role": "user"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(query_one("SELECT role FROM user WHERE id=?",
                                   (target_id,), path=db)["role"], "user")

        # 保护规则:不能禁用/降级自己
        admin_id = query_one("SELECT id FROM user WHERE username='admin'",
                             path=db)["id"]
        r = admin.post("/admin/users/active", data={
            "user_id": admin_id, "active": "0"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("err=", r.headers["location"])
        self.assertEqual(query_one("SELECT is_active FROM user WHERE id=?",
                                   (admin_id,), path=db)["is_active"], 1)
        r = admin.post("/admin/users/role", data={
            "user_id": admin_id, "role": "user"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("err=", r.headers["location"])
        self.assertEqual(query_one("SELECT role FROM user WHERE id=?",
                                   (admin_id,), path=db)["role"], "admin")

        # 普通用户不能访问管理端用户接口/页面
        normal, _ = _login("target", "newpass1")
        self.assertEqual(normal.get("/admin/users").status_code, 403)
        r = normal.post("/admin/users/active", data={
            "user_id": admin_id, "active": "0"}, follow_redirects=False)
        self.assertEqual(r.status_code, 403)

        # 管理员修改本人密码:错误/不一致拦截;成功后当前会话保留、其他会话失效
        other_admin, _ = _login("admin", "adminpw", portal="admin")
        r = admin.post("/admin/password", data={
            "old_password": "wrong", "new_password": "newpass1",
            "new_password2": "newpass1"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("err=", r.headers["location"])
        r = admin.post("/admin/password", data={
            "old_password": "adminpw", "new_password": "newpass1",
            "new_password2": "newpass2"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("err=", r.headers["location"])
        r = admin.post("/admin/password", data={
            "old_password": "adminpw", "new_password": "newpass1",
            "new_password2": "newpass1"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("msg=", r.headers["location"])
        self.assertEqual(admin.get("/admin/users").status_code, 200)
        self.assertEqual(other_admin.get("/admin/users", follow_redirects=False).status_code, 302)
        _, resp = _login("admin", "adminpw", portal="admin")
        self.assertEqual(resp.status_code, 400)
        _, resp = _login("admin", "newpass1", portal="admin")
        self.assertEqual(resp.status_code, 302)


if __name__ == "__main__":
    unittest.main()
