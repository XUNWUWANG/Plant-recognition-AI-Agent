"""用户、登录会话与权限校验。

会话 token 保存在进程内存(单机单进程部署),服务重启后需重新登录。
"""

import re
import secrets
from datetime import datetime

from . import security
from ..db.connection import execute, query_all, query_one, transaction

# token -> user_id(进程内会话)
_SESSIONS = {}

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
PASSWORD_MIN_LEN = 6


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _public(row):
    if not row:
        return None
    return {k: row[k] for k in
            ("id", "username", "role", "display_name", "is_active",
             "created_at", "last_login_at") if k in row}


def _validate_username(username):
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise ValueError("用户名需为 3-20 位字母、数字或下划线")
    return username


def _validate_password(password):
    if not password or len(password) < PASSWORD_MIN_LEN:
        raise ValueError(f"密码至少 {PASSWORD_MIN_LEN} 位")
    return password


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


def has_users(db_path=None):
    """是否已存在任意用户(/setup 首次设置判断用)。"""
    return query_one("SELECT id FROM user LIMIT 1", path=db_path) is not None


def register(username, password, display_name=None, db_path=None):
    """开放注册:角色固定 user;校验用户名格式、密码长度与唯一性。"""
    username = _validate_username(username)
    _validate_password(password)
    display_name = (display_name or "").strip() or None
    if query_one("SELECT id FROM user WHERE username=?", (username,), path=db_path):
        raise ValueError("用户名已存在")
    return create_user(username, password, role="user",
                       display_name=display_name, db_path=db_path)


def admin_create_user(username, password, role="user", display_name=None,
                      db_path=None):
    """管理员新建用户:与注册同一套校验,但可指定角色。"""
    username = _validate_username(username)
    _validate_password(password)
    if role not in ("user", "admin"):
        raise ValueError("角色只能是 user 或 admin")
    display_name = (display_name or "").strip() or None
    if query_one("SELECT id FROM user WHERE username=?", (username,), path=db_path):
        raise ValueError("用户名已存在")
    return create_user(username, password, role=role,
                       display_name=display_name, db_path=db_path)


def setup_admin(username, password, display_name=None, db_path=None):
    """首次设置:仅当系统没有任何用户时创建第一个管理员(CR-027)。"""
    if has_users(db_path):
        raise ValueError("系统已初始化,不能重复设置管理员")
    username = _validate_username(username)
    _validate_password(password)
    display_name = (display_name or "").strip() or "管理员"
    return create_user(username, password, role="admin",
                       display_name=display_name, db_path=db_path)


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


def login_role(username, password, role, db_path=None):
    """按端登录(CR-028):role 为 user/admin。

    返回 (token, error):成功 (token, None);失败 (None, "invalid") 表示用户名/密码错误,
    (None, "role_mismatch") 表示账号存在但角色不属于该登录入口。角色不符不写会话。
    """
    username = (username or "").strip()
    row = query_one("SELECT * FROM user WHERE username=?", (username,), path=db_path)
    if not row or not row.get("is_active"):
        return None, "invalid"
    if not security.verify_password(password, row["password_hash"]):
        return None, "invalid"
    if row["role"] != role:
        return None, "role_mismatch"
    execute("UPDATE user SET last_login_at=? WHERE id=?", (_now(), row["id"]),
            path=db_path)
    token = secrets.token_urlsafe(24)
    _SESSIONS[token] = row["id"]
    return token, None


def logout(token):
    _SESSIONS.pop(token, None)


def logout_user(user_id):
    """让指定用户的全部会话失效(禁用/重置密码时调用)。"""
    tokens = [t for t, uid in _SESSIONS.items() if uid == user_id]
    for t in tokens:
        _SESSIONS.pop(t, None)
    return len(tokens)


def logout_other_sessions(user_id, keep_token):
    """保留当前会话,踢掉该用户的其他会话(本人改密码时调用)。"""
    tokens = [t for t, uid in _SESSIONS.items()
              if uid == user_id and t != keep_token]
    for t in tokens:
        _SESSIONS.pop(t, None)
    return len(tokens)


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
    _validate_password(new_password)
    execute("UPDATE user SET password_hash=? WHERE id=?",
            (security.hash_password(new_password), user_id), path=db_path)
    return True


def set_password(user_id, new_password, db_path=None):
    """管理员重置密码(无需原密码);该用户全部会话立即失效。返回用户名。"""
    row = query_one("SELECT id, username FROM user WHERE id=?", (user_id,), path=db_path)
    if not row:
        raise ValueError("用户不存在")
    _validate_password(new_password)
    execute("UPDATE user SET password_hash=? WHERE id=?",
            (security.hash_password(new_password), user_id), path=db_path)
    logout_user(user_id)
    return row["username"]


def _other_active_admins(user_id, db_path=None):
    row = query_one(
        "SELECT COUNT(*) AS n FROM user WHERE role='admin' AND is_active=1 AND id<>?",
        (user_id,), path=db_path)
    return row["n"]


def set_active(user_id, active, operator_id=None, db_path=None):
    """启用/禁用用户;不能禁用自己或最后一个启用的管理员;禁用时踢掉其会话。"""
    row = query_one("SELECT * FROM user WHERE id=?", (user_id,), path=db_path)
    if not row:
        raise ValueError("用户不存在")
    active = bool(active)
    if not active and operator_id is not None and int(user_id) == int(operator_id):
        raise ValueError("不能禁用自己的账号")
    if not active and row["role"] == "admin" and row.get("is_active"):
        if _other_active_admins(user_id, db_path) == 0:
            raise ValueError("至少保留一个启用的管理员")
    execute("UPDATE user SET is_active=? WHERE id=?",
            (1 if active else 0, user_id), path=db_path)
    if not active:
        logout_user(user_id)
    return True


def set_role(user_id, role, operator_id=None, db_path=None):
    """修改角色;不能改自己的角色,不能降级最后一个启用的管理员。"""
    if role not in ("user", "admin"):
        raise ValueError("角色只能是 user 或 admin")
    row = query_one("SELECT * FROM user WHERE id=?", (user_id,), path=db_path)
    if not row:
        raise ValueError("用户不存在")
    if operator_id is not None and int(user_id) == int(operator_id):
        raise ValueError("不能修改自己的角色")
    if row["role"] == "admin" and role != "admin" and row.get("is_active"):
        if _other_active_admins(user_id, db_path) == 0:
            raise ValueError("至少保留一个启用的管理员")
    execute("UPDATE user SET role=? WHERE id=?", (role, user_id), path=db_path)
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
