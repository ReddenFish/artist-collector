# -*- coding: utf-8 -*-
"""Scheduler 自动增量抓取单测：同步完成 → 对已配置画师启动增量爬虫。"""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import server  # noqa: E402


PASS = 0
FAIL = []


def ck(cond, msg):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(msg)


class FakeSettings:
    def __init__(self, data, due=True):
        self.data = data
        self.due = due
        self.recorded = []
        self.missing = []

    def ensure_next_run(self, now):
        return True, (datetime(2026, 12, 20, 0, 0, 0) if self.due else datetime(2099, 1, 1, 0, 0, 0))

    def get(self):
        return dict(self.data)

    def record_run(self, now):
        self.recorded.append(now)

    def record_missing_attempt(self, trigger="schedule"):
        self.missing.append(trigger)
        self.due = False


class FakeSync:
    def __init__(self, settings, raise_missing=False, auto_finish=False):
        self.settings = settings
        self.running = False
        self.starts = []
        self.raise_missing = raise_missing
        self.auto_finish = auto_finish

    def is_running(self):
        return self.running

    def start(self, trigger="manual"):
        if self.raise_missing:
            raise server.ApiError(503, "sync_script_missing", "同步脚本不存在")
        self.starts.append(trigger)
        self.settings.due = False
        self.running = not self.auto_finish

    def record_missing_attempt(self, trigger="schedule"):
        self.settings.record_missing_attempt(trigger=trigger)


class FakeCrawler:
    def __init__(self, settings, busy=False, auto_finish=False, fail=None):
        self.settings = settings
        self.busy = busy
        self.starts = []
        self.kicks = 0
        self.auto_finish = auto_finish
        self.fail = fail

    def kick_eagle_retry(self):
        self.kicks += 1

    def running(self):
        return self.busy

    def start(self, artist_ids, trigger="crawl", sync_eagle=True, only_platform=None, incremental=True):
        if self.fail is not None:
            raise self.fail
        self.starts.append({
            "ids": list(artist_ids), "trigger": trigger, "sync_eagle": sync_eagle,
            "only_platform": only_platform, "incremental": incremental,
        })
        if not self.auto_finish:
            self.busy = True


def make_ctx(tmp, settings_data=None, due=True, sync_missing=False, crawler_busy=False,
             crawler_fail=None):
    data = {
        "enabled": True, "interval_hours": 12, "sources": ["pixiv", "twitter"],
        "sync_eagle": True,
    }
    if settings_data:
        data.update(settings_data)
    settings = FakeSettings(data, due=due)
    sync = FakeSync(settings, raise_missing=sync_missing)
    crawler = FakeCrawler(settings, busy=crawler_busy, fail=crawler_fail)
    repo = SimpleNamespace()
    cfg = SimpleNamespace(
        artists_file=Path(tmp) / "artists.json", data_dir=Path(tmp),
        display_path=lambda p: str(p),
    )
    return SimpleNamespace(settings=settings, sync=sync, crawler=crawler, repo=repo, cfg=cfg)


