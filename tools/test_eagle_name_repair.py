# -*- coding: utf-8 -*-
"""Eagle 历史条目标点文件名修复回归（隔离临时库，不碰真实 Eagle）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import eagle_media as em  # noqa: E402


class NameRepairTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ac_name_repair_")
        self.lib = Path(self.tmp.name) / "Test Library.library"
        self.iid = "full_test_pixiv_1"
        self.dir = self.lib / "images" / (self.iid + ".info")
        self.dir.mkdir(parents=True)
        self.old = "【约稿展示】捉住| ᐕ)⁾⁾ — 测试画师"
        self.disk = "【约稿展示】捉住 ᐕ)⁾⁾ — 测试画师"
        (self.dir / (self.disk + ".jpg")).write_bytes(b"fake-jpg")
        (self.dir / (self.disk + "_thumbnail.png")).write_bytes(b"fake-png")
        (self.dir / "metadata.json").write_text(json.dumps({
            "id": self.iid, "name": self.old, "folders": ["F1"],
        }, ensure_ascii=False), encoding="utf-8")
        self.calls = []
        self._orig_update = em._eagle_item_update
        em._eagle_item_update = lambda payload, **kw: self.calls.append(dict(payload))

    def tearDown(self):
        em._eagle_item_update = self._orig_update
        self.tmp.cleanup()

    def test_repairs_pipe_and_syncs_eagle(self):
        res = em.repair_item_name(self.iid, library=str(self.lib))
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        self.assertEqual(res["name"], "【约稿展示】捉住｜ ᐕ)⁾⁾ — 测试画师")
        self.assertTrue(res["eagle_synced"])
        self.assertTrue((self.dir / (res["name"] + ".jpg")).is_file())
        self.assertTrue((self.dir / (res["name"] + "_thumbnail.png")).is_file())
        self.assertFalse((self.dir / (self.disk + ".jpg")).exists())
        meta = json.loads((self.dir / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["name"], res["name"])
        self.assertEqual([c["name"] for c in self.calls], [res["name"]])
        self.assertEqual(self.calls[0]["id"], self.iid)

    def test_second_run_is_noop(self):
        em.repair_item_name(self.iid, library=str(self.lib))
        self.calls.clear()
        res = em.repair_item_name(self.iid, library=str(self.lib))
        self.assertTrue(res["ok"])
        self.assertFalse(res["changed"])
        self.assertEqual(self.calls, [])

    def test_missing_item_returns_reason(self):
        res = em.repair_item_name("full_missing", library=str(self.lib))
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "eagle_item_not_found")

    def test_eagle_sync_failure_keeps_disk_repair(self):
        def boom(payload, **kw):
            raise em.EagleMediaError(503, "eagle_unavailable", "boom")
        em._eagle_item_update = boom
        res = em.repair_item_name(self.iid, library=str(self.lib))
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        self.assertFalse(res["eagle_synced"])
        self.assertIn("boom", res["eagle_error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
