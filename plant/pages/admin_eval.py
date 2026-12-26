"""管理端·评测题管理与评测看板(CR-021)。

题目 CRUD 与相关性标注写入 eval_case / eval_relevance;看板只读聚合
eval_run / case_result / route_trace;评测触发仍由 CLI 完成。
"""

import statistics

import gradio as gr

from auth import service as auth_service
from db.connection import query_all, query_one, transaction

CASE_TYPES = ["entity", "symptom", "alias", "multi", "unanswerable"]
SPLITS = ["main", "blind"]
DIFFICULTIES = ["easy", "medium", "hard"]


def _admin(token, db_path=None):
    return auth_service.require_admin(token, db_path=db_path)


# ---------- 题目管理 ----------

def list_cases(token, split=None, type_=None, difficulty=None, keyword=None,
               db_path=None):
    _admin(token, db_path)
    sql = (
        "SELECT c.id, c.query, c.type, c.difficulty, c.plant_hint, c.split, c.note, "
        "(SELECT COUNT(*) FROM eval_relevance r WHERE r.case_id=c.id) AS rel_count "
        "FROM eval_case c WHERE 1=1 ")
    params = []
    if split:
        sql += "AND c.split=? "
        params.append(split)
    if type_:
        sql += "AND c.type=? "
        params.append(type_)
    if difficulty:
        sql += "AND c.difficulty=? "
        params.append(difficulty)
    if keyword:
        sql += "AND (c.query LIKE ? OR c.id LIKE ?) "
        params += [f"%{keyword}%", f"%{keyword}%"]
    sql += "ORDER BY c.split, c.id"
    rows = query_all(sql, tuple(params), path=db_path)
    for r in rows:
        r["relevant"] = [x["chunk_id"] for x in query_all(
            "SELECT chunk_id FROM eval_relevance WHERE case_id=? ORDER BY chunk_id",
            (r["id"],), path=db_path)]
    return rows


def get_case(token, case_id, db_path=None):
    _admin(token, db_path)
    row = query_one("SELECT * FROM eval_case WHERE id=?", (case_id,), path=db_path)
    if not row:
        return None
    row["relevant"] = [x["chunk_id"] for x in query_all(
        "SELECT chunk_id FROM eval_relevance WHERE case_id=? ORDER BY chunk_id",
        (case_id,), path=db_path)]
    return row


def _next_case_id(conn, split):
    prefix = "b" if split == "blind" else "q"
    rows = conn.execute("SELECT id FROM eval_case WHERE id LIKE ?", (prefix + "%",)).fetchall()
    nums = []
    for (cid,) in rows:
        tail = cid[len(prefix):]
        if tail.isdigit():
            nums.append(int(tail))
    return f"{prefix}{max(nums + [0]) + 1:03d}"


def save_case(token, case_id=None, query=None, type=None, difficulty=None,
              plant_hint=None, split="main", note=None, relevant=None,
              db_path=None):
    """新增或编辑题目;返回题目 id。保存失败整体回滚。"""
    _admin(token, db_path)
    query = (query or "").strip()
    if not query:
        raise ValueError("题干不能为空")
    if type not in CASE_TYPES:
        raise ValueError(f"type 不在允许范围:{CASE_TYPES}")
    if split not in SPLITS:
        raise ValueError(f"split 只能是 {SPLITS}")
    if difficulty and difficulty not in DIFFICULTIES:
        raise ValueError(f"difficulty 只能是 {DIFFICULTIES}")
    relevant = [str(r).strip() for r in (relevant or []) if str(r).strip()]
    if type == "unanswerable" and relevant:
        raise ValueError("unanswerable 题目不能有相关片段")
    if type != "unanswerable" and not relevant:
        raise ValueError("非 unanswerable 题目至少需要 1 个相关片段")

    with transaction(db_path) as conn:
        if case_id:
            exists = conn.execute("SELECT id FROM eval_case WHERE id=?",
                                  (case_id,)).fetchone()
        else:
            exists = None
        if not case_id:
            case_id = _next_case_id(conn, split)
        chunk_ids = {r[0] for r in conn.execute("SELECT chunk_id FROM knowledge_chunk")}
        for cid in relevant:
            if cid not in chunk_ids:
                raise ValueError(f"相关片段不存在:{cid}")
        if exists:
            conn.execute(
                "UPDATE eval_case SET query=?, type=?, difficulty=?, plant_hint=?, "
                "split=?, note=? WHERE id=?",
                (query, type, difficulty, plant_hint, split, note, case_id))
        else:
            conn.execute(
                "INSERT INTO eval_case(id, query, type, difficulty, plant_hint, "
                "split, note) VALUES (?,?,?,?,?,?,?)",
                (case_id, query, type, difficulty, plant_hint, split, note))
        conn.execute("DELETE FROM eval_relevance WHERE case_id=?", (case_id,))
        for cid in relevant:
            conn.execute(
                "INSERT OR IGNORE INTO eval_relevance(case_id, chunk_id, grade) "
                "VALUES (?,?,1)", (case_id, cid))
    return case_id


