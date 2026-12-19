# -*- coding: utf-8 -*-
"""Offline fake-API tests for the EaglePage image detection/repair flow.

Run: python -X utf8 tools/test_qt_eagle_repair_fake.py
No network, no Eagle, no data writes. QApplication uses the offscreen platform.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_SCALE_FACTOR", "1")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

from qt_app.api import ApiError  # noqa: E402
from qt_app.pages.eagle_page import (  # noqa: E402
    EaglePage,
    REPAIR_DRY_TIMEOUT,
    REPAIR_PATH,
    REPAIR_REAL_TIMEOUT,
)

APP = QApplication.instance() or QApplication([])
CHECKS = 0


def ok(cond, label):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(label)
    print("  PASS  %s" % label)


def sample_folders():
    return {
        "ok": True,
        "available": True,
        "root_exists": True,
        "root_folder_id": "MXQE7V5IIAEAC",
        "root_name": "画师收集器",
        "linked_count": 1,
        "total": 2,
        "folders": [
            {
                "id": "cat1", "name": "插画", "path": "插画", "parent_id": "MXQE7V5IIAEAC",
                "depth": 0, "item_count": 0, "descendant_count": 154, "in_root": False,
                "linked_artist_id": None, "linked_artist_name": None,
            },
            {
                "id": "a1", "name": "画师A", "path": "插画 / 画师A", "parent_id": "cat1",
                "depth": 1, "item_count": 154, "descendant_count": 0, "in_root": False,
                "linked_artist_id": "a1", "linked_artist_name": "画师A",
            },
        ],
    }


class FakeApi:
    def __init__(self, post_responses=None, folders_factory=None):
        self.folders_factory = folders_factory or sample_folders
        self.folders_calls = 0
        self.post_calls = []
        self.post_responses = list(post_responses or [])

    def eagle_folders(self):
        self.folders_calls += 1
        return self.folders_factory()

    def post(self, path, body=None, **kw):
        self.post_calls.append((path, dict(body or {}), dict(kw)))
        if self.post_responses:
            item = self.post_responses.pop(0)
        else:
            item = {"ok": True, "checked": 0, "healthy": 0, "broken": 0, "would_repair": 0,
                    "repaired": 0, "failed": 0, "message": ""}
        if callable(item):
            item = item(body or {})
        if isinstance(item, BaseException):
            raise item
        return item


class FakeShell:
    def __init__(self, api):
        self.api = api
        self.mode = "sync"
        self.queue = []
        self.toasts = []
        self.opened = []

    def run_async(self, fn, on_ok, on_err, owner=None):
        if self.mode == "manual":
            self.queue.append((fn, on_ok, on_err))
            return
        try:
            on_ok(fn())
        except Exception as exc:  # noqa: BLE001
            on_err(exc)

    def drain(self):
        while self.queue:
            fn, on_ok, on_err = self.queue.pop(0)
            try:
                on_ok(fn())
            except Exception as exc:  # noqa: BLE001
                on_err(exc)

    def toast(self, text, kind="info"):
        self.toasts.append((text, kind))

    def show_artist(self, artist_id):
        self.opened.append(artist_id)


def make_page(post_responses=None, folders_factory=None):
    api = FakeApi(post_responses=post_responses, folders_factory=folders_factory)
    shell = FakeShell(api)
    page = EaglePage(shell)
    page.resize(1180, 780)
    return page, api, shell


def dry_payload(checked=154, healthy=150, broken=4, would=3):
    return {
        "ok": True, "dry_run": True, "checked": checked, "healthy": healthy,
        "broken": broken, "would_repair": would, "repaired": 0, "failed": 0,
        "message": "只读检测完成：发现 %d 张破损，其中 %d 张可重新下载修复。" % (broken, would),
    }


def real_payload(checked=154, healthy=151, repaired=3, failed=0, ok_flag=True, message=""):
    return {
        "ok": ok_flag, "dry_run": False, "checked": checked, "healthy": healthy,
        "broken": repaired + failed, "repaired": repaired, "failed": failed,
        "message": message,
    }


def test_controls_initial():
    print("[1] 初始按钮/提示条状态")
    page, api, _ = make_page()
    ok(page._repair_btn is not None, "存在修复按钮")
    ok(page._repair_btn.objectName() == "eagleRepairBtn", "按钮 objectName=eagleRepairBtn")
    ok(page._repair_btn.text() == "检测并修复图片", "按钮文案=检测并修复图片")
    ok(page._repair_btn.isEnabled(), "初始按钮可用")
    ok(page._repair_panel.isHidden(), "初始修复提示条隐藏")
    ok(page._repair_phase == "idle", "初始 phase=idle")
    ok(page._repair_busy is False, "初始非 busy")
    ok(len(api.post_calls) == 0, "构造页面不调用 POST")


def test_healthy():
    print("[2] dry-run 全部健康")
    page, api, _ = make_page([{
        "ok": True, "dry_run": True, "checked": 154, "healthy": 154, "broken": 0,
        "would_repair": 0, "repaired": 0, "failed": 0, "message": "154 张图片全部健康",
    }])
    confirmed = []
    page._confirm_repair = lambda *a: confirmed.append(a) or True
    page._on_repair_clicked()
    ok(len(api.post_calls) == 1, "只发了一次 POST")
    path, body, kw = api.post_calls[0]
    ok(path == REPAIR_PATH == "/api/eagle/repair-images", "POST 路径正确")
    ok(body == {"dry_run": True}, "body 仅为 dry_run=true")
    ok(kw.get("timeout") == REPAIR_DRY_TIMEOUT and REPAIR_DRY_TIMEOUT >= 300.0,
       "检测使用独立超时且至少 300s（当前 %.0fs）" % REPAIR_DRY_TIMEOUT)
    ok(REPAIR_REAL_TIMEOUT >= 900.0, "真实修复使用独立超时且至少 900s")
    ok(confirmed == [], "健康时绝不弹确认、不触发真实修复")
    ok(page._repair_phase == "healthy", "phase=healthy")
    ok(page._repair_kind == "ok", "提示条 kind=ok")
    ok("全部健康" in page._repair_title.text(), "标题显示全部健康")
    ok("154" in page._repair_detail.text() and "无需修复" in page._repair_detail.text(), "详情含 154 与无需修复")
    ok(page._repair_panel.isHidden() is False, "修复提示条可见")
    ok(page._repair_btn.isEnabled() and page._repair_btn.text() == "检测并修复图片", "按钮恢复可用/文案")
    ok(page._repair_busy is False, "非 busy")
    ok(api.folders_calls == 0, "健康检测不刷新列表")


def test_broken_confirm_and_repair():
    print("[3] 有破图 → 确认 → 真实修复成功 → 刷新")
    page, api, _ = make_page([
        dry_payload(154, 150, 4, 3),
        real_payload(154, 151, 3, 0, True, "已修复 3 张，失败 0 张"),
    ])
    calls = []
    page._confirm_repair = lambda *a: calls.append(a) or True
    page._on_repair_clicked()
    ok(len(api.post_calls) == 2, "先 dry-run 再真实修复，共 2 次 POST")
    ok(api.post_calls[0][0] == REPAIR_PATH and api.post_calls[0][1] == {"dry_run": True}, "第 1 次 POST 为 dry_run=true")
    ok(api.post_calls[1][0] == REPAIR_PATH and api.post_calls[1][1] == {"dry_run": False}, "第 2 次 POST 为 dry_run=false")
    ok(api.post_calls[1][2].get("timeout") == REPAIR_REAL_TIMEOUT, "真实修复使用 900s 超时")
    ok(calls == [(154, 150, 4, 3, 1)], "确认框收到 checked/healthy/broken/would/unrepairable")
    ok(page._repair_phase == "repaired", "phase=repaired")
    ok(page._repair_kind == "ok", "修复成功 kind=ok")
    ok(page._repair_title.text() == "图片修复完成", "标题=图片修复完成")
    detail = page._repair_detail.text()
    ok("已修复 3 张" in detail and "失败 0 张" in detail and "已修复 3 张，失败 0 张" in detail, "详情含计数与服务 message")
    ok(page._repair_btn.isEnabled() and page._repair_btn.text() == "检测并修复图片", "修复完成后按钮恢复")
    ok(page._repair_busy is False, "修复完成后非 busy")
    ok(api.folders_calls == 1, "真实修复完成后自动 GET 刷新一次")
    ok(page._data is not None and len(page._data["folders"]) == 2, "刷新后列表数据仍在")
    ok(page._repair_result["repaired"] == 3, "保存最后一次修复结果")
    ok(page._repair_panel.isHidden() is False, "修复后提示条仍可见")


def test_cancel():
    print("[4] 有破图 → 用户取消：绝不发 real")
    page, api, _ = make_page([dry_payload(154, 152, 2, 2)])
    calls = []
    page._confirm_repair = lambda *a: calls.append(a) or False
    page._on_repair_clicked()
    ok(len(api.post_calls) == 1, "取消后仅 1 次只读 POST")
    ok(api.post_calls[0][1] == {"dry_run": True}, "唯一 POST 是 dry-run")
    ok(calls == [(154, 152, 2, 2, 0)], "确认框参数正确")
    ok(page._repair_phase == "cancelled", "phase=cancelled")
    ok(page._repair_kind == "warn", "取消 kind=warn")
    detail = page._repair_detail.text()
    ok("发现 2 张破损图片" in page._repair_title.text(), "提示标题保留发现数")
    ok("已取消修复" in detail and "未下载或修改任何图片" in detail, "详情明确说明已取消且未修改")
    ok(page._repair_btn.isEnabled() and page._repair_btn.text() == "检测并修复图片", "取消后按钮恢复")
    ok(api.folders_calls == 0, "取消不刷新")


def test_unrepairable_and_failure_payload():
    print("[5] 不可修复计数 + 确认框异常安全取消")
    page, api, _ = make_page([dry_payload(154, 152, 2, 0)])
    calls = []
    page._confirm_repair = lambda *a: calls.append(a) or False
    page._on_repair_clicked()
    ok(calls == [(154, 152, 2, 0, 2)], "不可修复=broken-would=2 传给确认框")
    detail = page._repair_detail.text()
    ok("0 张可重新下载修复" in detail and "2 张暂时无法自动修复" in detail, "详情显示可修复/不可修复数")
    ok(page._repair_phase == "cancelled" and len(api.post_calls) == 1, "确认取消不修复")

    page2, api2, _ = make_page([dry_payload(154, 152, 2, 2)])
    page2._confirm_repair = lambda *a: (_ for _ in ()).throw(RuntimeError("对话框无法显示"))
    page2._on_repair_clicked()
    ok(len(api2.post_calls) == 1, "确认框抛异常时仍绝不发 real")
    ok(page2._repair_phase == "cancelled" and page2._repair_kind == "warn", "确认框异常按安全取消处理")
    ok("确认窗口未能打开" in page2._repair_detail.text() and "未执行修复" in page2._repair_detail.text(), "异常说明清晰")
    ok(page2._repair_btn.isEnabled(), "异常后按钮仍可用")


def test_dry_errors():
    print("[6] dry-run 各类失败的中文提示")
    cases = [
        ("503", ApiError("media_repair_unavailable", status=503, code="media_repair_unavailable"),
         ["暂时不可用", "503", "media_repair_unavailable"]),
        ("404", ApiError("not found", status=404, code="not_found"), ["404", "不支持", "重启"]),
        ("timeout", ApiError("HTTPConnectionPool: Read timed out.", status=0, code="timeout"), ["超时", "重试"]),
    ]
    for name, exc, needles in cases:
        page, api, _ = make_page([exc])
        page._on_repair_clicked()
        ok(page._repair_phase == "failed" and page._repair_kind == "error", "%s: phase=failed, kind=error" % name)
        title = page._repair_title.text()
        detail = page._repair_detail.text()
        ok("图片检测失败" in title, "%s: 标题=图片检测失败" % name)
        for needle in needles:
            ok(needle in detail, "%s: 提示含“%s”" % (name, needle))
        ok(page._repair_btn.isEnabled() and page._repair_btn.text() == "检测并修复图片", "%s: 按钮恢复" % name)
        ok(len(api.post_calls) == 1, "%s: 失败不重试、不发 real" % name)

    page, api, _ = make_page([{
        "ok": False, "checked": 0, "healthy": 0, "broken": 0, "would_repair": 0,
        "repaired": 0, "failed": 0, "message": "数据库忙碌，请稍后重试",
    }])
    page._on_repair_clicked()
    ok(page._repair_phase == "failed" and page._repair_kind == "error", "ok=false: phase=failed, kind=error")
    ok("数据库忙碌" in page._repair_detail.text(), "ok=false: 显示服务 message")
    ok(len(api.post_calls) == 1 and page._repair_btn.isEnabled(), "ok=false: 不发 real，按钮恢复")

    page, api, _ = make_page(["not-a-dict"])
    page._on_repair_clicked()
    ok(page._repair_phase == "failed" and "无法识别" in page._repair_detail.text(), "非对象响应: 可读失败提示")
    ok(page._repair_btn.isEnabled(), "非对象响应: 按钮恢复")


def test_missing_post():
    print("[7] API 客户端缺少 post：只读页不崩溃")
    class NoPostApi:
        def eagle_folders(self):
            return sample_folders()

    api = NoPostApi()
    shell = FakeShell(api)
    page = EaglePage(shell)
    page._on_repair_clicked()
    ok(page._repair_phase == "failed" and page._repair_kind == "error", "缺 post: 可读失败")
    ok("不支持图片修复接口" in page._repair_detail.text(), "缺 post: 说明原因")
    ok(page._repair_btn.isEnabled(), "缺 post: 按钮仍可用")
    ok(shell.toasts == [], "缺 post: 不弹额外 toast")


def test_real_errors():
    print("[8] 真实修复失败：503 / 非对象 / HTTP200+ok=false 带计数")
    # 503
    page, api, _ = make_page([
        dry_payload(154, 152, 2, 2),
        ApiError("修复服务连接中断", status=503, code="media_repair_unavailable"),
    ])
    page._confirm_repair = lambda *a: True
    page._on_repair_clicked()
    ok(len(api.post_calls) == 2 and api.post_calls[1][1] == {"dry_run": False}, "503: 已发 real 请求")
    ok(page._repair_phase == "failed" and page._repair_kind == "error", "503: phase=failed, kind=error")
    ok(page._repair_title.text() == "图片修复失败", "503: 标题=图片修复失败")
    detail = page._repair_detail.text()
    ok("503" in detail and "暂时不可用" in detail and "修复服务连接中断" in detail, "503: 中文错误含原因")
    ok(page._repair_btn.isEnabled() and page._repair_btn.text() == "检测并修复图片", "503: 按钮恢复")
    ok(api.folders_calls == 1, "503: 仍刷新一次目录状态")

    # real timeout
    page, api, _ = make_page([
        dry_payload(154, 152, 2, 2),
        ApiError("request timed out", status=0, code="timeout"),
    ])
    page._confirm_repair = lambda *a: True
    page._on_repair_clicked()
    detail = page._repair_detail.text()
    ok("超时" in detail and "请勿重复提交" in detail, "real timeout: 提示可能仍在后台、勿重复提交")
    ok(page._repair_phase == "failed" and api.folders_calls == 1, "real timeout: 状态并刷新")

    # non-dict payload with ok=true: should fall to error, not falsely report success
    page, api, _ = make_page([dry_payload(154, 152, 2, 2), "not-a-dict"])
    page._confirm_repair = lambda *a: True
    page._on_repair_clicked()
    ok(page._repair_phase == "failed" and page._repair_kind == "error", "real 非对象: 失败而非假成功")
    ok(page._repair_btn.isEnabled(), "real 非对象: 按钮恢复")
    ok(api.folders_calls == 1, "real 非对象: 刷新")

    # HTTP 200 + ok=false with counts, raised as ApiError(payload) by ApiClient -> partial
    bad = ApiError(
        "2 张修复成功，1 张失败", status=200, code="repair_partial",
        payload={"ok": False, "dry_run": False, "checked": 154, "healthy": 151, "broken": 3,
                 "repaired": 2, "failed": 1, "message": "2 张修复成功，1 张失败"},
    )
    page, api, _ = make_page([dry_payload(154, 150, 4, 3), bad])
    page._confirm_repair = lambda *a: True
    page._on_repair_clicked()
    ok(page._repair_phase == "partial" and page._repair_kind == "error", "HTTP200+ok=false+计数: phase=partial, kind=error")
    title = page._repair_title.text()
    detail = page._repair_detail.text()
    ok("部分完成" in title and "1 张失败" in title, "部分失败标题含失败数")
    ok("已修复 2 张" in detail and "失败 1 张" in detail, "部分失败详情含已修复/失败")
    ok("2 张修复成功，1 张失败" in detail, "部分失败详情含服务 message")
    ok(page._repair_btn.isEnabled() and api.folders_calls == 1, "部分失败: 按钮恢复并刷新")


def test_real_zero_repaired_warning():
    print("[9] 真实修复返回 ok=true 但 repaired=0：不谎报成功")
    page, api, _ = make_page([
        dry_payload(154, 152, 2, 2),
        {"ok": True, "dry_run": False, "checked": 154, "healthy": 152, "broken": 2,
         "would_repair": 0, "repaired": 0, "failed": 0, "message": ""},
    ])
    page._confirm_repair = lambda *a: True
    page._on_repair_clicked()
    ok(page._repair_phase == "warning" and page._repair_kind == "warn", "repaired=0: phase=warning, kind=warn")
    ok("未生效" in page._repair_title.text(), "repaired=0: 标题提醒未生效")
    detail = page._repair_detail.text()
    ok("已修复 0 张" in detail and "检测到 2 张可修复图片" in detail, "repaired=0: 详情说明 0 与待修复数")
    ok(page._repair_btn.isEnabled() and api.folders_calls == 1, "repaired=0: 按钮恢复并刷新")


def test_busy_double_click():
    print("[10] 进行中 busy/二次点击防重")
    page, api, shell = make_page([{
        "ok": True, "dry_run": True, "checked": 154, "healthy": 154, "broken": 0,
        "would_repair": 0, "repaired": 0, "failed": 0, "message": "",
    }])
    shell.mode = "manual"
    page._on_repair_clicked()
    ok(page._repair_busy is True, "发起后 busy=true")
    ok(page._repair_btn.isEnabled() is False, "busy 时按钮禁用")
    ok(page._repair_btn.text() == "正在检测…", "busy 时按钮显示检测中")
    ok(page._repair_kind == "busy" and "正在检测图片" in page._repair_title.text(), "busy 时显示检测中提示条")
    ok(len(api.post_calls) == 0, "manual runner 尚未执行 fn，POST 未发")
    page._on_repair_clicked()
    ok(len(shell.queue) == 1, "busy 时二次点击被忽略，仍只有一个任务")
    shell.drain()
    ok(len(api.post_calls) == 1, "任务完成后只发过一次 POST")
    ok(page._repair_busy is False and page._repair_btn.isEnabled(), "完成后 busy=false 且按钮可用")
    ok(page._repair_btn.text() == "检测并修复图片", "完成后按钮文案恢复")
    ok(page._repair_phase == "healthy" and page._repair_kind == "ok", "完成后显示健康结果")


def test_pending_refresh_after_loading():
    print("[11] 修复结束时目录仍在加载：刷新延后且不丢")
    page, api, _ = make_page()
    page._loading = True
    page._pending_repair_would = 1
    page._on_repair_real_ok(real_payload(154, 153, 1, 0, True, ""))
    ok(page._repair_phase == "repaired" and page._repair_kind == "ok", "结果先正常展示")
    ok(page._repair_after_refresh is True, "标记待刷新")
    ok(api.folders_calls == 0, "正在加载时不重复发 GET")
    page._loading = False
    page._flush_repair_refresh()
    ok(api.folders_calls == 1, "加载结束后补发一次 GET")
    ok(page._repair_after_refresh is False, "待刷新标记清零")
    ok(page._repair_kind == "ok" and "图片修复完成" in page._repair_title.text(), "刷新后修复结果仍保留")


def test_confirmation_dialog_buttons():
    print("[12] 真实 QMessageBox：默认/取消按钮为“暂不修复”，立即修复返回 True")
    page, _, _ = make_page()
    page._repair_result = {"message": "3 张可修复"}

    def grab(click_text):
        state = {}

        def act():
            try:
                w = QApplication.activeModalWidget()
                state["is_messagebox"] = isinstance(w, QMessageBox)
                if not isinstance(w, QMessageBox):
                    return
                state["title"] = w.windowTitle()
                state["text"] = w.text()
                state["info"] = w.informativeText()
                state["buttons"] = [b.text() for b in w.buttons()]
                default = w.defaultButton()
                state["default"] = default.text() if default is not None else ""
                target = default if default is not None and default.text() == click_text else None
                if target is None:
                    for b in w.buttons():
                        if b.text() == click_text:
                            target = b
                            break
                if target is not None:
                    target.click()
                else:
                    w.reject()
            except Exception as exc:  # noqa: BLE001
                state["error"] = repr(exc)
                w = QApplication.activeModalWidget()
                if w is not None:
                    w.reject()

        QTimer.singleShot(150, act)
        return page._confirm_repair(154, 150, 4, 3, 1), state

    res, st = grab("暂不修复")
    ok(res is False, "取消按钮返回 False")
    ok(st.get("error") is None and st.get("is_messagebox") is True, "QMessageBox 正常弹出")
    ok(st.get("title") == "修复破损图片", "弹窗标题正确")
    ok(st.get("text") == "发现 4 张破损图片", "弹窗主文案含破损数")
    ok(st.get("default") == "暂不修复", "默认按钮/Enter 为暂不修复")
    ok("立即修复" in st.get("buttons", []) and "暂不修复" in st.get("buttons", []), "提供立即修复与暂不修复按钮")
    info = st.get("info", "")
    ok("共检查 154 张" in info and "健康 150 张" in info and "3 张可重新下载修复" in info and "1 张暂时无法自动修复" in info, "弹窗信息含三类计数")
    ok("覆盖对应本地文件" in info and "更新受影响的 Eagle 条目" in info, "弹窗明确真实修复的影响")
    ok("3 张可修复" in info, "弹窗包含服务 message")

    res, st = grab("立即修复")
    ok(res is True, "立即修复按钮返回 True")
    ok(st.get("error") is None and st.get("is_messagebox") is True, "第二次 QMessageBox 正常弹出")
    ok(st.get("default") == "暂不修复", "默认按钮始终安全为暂不修复")


def main():
    if "--dialog" in sys.argv:
        # QMessageBox 在当前 Qt 的 offscreen 插件下会访问冲突（QDialog 正常）。
        # 仅此真实弹窗用例需用 Windows 平台单独跑：
        #   QT_QPA_PLATFORM=windows python -X utf8 data/logs/test_qt_eagle_repair_fake.py --dialog
        tests = [test_confirmation_dialog_buttons]
    else:
        tests = [
            test_controls_initial, test_healthy, test_broken_confirm_and_repair, test_cancel,
            test_unrepairable_and_failure_payload, test_dry_errors, test_missing_post,
            test_real_errors, test_real_zero_repaired_warning, test_busy_double_click,
            test_pending_refresh_after_loading,
        ]
        print("  NOTE  真实 QMessageBox 弹窗在 offscreen 下不执行；请用 --dialog + Windows 平台单测")
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            import traceback
            print("  FAIL  %s: %r" % (fn.__name__, exc))
            traceback.print_exc()
    print("\nRESULT: %d checks, %d failed (tests: %d/%d passed)" % (
        CHECKS, failed, len(tests) - failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
