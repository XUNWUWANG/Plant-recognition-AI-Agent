"""管理端·知识文档/切片管理与索引重建(CR-022),仅 admin 可用。"""

import os

import gradio as gr

from auth import service as auth
from db.connection import db_path as resolve_db_path, query_all, query_one, transaction
from retrieval import rag, settings as st
from scripts import export_chunks as export_mod
from scripts import import_kb_doc as import_mod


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


# ---------- 页面 ----------

def _doc_rows(docs):
    return [[d["id"], d["filename"], d["title"] or "", d["status"], d["chunks"],
             d["enabled_chunks"], d["created_at"] or ""] for d in docs]


def _chunk_rows(chunks):
    return [[c["chunk_id"], c["plant"], c["section"],
             "启用" if c["is_enabled"] else "停用", c["text"]] for c in chunks]


def build(session):
    upload = gr.File(label="上传知识文档(.txt / .md)", file_types=[".txt", ".md"],
                     type="filepath")
    import_btn = gr.Button("导入文档", variant="primary")
    kb_msg = gr.Markdown("")
    docs_table = gr.Dataframe(
        headers=["ID", "文件名", "标题", "状态", "片段数", "启用数", "导入时间"],
        interactive=False)
    with gr.Row():
        doc_dd = gr.Dropdown(choices=[], label="选择文档", value=None)
        doc_enable_btn = gr.Button("启用文档", size="sm")
        doc_disable_btn = gr.Button("停用文档", size="sm")
        refresh_btn = gr.Button("刷新", size="sm")
    chunks_table = gr.Dataframe(
        headers=["chunk_id", "植物", "小节", "状态", "正文"], interactive=False)
    chunk_dd = gr.Dropdown(choices=[], label="选择片段(chunk_id)", value=None)
    chunk_text = gr.Textbox(label="片段正文", lines=4)
    chunk_enabled = gr.Checkbox(value=True, label="启用该片段")
    with gr.Row():
        save_chunk_btn = gr.Button("保存片段", variant="primary")
        rebuild_btn = gr.Button("重建索引(导出 chunks.json + 重载)")
    kb_stats = gr.Markdown("")

    def _refresh(token):
        try:
            docs = list_docs(token)
            chunks = list_chunks(token)
            choices = [d["id"] for d in docs]
            cchoices = [c["chunk_id"] for c in chunks]
            st_ = stats(token)
            return (_doc_rows(docs), gr.update(choices=choices),
                    _chunk_rows(chunks), gr.update(choices=cchoices),
                    f"DB 片段 {st_['db_total']}(启用 {st_['db_enabled']}) / 内存索引 {st_['rag_chunks']}")
        except Exception as e:  # noqa: BLE001
            return [], gr.update(), [], gr.update(), f"失败:{e}"

    def _import(token, path):
        try:
            r = import_doc(token, path, None)
            docs = list_docs(token)
            st_ = stats(token)
            return (f"已导入文档 #{r['doc_id']}:片段 {r['chunks']}(新增 {r['created']});请点击“重建索引”生效",
                    _doc_rows(docs), gr.update(choices=[d["id"] for d in docs]),
                    f"DB 片段 {st_['db_total']}(启用 {st_['db_enabled']}) / 内存索引 {st_['rag_chunks']}")
        except Exception as e:  # noqa: BLE001
            return f"导入失败:{e}", [], gr.update(), ""

    def _doc_status(token, doc_id, status):
        try:
            if not doc_id:
                return _doc_rows(list_docs(token)), "请先选择文档"
            set_doc_status(token, doc_id, status)
            return _doc_rows(list_docs(token)), f"文档 #{doc_id} 已{'启用' if status == 'enabled' else '停用'};请重建索引生效"
        except Exception as e:  # noqa: BLE001
            return _doc_rows(list_docs(token)), f"失败:{e}"

    def _doc_select(token, doc_id):
        try:
            chunks = list_chunks(token, doc_id)
            return (_chunk_rows(chunks),
                    gr.update(choices=[c["chunk_id"] for c in chunks], value=None))
        except Exception as e:  # noqa: BLE001
            return [], gr.update(choices=[], value=None)

    def _chunk_select(token, cid):
        try:
            rows = [c for c in list_chunks(token) if c["chunk_id"] == cid]
            if not rows:
                return "", True
            return rows[0]["text"], bool(rows[0]["is_enabled"])
        except Exception:  # noqa: BLE001
            return "", True

    def _save_chunk(token, cid, text, enabled):
        try:
            if not cid:
                return _chunk_rows(list_chunks(token)), "请先选择片段"
            update_chunk(token, cid, text=text, enabled=enabled)
            return _chunk_rows(list_chunks(token)), f"片段 {cid} 已保存;请重建索引生效"
        except Exception as e:  # noqa: BLE001
            return _chunk_rows(list_chunks(token)), f"失败:{e}"

    def _rebuild(token):
        try:
            n = rebuild_index(token)
            st_ = stats(token)
            return (f"索引已重建:导出 {n} 个启用片段;"
                    f"DB 片段 {st_['db_total']}(启用 {st_['db_enabled']}) / 内存索引 {st_['rag_chunks']}")
        except Exception as e:  # noqa: BLE001
            return f"重建失败(已保留旧缓存):{e}"

    import_btn.click(_import, [session, upload],
                     [kb_msg, docs_table, doc_dd, kb_stats])
    refresh_btn.click(_refresh, [session],
                      [docs_table, doc_dd, chunks_table, chunk_dd, kb_stats])
    doc_dd.change(_doc_select, [session, doc_dd], [chunks_table, chunk_dd])
    doc_enable_btn.click(lambda t, d: _doc_status(t, d, "enabled"), [session, doc_dd],
                         [docs_table, kb_msg])
    doc_disable_btn.click(lambda t, d: _doc_status(t, d, "disabled"), [session, doc_dd],
                          [docs_table, kb_msg])
    chunk_dd.change(_chunk_select, [session, chunk_dd], [chunk_text, chunk_enabled])
    save_chunk_btn.click(_save_chunk, [session, chunk_dd, chunk_text, chunk_enabled],
                         [chunks_table, kb_msg])
    rebuild_btn.click(_rebuild, [session], [kb_stats])
