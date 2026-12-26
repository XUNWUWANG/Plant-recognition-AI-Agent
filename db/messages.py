"""站内消息与系统公告的数据库操作(CR-023)。"""

from datetime import datetime

from .connection import execute, query_all, query_one, transaction

MESSAGE_KINDS = ["system", "review", "task", "reply"]


def _now():
    return datetime.now().isoformat(timespec="seconds")


def send_message(user_id, title, body, kind="system", db_path=None):
    title = (title or "").strip()
    body = (body or "").strip()
    if not title or not body:
        raise ValueError("标题和正文不能为空")
    if kind not in MESSAGE_KINDS:
        raise ValueError(f"kind 只能是 {MESSAGE_KINDS}")
    if not query_one("SELECT id FROM user WHERE id=?", (user_id,), path=db_path):
        raise ValueError("用户不存在")
    return execute(
        "INSERT INTO message(user_id, title, body, kind, is_read, created_at) "
        "VALUES (?,?,?,?,0,?)", (user_id, title, body, kind, _now()), path=db_path)


def list_messages(user_id, limit=100, db_path=None):
    return query_all(
        "SELECT id, user_id, title, body, kind, is_read, created_at, read_at "
        "FROM message WHERE user_id=? ORDER BY id DESC LIMIT ?",
        (user_id, limit), path=db_path)


def unread_count(user_id, db_path=None):
    row = query_one(
        "SELECT COUNT(*) AS n FROM message WHERE user_id=? AND is_read=0",
        (user_id,), path=db_path)
    return row["n"] if row else 0


def mark_read(message_id, user_id, db_path=None):
    """只能把自己的一条消息标记为已读。"""
    with transaction(db_path) as conn:
        cur = conn.execute(
            "UPDATE message SET is_read=1, read_at=? "
            "WHERE id=? AND user_id=? AND is_read=0",
            (_now(), message_id, user_id))
        if cur.rowcount == 0:
            own = conn.execute(
                "SELECT id FROM message WHERE id=? AND user_id=?",
                (message_id, user_id)).fetchone()
            if not own:
                raise ValueError("消息不存在或无权操作")
    return True


# ---------- 系统公告 ----------

def list_announcements(published_only=True, limit=None, db_path=None):
    sql = ("SELECT id, title, body, published, created_by, created_at, updated_at "
           "FROM announcement ")
    params = []
    if published_only:
        sql += "WHERE published=1 "
    sql += "ORDER BY id DESC"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return query_all(sql, tuple(params), path=db_path)


def latest_announcements(limit=3, db_path=None):
    return list_announcements(published_only=True, limit=limit, db_path=db_path)


def save_announcement(ann_id=None, title=None, body=None, published=1,
                      created_by=None, db_path=None):
    title = (title or "").strip()
    body = (body or "").strip()
    if not title or not body:
        raise ValueError("标题和正文不能为空")
    now = _now()
    with transaction(db_path) as conn:
        if ann_id:
            if not conn.execute("SELECT 1 FROM announcement WHERE id=?",
                                (ann_id,)).fetchone():
                raise ValueError("公告不存在")
            conn.execute(
                "UPDATE announcement SET title=?, body=?, published=?, updated_at=? "
                "WHERE id=?", (title, body, int(bool(published)), now, ann_id))
            return ann_id
        cur = conn.execute(
            "INSERT INTO announcement(title, body, published, created_by, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (title, body, int(bool(published)), created_by, now, now))
        return cur.lastrowid


def set_announcement_published(ann_id, published, db_path=None):
    with transaction(db_path) as conn:
        conn.execute("UPDATE announcement SET published=?, updated_at=? WHERE id=?",
                     (int(bool(published)), _now(), ann_id))
    return True


def delete_announcement(ann_id, db_path=None):
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM announcement WHERE id=?", (ann_id,))
    return True
