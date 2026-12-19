# -*- coding: utf-8 -*-
"""回归：预览刷新失败时，不得清空已建档画师已有的预览图/头像。

真实事故：蕾克Rike(pixiv_43955344) 刷新预览时 Pixiv 作品详情获取失败，
importers._fetch_pixiv 的失败清理把 data/images/imported/pixiv_43955344 整个删掉。
本套件验证失败回滚到刷新前状态、新导入失败不留下半成品目录、成功仍写入新图。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import importers  # noqa: E402
from importers import ImportFailure  # noqa: E402


def _work_body(work_id="101"):
    return {
        "illustId": work_id,
        "id": work_id,
        "xRestrict": 0,
        "illustTitle": "测试作品",
        "description": "",
        "tags": [],
        "urls": {"original": "https://i.pximg.net/img-original/%s.jpg" % work_id},
        "userName": "Test Artist",
        "createDate": "2025-01-01T00:00:00+09:00",
        "likeCount": 1,
        "bookmarkCount": 2,
        "pageCount": 1,
        "width": 100,
        "height": 100,
    }


class FetchMediaSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.media = Path(self.tmp.name) / "media"
        self.dest = self.media / "imported" / "pixiv_123"
        self.dest.mkdir(parents=True)
        self.old_work = b"OLD-WORK-BYTES"
        self.old_avatar = b"OLD-AVATAR-BYTES"
        (self.dest / "work_1.jpg").write_bytes(self.old_work)
        (self.dest / "avatar.jpg").write_bytes(self.old_avatar)
        self.target = importers.parse_target("https://www.pixiv.net/users/123")

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_json(self, session, url, timeout=(10, 25)):
        if "profile/all" in url:
            return {"illusts": {"101": True}, "manga": {}}
        return {"name": "Test Artist", "userId": "123", "imageBig": "", "image": ""}

    def _assert_existing_untouched(self):
        self.assertEqual((self.dest / "work_1.jpg").read_bytes(), self.old_work)
        self.assertEqual((self.dest / "avatar.jpg").read_bytes(), self.old_avatar)
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["avatar.jpg", "work_1.jpg"])

    def test_failure_before_download_preserves_existing_preview(self):
        def empty_profile(session, url, timeout=(10, 25)):
            if "profile/all" in url:
                return {"illusts": {}, "manga": {}}
            return {"name": "Test Artist", "userId": "123", "imageBig": "", "image": ""}

        with mock.patch.object(importers, "_pixiv_json", side_effect=empty_profile):
            with self.assertRaises(ImportFailure):
                importers._fetch_pixiv(self.target, self.media, safe_mode=False)
        self._assert_existing_untouched()

    def test_partial_overwrite_and_stray_files_are_rolled_back(self):
        def destructive_download(session, url, dest_dir, base, media_dir, referer=None, headers=None, timeout=(8, 30)):
            d = Path(dest_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / (base + ".jpg")).write_bytes(b"NEW-PARTIAL-BYTES")
            (d / "stray.jpg").write_bytes(b"STRAY")
            raise ImportFailure("image_failed", "simulated download failure", status=422)

        with mock.patch.object(importers, "_pixiv_json", side_effect=self._fake_json), \
                mock.patch.object(importers, "_fetch_pixiv_work", return_value=_work_body()), \
                mock.patch.object(importers, "_download_image", side_effect=destructive_download):
            with self.assertRaises(ImportFailure):
                importers._fetch_pixiv(self.target, self.media, safe_mode=False)
        self._assert_existing_untouched()

    def test_new_artist_failure_removes_partial_directory(self):
        target = importers.parse_target("https://www.pixiv.net/users/999")
        dest = self.media / "imported" / "pixiv_999"

        def partial_download(session, url, dest_dir, base, media_dir, referer=None, headers=None, timeout=(8, 30)):
            d = Path(dest_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / (base + ".jpg")).write_bytes(b"PARTIAL")
            raise ImportFailure("image_failed", "simulated download failure", status=422)

        with mock.patch.object(importers, "_pixiv_json", side_effect=self._fake_json), \
                mock.patch.object(importers, "_fetch_pixiv_work", return_value=_work_body()), \
                mock.patch.object(importers, "_download_image", side_effect=partial_download):
            with self.assertRaises(ImportFailure):
                importers._fetch_pixiv(target, self.media, safe_mode=False)
        self.assertFalse(dest.exists(), "新导入失败不应留下半成品目录")

    def test_success_writes_new_work_and_keeps_unrelated_existing_files(self):
        def ok_download(session, url, dest_dir, base, media_dir, referer=None, headers=None, timeout=(8, 30)):
            d = Path(dest_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / (base + ".jpg")).write_bytes(b"NEW-OK-BYTES")
            return "images/imported/pixiv_123/%s.jpg" % base

        with mock.patch.object(importers, "_pixiv_json", side_effect=self._fake_json), \
                mock.patch.object(importers, "_fetch_pixiv_work", return_value=_work_body()), \
                mock.patch.object(importers, "_download_image", side_effect=ok_download):
            raw, _info = importers._fetch_pixiv(self.target, self.media, safe_mode=False)
        self.assertEqual(raw["representative_works"][0]["image"], "images/imported/pixiv_123/work_1.jpg")
        self.assertEqual((self.dest / "work_1.jpg").read_bytes(), b"NEW-OK-BYTES")
        self.assertEqual((self.dest / "avatar.jpg").read_bytes(), self.old_avatar)


if __name__ == "__main__":
    unittest.main(verbosity=2)
