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
