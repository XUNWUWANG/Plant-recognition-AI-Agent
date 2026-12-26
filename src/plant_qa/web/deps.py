"""Cookie 会话解析与权限辅助(CR-025)。"""

from urllib.parse import quote

from fastapi.responses import RedirectResponse

from ..auth import service as auth_service

SESSION_COOKIE = "session"
SESSION_MAX_AGE = 28800  # 8 小时
SESSION_COOKIE_KWARGS = dict(
    key=SESSION_COOKIE, httponly=True, samesite="lax", path="/",
    max_age=SESSION_MAX_AGE)


def get_current_user(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return auth_service.get_user_by_token(token)


def get_current_token(request):
    return request.cookies.get(SESSION_COOKIE)


def set_session_cookie(response, token):
    response.set_cookie(value=token, **SESSION_COOKIE_KWARGS)
    return response


def clear_session_cookie(response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


def safe_next(next_url, default="/"):
    """仅允许站内路径,避免开放重定向。"""
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return default


def _redirect_to_login(request, prefix):
    nxt = request.url.path
    if request.url.query:
        nxt += "?" + request.url.query
    return RedirectResponse(f"{prefix}?next={quote(nxt, safe='/?=&')}", status_code=302)


def login_redirect(request):
    """用户端未登录:跳 /login?next=...(CR-028)。"""
    return _redirect_to_login(request, "/login")


def admin_login_redirect(request):
    """管理端未登录:跳 /admin/login?next=...(CR-028)。"""
    return _redirect_to_login(request, "/admin/login")
