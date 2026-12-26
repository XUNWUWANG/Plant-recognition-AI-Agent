"""管理端·基础数据(CR-020):植物主数据、病虫害库、养护模板。

所有写操作仅 admin 可用;页面回调与业务函数都会再次校验角色。
"""

from datetime import datetime

import gradio as gr

from auth import service as auth_service
from db.connection import query_all, query_one, transaction

SEASONS = ["spring", "summer", "autumn", "winter", "all"]
TASK_TYPES = ["watering", "fertilizing", "pruning", "repotting", "pest", "other"]
PEST_CATEGORIES = ["disease", "pest"]


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _admin(token, db_path=None):
    return auth_service.require_admin(token, db_path=db_path)


def dict_codes(dict_type, fallback, db_path=None):
    """枚举优先读数据字典(CR-024);表不存在或为空时回退常量。"""
    try:
        rows = query_all(
            "SELECT code FROM dict_item WHERE dict_type=? AND enabled=1 "
            "ORDER BY sort_order, id", (dict_type,), path=db_path)
        codes = [r["code"] for r in rows]
        return codes or list(fallback)
    except Exception:  # noqa: BLE001
        return list(fallback)


# ---------- 植物主数据 ----------

def list_plants(token, db_path=None):
    _admin(token, db_path)
    return query_all(
        "SELECT p.id, p.name, p.latin_name, p.family, p.genus, p.description, "
        "p.image_path, "
        "(SELECT COUNT(*) FROM plant_alias a WHERE a.plant_id=p.id) AS alias_count, "
        "(SELECT COUNT(*) FROM knowledge_chunk c WHERE c.plant_id=p.id) AS chunk_count "
        "FROM plant p ORDER BY p.id", path=db_path)


def update_plant(token, plant_id, latin_name=None, family=None, genus=None,
                 description=None, image_path=None, name=None, db_path=None):
    """编辑植物主数据;不允许修改 plant.name(会影响 chunk_id 与级联)。"""
    _admin(token, db_path)
    with transaction(db_path) as conn:
        row = conn.execute("SELECT name FROM plant WHERE id=?", (plant_id,)).fetchone()
        if not row:
            raise ValueError("植物不存在")
        if name is not None and name != row["name"]:
            raise ValueError("不支持修改植物名称(会影响 chunk_id)")
        conn.execute(
            "UPDATE plant SET latin_name=?, family=?, genus=?, description=?, "
            "image_path=?, updated_at=? WHERE id=?",
            (latin_name, family, genus, description, image_path, _now(), plant_id))
    return True


def list_aliases(token, plant_id, db_path=None):
    _admin(token, db_path)
    return query_all(
        "SELECT id, alias, alias_type FROM plant_alias WHERE plant_id=? ORDER BY id",
        (plant_id,), path=db_path)


def add_alias(token, plant_id, alias, alias_type="alias", db_path=None):
    _admin(token, db_path)
    alias = (alias or "").strip()
    if not alias:
        raise ValueError("别名不能为空")
    if alias_type not in ("alias", "latin"):
        raise ValueError("别名类型只能是 alias 或 latin")
    with transaction(db_path) as conn:
        if not conn.execute("SELECT 1 FROM plant WHERE id=?", (plant_id,)).fetchone():
            raise ValueError("植物不存在")
        try:
            conn.execute(
                "INSERT INTO plant_alias(plant_id, alias, alias_type) VALUES (?,?,?)",
                (plant_id, alias, alias_type))
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"别名已存在或写入失败:{e}")
    return True


def update_alias(token, alias_id, alias, alias_type=None, db_path=None):
    _admin(token, db_path)
    alias = (alias or "").strip()
    if not alias:
        raise ValueError("别名不能为空")
    with transaction(db_path) as conn:
        row = conn.execute("SELECT alias_type FROM plant_alias WHERE id=?",
                           (alias_id,)).fetchone()
        if not row:
            raise ValueError("别名不存在")
        atype = alias_type or row["alias_type"]
        if atype not in ("alias", "latin"):
            raise ValueError("别名类型只能是 alias 或 latin")
        try:
            conn.execute("UPDATE plant_alias SET alias=?, alias_type=? WHERE id=?",
                         (alias, atype, alias_id))
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"别名已存在或写入失败:{e}")
    return True


