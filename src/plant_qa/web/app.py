"""FastAPI 应用:路由注册、模板与静态资源挂载(CR-025)。

阶段一:登录 + 用户端 7 页(/login / /qa /diagnosis /history /messages /account)
与用户端 JSON API。
"""

import os
import shutil
import tempfile
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from ..auth import service as auth_service
from ..db import ensure_db
from ..db import messages as msg_db
from ..db import qa as qa_db
from ..db.connection import query_all, query_one
from ..services import orchestrator
from ..services import (account, base as admin_base, data as admin_data,
                        eval as admin_eval, kb as admin_kb,
                        messages as msg_page)
from ..services.diagnosis import format_result, recent_records, save_diagnosis
from ..vision.diagnosis import diagnose_plant

from .deps import (admin_login_redirect, clear_session_cookie,
                   get_current_token, get_current_user, login_redirect,
                   safe_next, set_session_cookie)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

ensure_db()

app = FastAPI(title="植物识别与养护问答助手")
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")),
          name="static")


@app.middleware("http")
async def first_run_setup_guard(request: Request, call_next):
    """CR-027:数据库里没有任何用户时,除 /setup 与静态资源外全部引导到 /setup。"""
    path = request.url.path
    if path == "/setup" or path.startswith("/static/"):
        return await call_next(request)
    if not auth_service.has_users():
        return RedirectResponse("/setup", status_code=302)
    return await call_next(request)


# ---------- 公共辅助 ----------

def _landing(user):
    return "/admin" if user and user.get("role") == "admin" else "/"


def _ctx(user, **kw):
    ctx = {
        "user": user,
        "unread": msg_db.unread_count(user["id"]) if user else 0,
        "active": "",
        "title": "植物识别与养护助手",
    }
    ctx.update(kw)
    return ctx


def _render(request, name, status_code=200, **kw):
    return templates.TemplateResponse(request, name, _ctx(kw.pop("user", None), **kw),
                                      status_code=status_code)


def _page_user(request):
    """用户端页面:未登录跳 /login;管理员账号严格隔离,302 回 /admin(CR-028)。"""
    user = get_current_user(request)
    if not user:
        return None, login_redirect(request)
    if user.get("role") == "admin":
        return None, RedirectResponse("/admin", status_code=302)
    return user, None


def _page_admin(request):
    """管理端页面:未登录跳 /admin/login,普通用户 403。"""
    user = get_current_user(request)
    if not user:
        return None, admin_login_redirect(request)
    if user.get("role") != "admin":
        return None, _render(request, "403.html", status_code=403, user=user,
                             title="无权限")
    return user, None


def _api_user(request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    if user.get("role") != "user":
        raise HTTPException(status_code=403, detail="管理员账号请使用管理端")
    return user


def _api_admin(request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


async def _save_upload(file: UploadFile):
    suffix = os.path.splitext(file.filename or "upload.jpg")[1] or ".jpg"
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "wb") as f:
        f.write(await file.read())
    return path


def _cleanup(path):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": str(exc.detail)},
                            status_code=exc.status_code)
    if exc.status_code == 404:
        return templates.TemplateResponse(
            request, "404.html", _ctx(get_current_user(request), title="页面不存在"),
            status_code=404)
    if exc.status_code == 403:
        return templates.TemplateResponse(
            request, "403.html", _ctx(get_current_user(request), title="无权限"),
            status_code=403)
    return JSONResponse({"ok": False, "error": str(exc.detail)},
                        status_code=exc.status_code)


# ---------- 首次设置 / 注册(CR-027) ----------

@app.get("/setup")
def setup_page(request: Request):
    if auth_service.has_users():
        return RedirectResponse("/login", status_code=302)
    return _render(request, "setup.html", title="首次设置", error=None,
                   username="admin")


@app.post("/setup")
async def setup_submit(request: Request, username: str = Form(""),
                       password: str = Form(""), password2: str = Form("")):
    if auth_service.has_users():
        return RedirectResponse("/login", status_code=302)
    username = username.strip()
    if password != password2:
        return _render(request, "setup.html", status_code=400, title="首次设置",
                       error="两次输入的密码不一致", username=username)
    try:
        auth_service.setup_admin(username, password)
    except ValueError as e:
        return _render(request, "setup.html", status_code=400, title="首次设置",
                       error=str(e), username=username)
    token = auth_service.login(username, password)
    user = auth_service.get_user_by_token(token)
    resp = RedirectResponse(_landing(user), status_code=302)
    return set_session_cookie(resp, token)


