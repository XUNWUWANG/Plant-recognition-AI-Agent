"""问答记录与反馈的数据库操作(CR-016)。"""

import json
from datetime import datetime

from .connection import execute, query_all, query_one, transaction


def _now():
    return datetime.now().isoformat(timespec="seconds")


def record_qa(user_id, question=None, image_path=None, recognized_plant=None,
              confidence=None, route=None, answer_text=None, evidence_ids=None,
              latency_ms=None, db_path=None):
    conn_evidence = json.dumps(evidence_ids or [], ensure_ascii=False)
    return execute(
        "INSERT INTO qa_history(user_id, question, image_path, recognized_plant, "
        "confidence, route, answer_text, evidence_ids, latency_ms, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (user_id, question, image_path, recognized_plant, confidence, route,
         answer_text, conn_evidence, latency_ms, _now()), path=db_path)


def latest_qa_id(user_id, db_path=None):
    row = query_one(
        "SELECT MAX(id) AS id FROM qa_history WHERE user_id=?", (user_id,),
        path=db_path)
    return row["id"] if row else None


def list_history(user_id=None, is_admin=False, limit=100, db_path=None):
    """普通用户只看自己的;管理员看全部。返回带最新反馈的列表。"""
    sql = (
        "SELECT q.id, q.user_id, u.username, q.question, q.image_path, "
        "q.recognized_plant, q.confidence, q.route, q.answer_text, "
        "q.evidence_ids, q.latency_ms, q.created_at, "
        "(SELECT f.rating FROM feedback f WHERE f.qa_id=q.id ORDER BY f.id DESC LIMIT 1) AS rating, "
        "(SELECT f.comment FROM feedback f WHERE f.qa_id=q.id ORDER BY f.id DESC LIMIT 1) AS comment "
        "FROM qa_history q LEFT JOIN user u ON u.id=q.user_id ")
    params = []
    if not is_admin:
        sql += "WHERE q.user_id=? "
        params.append(user_id)
    sql += "ORDER BY q.id DESC LIMIT ?"
    params.append(limit)
    return query_all(sql, tuple(params), path=db_path)


def add_feedback(qa_id, user_id, rating, comment=None, db_path=None):
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        raise ValueError("评分需为 1-5 的整数")
    if not 1 <= rating <= 5:
        raise ValueError("评分需为 1-5 的整数")
    if not query_one("SELECT id FROM qa_history WHERE id=?", (qa_id,), path=db_path):
        raise ValueError("问答记录不存在")
    return execute(
        "INSERT INTO feedback(qa_id, user_id, rating, comment, created_at) "
        "VALUES (?,?,?,?,?)",
        (qa_id, user_id, rating, comment, _now()), path=db_path)


def list_feedback(user_id=None, is_admin=False, db_path=None):
    sql = ("SELECT f.id, f.qa_id, f.user_id, u.username, f.rating, f.comment, "
           "f.created_at FROM feedback f LEFT JOIN user u ON u.id=f.user_id ")
    params = []
    if not is_admin:
        sql += "WHERE f.user_id=? "
        params.append(user_id)
    sql += "ORDER BY f.id DESC"
    return query_all(sql, tuple(params), path=db_path)
