"""用户、登录会话与权限校验。

会话 token 保存在进程内存(单机单进程部署),服务重启后需重新登录。
"""

import secrets
from datetime import datetime

from auth import security
from db.connection import execute, query_all, query_one, transaction

# token -> user_id(进程内会话)
_SESSIONS = {}


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _public(row):
    if not row:
        return None
    return {k: row[k] for k in
            ("id", "username", "role", "display_name", "is_active",
             "created_at", "last_login_at") if k in row}


def create_user(username, password, role="user", display_name=None,
                db_path=None):
    username = (username or "").strip()
    if not username:
        raise ValueError("用户名不能为空")
    if role not in ("user", "admin"):
        raise ValueError("角色只能是 user 或 admin")
    if query_one("SELECT id FROM user WHERE username=?", (username,), path=db_path):
        raise ValueError("用户名已存在")
    return execute(
        "INSERT INTO user(username, password_hash, role, display_name, "
        "is_active, created_at) VALUES (?,?,?,?,1,?)",
        (username, security.hash_password(password), role, display_name, _now()),
        path=db_path)


def get_user(user_id, db_path=None):
    return _public(query_one("SELECT * FROM user WHERE id=?", (user_id,), path=db_path))


def list_users(db_path=None):
    rows = query_all("SELECT * FROM user ORDER BY id", path=db_path)
    return [_public(r) for r in rows]


def authenticate(username, password, db_path=None):
    row = query_one("SELECT * FROM user WHERE username=?", (username,), path=db_path)
    if not row or not row.get("is_active"):
        return None
    if not security.verify_password(password, row["password_hash"]):
        return None
    execute("UPDATE user SET last_login_at=? WHERE id=?", (_now(), row["id"]),
            path=db_path)
    return _public(row)


def login(username, password, db_path=None):
    """校验通过返回会话 token;失败返回 None。"""
    user = authenticate(username, password, db_path=db_path)
    if not user:
        return None
    token = secrets.token_urlsafe(24)
    _SESSIONS[token] = user["id"]
    return token


def logout(token):
    _SESSIONS.pop(token, None)


def get_user_by_token(token, db_path=None):
    if not token:
        return None
    uid = _SESSIONS.get(token)
    if uid is None:
        return None
    user = get_user(uid, db_path=db_path)
    if not user or not user.get("is_active"):
        return None
    return user


def require_login(token, db_path=None):
    user = get_user_by_token(token, db_path=db_path)
    if not user:
        raise PermissionError("请先登录")
    return user


def require_admin(token, db_path=None):
    user = require_login(token, db_path=db_path)
    if user.get("role") != "admin":
        raise PermissionError("需要管理员权限")
    return user


def change_password(user_id, old_password, new_password, db_path=None):
    row = query_one("SELECT * FROM user WHERE id=?", (user_id,), path=db_path)
    if not row or not security.verify_password(old_password, row["password_hash"]):
        raise ValueError("原密码不正确")
    if not new_password:
        raise ValueError("新密码不能为空")
    execute("UPDATE user SET password_hash=? WHERE id=?",
            (security.hash_password(new_password), user_id), path=db_path)
    return True


def ensure_admin(db_path=None, password=None, verbose=True):
    """没有管理员时创建 admin 账号;返回 (username, password) 或 None。"""
    row = query_one("SELECT id FROM user WHERE role='admin' LIMIT 1", path=db_path)
    if row:
        return None
    pwd = password or security.generate_password()
    create_user("admin", pwd, role="admin", display_name="管理员", db_path=db_path)
    if verbose:
        print("已创建初始管理员账号:admin")
        print(f"初始密码:{pwd}  (请登录后立即修改)")
    return "admin", pwd