def delete_case(token, case_id, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM eval_case WHERE id=?", (case_id,))
    return True


def search_chunks(token, keyword=None, limit=30, db_path=None):
    _admin(token, db_path)
    sql = ("SELECT c.chunk_id, c.section, c.text, p.name AS plant "
           "FROM knowledge_chunk c JOIN plant p ON p.id=c.plant_id ")
    params = []
    if keyword:
        sql += "WHERE c.chunk_id LIKE ? OR c.text LIKE ? OR p.name LIKE ? "
        params += [f"%{keyword}%"] * 3
    sql += "ORDER BY c.chunk_id LIMIT ?"
    params.append(limit)
    rows = query_all(sql, tuple(params), path=db_path)
    for r in rows:
        r["summary"] = (r["text"] or "")[:60]
    return rows


# ---------- 评测看板(只读) ----------

def list_runs(token, db_path=None):
    _admin(token, db_path)
    return query_all(
        "SELECT run_id, config, created_at, recall5, mrr, latency_med_ms, "
        "latency_p95_ms FROM eval_run ORDER BY run_id DESC", path=db_path)


def _p95(vals):
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[max(0, int(round(0.95 * (len(s) - 1))))]


def dashboard(token, run_id=None, db_path=None):
    """返回指定 run_id(默认最新)的看板数据。"""
    _admin(token, db_path)
    if run_id in ("", None):
        row = query_one("SELECT MAX(run_id) AS rid FROM eval_run", path=db_path)
        run_id = row["rid"] if row else None
    if run_id is None:
        return {"run_id": None, "summary": [], "by_type": [], "route_dist": [],
                "failures": []}
    run_id = int(run_id)
    run = query_one("SELECT * FROM eval_run WHERE run_id=?", (run_id,), path=db_path)
    summary = []
    if run:
        agg = query_one(
            "SELECT AVG(top1_hit) AS top1 FROM case_result WHERE run_id=?",
            (run_id,), path=db_path)
        summary.append({
            "run_id": run_id, "config": run["config"],
            "created_at": run["created_at"],
            "top1": agg["top1"] if agg and agg["top1"] is not None else None,
            "recall5": run["recall5"], "mrr": run["mrr"],
            "latency_med_ms": run["latency_med_ms"],
            "latency_p95_ms": run["latency_p95_ms"],
        })
    by_type = query_all(
        "SELECT type, COUNT(*) AS n, AVG(recall5) AS recall5, AVG(mrr) AS mrr, "
        "AVG(top1_hit) AS top1 FROM case_result WHERE run_id=? AND recall5 IS NOT NULL "
        "GROUP BY type ORDER BY type", (run_id,), path=db_path)
    route_dist = query_all(
        "SELECT route, COUNT(*) AS n, SUM(retried) AS retried FROM route_trace "
        "WHERE run_id=? GROUP BY route ORDER BY n DESC", (run_id,), path=db_path)
    if not route_dist:
        route_dist = query_all(
            "SELECT route, COUNT(*) AS n, SUM(retried) AS retried FROM case_result "
            "WHERE run_id=? GROUP BY route ORDER BY n DESC", (run_id,), path=db_path)
    failures = query_all(
        "SELECT cr.case_id, c.query, cr.type, cr.route, cr.top1_id, cr.recall5, cr.mrr "
        "FROM case_result cr LEFT JOIN eval_case c ON c.id=cr.case_id "
        "WHERE cr.run_id=? AND cr.recall5 IS NOT NULL AND cr.recall5 < 1 "
        "ORDER BY cr.recall5 ASC, cr.case_id LIMIT 20", (run_id,), path=db_path)
    return {"run_id": run_id, "summary": summary, "by_type": by_type,
            "route_dist": route_dist, "failures": failures}


# ---------- 页面 ----------

def _case_rows(cases):
    return [[c["id"], c["split"], c["type"], c["difficulty"] or "",
             c["query"], c["plant_hint"] or "", c["rel_count"], c["note"] or ""]
            for c in cases]


def _chunk_label(cid, plant=None, section=None, summary=""):
    return f"{cid} | {plant or ''} {section or ''} | {summary}" if plant else cid


def _chunk_id_from_label(label):
    return (label or "").split(" | ", 1)[0].strip()


def build(session):
    with gr.Tabs():
        with gr.Tab("评测题管理"):
            with gr.Row():
                f_split = gr.Dropdown([""] + SPLITS, value="", label="split")
                f_type = gr.Dropdown([""] + CASE_TYPES, value="", label="type")
                f_diff = gr.Dropdown([""] + DIFFICULTIES, value="", label="difficulty")
                f_kw = gr.Textbox(label="关键词")
            search_btn = gr.Button("查询", size="sm")
            case_table = gr.Dataframe(
                headers=["ID", "split", "type", "难度", "题干", "植物提示",
                         "相关数", "备注"], interactive=False)
            case_msg = gr.Markdown("")

            case_dd = gr.Dropdown(choices=["(新建)"], value="(新建)", label="选择题目")
            c_query = gr.Textbox(label="题干", lines=2)
            with gr.Row():
                c_type = gr.Dropdown(CASE_TYPES, value="symptom", label="type")
                c_split = gr.Dropdown(SPLITS, value="main", label="split")
                c_diff = gr.Dropdown([""] + DIFFICULTIES, value="easy", label="difficulty")
                c_plant = gr.Textbox(label="植物提示(可空)")
            c_note = gr.Textbox(label="备注")
            chunk_kw = gr.Textbox(label="搜索相关片段(关键词)")
            chunk_search_btn = gr.Button("搜索片段", size="sm")
            chunk_table = gr.Dataframe(
                headers=["chunk_id", "植物", "小节", "摘要"], interactive=False)
            rel_box = gr.CheckboxGroup(choices=[], label="勾选相关片段")
            with gr.Row():
                save_case_btn = gr.Button("保存题目并写入相关性", variant="primary")
                del_case_btn = gr.Button("删除当前题目")

            def _case_refresh(token, split, type_, diff, kw):
                try:
                    cases = list_cases(token, split=split or None, type_=type_ or None,
                                       difficulty=diff or None, keyword=kw or None)
                    return _case_rows(cases), f"共 {len(cases)} 题"
                except Exception as e:  # noqa: BLE001
                    return [], f"失败:{e}"

            def _case_choices(token):
                try:
                    cases = list_cases(token)
                    return gr.update(choices=["(新建)"] + [c["id"] for c in cases])
                except Exception:  # noqa: BLE001
                    return gr.update(choices=["(新建)"])

            def _case_load(case_id, token):
                if case_id in (None, "", "(新建)"):
                    return "", "symptom", "main", "easy", "", "", [], gr.update(choices=[], value=[])
                try:
                    c = get_case(token, case_id)
                    if not c:
                        return "", "symptom", "main", "easy", "", "", [], gr.update(choices=[], value=[])
                    labels = list(c["relevant"])
                    return (c["query"], c["type"], c["split"], c["difficulty"] or "",
                            c["plant_hint"] or "", c["note"] or "", [],
                            gr.update(choices=labels, value=labels))
                except Exception:  # noqa: BLE001
                    return "", "symptom", "main", "easy", "", "", [], gr.update(choices=[], value=[])

            def _chunk_search(token, kw, selected):
                try:
                    rows = search_chunks(token, kw or None)
                    labels = [_chunk_label(r["chunk_id"], r["plant"], r["section"], r["summary"])
                              for r in rows]
                    selected = selected or []
                    for s in selected:
                        if s not in labels:
                            labels.append(s)
                    table = [[r["chunk_id"], r["plant"], r["section"], r["summary"]]
                             for r in rows]
                    return table, gr.update(choices=labels, value=selected)
                except Exception as e:  # noqa: BLE001
                    return [], gr.update(choices=[], value=[])

            def _case_save(token, case_id, query, type_, split, diff, plant, note, rel_labels):
                try:
                    rel = [_chunk_id_from_label(x) for x in (rel_labels or [])]
                    cid = None if case_id in (None, "", "(新建)") else case_id
                    new_id = save_case(token, case_id=cid, query=query, type=type_,
                                       difficulty=diff or None, plant_hint=plant or None,
                                       split=split, note=note or None, relevant=rel)
                    cases = list_cases(token)
                    return _case_rows(cases), f"已保存:{new_id}", \
                        gr.update(choices=["(新建)"] + [c["id"] for c in cases], value=new_id)
                except Exception as e:  # noqa: BLE001
                    cases = list_cases(token) if True else []
                    return _case_rows(cases), f"失败:{e}", gr.update()

            def _case_delete(token, case_id):
                try:
                    if case_id in (None, "", "(新建)"):
                        return _case_rows(list_cases(token)), "请先选择题目", gr.update()
                    delete_case(token, case_id)
                    cases = list_cases(token)
                    return _case_rows(cases), f"已删除:{case_id}", \
                        gr.update(choices=["(新建)"] + [c["id"] for c in cases], value="(新建)")
                except Exception as e:  # noqa: BLE001
                    return _case_rows(list_cases(token)), f"失败:{e}", gr.update()

            search_btn.click(_case_refresh, [session, f_split, f_type, f_diff, f_kw],
                             [case_table, case_msg])
            case_dd.change(_case_load, [case_dd, session],
                           [c_query, c_type, c_split, c_diff, c_plant, c_note,
                            chunk_table, rel_box])
            chunk_search_btn.click(_chunk_search, [session, chunk_kw, rel_box],
                                   [chunk_table, rel_box])
            save_case_btn.click(_case_save,
                                [session, case_dd, c_query, c_type, c_split, c_diff,
                                 c_plant, c_note, rel_box],
                                [case_table, case_msg, case_dd])
            del_case_btn.click(_case_delete, [session, case_dd],
                               [case_table, case_msg, case_dd])
            gr.Button("刷新题目列表", size="sm").click(
                _case_refresh, [session, f_split, f_type, f_diff, f_kw],
                [case_table, case_msg]).then(_case_choices, [session], [case_dd])

        with gr.Tab("评测看板(只读)"):
            run_dd = gr.Dropdown(choices=[], value=None, label="选择 run_id")
            refresh_dash = gr.Button("刷新看板", size="sm")
            dash_msg = gr.Markdown("")
            summary_table = gr.Dataframe(
                headers=["run_id", "config", "Top-1", "Recall@5", "MRR",
                         "延迟中位(ms)", "延迟 P95(ms)"], interactive=False)
            by_type_table = gr.Dataframe(
                headers=["type", "题数", "Top-1", "Recall@5", "MRR"], interactive=False)
            route_table = gr.Dataframe(
                headers=["route", "题数", "回退次数"], interactive=False)
            failure_table = gr.Dataframe(
                headers=["case_id", "query", "type", "route", "top1_id",
                         "recall5", "mrr"], interactive=False)

            def _dash_refresh(token, run_id):
                try:
                    runs = list_runs(token)
                    choices = [(f"{r['run_id']} · {r['config']} · {r['created_at']}", r["run_id"])
                               for r in runs]
                    rid = run_id if run_id else (runs[0]["run_id"] if runs else None)
                    if rid is None:
                        return gr.update(choices=[], value=None), "暂无评测记录", [], [], [], []
                    d = dashboard(token, rid)
                    s = d["summary"][0] if d["summary"] else None
                    summary = [[s["run_id"], s["config"],
                                f"{s['top1']:.3f}" if s["top1"] is not None else "-",
                                f"{s['recall5']:.3f}" if s["recall5"] is not None else "-",
                                f"{s['mrr']:.3f}" if s["mrr"] is not None else "-",
                                f"{s['latency_med_ms']:.2f}" if s["latency_med_ms"] is not None else "-",
                                f"{s['latency_p95_ms']:.2f}" if s["latency_p95_ms"] is not None else "-"]]
                    by_type = [[r["type"], r["n"],
                                f"{r['top1']:.3f}" if r["top1"] is not None else "-",
                                f"{r['recall5']:.3f}" if r["recall5"] is not None else "-",
                                f"{r['mrr']:.3f}" if r["mrr"] is not None else "-"]
                               for r in d["by_type"]]
                    routes = [[r["route"], r["n"], r["retried"] or 0] for r in d["route_dist"]]
                    fails = [[r["case_id"], r["query"] or "", r["type"], r["route"],
                              r["top1_id"] or "", r["recall5"], r["mrr"]]
                             for r in d["failures"]]
                    return (gr.update(choices=choices, value=rid),
                            f"当前 run_id={rid}", summary, by_type, routes, fails)
                except Exception as e:  # noqa: BLE001
                    return gr.update(), f"失败:{e}", [], [], [], []

            def _dash_change(token, run_id):
                try:
                    d = dashboard(token, run_id)
                    s = d["summary"][0] if d["summary"] else None
                    summary = [[s["run_id"], s["config"],
                                f"{s['top1']:.3f}" if s["top1"] is not None else "-",
                                f"{s['recall5']:.3f}" if s["recall5"] is not None else "-",
                                f"{s['mrr']:.3f}" if s["mrr"] is not None else "-",
                                f"{s['latency_med_ms']:.2f}" if s["latency_med_ms"] is not None else "-",
                                f"{s['latency_p95_ms']:.2f}" if s["latency_p95_ms"] is not None else "-"]] if s else []
                    by_type = [[r["type"], r["n"],
                                f"{r['top1']:.3f}" if r["top1"] is not None else "-",
                                f"{r['recall5']:.3f}" if r["recall5"] is not None else "-",
                                f"{r['mrr']:.3f}" if r["mrr"] is not None else "-"]
                               for r in d["by_type"]]
                    routes = [[r["route"], r["n"], r["retried"] or 0] for r in d["route_dist"]]
                    fails = [[r["case_id"], r["query"] or "", r["type"], r["route"],
                              r["top1_id"] or "", r["recall5"], r["mrr"]]
                             for r in d["failures"]]
                    return f"run_id={d['run_id']}", summary, by_type, routes, fails
                except Exception as e:  # noqa: BLE001
                    return f"失败:{e}", [], [], [], []

            refresh_dash.click(_dash_refresh, [session, run_dd],
                               [run_dd, dash_msg, summary_table, by_type_table,
                                route_table, failure_table])
            run_dd.change(_dash_change, [session, run_dd],
                          [dash_msg, summary_table, by_type_table, route_table,
                           failure_table])
