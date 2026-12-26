"""CR-022:知识文档/切片管理与索引重建(临时 sqlite,不依赖模型)。"""

import json
import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "src"), _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plant_qa.auth import service as auth  # noqa: E402
from plant_qa.services import kb as admin_kb  # noqa: E402
from plant_qa.retrieval import kb_parse, rag, settings as st  # noqa: E402
from scripts import export_chunks as export_mod  # noqa: E402
from scripts import import_kb_doc as import_mod  # noqa: E402
from scripts import init_db as init_mod  # noqa: E402

DOC = """## 测试花
### 特征
别名/学名：测试别名；Testus flora。叶片圆形，测试用植物，用于验证导入与检索流程。
### 光照
喜欢明亮的散射光，放在窗边，避免正午强光直晒，这是测试光照说明文字。
### 常见问题
叶子发黄怎么办？先检查浇水频率与通风，这是测试常见问题答案文字。
"""


class TestKbAdmin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "app.db")
        self.chunks = os.path.join(self.tmp.name, "chunks.json")
        init_mod.init_db(self.db, verbose=False, admin_password="admin-pw")
        self.admin = auth.login("admin", "admin-pw", db_path=self.db)
        auth.create_user("normal", "pw", role="user", db_path=self.db)
        self.user = auth.login("normal", "pw", db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_consistency(self):
        old = rag._parse_kb()
        new = kb_parse.parse_kb_dir(st.KB_DIR, st.CHUNK_MIN_LEN)
        self.assertEqual(old, new)
        self.assertEqual(len(new), 140)

    def test_import_idempotent_and_unique_ids(self):
        r1 = import_mod.import_document(self.db, "newdoc.txt", DOC)
        self.assertEqual(r1["chunks"], 3)
        r2 = import_mod.import_document(self.db, "newdoc.txt", DOC)
        self.assertEqual(r2["chunks"], 3)
        self.assertEqual(r2["created"], 0)
        docs = admin_kb.list_docs(self.admin, db_path=self.db)
        doc = next(d for d in docs if d["filename"] == "newdoc.txt")
        self.assertEqual(doc["chunks"], 3)
        # 另一文档同名小节 → #2
        r3 = import_mod.import_document(self.db, "other.txt",
                                        DOC.replace("测试答案", "另一答案"))
        rows = admin_kb.list_chunks(self.admin, r3["doc_id"], db_path=self.db)
        ids = sorted(c["chunk_id"] for c in rows)
        self.assertIn("测试花#光照#2", ids)

    def test_export_filters_disabled(self):
        import_mod.import_document(self.db, "newdoc.txt", DOC)
        n_all = export_mod.export_chunks(self.db, self.chunks)
        self.assertEqual(n_all, 143)
        with open(self.chunks, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["source"], "db")
        self.assertIn("测试花#光照", {c["id"] for c in data["chunks"]})

        admin_kb.update_chunk(self.admin, "测试花#光照", enabled=False, db_path=self.db)
        n2 = export_mod.export_chunks(self.db, self.chunks)
        self.assertEqual(n2, 142)
        with open(self.chunks, encoding="utf-8") as f:
            ids = {c["id"] for c in json.load(f)["chunks"]}
        self.assertNotIn("测试花#光照", ids)

        admin_kb.update_chunk(self.admin, "测试花#光照", enabled=True, db_path=self.db)
        docs = admin_kb.list_docs(self.admin, db_path=self.db)
        doc = next(d for d in docs if d["filename"] == "newdoc.txt")
        admin_kb.set_doc_status(self.admin, doc["id"], "disabled", db_path=self.db)
        n3 = export_mod.export_chunks(self.db, self.chunks)
        self.assertEqual(n3, 140)
        with open(self.chunks, encoding="utf-8") as f:
            ids = {c["id"] for c in json.load(f)["chunks"]}
        self.assertFalse(any(i.startswith("测试花#") for i in ids))

    def test_reload_and_retrieval(self):
        import_mod.import_document(self.db, "newdoc.txt", DOC)
        old_cache = st.CHUNKS_CACHE
        try:
            st.CHUNKS_CACHE = self.chunks
            n = admin_kb.rebuild_index(self.admin, db_path=self.db, out_path=self.chunks)
            self.assertEqual(n, 143)
            self.assertEqual(len(rag.get_chunks()), 143)
            d = rag.retrieve_debug("测试花怎么养")
            self.assertTrue(d["results"])
            self.assertEqual(d["results"][0]["plant"], "测试花")
            self.assertEqual(d["route"], "bm25")
            st_ = admin_kb.stats(self.admin, db_path=self.db)
            self.assertEqual(st_["db_enabled"], 143)
            self.assertEqual(st_["rag_chunks"], 143)
        finally:
            st.CHUNKS_CACHE = old_cache
            rag.reload(rebuild=False)

    def test_permission(self):
        with self.assertRaises(PermissionError):
            admin_kb.list_docs(self.user, db_path=self.db)
        with self.assertRaises(PermissionError):
            admin_kb.rebuild_index(self.user, db_path=self.db, out_path=self.chunks)


if __name__ == "__main__":
    unittest.main()
