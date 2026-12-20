# -*- coding: utf-8 -*-
"""Eagle 画廊相册标注单测（纯函数，不发网络请求、不写真实 data）。"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))
import server  # noqa: E402


def ew(eid, url="", title="x"):
    return {"key": eid, "eagle_item_id": eid, "title": title, "url": url, "source": "eagle"}


def cw(key, eid="", album="", idx=0, cnt=1, source="pixiv"):
    w = {"key": key, "work_id": key, "title": key, "source": source, "image": "local",
         "url": "https://www.pixiv.net/artworks/" + key.split("_")[-1].split("_p")[0]}
    if eid:
        w["eagle_item_id"] = eid
    if album:
        w.update({"album_id": album, "album_index": idx, "album_count": cnt, "is_album": cnt > 1})
    return w


class EagleAlbumTests(unittest.TestCase):
    def test_mapped_and_duplicate_page_counts(self):
        crawler = [
            cw("pixiv_100_p0", "e0", "pixiv_100", 0, 3),
            cw("pixiv_100_p1", "e1", "pixiv_100", 1, 3),
            cw("pixiv_100_p2", "e0", "pixiv_100", 2, 3),  # 与 p0 复用同一 Eagle 条目
        ]
        eagle = [ew("e0", title="a"), ew("e1", title="b")]
        out = server.annotate_eagle_gallery(eagle, crawler, data_dir=".", base_url="http://x")
        self.assertEqual(len(out), 2)
        self.assertTrue(all(w["is_album"] for w in out))
        self.assertTrue(all(w["album_count"] == 2 for w in out))
        self.assertEqual(out[0]["source"], "pixiv")
        self.assertEqual(out[0]["album_id"], "pixiv_100")

    def test_missing_eagle_uses_local_cache(self):
        crawler = [cw("pixiv_200_p0", "e2", "pixiv_200", 0, 2),
                   cw("pixiv_200_p1", "e3", "pixiv_200", 1, 2)]
        fake = SimpleNamespace(
            local_fallback_media=lambda eid, kind, data_dir=None: Path("x") if eid in ("e2",) else None,
            media_url=lambda eid, kind, base=None: "http://x/api/eagle/media/%s?kind=%s" % (eid, kind),
            has_thumbnail=lambda eid, data_dir=None: False,
        )
        old = server.eagle_media_api
        server.eagle_media_api = fake
        try:
            out = server.annotate_eagle_gallery([], crawler, data_dir=".", base_url="http://x")
        finally:
            server.eagle_media_api = old
        self.assertEqual([w["key"] for w in out], ["e2"])
        self.assertTrue(out[0]["from_local_cache"])
        self.assertFalse(out[0]["is_album"])

    def test_native_artstation_grouping(self):
        eagle = [
            ew("a1", "https://www.artstation.com/artwork/abc", "P"),
            ew("a2", "https://www.artstation.com/artwork/abc", "P"),
            ew("a3", "https://www.artstation.com/artwork/def", "Q"),
            ew("k1", "", "native"),
        ]
        out = server.annotate_eagle_gallery(eagle, [], data_dir=".", base_url="http://x")
        g = [w for w in out if w.get("album_id") == "abc"]
        self.assertEqual(len(g), 2)
        self.assertTrue(all(w["is_album"] and w["album_count"] == 2 and w["source"] == "artstation" for w in g))
        self.assertEqual([w.get("is_album") for w in out if w["key"] in ("a3", "k1")], [None, None])

    def test_native_pixiv_grouping(self):
        eagle = [
            ew("p1", "https://www.pixiv.net/artworks/12345", "A"),
            ew("p2", "https://www.pixiv.net/artworks/12345", "A"),
            ew("p3", "https://www.pixiv.net/artworks/12345", "A"),
        ]
        out = server.annotate_eagle_gallery(eagle, [], data_dir=".", base_url="http://x")
        self.assertTrue(all(w["is_album"] and w["album_count"] == 3 and w["source"] == "pixiv" for w in out))


if __name__ == "__main__":
    unittest.main(verbosity=2)