@app.get("/register")
def register_page(request: Request):
    user = get_current_user(request)
    if user:
        return RedirectResponse(_landing(user), status_code=302)
    return _render(request, "register.html", title="注册", error=None,
                   username="", display_name="")


@app.post("/register")
async def register_submit(request: Request, username: str = Form(""),
                          password: str = Form(""), password2: str = Form(""),
                          display_name: str = Form("")):
    user = get_current_user(request)
    if user:
        return RedirectResponse(_landing(user), status_code=302)
    username = username.strip()
    display_name = display_name.strip()
    if password != password2:
        return _render(request, "register.html", status_code=400, title="注册",
                       error="两次输入的密码不一致", username=username,
                       display_name=display_name)
    try:
        auth_service.register(username, password,
                              display_name=display_name or None)
    except ValueError as e:
        return _render(request, "register.html", status_code=400, title="注册",
                       error=str(e), username=username,
                       display_name=display_name)
    token = auth_service.login(username, password)
    resp = RedirectResponse("/", status_code=302)
    return set_session_cookie(resp, token)


# ---------- 登录 / 登出(用户端 /login,管理端 /admin/login,CR-028) ----------

@app.get("/login")
def login_page(request: Request, next: str = "/"):
    user = get_current_user(request)
    if user:
        return RedirectResponse(_landing(user), status_code=302)
    return _render(request, "login.html", next=safe_next(next), error=None,
                   title="登录")


@app.post("/login")
async def login_submit(request: Request, username: str = Form(""),
                       password: str = Form(""), next: str = Form("/")):
    token, err = auth_service.login_role(username.strip(), password, "user")
    if not token:
        msg = "用户名或密码错误" if err == "invalid" else "管理员账号请从管理端入口登录"
        return _render(request, "login.html", status_code=400,
                       next=safe_next(next), error=msg, username=username,
                       title="登录")
    target = safe_next(next)
    if target.startswith("/admin") or target in ("/login", "/register", "/setup"):
        target = "/"
    resp = RedirectResponse(target, status_code=302)
    return set_session_cookie(resp, token)


@app.get("/admin/login")
def admin_login_page(request: Request, next: str = "/admin"):
    user = get_current_user(request)
    if user:
        return RedirectResponse(_landing(user), status_code=302)
    return _render(request, "admin_login.html", next=safe_next(next, "/admin"),
                   error=None, title="管理端登录")


@app.post("/admin/login")
async def admin_login_submit(request: Request, username: str = Form(""),
                             password: str = Form(""), next: str = Form("/admin")):
    token, err = auth_service.login_role(username.strip(), password, "admin")
    if not token:
        msg = "用户名或密码错误" if err == "invalid" else "普通用户账号请从用户端入口登录"
        return _render(request, "admin_login.html", status_code=400,
                       next=safe_next(next, "/admin"), error=msg,
                       username=username, title="管理端登录")
    target = safe_next(next, "/admin")
    if not (target == "/admin" or target.startswith("/admin/")):
        target = "/admin"
    resp = RedirectResponse(target, status_code=302)
    return set_session_cookie(resp, token)


@app.get("/logout")
def logout_get(request: Request):
    user = get_current_user(request)
    target = "/admin/login" if user and user.get("role") == "admin" else "/login"
    auth_service.logout(get_current_token(request))
    resp = RedirectResponse(target, status_code=302)
    return clear_session_cookie(resp)


class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def api_login(data: LoginIn):
    token, err = auth_service.login_role(data.username.strip(), data.password, "user")
    if not token:
        msg = "用户名或密码错误" if err == "invalid" else "管理员账号请从管理端入口登录"
        return JSONResponse({"ok": False, "error": msg},
                            status_code=401 if err == "invalid" else 403)
    user = auth_service.get_user_by_token(token)
    resp = JSONResponse({"ok": True, "user": user, "landing": "/"})
    return set_session_cookie(resp, token)


@app.post("/api/logout")
def api_logout(request: Request):
    user = get_current_user(request)
    target = "/admin/login" if user and user.get("role") == "admin" else "/login"
    auth_service.logout(get_current_token(request))
    resp = JSONResponse({"ok": True, "redirect": target})
    return clear_session_cookie(resp)


# ---------- 用户端页面 ----------

