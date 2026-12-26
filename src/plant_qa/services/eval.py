"""管理端评测服务(CR-021),从 plant/pages/admin_eval.py 抽出。"""

import statistics


from ..auth import service as auth_service
from ..db.connection import query_all, query_one, transaction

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