def write_artists(tmp, artists):
    (Path(tmp) / "artists.json").write_text(json.dumps({"artists": artists}, ensure_ascii=False), encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        write_artists(tmp, [
            {"id": "pixiv_1", "crawler_targets": {"pixiv": ["111"], "twitter": [""]}},
            {"id": "twitter_2", "crawler_targets": {"twitter": ["handle2"], "pixiv": []}},
            {"id": "twitter_3", "crawler_targets": {"twitter": ["handle3"]}},
            {"id": "pixiv_4", "crawler_targets": {"pixiv": []}},          # 无有效目标，不抓
            {"id": "xhs_5", "crawler_targets": {"xiaohongshu": ["note"]}},  # 来源未启用，不抓
            {"id": "broken", "crawler_targets": "bad"},                    # 宽容解析，不抓
            {"id": "", "crawler_targets": {"pixiv": ["999"]}},             # 无 id，不抓
        ])

        # 1) 正常流程：同步运行中不抓；同步结束后自动启动增量抓取。
        ctx = make_ctx(tmp)
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once()
        ck(len(ctx.sync.starts) == 1 and ctx.sync.starts[0] == "schedule", "tick1 启动定时同步")
        ck(ctx.crawler.starts == [], "同步运行中不启动爬虫")
        ck(sch._auto_crawl_pending is True, "同步运行中保持 pending")
        ck(sch.last_trigger is not None, "last_trigger 记录")
        ctx.sync.running = False
        sch.tick_once()
        ck(len(ctx.crawler.starts) == 1, "同步结束后启动一次自动增量抓取")
        call = ctx.crawler.starts[0]
        ck(call["ids"] == ["pixiv_1", "twitter_2", "twitter_3"], "只选 sources 启用且有有效目标的画师: %r" % (call["ids"],))
        ck(call["trigger"] == "schedule", "trigger=schedule")
        ck(call["sync_eagle"] is True, "sync_eagle 透传")
        ck(call["incremental"] is True, "incremental=True")
        ck(call["only_platform"] is None, "不限平台")
        ck(sch.last_auto_crawl is not None, "last_auto_crawl 记录")
        sch.tick_once()
        ck(len(ctx.crawler.starts) == 1, "crawler 运行中不重复启动")
        ck(len(ctx.sync.starts) == 1, "同步未再次到期不重复启动")

        # 2) 来源过滤：只启用 pixiv 时仅 pixiv 目标；sync_eagle False 透传。
        ctx = make_ctx(tmp, settings_data={"sources": ["pixiv"], "sync_eagle": False})
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once(); ctx.sync.running = False; sch.tick_once()
        call = ctx.crawler.starts[0]
        ck(call["ids"] == ["pixiv_1"], "sources=pixiv 只抓 pixiv 目标: %r" % (call["ids"],))
        ck(call["sync_eagle"] is False, "sync_eagle=False 透传")

        # 3) 爬虫正忙：延后到下一 tick，且不会丢任务。
        ctx = make_ctx(tmp, crawler_busy=True)
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once(); ctx.sync.running = False
        sch.tick_once()
        ck(ctx.crawler.starts == [], "爬虫忙时不启动")
        ck(sch._auto_crawl_pending is True, "爬虫忙时保持 pending")
        ctx.crawler.busy = False
        sch.tick_once()
        ck(len(ctx.crawler.starts) == 1, "爬虫空闲后补启动一次")

        # 4) 没有可用目标：不启动爬虫、不报错。
        with tempfile.TemporaryDirectory() as tmp2:
            write_artists(tmp2, [{"id": "pixiv_only", "crawler_targets": {"pixiv": [""]}}])
            ctx = make_ctx(tmp2)
            sch = server.Scheduler(ctx, tick_seconds=0.1)
            sch.tick_once(); ctx.sync.running = False; sch.tick_once()
            ck(ctx.crawler.starts == [], "无有效目标不启动爬虫")
            ck(sch._auto_crawl_pending is False, "无目标时清除 pending")
            ck(sch.last_error is None, "无目标不记错误")

        # 5) 同步脚本缺失：记录 missing 后仍继续自动增量抓取。
        ctx = make_ctx(tmp, sync_missing=True)
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once()
        ck(ctx.settings.missing == ["schedule"], "脚本缺失记录 missing")
        ck(len(ctx.sync.starts) == 0, "脚本缺失不调用 start")
        ck(len(ctx.crawler.starts) == 1, "脚本缺失仍启动自动增量抓取")

        # 6) 爬虫启动抛错：写入 last_error，不抛出 tick_once。
        ctx = make_ctx(tmp, crawler_fail=server.ApiError(409, "crawler_busy", "爬虫正在运行"))
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once(); ctx.sync.running = False
        sch.tick_once()
        ck(sch.last_error and "自动增量抓取" in sch.last_error, "爬虫异常写 last_error: %r" % (sch.last_error,))
        ck(sch._auto_crawl_pending is False, "异常后清除 pending 不无限重试")

        # 7) 未到期：不触发同步也不触发抓取，但 kick_eagle_retry 仍被调用。
        ctx = make_ctx(tmp, due=False)
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once()
        ck(ctx.crawler.kicks == 1, "每次 tick 都会 kick_eagle_retry")
        ck(ctx.sync.starts == [] and ctx.crawler.starts == [], "未到期不启动任何任务")

        # 8) auto_finish 同步：若同步启动后立即结束，本 tick 就会续跑增量抓取。
        ctx = make_ctx(tmp)
        ctx.sync.auto_finish = True
        ctx.crawler.auto_finish = True
        sch = server.Scheduler(ctx, tick_seconds=0.1)
        sch.tick_once()
        ck(len(ctx.sync.starts) == 1 and len(ctx.crawler.starts) == 1, "同步即时完成时同一 tick 启动增量抓取")

    print("RESULT pass=%d fail=%d" % (PASS, len(FAIL)))
    for f in FAIL:
        print("FAIL:", f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
