"""站内消息与公告服务(CR-023),从 plant/pages/messages.py 抽出。"""


from ..auth import service as auth_service
from ..db import messages as msg_db


def _login(token, db_path=None):
    return auth_service.require_login(token, db_path=db_path)


def _admin(token, db_path=None):
    return auth_service.require_admin(token, db_path=db_path)


# ---------- 业务函数(可在测试中直接调用) ----------

def user_messages(token, db_path=None):
    user = _login(token, db_path)
    return msg_db.list_messages(user["id"], db_path=db_path), \
        msg_db.unread_count(user["id"], db_path=db_path)


def user_mark_read(token, message_id, db_path=None):
    user = _login(token, db_path)
    msg_db.mark_read(int(message_id), user["id"], db_path=db_path)
    return True


def user_announcements(token, db_path=None):
    _login(token, db_path)
    return msg_db.list_announcements(published_only=True, db_path=db_path)


def admin_send_message(token, user_id, title, body, kind="system", db_path=None):
    _admin(token, db_path)
    return msg_db.send_message(int(user_id), title, body, kind=kind, db_path=db_path)


def admin_list_announcements(token, db_path=None):
    _admin(token, db_path)
    return msg_db.list_announcements(published_only=False, db_path=db_path)


def admin_save_announcement(token, ann_id, title, body, published=True,
                            db_path=None):
    admin = _admin(token, db_path)
    return msg_db.save_announcement(
        ann_id=int(ann_id) if ann_id else None, title=title, body=body,
        published=published, created_by=admin["id"], db_path=db_path)


def admin_delete_announcement(token, ann_id, db_path=None):
    _admin(token, db_path)
    return msg_db.delete_announcement(int(ann_id), db_path=db_path)


def admin_set_published(token, ann_id, published, db_path=None):
    _admin(token, db_path)
    return msg_db.set_announcement_published(int(ann_id), published, db_path=db_path)
