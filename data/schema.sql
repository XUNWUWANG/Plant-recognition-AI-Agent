-- 植物养护问答系统 数据库结构(SQLite)
-- 知识库主数据(CR-015)

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS plant (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT UNIQUE NOT NULL,
  latin_name TEXT,
  family TEXT,
  genus TEXT,
  description TEXT,
  image_path TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS plant_alias (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  plant_id INTEGER NOT NULL REFERENCES plant(id) ON DELETE CASCADE,
  alias TEXT NOT NULL,
  alias_type TEXT DEFAULT 'alias',
  UNIQUE(plant_id, alias)
);

CREATE TABLE IF NOT EXISTS knowledge_doc (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  filename TEXT NOT NULL,
  title TEXT,
  status TEXT NOT NULL DEFAULT 'enabled',
  chunk_count INTEGER NOT NULL DEFAULT 0,
  imported_by INTEGER REFERENCES user(id),
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS knowledge_chunk (
  chunk_id TEXT PRIMARY KEY,
  plant_id INTEGER NOT NULL REFERENCES plant(id) ON DELETE CASCADE,
  section TEXT NOT NULL,
  text TEXT NOT NULL,
  source TEXT,
  updated_at TEXT,
  doc_id INTEGER REFERENCES knowledge_doc(id),
  is_enabled INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_plant ON knowledge_chunk(plant_id);

-- 评测题与实验记录(CR-017)

CREATE TABLE IF NOT EXISTS eval_case (
  id TEXT PRIMARY KEY,
  query TEXT NOT NULL,
  type TEXT NOT NULL,
  difficulty TEXT,
  plant_hint TEXT,
  split TEXT NOT NULL,
  note TEXT
);

CREATE TABLE IF NOT EXISTS eval_relevance (
  case_id TEXT NOT NULL REFERENCES eval_case(id) ON DELETE CASCADE,
  chunk_id TEXT NOT NULL REFERENCES knowledge_chunk(chunk_id) ON DELETE CASCADE,
  grade INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (case_id, chunk_id)
);

CREATE TABLE IF NOT EXISTS eval_run (
  run_id INTEGER PRIMARY KEY,
  config TEXT,
  created_at TEXT,
  recall5 REAL,
  mrr REAL,
  latency_med_ms REAL,
  latency_p95_ms REAL
);

CREATE TABLE IF NOT EXISTS case_result (
  id INTEGER PRIMARY KEY,
  run_id INTEGER,
  case_id TEXT,
  type TEXT,
  route TEXT,
  retried INTEGER,
  recall5 REAL,
  mrr REAL,
  latency_ms REAL,
  top1_id TEXT,
  top1_score REAL,
  top1_hit INTEGER
);

CREATE TABLE IF NOT EXISTS route_trace (
  id INTEGER PRIMARY KEY,
  run_id INTEGER,
  case_id TEXT,
  route TEXT,
  retried INTEGER,
  coverage REAL,
  top1_cos REAL
);

-- 用户、问答记录与反馈(CR-016)

CREATE TABLE IF NOT EXISTS user (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  display_name TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT,
  last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS qa_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES user(id),
  question TEXT,
  image_path TEXT,
  recognized_plant TEXT,
  confidence REAL,
  route TEXT,
  answer_text TEXT,
  evidence_ids TEXT,
  latency_ms REAL,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  qa_id INTEGER NOT NULL REFERENCES qa_history(id) ON DELETE CASCADE,
  user_id INTEGER REFERENCES user(id),
  rating INTEGER,
  comment TEXT,
  created_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_qa_history_user ON qa_history(user_id);
CREATE INDEX IF NOT EXISTS idx_feedback_qa ON feedback(qa_id);

-- 病虫害辅助诊断记录(CR-019)

CREATE TABLE IF NOT EXISTS diagnosis_record (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES user(id),
  image_path TEXT NOT NULL,
  plant_id INTEGER REFERENCES plant(id),
  plant_name TEXT,
  symptom_text TEXT,
  suspected TEXT,
  advice TEXT,
  confidence REAL,
  model TEXT,
  raw_response TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_diagnosis_user ON diagnosis_record(user_id);

-- 病虫害库与养护模板(CR-020)

CREATE TABLE IF NOT EXISTS pest_disease (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  symptoms TEXT,
  cause TEXT,
  treatment TEXT,
  prevention TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS pest_disease_plant (
  pest_id INTEGER NOT NULL REFERENCES pest_disease(id) ON DELETE CASCADE,
  plant_id INTEGER NOT NULL REFERENCES plant(id) ON DELETE CASCADE,
  PRIMARY KEY (pest_id, plant_id)
);

CREATE TABLE IF NOT EXISTS care_template (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  plant_id INTEGER REFERENCES plant(id),
  season TEXT,
  growth_stage TEXT,
  task_type TEXT NOT NULL,
  title TEXT NOT NULL,
  instruction TEXT,
  interval_days INTEGER,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT,
  updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_care_template_plant ON care_template(plant_id);

-- 站内消息与系统公告(CR-023)

CREATE TABLE IF NOT EXISTS message (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'system',
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  read_at TEXT
);

CREATE TABLE IF NOT EXISTS announcement (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  published INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER REFERENCES user(id),
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_message_user ON message(user_id);

-- 数据字典(CR-024)

CREATE TABLE IF NOT EXISTS dict_item (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dict_type TEXT NOT NULL,
  code TEXT NOT NULL,
  label TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  UNIQUE(dict_type, code)
);