def delete_alias(token, alias_id, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM plant_alias WHERE id=?", (alias_id,))
    return True


def list_chunks_for_plant(token, plant_id, db_path=None):
    _admin(token, db_path)
    return query_all(
        "SELECT chunk_id, section, text FROM knowledge_chunk WHERE plant_id=? "
        "ORDER BY rowid", (plant_id,), path=db_path)


# ---------- 病虫害库 ----------

def list_pests(token, db_path=None):
    _admin(token, db_path)
    rows = query_all("SELECT * FROM pest_disease ORDER BY id", path=db_path)
    for r in rows:
        ps = query_all(
            "SELECT p.id, p.name FROM pest_disease_plant pp "
            "JOIN plant p ON p.id=pp.plant_id WHERE pp.pest_id=? ORDER BY p.id",
            (r["id"],), path=db_path)
        r["plant_ids"] = [p["id"] for p in ps]
        r["plant_names"] = "、".join(p["name"] for p in ps)
    return rows


def save_pest(token, pest_id=None, name=None, category="disease",
              symptoms=None, cause=None, treatment=None, prevention=None,
              enabled=1, plant_ids=None, db_path=None):
    _admin(token, db_path)
    name = (name or "").strip()
    if not name:
        raise ValueError("病虫害名称不能为空")
    if category not in dict_codes("pest_category", PEST_CATEGORIES, db_path):
        raise ValueError("category 不在允许的枚举内")
    plant_ids = [int(p) for p in (plant_ids or [])]
    with transaction(db_path) as conn:
        for pid in plant_ids:
            if not conn.execute("SELECT 1 FROM plant WHERE id=?", (pid,)).fetchone():
                raise ValueError(f"植物不存在:{pid}")
        now = _now()
        if pest_id:
            if not conn.execute("SELECT 1 FROM pest_disease WHERE id=?",
                                (pest_id,)).fetchone():
                raise ValueError("病虫害不存在")
            conn.execute(
                "UPDATE pest_disease SET name=?, category=?, symptoms=?, cause=?, "
                "treatment=?, prevention=?, enabled=?, updated_at=? WHERE id=?",
                (name, category, symptoms, cause, treatment, prevention,
                 int(bool(enabled)), now, pest_id))
            target = pest_id
        else:
            cur = conn.execute(
                "INSERT INTO pest_disease(name, category, symptoms, cause, treatment, "
                "prevention, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (name, category, symptoms, cause, treatment, prevention,
                 int(bool(enabled)), now, now))
            target = cur.lastrowid
        conn.execute("DELETE FROM pest_disease_plant WHERE pest_id=?", (target,))
        conn.executemany(
            "INSERT INTO pest_disease_plant(pest_id, plant_id) VALUES (?,?)",
            [(target, pid) for pid in plant_ids])
    return target