@app.get("/")
def home_page(request: Request):
    user, resp = _page_user(request)
    if resp:
        return resp
    anns = msg_db.latest_announcements(3)
    return _render(request, "home.html", user=user, active="home", title="首页",
                   announcements=anns)


@app.get("/qa")
def qa_page(request: Request):
    user, resp = _page_user(request)
    if resp:
        return resp
    return _render(request, "qa.html", user=user, active="qa", title="识别 / 问答")


@app.get("/diagnosis")
def diagnosis_page(request: Request, token_dummy: Optional[str] = None):
    user, resp = _page_user(request)
    if resp:
        return resp
    return _render(request, "diagnosis.html", user=user, active="diagnosis",
                   title="病虫害诊断")


@app.get("/history")
def history_page(request: Request):
    user, resp = _page_user(request)
    if resp:
        return resp
    rows = qa_db.list_history(user_id=user["id"],
                              is_admin=(user["role"] == "admin"))
    return _render(request, "history.html", user=user, active="history",
                   title="历史记录", rows=rows)


@app.get("/messages")
def messages_page(request: Request):
    user, resp = _page_user(request)
    if resp:
        return resp
    msgs = msg_db.list_messages(user["id"])
    anns = msg_db.list_announcements(published_only=True)
    return _render(request, "messages.html", user=user, active="messages",
                   title="消息与公告", messages=msgs, announcements=anns)


@app.get("/account")
def account_page(request: Request):
    user, resp = _page_user(request)
    if resp:
        return resp
    return _render(request, "account.html", user=user, active="account",
                   title="账号设置")


# ---------- 用户端 JSON API ----------

@app.post("/api/qa")
async def api_qa(request: Request, image: Optional[UploadFile] = File(None),
                 route: str = Form("api"), question: str = Form("")):
    user = _api_user(request)
    q = (question or "").strip()
    has_image = bool(image is not None and (image.filename or "").strip())
    if not has_image and not q:
        return {"ok": False, "error": "请上传植物照片,或输入一个问题。"}
    path = None
    try:
        if has_image:
            path = await _save_upload(image)
        route_val = route if route in ("api", "local") else "api"
        md = orchestrator.agent_handle(path, route_val, q, user_id=user["id"])
        qa_id = qa_db.latest_qa_id(user["id"])
        return {"ok": True, "markdown": md, "qa_id": qa_id}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        _cleanup(path)


class FeedbackIn(BaseModel):
    qa_id: int
    rating: int
    comment: str = ""


@app.post("/api/feedback")
def api_feedback(request: Request, data: FeedbackIn):
    user = _api_user(request)
    row = query_one("SELECT user_id FROM qa_history WHERE id=?", (data.qa_id,))
    if not row or (row["user_id"] != user["id"] and user["role"] != "admin"):
        return JSONResponse({"ok": False, "error": "问答记录不存在或无权评价"},
                            status_code=404)
    try:
        qa_db.add_feedback(data.qa_id, user["id"], data.rating, data.comment)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    return {"ok": True}


@app.get("/api/history")
def api_history(request: Request):
    user = _api_user(request)
    rows = qa_db.list_history(user_id=user["id"],
                              is_admin=(user["role"] == "admin"))
    return {"ok": True, "rows": rows}


@app.post("/api/diagnosis")
async def api_diagnosis(request: Request, image: Optional[UploadFile] = File(None),
                        plant_name: str = Form(""), symptom_text: str = Form("")):
    user = _api_user(request)
    if image is None or not (image.filename or "").strip():
        return {"ok": False, "error": "请先上传一张病叶或病株照片。"}
    path = None
    try:
        path = await _save_upload(image)
        result = diagnose_plant(path, symptom_text or None)
        if not result.get("ok"):
            return {"ok": False, "error": result.get("error") or "诊断失败",
                    "markdown": format_result(result)}
        rec_id = save_diagnosis(user["id"], path, plant_name or None,
                                symptom_text or None, result)
        return {"ok": True, "markdown": format_result(result), "record_id": rec_id}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        _cleanup(path)


@app.get("/api/diagnosis/records")
def api_diagnosis_records(request: Request):
    user = _api_user(request)
    rows = recent_records(user["id"])
    return {"ok": True, "rows": [[r["id"], r["created_at"], r["plant_name"] or "",
                                  r["suspected_text"],
                                  r["confidence"] if r["confidence"] is not None else "",
                                  r["advice"] or ""] for r in rows]}


