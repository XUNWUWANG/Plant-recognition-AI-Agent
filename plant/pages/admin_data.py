"""管理端·数据字典与导入导出(CR-024),仅 admin 可用。"""

import os

import gradio as gr

from auth import service as auth_service
from db.connection import db_path as resolve_db_path, query_all, query_one, transaction
from retrieval import settings as st
from scripts import export_data as export_mod
from scripts import import_data as import_mod


def _admin(token, db_path=None):
    return auth_service.require_admin(token, db_path=db_path)


def list_dict(token, dict_type=None, db_path=None):
    _admin(token, db_path)
    sql = ("SELECT id, dict_type, code, label, sort_order, enabled FROM dict_item ")
    params = []
    if dict_type:
        sql += "WHERE dict_type=? "
        params.append(dict_type)
    sql += "ORDER BY dict_type, sort_order, id"
    return query_all(sql, tuple(params), path=db_path)


def save_dict_item(token, item_id=None, dict_type=None, code=None, label=None,
                   sort_order=0, enabled=1, db_path=None):
    _admin(token, db_path)
    dict_type = (dict_type or "").strip()
    code = (code or "").strip()
    label = (label or "").strip()
    if not dict_type or not code or not label:
        raise ValueError("dict_type / code / label 不能为空")
    with transaction(db_path) as conn:
        if item_id:
            if not conn.execute("SELECT 1 FROM dict_item WHERE id=?",
                                (item_id,)).fetchone():
                raise ValueError("字典项不存在")
            conn.execute(
                "UPDATE dict_item SET dict_type=?, code=?, label=?, sort_order=?, "
                "enabled=? WHERE id=?",
                (dict_type, code, label, int(sort_order or 0), int(bool(enabled)),
                 item_id))
            return item_id
        try:
            cur = conn.execute(
                "INSERT INTO dict_item(dict_type, code, label, sort_order, enabled) "
                "VALUES (?,?,?,?,?)",
                (dict_type, code, label, int(sort_order or 0), int(bool(enabled))))
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"字典项已存在或写入失败:{e}")
        return cur.lastrowid


