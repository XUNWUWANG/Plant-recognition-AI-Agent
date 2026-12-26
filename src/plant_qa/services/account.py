"""账号与问答服务:从 plant/ui.py 抽出的等价逻辑(CR-025 阶段三)。

保留原函数名与签名(login_fn/logout_fn/change_password_fn/run_qa/
submit_feedback/history_rows),便于既有测试与调用方迁移。
"""

from ..auth import service as auth_service
from ..db import qa as qa_db
from . import orchestrator

_ROUTE = {"大模型识别": "api", "本地模型识别": "local"}


def _user(token, db_path=None):
    return auth_service.get_user_by_token(token, db_path=db_path) if token else None


def login_fn(username, password, db_path=None):
    token = auth_service.login(username, password, db_path=db_path)
    if not token:
        return None, "登录失败:用户名或密码错误", "未登录"
    user = auth_service.get_user_by_token(token, db_path=db_path)
    label = f"当前用户:{user['username']}({user['role']})"
    return token, f"登录成功,欢迎 {user['display_name'] or user['username']}", label


def logout_fn(token):
    auth_service.logout(token)
    return None, "已退出登录", "未登录"


def admin_visibility(token):
    user = _user(token)
    return bool(user and user.get("role") == "admin")


def change_password_fn(token, old_password, new_password, db_path=None):
    user = _user(token, db_path)
    if not user:
        return "请先登录。"
    try:
        auth_service.change_password(user["id"], old_password, new_password,
                                     db_path=db_path)
        auth_service.logout_other_sessions(user["id"], token)
    except Exception as e:  # noqa: BLE001
        return f"修改失败: {e}"
    return "密码已修改。"


def run_qa(img, route_label, question, token=None, db_path=None):
    """问答:必须已登录;返回 (Markdown, qa_id)。"""
    user = _user(token, db_path)
    if not user:
        return "请先登录后再提问。", None
    route = _ROUTE.get(route_label, "api")
    try:
        md = orchestrator.agent_handle(img, route, question,
                                       user_id=user["id"], db_path=db_path)
        qa_id = qa_db.latest_qa_id(user["id"], db_path=db_path)
        return md, qa_id
    except Exception as e:  # noqa: BLE001
        return f"出错了: {e}", None


def run(img, route_label, question, token=None, db_path=None):
    """兼容旧调用:只返回 Markdown 文本。"""
    return run_qa(img, route_label, question, token, db_path)[0]


def submit_feedback(token, qa_id, rating, comment, db_path=None):
    user = _user(token, db_path)
    if not user:
        return "请先登录后再提交反馈。"
    if not qa_id:
        return "还没有可评价的回答,请先提问。"
    try:
        qa_db.add_feedback(int(qa_id), user["id"], rating, comment,
                           db_path=db_path)
    except Exception as e:  # noqa: BLE001
        return f"反馈失败: {e}"
    return "反馈已提交,谢谢!"


def history_rows(token, db_path=None):
    user = _user(token, db_path)
    if not user:
        return [], "请先登录查看历史记录。"
    rows = qa_db.list_history(user_id=user["id"],
                              is_admin=(user["role"] == "admin"),
                              db_path=db_path)
    data = [[r["id"], r.get("username") or "", r.get("question") or "",
             r.get("recognized_plant") or "", r.get("route") or "",
             r.get("created_at") or "",
             r["rating"] if r.get("rating") is not None else "",
             r.get("comment") or ""] for r in rows]
    scope = "管理员可见全部" if user["role"] == "admin" else "仅本人"
    return data, f"共 {len(rows)} 条记录({scope})"
