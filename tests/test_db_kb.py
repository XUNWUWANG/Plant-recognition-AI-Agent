"""CR-015:知识库主数据落库与导出脚本测试(临时 sqlite,不依赖模型)。"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plant_qa.retrieval import rag  # noqa: E402
from scripts import export_chunks as exp_mod  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402


class TestDbKb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        self.chunks = os.path.join(self.tmp.name, "chunks.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_init_counts(self):
        stats = init_mod.init_db(self.db, verbose=False)
        self.assertEqual(stats["plants"], 20)
        self.assertEqual(stats["chunks"], 140)
        self.assertEqual(stats["aliases"], 61)
        conn = sqlite3.connect(self.db)
        row = conn.execute(
            "SELECT a.alias, a.alias_type FROM plant_alias a "
            "JOIN plant p ON p.id=a.plant_id WHERE p.name='绿萝' ORDER BY a.id"
        ).fetchall()
        conn.close()
        self.assertIn(("黄金葛", "alias"), row)
        self.assertIn(("Epipremnum aureum", "latin"), row)

    def test_init_idempotent(self):
        s1 = init_mod.init_db(self.db, verbose=False)
        s2 = init_mod.init_db(self.db, verbose=False)
        self.assertTrue(s1["seeded"])
        self.assertFalse(s2["seeded"])
        self.assertEqual(s1["chunks"], s2["chunks"])
        self.assertEqual(s1["aliases"], s2["aliases"])

    def test_export_chunks(self):
        init_mod.init_db(self.db, verbose=False)
        n = exp_mod.export_chunks(self.db, self.chunks)
        self.assertEqual(n, 140)
        with open(self.chunks, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(len(data["chunks"]), 140)
        self.assertEqual(data["source"], "db")
        self.assertEqual(data["kb_hash"], exp_mod.content_hash(data["chunks"]))
        cid = {c["id"]: c for c in data["chunks"]}
        self.assertIn("绿萝#光照", cid)
        self.assertIn("黄金葛", cid["绿萝#特征"]["aliases"])

    def test_db_is_source_for_alias(self):
        init_mod.init_db(self.db, verbose=False)
        conn = sqlite3.connect(self.db)
        pid = conn.execute("SELECT id FROM plant WHERE name='绿萝'").fetchone()[0]
        conn.execute(
            "INSERT OR IGNORE INTO plant_alias(plant_id, alias, alias_type) VALUES (?,?,?)",
            (pid, "测试别名", "alias"))
        conn.commit()
        conn.close()
        exp_mod.export_chunks(self.db, self.chunks)
        with open(self.chunks, encoding="utf-8") as f:
            data = json.load(f)
        green = [c for c in data["chunks"] if c["plant"] == "绿萝"]
        self.assertTrue(all("测试别名" in c["aliases"] for c in green))

    def test_force_reseeds(self):
        init_mod.init_db(self.db, verbose=False)
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE knowledge_chunk SET text='x' WHERE chunk_id='绿萝#光照'")
        conn.commit()
        conn.close()
        init_mod.init_db(self.db, force=True, verbose=False)
        conn = sqlite3.connect(self.db)
        text = conn.execute(
            "SELECT text FROM knowledge_chunk WHERE chunk_id='绿萝#光照'").fetchone()[0]
        conn.close()
        self.assertNotEqual(text, "x")


if __name__ == "__main__":
    unittest.main()
