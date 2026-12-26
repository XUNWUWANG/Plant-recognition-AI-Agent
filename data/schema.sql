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

CREATE TABLE IF NOT EXISTS knowledge_chunk (
  chunk_id TEXT PRIMARY KEY,
  plant_id INTEGER NOT NULL REFERENCES plant(id) ON DELETE CASCADE,
  section TEXT NOT NULL,
  text TEXT NOT NULL,
  source TEXT,
  updated_at TEXT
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
