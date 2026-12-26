"""FastAPI 应用:路由注册、模板与静态资源挂载(CR-025)。

阶段一:登录 + 用户端 7 页(/login / /qa /diagnosis /history /messages /account)
与用户端 JSON API。
"""

import os
import tempfile
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import auth.service as auth_service
from db import ensure_db
from db import messages as msg_db
from db import qa as qa_db
from db.connection import query_one
from plant import orchestrator
from plant.pages.diagnosis import format_result, recent_records, save_diagnosis
from vision.diagnosis import diagnose_plant

from .deps import (clear_session_cookie, get_current_token, get_current_user,
                   login_redirect, safe_next, set_session_cookie)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

ensure_db()

app = FastAPI(title="植物识别与养护问答助手")
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")),
          name="static")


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
    user = get_current_user(request)
    if not user:
        return None, login_redirect(request)
    return user, None


def _page_admin(request):
    """阶段二使用:页面需 admin;未登录跳转,普通用户 403。"""
    user, resp = _page_user(request)
    if resp:
        return None, resp
    if user.get("role") != "admin":
        return None, _render(request, "403.html", status_code=403, user=user,
                             title="无权限")
    return user, None


def _api_user(request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def _api_admin(request):
    user = _api_user(request)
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


# ---------- 登录 / 登出 ----------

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
    token = auth_service.login(username.strip(), password)
    if not token:
        return _render(request, "login.html", status_code=400,
                       next=safe_next(next), error="用户名或密码错误", username=username,
                       title="登录")
    user = auth_service.get_user_by_token(token)
    target = safe_next(next)
    if target == "/":
        target = _landing(user)
    resp = RedirectResponse(target, status_code=302)
    return set_session_cookie(resp, token)


@app.get("/logout")
def logout_get(request: Request):
    auth_service.logout(get_current_token(request))
    resp = RedirectResponse("/login", status_code=302)
    return clear_session_cookie(resp)


class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def api_login(data: LoginIn):
    token = auth_service.login(data.username.strip(), data.password)
    if not token:
        return JSONResponse({"ok": False, "error": "用户名或密码错误"}, status_code=401)
    user = auth_service.get_user_by_token(token)
    resp = JSONResponse({"ok": True, "user": user, "landing": _landing(user)})
    return set_session_cookie(resp, token)


@app.post("/api/logout")
def api_logout(request: Request):
    auth_service.logout(get_current_token(request))
    resp = JSONResponse({"ok": True})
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
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    return {"ok": True}