def delete_pest(token, pest_id, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM pest_disease WHERE id=?", (pest_id,))
    return True


def set_pest_enabled(token, pest_id, enabled, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("UPDATE pest_disease SET enabled=?, updated_at=? WHERE id=?",
                     (int(bool(enabled)), _now(), pest_id))
    return True


# ---------- 养护模板 ----------

def list_templates(token, db_path=None):
    _admin(token, db_path)
    return query_all(
        "SELECT t.*, p.name AS plant_name FROM care_template t "
        "LEFT JOIN plant p ON p.id=t.plant_id ORDER BY t.id", path=db_path)


def save_template(token, template_id=None, plant_id=None, season="all",
                  growth_stage=None, task_type="watering", title=None,
                  instruction=None, interval_days=None, enabled=1, db_path=None):
    _admin(token, db_path)
    title = (title or "").strip()
    if not title:
        raise ValueError("标题不能为空")
    if task_type not in dict_codes("task_type", TASK_TYPES, db_path):
        raise ValueError("task_type 不在允许的枚举内")
    if season not in dict_codes("season", SEASONS, db_path):
        raise ValueError("season 不在允许的枚举内")
    if plant_id in ("", None):
        plant_id = None
    else:
        plant_id = int(plant_id)
    if interval_days in ("", None):
        interval_days = None
    else:
        interval_days = int(interval_days)
        if interval_days < 0:
            raise ValueError("interval_days 不能为负")
    with transaction(db_path) as conn:
        if plant_id is not None and not conn.execute(
                "SELECT 1 FROM plant WHERE id=?", (plant_id,)).fetchone():
            raise ValueError(f"植物不存在:{plant_id}")
        now = _now()
        if template_id:
            if not conn.execute("SELECT 1 FROM care_template WHERE id=?",
                                (template_id,)).fetchone():
                raise ValueError("养护模板不存在")
            conn.execute(
                "UPDATE care_template SET plant_id=?, season=?, growth_stage=?, "
                "task_type=?, title=?, instruction=?, interval_days=?, enabled=?, "
                "updated_at=? WHERE id=?",
                (plant_id, season, growth_stage, task_type, title, instruction,
                 interval_days, int(bool(enabled)), now, template_id))
            return template_id
        cur = conn.execute(
            "INSERT INTO care_template(plant_id, season, growth_stage, task_type, "
            "title, instruction, interval_days, enabled, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (plant_id, season, growth_stage, task_type, title, instruction,
             interval_days, int(bool(enabled)), now, now))
        return cur.lastrowid


def delete_template(token, template_id, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM care_template WHERE id=?", (template_id,))
    return True


def set_template_enabled(token, template_id, enabled, db_path=None):
    _admin(token, db_path)
    with transaction(db_path) as conn:
        conn.execute("UPDATE care_template SET enabled=?, updated_at=? WHERE id=?",
                     (int(bool(enabled)), _now(), template_id))
    return True


# ---------- 管理端页面(仅 admin 可见,回调内再次校验) ----------

def _plant_choices(db_path=None):
    try:
        rows = query_all("SELECT id, name FROM plant ORDER BY id", path=db_path)
        return [(f"{r['id']} - {r['name']}", r["id"]) for r in rows]
    except Exception:  # noqa: BLE001
        return []


def _pest_choices(db_path=None):
    try:
        rows = query_all("SELECT id, name FROM pest_disease ORDER BY id", path=db_path)
        return [(f"{r['id']} - {r['name']}", r["id"]) for r in rows]
    except Exception:  # noqa: BLE001
        return []


def _template_choices(db_path=None):
    try:
        rows = query_all("SELECT id, title FROM care_template ORDER BY id", path=db_path)
        return [(f"{r['id']} - {r['title']}", r["id"]) for r in rows]
    except Exception:  # noqa: BLE001
        return []


def _plant_rows(token):
    rows = list_plants(token)
    return [[r["id"], r["name"], r["latin_name"] or "", r["family"] or "",
             r["genus"] or "", r["description"] or "", r["image_path"] or "",
             r["alias_count"], r["chunk_count"]] for r in rows]


def _pest_rows(token):
    rows = list_pests(token)
    return [[r["id"], r["name"], r["category"], r["symptoms"] or "",
             r["treatment"] or "", r["plant_names"], "启用" if r["enabled"] else "停用"]
            for r in rows]


def _template_rows(token):
    rows = list_templates(token)
    return [[r["id"], r["plant_name"] or "通用", r["season"] or "",
             r["growth_stage"] or "", r["task_type"], r["title"],
             r["interval_days"] if r["interval_days"] is not None else "",
             "启用" if r["enabled"] else "停用"] for r in rows]


def _alias_rows(token, plant_id):
    rows = list_aliases(token, plant_id)
    return [[r["id"], r["alias"], r["alias_type"]] for r in rows]


def _chunk_rows(token, plant_id):
    rows = list_chunks_for_plant(token, plant_id)
    return [[r["chunk_id"], r["section"], r["text"]] for r in rows]


def build(session):
    """构建管理端基础数据页(植物主数据 / 病虫害库 / 养护模板)。"""
    with gr.Tabs():
        # ----- 植物主数据 -----
        with gr.Tab("植物主数据"):
            plant_table = gr.Dataframe(
                headers=["ID", "名称(不可改)", "学名", "科", "属", "描述", "图片路径",
                         "别名数", "片段数"], interactive=False)
            refresh_plants = gr.Button("刷新列表", size="sm")
            plant_dd = gr.Dropdown(choices=_plant_choices(), label="选择植物", value=None)
            plant_name = gr.Textbox(label="名称(不可修改)", interactive=False)
            with gr.Row():
                p_latin = gr.Textbox(label="学名")
                p_family = gr.Textbox(label="科")
                p_genus = gr.Textbox(label="属")
            p_desc = gr.Textbox(label="描述", lines=2)
            p_img = gr.Textbox(label="图片路径")
            save_plant_btn = gr.Button("保存植物信息", variant="primary")
            plant_msg = gr.Markdown("")
            with gr.Row():
                alias_table = gr.Dataframe(headers=["ID", "别名", "类型"], interactive=False)
                with gr.Column():
                    alias_id = gr.Number(label="别名 ID(编辑/删除时填)", precision=0)
                    alias_text = gr.Textbox(label="别名")
                    alias_type = gr.Dropdown(["alias", "latin"], value="alias", label="类型")
                    add_alias_btn = gr.Button("新增别名", size="sm")
                    upd_alias_btn = gr.Button("修改别名", size="sm")
                    del_alias_btn = gr.Button("删除别名", size="sm")
            alias_msg = gr.Markdown("")
            chunk_table = gr.Dataframe(headers=["chunk_id", "小节", "正文"], interactive=False)

            def _load_plant(token, pid):
                try:
                    rows = list_plants(token)
                    r = next((x for x in rows if x["id"] == pid), None)
                    if not r:
                        return "", "", "", "", "", [], [], ""
                    return (r["latin_name"] or "", r["family"] or "", r["genus"] or "",
                            r["description"] or "", r["image_path"] or "",
                            _alias_rows(token, pid), _chunk_rows(token, pid),
                            r["name"])
                except Exception as e:  # noqa: BLE001
                    return "", "", "", "", "", [], [], f"失败:{e}"

            def _plant_refresh(token):
                try:
                    return _plant_rows(token), "已刷新"
                except Exception as e:  # noqa: BLE001
                    return [], f"失败:{e}"

            def _plant_save(token, pid, latin, family, genus, desc, image):
                try:
                    if not pid:
                        return _plant_rows(token), "请先选择植物"
                    update_plant(token, int(pid), latin_name=latin, family=family,
                                 genus=genus, description=desc, image_path=image)
                    return _plant_rows(token), "已保存"
                except Exception as e:  # noqa: BLE001
                    return _plant_rows(token), f"失败:{e}"

            def _alias_add(token, pid, alias, atype):
                try:
                    add_alias(token, int(pid), alias, atype)
                    return _alias_rows(token, int(pid)), "已新增别名"
                except Exception as e:  # noqa: BLE001
                    return _alias_rows(token, int(pid)) if pid else [], f"失败:{e}"

            def _alias_upd(token, pid, aid, alias, atype):
                try:
                    update_alias(token, int(aid), alias, atype)
                    return _alias_rows(token, int(pid)), "已修改别名"
                except Exception as e:  # noqa: BLE001
                    return _alias_rows(token, int(pid)) if pid else [], f"失败:{e}"

            def _alias_del(token, pid, aid):
                try:
                    delete_alias(token, int(aid))
                    return _alias_rows(token, int(pid)), "已删除别名"
                except Exception as e:  # noqa: BLE001
                    return _alias_rows(token, int(pid)) if pid else [], f"失败:{e}"

            refresh_plants.click(_plant_refresh, [session], [plant_table, plant_msg])
            plant_dd.change(_load_plant, [session, plant_dd],
                            [p_latin, p_family, p_genus, p_desc, p_img,
                             alias_table, chunk_table, plant_name])
            save_plant_btn.click(_plant_save,
                                 [session, plant_dd, p_latin, p_family, p_genus,
                                  p_desc, p_img], [plant_table, plant_msg])
            add_alias_btn.click(_alias_add,
                                [session, plant_dd, alias_text, alias_type],
                                [alias_table, alias_msg])
            upd_alias_btn.click(_alias_upd,
                                [session, plant_dd, alias_id, alias_text, alias_type],
                                [alias_table, alias_msg])
            del_alias_btn.click(_alias_del, [session, plant_dd, alias_id],
                                [alias_table, alias_msg])

        # ----- 病虫害库 -----
        with gr.Tab("病虫害库"):
            pest_table = gr.Dataframe(
                headers=["ID", "名称", "类别", "症状", "防治", "关联植物", "状态"],
                interactive=False)
            refresh_pests = gr.Button("刷新列表", size="sm")
            pest_dd = gr.Dropdown(choices=_pest_choices(), label="选择病虫害(新建留空)",
                                  value=None, allow_custom_value=False)
            with gr.Row():
                pest_name = gr.Textbox(label="名称")
                pest_cat = gr.Dropdown(
                    dict_codes("pest_category", PEST_CATEGORIES), value="disease",
                    label="类别")
            pest_symptoms = gr.Textbox(label="症状", lines=2)
            pest_cause = gr.Textbox(label="病因", lines=2)
            pest_treat = gr.Textbox(label="防治/处置", lines=2)
            pest_prev = gr.Textbox(label="预防", lines=2)
            pest_plants = gr.Dropdown(choices=_plant_choices(), multiselect=True,
                                      label="关联植物")
            pest_enabled = gr.Checkbox(value=True, label="启用")
            with gr.Row():
                save_pest_btn = gr.Button("保存病虫害", variant="primary")
                del_pest_btn = gr.Button("删除选中的病虫害")
            pest_msg = gr.Markdown("")

            def _pest_refresh(token):
                try:
                    return _pest_rows(token), "已刷新"
                except Exception as e:  # noqa: BLE001
                    return [], f"失败:{e}"

            def _pest_load(token, pid):
                try:
                    rows = list_pests(token)
                    r = next((x for x in rows if x["id"] == pid), None)
                    if not r:
                        return "", "disease", "", "", "", "", [], True
                    return (r["name"], r["category"], r["symptoms"] or "",
                            r["cause"] or "", r["treatment"] or "",
                            r["prevention"] or "", r["plant_ids"], bool(r["enabled"]))
                except Exception:  # noqa: BLE001
                    return "", "disease", "", "", "", "", [], True

            def _pest_save(token, pid, name, cat, sym, cause, treat, prev, plants,
                           enabled):
                try:
                    save_pest(token, pest_id=int(pid) if pid else None, name=name,
                              category=cat, symptoms=sym, cause=cause,
                              treatment=treat, prevention=prev, enabled=enabled,
                              plant_ids=plants)
                    return _pest_rows(token), "已保存"
                except Exception as e:  # noqa: BLE001
                    return _pest_rows(token), f"失败:{e}"

            def _pest_del(token, pid):
                try:
                    if not pid:
                        return _pest_rows(token), "请先选择病虫害"
                    delete_pest(token, int(pid))
                    return _pest_rows(token), "已删除"
                except Exception as e:  # noqa: BLE001
                    return _pest_rows(token), f"失败:{e}"

            refresh_pests.click(_pest_refresh, [session], [pest_table, pest_msg])
            pest_dd.change(_pest_load, [session, pest_dd],
                           [pest_name, pest_cat, pest_symptoms, pest_cause,
                            pest_treat, pest_prev, pest_plants, pest_enabled])
            save_pest_btn.click(_pest_save,
                                [session, pest_dd, pest_name, pest_cat, pest_symptoms,
                                 pest_cause, pest_treat, pest_prev, pest_plants,
                                 pest_enabled], [pest_table, pest_msg])
            del_pest_btn.click(_pest_del, [session, pest_dd], [pest_table, pest_msg])

        # ----- 养护模板 -----
        with gr.Tab("养护模板"):
            tpl_table = gr.Dataframe(
                headers=["ID", "植物", "季节", "生长阶段", "任务类型", "标题",
                         "间隔天数", "状态"], interactive=False)
            refresh_tpl = gr.Button("刷新列表", size="sm")
            tpl_dd = gr.Dropdown(choices=_template_choices(), label="选择模板(新建留空)",
                                 value=None)
            tpl_plant = gr.Dropdown(choices=[("通用", "")] + _plant_choices(),
                                    label="植物(通用=不选)", value="")
            with gr.Row():
                tpl_season = gr.Dropdown(dict_codes("season", SEASONS), value="all",
                                         label="季节")
                tpl_task = gr.Dropdown(dict_codes("task_type", TASK_TYPES),
                                       value="watering", label="任务类型")
                tpl_stage = gr.Textbox(label="生长阶段(可空)")
            tpl_title = gr.Textbox(label="标题")
            tpl_instr = gr.Textbox(label="说明", lines=2)
            tpl_interval = gr.Number(label="间隔天数(可空)", precision=0)
            tpl_enabled = gr.Checkbox(value=True, label="启用")
            with gr.Row():
                save_tpl_btn = gr.Button("保存模板", variant="primary")
                del_tpl_btn = gr.Button("删除选中的模板")
            tpl_msg = gr.Markdown("")

            def _tpl_refresh(token):
                try:
                    return _template_rows(token), "已刷新"
                except Exception as e:  # noqa: BLE001
                    return [], f"失败:{e}"

            def _tpl_load(token, tid):
                try:
                    rows = list_templates(token)
                    r = next((x for x in rows if x["id"] == tid), None)
                    if not r:
                        return "", "all", "watering", "", "", "", None, True
                    return (r["plant_id"] or "", r["season"] or "all",
                            r["task_type"], r["growth_stage"] or "", r["title"],
                            r["instruction"] or "", r["interval_days"],
                            bool(r["enabled"]))
                except Exception:  # noqa: BLE001
                    return "", "all", "watering", "", "", "", None, True

            def _tpl_save(token, tid, plant, season, task, stage, title, instr,
                           interval, enabled):
                try:
                    save_template(token, template_id=int(tid) if tid else None,
                                  plant_id=plant or None, season=season,
                                  growth_stage=stage, task_type=task, title=title,
                                  instruction=instr, interval_days=interval,
                                  enabled=enabled)
                    return _template_rows(token), "已保存"
                except Exception as e:  # noqa: BLE001
                    return _template_rows(token), f"失败:{e}"

            def _tpl_del(token, tid):
                try:
                    if not tid:
                        return _template_rows(token), "请先选择模板"
                    delete_template(token, int(tid))
                    return _template_rows(token), "已删除"
                except Exception as e:  # noqa: BLE001
                    return _template_rows(token), f"失败:{e}"

            refresh_tpl.click(_tpl_refresh, [session], [tpl_table, tpl_msg])
            tpl_dd.change(_tpl_load, [session, tpl_dd],
                          [tpl_plant, tpl_season, tpl_task, tpl_stage, tpl_title,
                           tpl_instr, tpl_interval, tpl_enabled])
            save_tpl_btn.click(_tpl_save,
                               [session, tpl_dd, tpl_plant, tpl_season, tpl_task,
                                tpl_stage, tpl_title, tpl_instr, tpl_interval,
                                tpl_enabled], [tpl_table, tpl_msg])
            del_tpl_btn.click(_tpl_del, [session, tpl_dd], [tpl_table, tpl_msg])
