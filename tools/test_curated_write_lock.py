#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-18 扩展：server.py 所有 curated 写入口的跨进程共享锁集成回归（隔离副本 + 独立端口）。

验证定稿锁序 shared(artists.json.lock) → repo._lock：
- 外部（模拟 sync_all / curate / DSH）持共享锁时，HTTP PATCH artist / POST folder 必须等待；
- 它们等待 shared 期间不得持有 repo._lock：并发 GET /api/artists 必须立即返回；
- 外部释放后两个写请求都成功、内容生效；随后清理恢复；
- 共享锁超时 / 取消 → ApiError(503, curated_busy, retryable=True)；
- locked helper 缺失（acquire_curated_lock=None）→ 503 curated_lock_unavailable；
- 真实 data 静态文件前后 hash 不变（不写真实 data/8788）。

用法：python -X utf8 tools/test_curated_write_lock.py [--port 8817] [--keep]
"""
from __future__ import annotations

import argparse
import tempfile
import threading
import time
import traceback
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import curated_lock as clock  # noqa: E402
import server as srvmod  # noqa: E402
import test_taxonomy_api as tax  # noqa: E402

CHECKS = tax.CHECKS
DEFAULT_PORT = 8817
PLAIN_ID = "pixiv_1589657"


def _guard_error(repo, label):
    """进入 Repo._curated_write_guard 并捕获 ApiError，返回 (exc, entered)。"""
    entered = {"value": False}
    try:
        with repo._curated_write_guard():
            entered["value"] = True
    except srvmod.ApiError as exc:
        return exc, entered["value"]
    return None, entered["value"]


def check_error_mappings(data_dir):
    print("\n--- 共享锁异常 → 503 映射（单元级，不触真实服务）---")
    repo = srvmod.Repo.__new__(srvmod.Repo)
    repo.cfg = type("FakeCfg", (), {"data_dir": data_dir})()
    repo._lock = threading.RLock()
    orig_acquire = srvmod.acquire_curated_lock
    orig_timeout = srvmod._CuratedLockTimeout
    orig_cancelled = srvmod._CuratedLockCancelled
    try:
        def timeout_fake(**kwargs):
            raise orig_timeout("timeout-probe")

        srvmod.acquire_curated_lock = timeout_fake
        exc, entered = _guard_error(repo, "timeout")
        CHECKS.ok(not entered, "等待共享锁超时：不进入临界区")
        CHECKS.ok(exc is not None, "等待共享锁超时：抛 ApiError")
        if exc is not None:
            CHECKS.eq((exc.status, exc.code), (503, "curated_busy"), "超时 → 503 curated_busy")
            CHECKS.eq(exc.extra.get("retryable"), True, "超时 extra.retryable=True")
            CHECKS.ok("档案数据正在同步或写入" in exc.message, "超时中文 message", exc.message)
            CHECKS.ok("timeout-probe" in exc.message, "超时 message 携带底层原因", exc.message)

        def cancelled_fake(**kwargs):
            raise orig_cancelled("cancel-probe")

        srvmod.acquire_curated_lock = cancelled_fake
        exc, entered = _guard_error(repo, "cancelled")
        CHECKS.ok(not entered, "等待共享锁取消：不进入临界区")
        if exc is not None:
            CHECKS.eq((exc.status, exc.code), (503, "curated_busy"), "取消 → 503 curated_busy")
            CHECKS.ok("cancel-probe" in exc.message, "取消 message 携带底层原因", exc.message)

        srvmod.acquire_curated_lock = None
        exc, entered = _guard_error(repo, "unavailable")
        CHECKS.ok(not entered, "helper 缺失：不进入临界区")
        CHECKS.ok(exc is not None, "helper 缺失：抛 ApiError")
        if exc is not None:
            CHECKS.eq((exc.status, exc.code), (503, "curated_lock_unavailable"), "helper 缺失 → 503 curated_lock_unavailable")
            CHECKS.ok("跨进程写锁模块不可用" in exc.message, "helper 缺失中文 message", exc.message)
    finally:
        srvmod.acquire_curated_lock = orig_acquire
        srvmod._CuratedLockTimeout = orig_timeout
        srvmod._CuratedLockCancelled = orig_cancelled


def check_http_lock_behavior(port, data_dir):
    print("\n--- HTTP 写入口等待 shared 锁；等待期间读不被 repo._lock 阻塞 ---")
    results = {}

    def do_request(key, method, path, body=None):
        started = time.monotonic()
        try:
            status, payload = tax.http(port, method, path, body=body if body is not None else tax.UNSET, timeout=70)
        except Exception as exc:  # pragma: no cover - 兜底记录
            status, payload = 0, {"_exc": repr(exc)}
        results[key] = {"status": status, "payload": payload, "elapsed": time.monotonic() - started}

    held = None
    threads = []
    try:
        held = clock.acquire(data_dir=str(data_dir), timeout=5.0)
        CHECKS.ok(held is not None, "外部进程/线程成功持有 isolated 共享锁")
        writer_opts = [
            ("patch", "PATCH", "/api/artists/%s" % PLAIN_ID, {"sub_tags": ["日系", "日系"]}),
            ("folder", "POST", "/api/folders", {"name": "LockProbe", "parent_id": "f_root_artist"}),
        ]
        for key, method, path, body in writer_opts:
            th = threading.Thread(target=do_request, args=(key, method, path, body), daemon=True)
            th.start()
            threads.append(th)
        time.sleep(0.55)
        CHECKS.ok(all(th.is_alive() for th in threads), "外部持 shared 时 PATCH artist / POST folder 均在等待（未提前完成）")

        read_t0 = time.monotonic()
        st, payload = tax.http(port, "GET", "/api/artists", timeout=3.0)
        read_elapsed = time.monotonic() - read_t0
        CHECKS.eq(st, 200, "写请求等待 shared 期间 GET /api/artists 仍 200")
        CHECKS.ok(read_elapsed < 1.2, "GET /api/artists 未被写等待阻塞（证明未先持 repo._lock）", "%.3fs" % read_elapsed)
        if isinstance(payload, dict):
            CHECKS.ok(isinstance(payload.get("artists"), list), "GET 读结果结构正常")
        read_t0 = time.monotonic()
        st, payload = tax.http(port, "GET", "/api/categories", timeout=3.0)
        read_elapsed2 = time.monotonic() - read_t0
        CHECKS.eq(st, 200, "写请求等待 shared 期间 GET /api/categories 仍 200")
        CHECKS.ok(read_elapsed2 < 1.2, "GET /api/categories 未被阻塞", "%.3fs" % read_elapsed2)
        time.sleep(0.2)
        CHECKS.ok(all(th.is_alive() for th in threads), "等待 0.75s 后写请求仍被 shared 锁挡住")
    finally:
        if held is not None:
            held.release()

    for th in threads:
        th.join(timeout=10.0)
    CHECKS.ok(all(not th.is_alive() for th in threads), "释放 shared 后所有等待的写请求完成")
    patch = results.get("patch") or {}
    folder = results.get("folder") or {}
    CHECKS.eq(patch.get("status"), 200, "释放后 PATCH artist → 200")
    CHECKS.ok(patch.get("elapsed", 0) >= 0.55, "PATCH artist 确实等待到外部释放之后", "%.3fs" % patch.get("elapsed", 0))
    patch_payload = patch.get("payload") if isinstance(patch.get("payload"), dict) else {}
    artist = patch_payload.get("artist") if isinstance(patch_payload.get("artist"), dict) else {}
    CHECKS.eq(artist.get("sub_tags"), ["日系"], "PATCH artist 在释放后写入并去重")
    CHECKS.eq(folder.get("status"), 201, "释放后 POST folder → 201")
    CHECKS.ok(folder.get("elapsed", 0) >= 0.55, "POST folder 确实等待到外部释放之后", "%.3fs" % folder.get("elapsed", 0))
    folder_payload = folder.get("payload") if isinstance(folder.get("payload"), dict) else {}
    folder_obj = folder_payload.get("folder") if isinstance(folder_payload.get("folder"), dict) else {}
    created_id = folder_obj.get("id") or ""
    CHECKS.ok(bool(created_id), "释放后 POST folder 返回 created folder id", created_id)

    st, payload = tax.http(port, "GET", "/api/artists/%s" % PLAIN_ID)
    got = payload.get("artist") if isinstance(payload, dict) and isinstance(payload.get("artist"), dict) else {}
    CHECKS.eq(st, 200, "读回 PATCH 后的 artist → 200")
    CHECKS.eq(got.get("sub_tags"), ["日系"], "持久化读回 sub_tags=['日系']")
    # 清理：恢复 sub_tags=[] 并删除探针文件夹（同样走共享锁）
    st, payload = tax.http(port, "PATCH", "/api/artists/%s" % PLAIN_ID, body={"sub_tags": []})
    CHECKS.eq(st, 200, "清理恢复 sub_tags=[] → 200")
    if created_id:
        st, payload = tax.http(port, "DELETE", "/api/folders/%s" % created_id)
        CHECKS.eq(st, 200, "清理删除探针文件夹 → 200")
    st, payload = tax.http(port, "GET", "/api/artists/%s" % PLAIN_ID)
    got = payload.get("artist") if isinstance(payload, dict) and isinstance(payload.get("artist"), dict) else {}
    CHECKS.eq(got.get("sub_tags"), [], "清理后 sub_tags 恢复 []")


def main():
    parser = argparse.ArgumentParser(description="curated 共享锁 ↔ server.py HTTP 写入口集成回归（隔离副本 + 独立端口）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="隔离端口，默认 %d（避开真实 8788）" % DEFAULT_PORT)
    parser.add_argument("--keep", action="store_true", help="保留临时副本目录便于排查")
    args = parser.parse_args()
    if args.port in (8788, 8801, 8804, 8795, 8796, 8797, 8806, 8813, 8814):
        print("拒绝使用保留端口 %d；请换一个隔离端口（默认 8817）。" % args.port)
        return 2
    if not tax.port_free(args.port):
        print("端口 %d 已被占用，请先确认不是真实服务并释放端口。" % args.port)
        return 2

    print("=" * 78)
    print("curated 共享锁 ↔ server.py 写入口集成回归（隔离 data + 端口 %d）" % args.port)
    print("=" * 78)
    real_before = tax.real_hashes()
    root_tmp = Path(tempfile.mkdtemp(prefix="curated_lock_test_"))
    handle = None
    try:
        data_dir = tax.build_isolated_data(root_tmp)
        stub_path = tax.write_stub(root_tmp)
        calls_log = root_tmp / "stub_calls.jsonl"
        server_log = root_tmp / "server.log"
        calls_log.write_text("", encoding="utf-8")
        handle = tax.ServerHandle(args.port, data_dir, stub_path, calls_log, server_log)
        try:
            health = handle.start("normal")
            CHECKS.ok(isinstance(health, dict) and health.get("ok"), "隔离 server 启动健康检查通过")
            check_error_mappings(data_dir)
            check_http_lock_behavior(args.port, data_dir)
        except Exception:
            CHECKS.fail("测试执行异常：" + traceback.format_exc(limit=12))
            traceback.print_exc()
        finally:
            handle.stop()
        CHECKS.ok(tax.port_free(args.port), "测试结束端口 %d 已释放" % args.port)
    finally:
        real_after = tax.real_hashes()
        changed_static = [rel for rel in tax.REAL_STATIC_FILES if real_before.get(rel) != real_after.get(rel)]
        CHECKS.eq(changed_static, [], "真实 data 静态文件（folders/settings）前后 hash 不变")
        changed_active = [rel for rel in tax.REAL_ACTIVE_FILES if real_before.get(rel) != real_after.get(rel)]
        if changed_active:
            print("  注意：真实活跃文件被外部（运行中的 DSH/同步）变更（非本测试）：%s" % ", ".join(changed_active))
        else:
            print("  真实 data 关键文件前后 hash 完全一致（本测试未写真实 data）")
        if not args.keep:
            try:
                import shutil
                shutil.rmtree(root_tmp, ignore_errors=True)
            except Exception:
                pass
        else:
            print("  保留临时副本：%s" % root_tmp)

    print("\n" + "=" * 78)
    print("结果：通过 %d / 失败 %d / 跳过 %d" % (CHECKS.passed, CHECKS.failed, CHECKS.skipped))
    if CHECKS.failures:
        print("失败详情：")
        for msg in CHECKS.failures:
            print("  - " + msg)
    print("=" * 78)
    return 0 if CHECKS.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