def set_dict_enabled(token, item_id, enabled, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("UPDATE dict_item SET enabled=? WHERE id=?",
                     (int(bool(enabled)), item_id))
    return True


def delete_dict_item(token, item_id, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM dict_item WHERE id=?", (item_id,))
    return True


def export_file(token, what, fmt, out_path=None, db_path=None):
    _admin(token, db_path)
    out = out_path or os.path.join(st.BASE_DIR, "data", "exports", f"{what}.{fmt}")
    return export_mod.export_data(what, fmt, out, db_path=db_path or resolve_db_path())


def import_file(token, what, file_path, dry_run=False, db_path=None):
    _admin(token, db_path)
    if not file_path or not os.path.exists(file_path):
        raise ValueError("请先上传 .json 或 .csv 文件")
    return import_mod.import_data(what, file_path, dry_run=dry_run,
                                  db_path=db_path or resolve_db_path())


def _dict_rows(rows):
    return [[r["id"], r["dict_type"], r["code"], r["label"], r["sort_order"],
             "启用" if r["enabled"] else "停用"] for r in rows]


def build(session):
    with gr.Tabs():
        with gr.Tab("数据字典"):
            type_filter = gr.Textbox(label="按 dict_type 筛选(可空)")
            refresh_btn = gr.Button("刷新字典", size="sm")
            table = gr.Dataframe(
                headers=["ID", "dict_type", "code", "label", "排序", "状态"],
                interactive=False)
            item_id = gr.Number(label="字典项 ID(编辑时填)", precision=0)
            with gr.Row():
                d_type = gr.Textbox(label="dict_type")
                d_code = gr.Textbox(label="code")
                d_label = gr.Textbox(label="label")
                d_sort = gr.Number(label="排序", value=0, precision=0)
            d_enabled = gr.Checkbox(value=True, label="启用")
            with gr.Row():
                save_btn = gr.Button("保存字典项", variant="primary")
                enable_btn = gr.Button("启用")
                disable_btn = gr.Button("停用")
                del_btn = gr.Button("删除")
            dict_msg = gr.Markdown("")

            def _refresh(token, dtype):
                try:
                    return _dict_rows(list_dict(token, dtype or None)), "已刷新"
                except Exception as e:  # noqa: BLE001
                    return [], f"失败:{e}"

            def _save(token, iid, dtype, code, label, sort, enabled):
                try:
                    new_id = save_dict_item(token, int(iid) if iid else None,
                                            dtype, code, label, sort or 0, enabled)
                    return _dict_rows(list_dict(token)), f"已保存 #{new_id}"
                except Exception as e:  # noqa: BLE001
                    return _dict_rows(list_dict(token)), f"失败:{e}"

            def _toggle(token, iid, flag):
                try:
                    if not iid:
                        return _dict_rows(list_dict(token)), "请填写字典项 ID"
                    set_dict_enabled(token, int(iid), flag)
                    return _dict_rows(list_dict(token)), "已更新状态"
                except Exception as e:  # noqa: BLE001
                    return _dict_rows(list_dict(token)), f"失败:{e}"

            def _delete(token, iid):
                try:
                    if not iid:
                        return _dict_rows(list_dict(token)), "请填写字典项 ID"
                    delete_dict_item(token, int(iid))
                    return _dict_rows(list_dict(token)), "已删除"
                except Exception as e:  # noqa: BLE001
                    return _dict_rows(list_dict(token)), f"失败:{e}"

            refresh_btn.click(_refresh, [session, type_filter], [table, dict_msg])
            save_btn.click(_save,
                           [session, item_id, d_type, d_code, d_label, d_sort, d_enabled],
                           [table, dict_msg])
            enable_btn.click(lambda t, i: _toggle(t, i, True), [session, item_id],
                             [table, dict_msg])
            disable_btn.click(lambda t, i: _toggle(t, i, False), [session, item_id],
                              [table, dict_msg])
            del_btn.click(_delete, [session, item_id], [table, dict_msg])

        with gr.Tab("导入导出"):
            gr.Markdown("### 导出")
            with gr.Row():
                ex_what = gr.Dropdown(export_mod.WHATS, value="plants", label="导出类型")
                ex_fmt = gr.Dropdown(["json", "csv"], value="json", label="格式")
                export_btn = gr.Button("导出并生成下载文件", variant="primary")
            export_msg = gr.Markdown("")
            export_file_out = gr.File(label="下载导出文件", interactive=False)

            gr.Markdown("### 导入(先预览 dry-run,再确认导入)")
            with gr.Row():
                im_what = gr.Dropdown(import_mod.WHATS, value="plants", label="导入类型")
                upload = gr.File(label="上传 .json / .csv", file_types=[".json", ".csv"],
                                 type="filepath")
            with gr.Row():
                dry_btn = gr.Button("预览(dry-run)")
                import_btn = gr.Button("确认导入", variant="primary")
            import_msg = gr.Markdown("")

            def _export(token, what, fmt):
                try:
                    path = export_file(token, what, fmt)
                    return f"已导出:{path}", path
                except Exception as e:  # noqa: BLE001
                    return f"导出失败:{e}", None

            def _import(token, what, path, dry):
                try:
                    s = import_file(token, what, path, dry_run=dry)
                    tag = "预览(dry-run,未落库)" if dry else "已导入"
                    return (f"{tag}:新增 {s['added']} / 更新 {s['updated']} / 跳过 {s['skipped']}")
                except Exception as e:  # noqa: BLE001
                    return f"导入失败(已回滚):{e}"

            export_btn.click(_export, [session, ex_what, ex_fmt],
                             [export_msg, export_file_out])
            dry_btn.click(lambda t, w, p: _import(t, w, p, True),
                          [session, im_what, upload], [import_msg])
            import_btn.click(lambda t, w, p: _import(t, w, p, False),
                             [session, im_what, upload], [import_msg])
