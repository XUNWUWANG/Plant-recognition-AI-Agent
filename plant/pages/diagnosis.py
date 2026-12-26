"""病虫害图片辅助诊断页面(CR-019):需登录,结果写入 diagnosis_record。"""

import json
from datetime import datetime

import gradio as gr

import config as cfg
from auth import service as auth_service
from db.connection import execute, query_all, query_one
from vision.diagnosis import DIAGNOSIS_DISCLAIMER, diagnose_plant

_REC_HEADERS = ["ID", "时间", "植物", "疑似", "置信度", "建议"]


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _plant_id_by_name(name, db_path=None):
    if not name:
        return None, None
    row = query_one("SELECT id, name FROM plant WHERE name=?", (name.strip(),),
                    path=db_path)
    if row:
        return row["id"], row["name"]
    row = query_one(
        "SELECT p.id, p.name FROM plant_alias a JOIN plant p ON p.id=a.plant_id "
        "WHERE a.alias=?", (name.strip(),), path=db_path)
    if row:
        return row["id"], row["name"]
    return None, name.strip()


def save_diagnosis(user_id, image_path, plant_name, symptom_text, result,
                   db_path=None):
    """仅当 result.ok 时写入 diagnosis_record;返回记录 id。"""
    if not result.get("ok"):
        return None
    pid, pname = _plant_id_by_name(plant_name, db_path=db_path)
    return execute(
        "INSERT INTO diagnosis_record(user_id, image_path, plant_id, plant_name, "
        "symptom_text, suspected, advice, confidence, model, raw_response, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, image_path, pid, pname, symptom_text,
         json.dumps(result.get("suspected", []), ensure_ascii=False),
         result.get("advice"), result.get("confidence"), cfg.MODEL,
         result.get("raw"), _now()), path=db_path)


def recent_records(user_id, limit=20, db_path=None):
    rows = query_all(
        "SELECT id, image_path, plant_name, symptom_text, suspected, advice, "
        "confidence, created_at FROM diagnosis_record WHERE user_id=? "
        "ORDER BY id DESC LIMIT ?", (user_id, limit), path=db_path)
    out = []
    for r in rows:
        try:
            sus = "、".join(json.loads(r["suspected"] or "[]"))
        except Exception:  # noqa: BLE001
            sus = r["suspected"] or ""
        out.append({**r, "suspected_text": sus})
    return out


def format_result(result):
    if not result.get("ok"):
        return (f"诊断失败:{result.get('error') or '未知错误'}\n\n"
                f"> {DIAGNOSIS_DISCLAIMER}")
    sus = "、".join(result.get("suspected") or []) or "未能明确判断"
    conf = result.get("confidence")
    conf_txt = f"{conf:.0%}" if isinstance(conf, (int, float)) else "-"
    md = ["## 病虫害辅助诊断", f"**疑似病虫害:** {sus}",
          f"**置信度:** {conf_txt}", "", "### 处置建议",
          result.get("advice") or "(无)", "", f"> {DIAGNOSIS_DISCLAIMER}"]
    return "\n".join(md)


def records_table(user_id, db_path=None):
    rows = recent_records(user_id, db_path=db_path)
    data = [[r["id"], r["created_at"], r["plant_name"] or "",
             r["suspected_text"], r["confidence"] if r["confidence"] is not None else "",
             r["advice"] or ""] for r in rows]
    return data, f"最近 {len(rows)} 条本人诊断记录"


def diagnose_for_ui(img_path, plant_name, symptom_text, token, db_path=None):
    """页面回调:校验登录 → 调大模型 → 成功才落库。返回 (Markdown, 记录表数据, 提示)。"""
    user = auth_service.get_user_by_token(token, db_path=db_path)
    if not user:
        return "请先登录后再使用病虫害诊断。", [], "未登录"
    if not img_path:
        return "请先上传一张病叶或病株照片。", records_table(user["id"], db_path)[0], ""
    result = diagnose_plant(img_path, symptom_text)
    if not result.get("ok"):
        data, _ = records_table(user["id"], db_path)
        return format_result(result), data, "诊断未完成(未写入记录)"
    rec_id = save_diagnosis(user["id"], img_path, plant_name, symptom_text,
                            result, db_path=db_path)
    data, summary = records_table(user["id"], db_path)
    return format_result(result), data, f"已保存为诊断记录 #{rec_id}"


def refresh_records(token, db_path=None):
    user = auth_service.get_user_by_token(token, db_path=db_path)
    if not user:
        return []
    return records_table(user["id"], db_path=db_path)[0]


def build(session):
    """在 ui.py 的 Tab 内构建页面。"""
    img = gr.Image(type="filepath", height=260,
                   label="病叶/病株照片(可上传/拍照/粘贴)",
                   sources=["upload", "webcam", "clipboard"], interactive=True)
    with gr.Row():
        plant_name = gr.Textbox(label="植物名(可不填)", scale=1)
        symptom = gr.Textbox(label="症状描述(可不填)", lines=2, scale=2)
    btn = gr.Button("开始辅助诊断", variant="primary")
    out = gr.Markdown()
    msg = gr.Markdown("")
    refresh = gr.Button("刷新记录", size="sm")
    table = gr.Dataframe(headers=_REC_HEADERS, interactive=False)
    btn.click(diagnose_for_ui, [img, plant_name, symptom, session],
              [out, table, msg])
    refresh.click(refresh_records, [session], [table])
