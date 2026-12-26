"""站内消息与系统公告页面(CR-023):用户端消息/公告,管理端公告与发消息。"""

import gradio as gr

from auth import service as auth_service
from db import messages as msg_db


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


# ---------- 页面 ----------

def _ann_rows(anns):
    return [[a["id"], a["title"], a["body"], "已发布" if a["published"] else "未发布",
             a["created_at"] or ""] for a in anns]


def _msg_rows(msgs):
    return [[m["id"], m["title"], m["body"], m["kind"],
             "已读" if m["is_read"] else "未读", m["created_at"] or ""] for m in msgs]


def build_user_tab(session):
    refresh_btn = gr.Button("刷新消息与公告", size="sm")
    unread_md = gr.Markdown("")
    ann_table = gr.Dataframe(
        headers=["ID", "公告标题", "内容", "状态", "发布时间"], interactive=False)
    msg_table = gr.Dataframe(
        headers=["ID", "标题", "内容", "类型", "状态", "时间"], interactive=False)
    with gr.Row():
        msg_id = gr.Number(label="消息 ID", precision=0)
        read_btn = gr.Button("标记已读", size="sm")
    msg_msg = gr.Markdown("")

    def _refresh(token):
        try:
            anns = user_announcements(token)
            msgs, unread = user_messages(token)
            return _ann_rows(anns), _msg_rows(msgs), f"未读消息:{unread} 条"
        except Exception as e:  # noqa: BLE001
            return [], [], f"失败:{e}"

    def _read(token, mid):
        try:
            if not mid:
                return [], "请填写消息 ID"
            user_mark_read(token, int(mid))
            msgs, unread = user_messages(token)
            return _msg_rows(msgs), f"已标记已读;未读消息:{unread} 条"
        except Exception as e:  # noqa: BLE001
            msgs, _ = user_messages(token) if token else ([], 0)
            return _msg_rows(msgs), f"失败:{e}"

    refresh_btn.click(_refresh, [session], [ann_table, msg_table, unread_md])
    read_btn.click(_read, [session, msg_id], [msg_table, msg_msg])


def build_admin_tab(session):
    with gr.Tabs():
        with gr.Tab("公告管理"):
            ann_table = gr.Dataframe(
                headers=["ID", "标题", "内容", "状态", "创建时间"], interactive=False)
            ann_id = gr.Number(label="公告 ID(编辑/删除时填)", precision=0)
            ann_title = gr.Textbox(label="标题")
            ann_body = gr.Textbox(label="正文", lines=3)
            ann_pub = gr.Checkbox(value=True, label="发布")
            with gr.Row():
                save_btn = gr.Button("保存公告", variant="primary")
                pub_btn = gr.Button("发布选中公告")
                unpub_btn = gr.Button("取消发布")
                del_btn = gr.Button("删除公告")
            ann_msg = gr.Markdown("")
            refresh_ann = gr.Button("刷新公告", size="sm")

            def _ann_refresh(token):
                try:
                    return _ann_rows(admin_list_announcements(token))
                except Exception:  # noqa: BLE001
                    return []

            def _ann_save(token, aid, title, body, pub):
                try:
                    ann_id_ = admin_save_announcement(token, aid, title, body, pub)
                    return _ann_rows(admin_list_announcements(token)), f"已保存公告 #{ann_id_}"
                except Exception as e:  # noqa: BLE001
                    return _ann_rows(admin_list_announcements(token)), f"失败:{e}"

            def _ann_pub(token, aid, flag):
                try:
                    if not aid:
                        return _ann_rows(admin_list_announcements(token)), "请填写公告 ID"
                    admin_set_published(token, int(aid), flag)
                    return _ann_rows(admin_list_announcements(token)), "已更新发布状态"
                except Exception as e:  # noqa: BLE001
                    return _ann_rows(admin_list_announcements(token)), f"失败:{e}"

            def _ann_del(token, aid):
                try:
                    if not aid:
                        return _ann_rows(admin_list_announcements(token)), "请填写公告 ID"
                    admin_delete_announcement(token, int(aid))
                    return _ann_rows(admin_list_announcements(token)), "已删除"
                except Exception as e:  # noqa: BLE001
                    return _ann_rows(admin_list_announcements(token)), f"失败:{e}"

            refresh_ann.click(_ann_refresh, [session], [ann_table])
            save_btn.click(_ann_save, [session, ann_id, ann_title, ann_body, ann_pub],
                           [ann_table, ann_msg])
            pub_btn.click(lambda t, a: _ann_pub(t, a, True), [session, ann_id],
                          [ann_table, ann_msg])
            unpub_btn.click(lambda t, a: _ann_pub(t, a, False), [session, ann_id],
                            [ann_table, ann_msg])
            del_btn.click(_ann_del, [session, ann_id], [ann_table, ann_msg])

        with gr.Tab("发送站内消息"):
            users = [u for u in auth_service.list_users() if u.get("is_active")]
            user_dd = gr.Dropdown(
                choices=[(f"{u['id']} · {u['username']}({u['role']})", u["id"])
                         for u in users], label="选择用户")
            m_title = gr.Textbox(label="标题")
            m_body = gr.Textbox(label="正文", lines=3)
            m_kind = gr.Dropdown(msg_db.MESSAGE_KINDS, value="system", label="类型")
            send_btn = gr.Button("发送消息", variant="primary")
            send_msg = gr.Markdown("")

            def _send(token, uid, title, body, kind):
                try:
                    if not uid:
                        return "请选择用户"
                    mid = admin_send_message(token, int(uid), title, body, kind)
                    return f"已发送消息 #{mid}"
                except Exception as e:  # noqa: BLE001
                    return f"失败:{e}"

            send_btn.click(_send, [session, user_dd, m_title, m_body, m_kind],
                           [send_msg])