@app.get("/api/messages")
def api_messages(request: Request):
    user = _api_user(request)
    return {"ok": True, "messages": msg_db.list_messages(user["id"]),
            "unread": msg_db.unread_count(user["id"])}


@app.get("/api/announcements")
def api_announcements(request: Request):
    _api_user(request)
    return {"ok": True, "announcements": msg_db.list_announcements(published_only=True)}


@app.post("/api/messages/{mid}/read")
def api_message_read(request: Request, mid: int):
    user = _api_user(request)
    try:
        msg_db.mark_read(mid, user["id"])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    return {"ok": True, "unread": msg_db.unread_count(user["id"])}


class PasswordIn(BaseModel):
    old_password: str
    new_password: str


@app.post("/api/change-password")
def api_change_password(request: Request, data: PasswordIn):
    user = _api_user(request)
    try:
        auth_service.change_password(user["id"], data.old_password,
                                     data.new_password)
        auth_service.logout_other_sessions(user["id"], get_current_token(request))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    return {"ok": True}


# ================= 管理端页面(CR-025 阶段二) =================

def _qredirect(path, msg=None, err=None, anchor=None, **extra):
    from urllib.parse import urlencode
    params = {}
    if msg:
        params["msg"] = msg
    if err:
        params["err"] = err
    params.update({k: v for k, v in extra.items() if v not in (None, "")})
    url = path
    if params:
        url += "?" + urlencode(params)
    if anchor:
        url += "#" + anchor
    return RedirectResponse(url, status_code=303)


def _form_bool(form, key):
    """处理 hidden 0 + checkbox 1 的组合。"""
    return 1 if "1" in [str(x) for x in form.getlist(key)] else 0


def _save_named_upload(filename, data):
    """把上传文件写入临时目录,保留原文件名(供按文件名识别的导入函数使用)。"""
    tmpdir = tempfile.mkdtemp()
    path = os.path.join(tmpdir, os.path.basename(filename or "upload.txt"))
    with open(path, "wb") as f:
        f.write(data)
    return tmpdir, path


