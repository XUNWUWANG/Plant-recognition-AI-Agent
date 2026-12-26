"""管理端基础数据服务(CR-020/024),从 plant/pages/admin_base.py 抽出。"""

from datetime import datetime


from ..auth import service as auth_service
from ..db.connection import query_all, query_one, transaction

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
