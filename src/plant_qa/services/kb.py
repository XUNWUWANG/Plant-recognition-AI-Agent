"""知识库管理服务(CR-022),从 plant/pages/admin_kb.py 抽出。"""

import os


from ..auth import service as auth
from ..db.connection import db_path as resolve_db_path, query_all, query_one, transaction
from ..retrieval import rag, settings as st
from .._script_loader import load_script

export_mod = load_script("export_chunks")
import_mod = load_script("import_kb_doc")


def _admin(token, db_path=None):
    return auth.require_admin(token, db_path=db_path)


def list_docs(token, db_path=None):
    _admin(token, db_path)
    return query_all(
        "SELECT d.id, d.filename, d.title, d.status, "
        "(SELECT COUNT(*) FROM knowledge_chunk c WHERE c.doc_id=d.id) AS chunks, "
        "(SELECT COUNT(*) FROM knowledge_chunk c WHERE c.doc_id=d.id AND c.is_enabled=1) "
        "AS enabled_chunks, d.created_at, d.updated_at "
        "FROM knowledge_doc d ORDER BY d.id DESC", path=db_path)


def list_chunks(token, doc_id=None, db_path=None):
    _admin(token, db_path)
    sql = ("SELECT c.chunk_id, c.section, c.text, c.source, c.doc_id, c.is_enabled, "
           "p.name AS plant FROM knowledge_chunk c JOIN plant p ON p.id=c.plant_id ")
    params = []
    if doc_id not in (None, ""):
        sql += "WHERE c.doc_id=? "
        params.append(doc_id)
    sql += "ORDER BY c.chunk_id"
    return query_all(sql, tuple(params), path=db_path)


def import_doc(token, file_path, title=None, db_path=None):
    """上传并导入 txt/md 文档;返回 {doc_id, chunks, created}。"""
    user = _admin(token, db_path)
    if not file_path or not os.path.exists(file_path):
        raise ValueError("请先上传 txt 或 md 文档")
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in import_mod.ALLOWED_EXT:
        raise ValueError("仅支持 .txt / .md 文档")
    with open(file_path, encoding="utf-8") as f:
        content = f.read()
    return import_mod.import_document(
        db_path or resolve_db_path(), os.path.basename(file_path), content,
        title=title, imported_by=user["id"])


def set_doc_status(token, doc_id, status, db_path=None):
    _admin(token, db_path)
    if status not in ("enabled", "disabled"):
        raise ValueError("状态只能是 enabled 或 disabled")
    with transaction(db_path) as conn:
        conn.execute("UPDATE knowledge_doc SET status=?, updated_at=? WHERE id=?",
                     (status, import_mod._now(), doc_id))
    return True


def update_chunk(token, chunk_id, text=None, enabled=None, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        row = conn.execute("SELECT chunk_id FROM knowledge_chunk WHERE chunk_id=?",
                           (chunk_id,)).fetchone()
        if not row:
            raise ValueError("片段不存在")
        if text is not None:
            if not text.strip():
                raise ValueError("片段正文不能为空")
            conn.execute("UPDATE knowledge_chunk SET text=?, updated_at=? WHERE chunk_id=?",
                         (text.strip(), import_mod._now(), chunk_id))
        if enabled is not None:
            conn.execute("UPDATE knowledge_chunk SET is_enabled=? WHERE chunk_id=?",
                         (int(bool(enabled)), chunk_id))
    return True


def rebuild_index(token, db_path=None, out_path=None):
    """DB → chunks.json → 重载检索索引;失败恢复旧 chunks.json 并抛错。"""
    _admin(token, db_path)
    db = db_path or resolve_db_path()
    out = out_path or st.CHUNKS_CACHE
    backup = None
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            backup = f.read()
    try:
        n = export_mod.export_chunks(db_path=db, out_path=out)
        rag.reload(rebuild=True)
        return n
    except Exception:
        if backup is not None:
            with open(out, "w", encoding="utf-8") as f:
                f.write(backup)
        rag.reload(rebuild=False)
        raise


def stats(token, db_path=None):
    _admin(token, db_path)
    row = query_one(
        "SELECT COUNT(*) AS total, SUM(is_enabled) AS enabled FROM knowledge_chunk",
        path=db_path)
    rag_n = len(rag.get_chunks())
    return {"db_total": row["total"] if row else 0,
            "db_enabled": row["enabled"] if row and row["enabled"] is not None else 0,
            "rag_chunks": rag_n}