@app.get("/admin")
def admin_dashboard(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    stats = {
        "plants": query_one("SELECT COUNT(*) AS n FROM plant")["n"],
        "chunks_total": query_one("SELECT COUNT(*) AS n FROM knowledge_chunk")["n"],
        "chunks_enabled": query_one(
            "SELECT COALESCE(SUM(is_enabled),0) AS n FROM knowledge_chunk")["n"],
        "qa_count": query_one("SELECT COUNT(*) AS n FROM qa_history")["n"],
        "user_count": query_one("SELECT COUNT(*) AS n FROM user")["n"],
    }
    runs = query_all(
        "SELECT run_id, config, created_at, recall5, mrr, latency_med_ms "
        "FROM eval_run ORDER BY run_id DESC LIMIT 8")
    latest = admin_eval.dashboard(token, None)
    return _render(request, "admin/dashboard.html", user=user, active="admin",
                   title="总览", stats=stats, runs=runs, latest=latest)


# ---------- 用户管理 /admin/users(CR-027) ----------

@app.get("/admin/users")
def admin_users_page(request: Request, msg: str = "", err: str = ""):
    user, resp = _page_admin(request)
    if resp:
        return resp
    users = auth_service.list_users()
    return _render(request, "admin/users.html", user=user, active="users",
                   title="用户管理", users=users, msg=msg, err=err)


@app.post("/admin/password")
def admin_change_own_password(request: Request, old_password: str = Form(""),
                              new_password: str = Form(""),
                              new_password2: str = Form("")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    if new_password != new_password2:
        return _qredirect("/admin/users", err="两次输入的新密码不一致",
                          anchor="my-password")
    try:
        auth_service.change_password(user["id"], old_password, new_password)
        auth_service.logout_other_sessions(user["id"], get_current_token(request))
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/users", err=str(e), anchor="my-password")
    return _qredirect("/admin/users", msg="密码已修改", anchor="my-password")


@app.post("/admin/users/create")
def admin_users_create(request: Request, username: str = Form(""),
                       password: str = Form(""), role: str = Form("user"),
                       display_name: str = Form("")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        auth_service.admin_create_user(username, password, role=role,
                                       display_name=display_name)
        return _qredirect("/admin/users", msg=f"已创建用户 {username.strip()}",
                          anchor="users")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/users", err=str(e), anchor="user-form")


@app.post("/admin/users/reset-password")
def admin_users_reset_password(request: Request, user_id: int = Form(...),
                               new_password: str = Form("")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        name = auth_service.set_password(user_id, new_password)
        return _qredirect("/admin/users",
                          msg=f"已重置 {name} 的密码,该用户需重新登录",
                          anchor="users")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/users", err=str(e), anchor="users")


@app.post("/admin/users/role")
def admin_users_role(request: Request, user_id: int = Form(...),
                     role: str = Form("user")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        auth_service.set_role(user_id, role, operator_id=user["id"])
        return _qredirect("/admin/users",
                          msg=f"已更新用户 #{user_id} 的角色为 {role}",
                          anchor="users")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/users", err=str(e), anchor="users")


@app.post("/admin/users/active")
def admin_users_active(request: Request, user_id: int = Form(...),
                       active: str = Form("1")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    enable = active == "1"
    try:
        auth_service.set_active(user_id, enable, operator_id=user["id"])
        return _qredirect("/admin/users",
                          msg=("已启用" if enable else "已禁用") + f"用户 #{user_id}",
                          anchor="users")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/users", err=str(e), anchor="users")


# ---------- 基础数据 /admin/plants ----------

@app.get("/admin/plants")
def admin_plants_page(request: Request, plant_id: Optional[int] = None,
                      pest_id: Optional[int] = None,
                      template_id: Optional[int] = None,
                      msg: str = "", err: str = ""):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    plants = admin_base.list_plants(token)
    pests = admin_base.list_pests(token)
    templates = admin_base.list_templates(token)
    sel_plant = next((p for p in plants if p["id"] == plant_id), None) \
        if plant_id else None
    aliases = admin_base.list_aliases(token, plant_id) if sel_plant else []
    chunks = admin_base.list_chunks_for_plant(token, plant_id) if sel_plant else []
    sel_pest = next((p for p in pests if p["id"] == pest_id), None) \
        if pest_id else None
    sel_tpl = next((t for t in templates if t["id"] == template_id), None) \
        if template_id else None
    return _render(
        request, "admin/plants.html", user=user, active="plants", title="基础数据",
        plants=plants, pests=pests, templates=templates, sel_plant=sel_plant,
        aliases=aliases, chunks=chunks, sel_pest=sel_pest, sel_tpl=sel_tpl,
        seasons=admin_base.dict_codes("season", admin_base.SEASONS),
        task_types=admin_base.dict_codes("task_type", admin_base.TASK_TYPES),
        categories=admin_base.dict_codes("pest_category", admin_base.PEST_CATEGORIES),
        msg=msg, err=err)


@app.post("/admin/plants/update")
def admin_plants_update(request: Request, plant_id: int = Form(...),
                        latin_name: str = Form(""), family: str = Form(""),
                        genus: str = Form(""), description: str = Form(""),
                        image_path: str = Form("")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    try:
        admin_base.update_plant(token, plant_id, latin_name=latin_name or None,
                                family=family or None, genus=genus or None,
                                description=description or None,
                                image_path=image_path or None)
        return _qredirect("/admin/plants", msg="植物信息已保存", anchor="plants",
                          plant_id=plant_id)
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="plants")


@app.post("/admin/plants/alias/add")
def admin_alias_add(request: Request, plant_id: int = Form(...),
                    alias: str = Form(""), alias_type: str = Form("alias")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_base.add_alias(get_current_token(request), plant_id, alias,
                             alias_type)
        return _qredirect("/admin/plants", msg="别名已新增", anchor="plants",
                          plant_id=plant_id)
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="plants",
                          plant_id=plant_id)


@app.post("/admin/plants/alias/delete")
def admin_alias_delete(request: Request, plant_id: int = Form(...),
                       alias_id: int = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_base.delete_alias(get_current_token(request), alias_id)
        return _qredirect("/admin/plants", msg="别名已删除", anchor="plants",
                          plant_id=plant_id)
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="plants",
                          plant_id=plant_id)


@app.post("/admin/pests/save")
async def admin_pest_save(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    token = get_current_token(request)
    pid = str(form.get("pest_id") or "").strip()
    plant_ids = [int(x) for x in form.getlist("plant_ids") if str(x).strip()]
    try:
        target = admin_base.save_pest(
            token, pest_id=int(pid) if pid else None,
            name=form.get("name"), category=form.get("category"),
            symptoms=form.get("symptoms") or None, cause=form.get("cause") or None,
            treatment=form.get("treatment") or None,
            prevention=form.get("prevention") or None,
            enabled=_form_bool(form, "enabled"), plant_ids=plant_ids)
        return _qredirect("/admin/plants", msg=f"已保存病虫害 #{target}",
                          anchor="pests")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="pests")


@app.post("/admin/pests/delete")
def admin_pest_delete(request: Request, pest_id: int = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_base.delete_pest(get_current_token(request), pest_id)
        return _qredirect("/admin/plants", msg="病虫害已删除", anchor="pests")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="pests")


@app.post("/admin/templates/save")
async def admin_template_save(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    token = get_current_token(request)
    tid = str(form.get("template_id") or "").strip()
    try:
        target = admin_base.save_template(
            token, template_id=int(tid) if tid else None,
            plant_id=form.get("plant_id") or None,
            season=form.get("season") or "all",
            growth_stage=form.get("growth_stage") or None,
            task_type=form.get("task_type"),
            title=form.get("title"), instruction=form.get("instruction") or None,
            interval_days=form.get("interval_days") or None,
            enabled=_form_bool(form, "enabled"))
        return _qredirect("/admin/plants", msg=f"已保存养护模板 #{target}",
                          anchor="templates")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="templates")


@app.post("/admin/templates/delete")
def admin_template_delete(request: Request, template_id: int = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_base.delete_template(get_current_token(request), template_id)
        return _qredirect("/admin/plants", msg="养护模板已删除", anchor="templates")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/plants", err=str(e), anchor="templates")


# ---------- 评测题与看板 /admin/eval ----------

@app.get("/admin/eval")
def admin_eval_page(request: Request, split: str = "", type: str = "",
                    difficulty: str = "", keyword: str = "", case_id: str = "",
                    chunk_q: str = "", run_id: Optional[int] = None,
                    msg: str = "", err: str = ""):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    cases = admin_eval.list_cases(token, split=split or None, type_=type or None,
                                  difficulty=difficulty or None,
                                  keyword=keyword or None)
    selected = admin_eval.get_case(token, case_id) if case_id else None
    chunk_results = []
    if chunk_q or selected:
        chunk_results = admin_eval.search_chunks(token, chunk_q or None, limit=50)
    opts, seen = [], set()
    if selected:
        for cid in selected["relevant"]:
            row = query_one(
                "SELECT c.chunk_id, c.section, c.text, p.name AS plant "
                "FROM knowledge_chunk c JOIN plant p ON p.id=c.plant_id "
                "WHERE c.chunk_id=?", (cid,))
            if row:
                opts.append({"id": cid,
                             "label": f"{cid} | {row['plant']} {row['section']} | {row['text'][:40]}"})
            else:
                opts.append({"id": cid, "label": cid})
            seen.add(cid)
    if chunk_q:
        for r in chunk_results:
            if r["chunk_id"] in seen:
                continue
            opts.append({"id": r["chunk_id"],
                         "label": f"{r['chunk_id']} | {r['plant']} {r['section']} | {r['summary']}"})
            seen.add(r["chunk_id"])
    runs = admin_eval.list_runs(token)
    rid = run_id if run_id is not None else (runs[0]["run_id"] if runs else None)
    dash = admin_eval.dashboard(token, rid)
    return _render(
        request, "admin/eval.html", user=user, active="eval",
        title="评测题与看板", cases=cases, selected=selected, opts=opts,
        chunk_results=chunk_results, chunk_q=chunk_q, filters={},
        split=split, type=type, difficulty=difficulty, keyword=keyword,
        case_types=admin_eval.CASE_TYPES, runs=runs, rid=rid, dash=dash,
        msg=msg, err=err)


@app.post("/admin/eval/case/save")
async def admin_eval_case_save(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    token = get_current_token(request)
    case_id = str(form.get("case_id") or "").strip() or None
    relevant = [str(x) for x in form.getlist("relevant") if str(x).strip()]
    manual = str(form.get("relevant_manual") or "")
    if manual:
        relevant += [x.strip() for x in manual.split(",") if x.strip()]
    try:
        new_id = admin_eval.save_case(
            token, case_id=case_id, query=form.get("query"), type=form.get("type"),
            difficulty=form.get("difficulty") or None,
            plant_hint=form.get("plant_hint") or None,
            split=form.get("split") or "main", note=form.get("note") or None,
            relevant=relevant)
        return _qredirect("/admin/eval", msg=f"已保存题目 {new_id}",
                          anchor="case-form", case_id=new_id)
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/eval", err=str(e), anchor="case-form",
                          case_id=case_id or "")


@app.post("/admin/eval/case/delete")
def admin_eval_case_delete(request: Request, case_id: str = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_eval.delete_case(get_current_token(request), case_id)
        return _qredirect("/admin/eval", msg=f"已删除题目 {case_id}", anchor="cases")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/eval", err=str(e), anchor="cases")


# ---------- 知识库 /admin/kb ----------

@app.get("/admin/kb")
def admin_kb_page(request: Request, doc_id: Optional[int] = None,
                  chunk_id: str = "", msg: str = "", err: str = ""):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    docs = admin_kb.list_docs(token)
    chunks = admin_kb.list_chunks(token, doc_id)
    stats_ = admin_kb.stats(token)
    selected_chunk = None
    if chunk_id:
        selected_chunk = next(
            (c for c in admin_kb.list_chunks(token) if c["chunk_id"] == chunk_id),
            None)
    return _render(request, "admin/kb.html", user=user, active="kb",
                   title="知识库", docs=docs, chunks=chunks, doc_id=doc_id,
                   stats=stats_, selected_chunk=selected_chunk, msg=msg, err=err)


@app.post("/admin/kb/upload")
async def admin_kb_upload(request: Request, file: UploadFile = File(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    if not file or not (file.filename or "").strip():
        return _qredirect("/admin/kb", err="请选择要上传的文档")
    tmpdir, path = _save_named_upload(file.filename, await file.read())
    try:
        r = admin_kb.import_doc(token, path)
        return _qredirect(
            "/admin/kb",
            msg=f"已导入文档 #{r['doc_id']}:片段 {r['chunks']}(新增 {r['created']});请点击“重建索引”生效")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/kb", err=f"导入失败:{e}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


@app.post("/admin/kb/doc/status")
def admin_kb_doc_status(request: Request, doc_id: int = Form(...),
                        status: str = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_kb.set_doc_status(get_current_token(request), doc_id, status)
        return _qredirect("/admin/kb",
                          msg=f"文档 #{doc_id} 已{'启用' if status == 'enabled' else '停用'};请重建索引生效")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/kb", err=str(e))


@app.post("/admin/kb/chunk/save")
async def admin_kb_chunk_save(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    try:
        chunk_id = str(form.get("chunk_id") or "")
        admin_kb.update_chunk(get_current_token(request), chunk_id,
                              text=form.get("text"),
                              enabled=_form_bool(form, "enabled"))
        return _qredirect("/admin/kb", msg=f"片段 {chunk_id} 已保存;请重建索引生效",
                          anchor="chunks", doc_id=form.get("doc_id") or "")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/kb", err=str(e), anchor="chunks")


@app.post("/admin/kb/rebuild")
def admin_kb_rebuild(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        n = admin_kb.rebuild_index(get_current_token(request))
        return _qredirect("/admin/kb", msg=f"索引已重建:导出 {n} 个启用片段")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/kb", err=f"重建失败(已保留旧缓存):{e}")


# ---------- 公告与消息 /admin/messages ----------

@app.get("/admin/messages")
def admin_messages_page(request: Request, ann_id: Optional[int] = None,
                        msg: str = "", err: str = ""):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    anns = msg_page.admin_list_announcements(token)
    sel_ann = next((a for a in anns if a["id"] == ann_id), None) if ann_id else None
    users = auth_service.list_users()
    return _render(request, "admin/messages.html", user=user, active="messages",
                   title="公告与消息", announcements=anns, sel_ann=sel_ann,
                   users=users, kinds=msg_db.MESSAGE_KINDS, msg=msg, err=err)


@app.post("/admin/messages/announcement/save")
async def admin_announcement_save(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    aid = str(form.get("ann_id") or "").strip()
    try:
        target = msg_page.admin_save_announcement(
            get_current_token(request), int(aid) if aid else None,
            form.get("title"), form.get("body"),
            bool(_form_bool(form, "published")))
        return _qredirect("/admin/messages", msg=f"已保存公告 #{target}",
                          anchor="ann-form")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/messages", err=str(e), anchor="ann-form")


@app.post("/admin/messages/announcement/publish")
def admin_announcement_publish(request: Request, ann_id: int = Form(...),
                               published: str = Form("1")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        msg_page.admin_set_published(get_current_token(request), ann_id,
                                     published == "1")
        return _qredirect("/admin/messages", msg="公告发布状态已更新")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/messages", err=str(e))


@app.post("/admin/messages/announcement/delete")
def admin_announcement_delete(request: Request, ann_id: int = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        msg_page.admin_delete_announcement(get_current_token(request), ann_id)
        return _qredirect("/admin/messages", msg="公告已删除")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/messages", err=str(e))


@app.post("/admin/messages/send")
def admin_message_send(request: Request, user_id: int = Form(...),
                       title: str = Form(""), body: str = Form(""),
                       kind: str = Form("system")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        mid = msg_page.admin_send_message(get_current_token(request), user_id,
                                          title, body, kind)
        return _qredirect("/admin/messages", msg=f"已发送消息 #{mid}")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/messages", err=str(e))


# ---------- 数据字典与导入导出 /admin/data ----------

WHATS = ["plants", "pests", "templates", "dict"]


@app.get("/admin/data")
def admin_data_page(request: Request, dict_type: str = "",
                    item_id: Optional[int] = None, msg: str = "", err: str = ""):
    user, resp = _page_admin(request)
    if resp:
        return resp
    token = get_current_token(request)
    rows = admin_data.list_dict(token, dict_type or None)
    sel_item = None
    if item_id:
        sel_item = next((r for r in admin_data.list_dict(token)
                         if r["id"] == item_id), None)
    return _render(request, "admin/data.html", user=user, active="data",
                   title="数据字典 / 导入导出", rows=rows, dict_type=dict_type,
                   sel_item=sel_item, whats=WHATS, msg=msg, err=err)


@app.post("/admin/data/dict/save")
async def admin_data_dict_save(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    iid = str(form.get("item_id") or "").strip()
    try:
        new_id = admin_data.save_dict_item(
            get_current_token(request), int(iid) if iid else None,
            form.get("dict_type"), form.get("code"), form.get("label"),
            form.get("sort_order") or 0, _form_bool(form, "enabled"))
        return _qredirect("/admin/data", msg=f"已保存字典项 #{new_id}",
                          anchor="dict-form")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/data", err=str(e), anchor="dict-form")


@app.post("/admin/data/dict/toggle")
def admin_data_dict_toggle(request: Request, item_id: int = Form(...),
                           enabled: str = Form("1")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_data.set_dict_enabled(get_current_token(request), item_id,
                                    enabled == "1")
        return _qredirect("/admin/data", msg="字典项状态已更新", anchor="dict")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/data", err=str(e), anchor="dict")


@app.post("/admin/data/dict/delete")
def admin_data_dict_delete(request: Request, item_id: int = Form(...)):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        admin_data.delete_dict_item(get_current_token(request), item_id)
        return _qredirect("/admin/data", msg="字典项已删除", anchor="dict")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/data", err=str(e), anchor="dict")


@app.post("/admin/data/export")
def admin_data_export(request: Request, what: str = Form(...),
                      format: str = Form("json")):
    user, resp = _page_admin(request)
    if resp:
        return resp
    try:
        path = admin_data.export_file(get_current_token(request), what, format)
        return FileResponse(path, filename=os.path.basename(path),
                            media_type="application/octet-stream")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/data", err=f"导出失败:{e}", anchor="export")


@app.post("/admin/data/import")
async def admin_data_import(request: Request):
    user, resp = _page_admin(request)
    if resp:
        return resp
    form = await request.form()
    what = str(form.get("what") or "")
    dry_run = "1" in [str(x) for x in form.getlist("dry_run")]
    file = form.get("file")
    if file is None or not getattr(file, "filename", ""):
        return _qredirect("/admin/data", err="请选择要导入的 .json / .csv 文件",
                          anchor="import")
    data = await file.read()
    tmpdir, path = _save_named_upload(file.filename, data)
    try:
        s = admin_data.import_file(get_current_token(request), what, path,
                                   dry_run=dry_run)
        tag = "预览(dry-run,未落库)" if dry_run else "已导入"
        return _qredirect(
            "/admin/data",
            msg=f"{tag}:新增 {s['added']} / 更新 {s['updated']} / 跳过 {s['skipped']}",
            anchor="import")
    except Exception as e:  # noqa: BLE001
        return _qredirect("/admin/data", err=f"导入失败(已回滚):{e}", anchor="import")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
