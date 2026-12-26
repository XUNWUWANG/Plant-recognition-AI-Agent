"""数据字典与导入导出服务(CR-024),从 plant/pages/admin_data.py 抽出。"""

import os


from ..auth import service as auth_service
from ..db.connection import db_path as resolve_db_path, query_all, query_one, transaction
from ..retrieval import settings as st
from .._script_loader import load_script

export_mod = load_script("export_data")
import_mod = load_script("import_data")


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
