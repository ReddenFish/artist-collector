# -*- coding: utf-8 -*-
"""进度中心（ProgressHub）验证：更新预览任务进度源 + FollowingPage 上报（offscreen fake）。

覆盖：
- 单元：begin/update/finish/reset 快照字段、done 夹取、幂等、信号顺序、多任务、task_id 复用；
- 线程：Python 工作线程 emit，QObject 槽在 GUI 线程按顺序收到 started→progress→finished；
- 集成（复用 tools/test_qt_following_new_round.py 的 FakeApi/Harness，仅内存 fake，不联网、不写 data）：
  1) 待采集批量「更新预览与信息」成功：1 个任务 total=10，done 1..10 与画师名逐一对应，ok=True；
  2) import 批量与 XHS 单条不上报；
  3) 批量取消：ok=False，汇总「已取消：更新预览与信息 4/10 …」，done=4；
  4) 部分失败：ok=False，汇总「已更新 9 位 · 失败 1 位」，done=10；
  5) HTTP 中断：ok=False，汇总「更新预览与信息中断 4/10 … 原因：…」，done=4；
  6) 单行「更新预览图」：total=1，成功 ok=True（自动导入并更新）/ HTTP 失败 ok=False / 上游错误 ok=False。
运行：
    python -X utf8 tools/test_qt_progress_hub.py
"""
import os
import sys
import threading
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
for _p in (ROOT, TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# 导入 base 会创建 offscreen QApplication、apply_app_theme；不会运行它的 main()。
import test_qt_following_new_round as base  # noqa: E402
from PyQt5.QtCore import QObject, QThread, pyqtSlot  # noqa: E402

from qt_app.progress_hub import ProgressHub, progress_hub  # noqa: E402

MAIN_TID = int(QThread.currentThreadId())
app = base.app
pump = base.pump
wait = base.wait

results = []


def check(label, cond, detail=""):
    ok = bool(cond)
    results.append((label, ok, "" if ok else str(detail)[:400]))
    print(("[PASS] " if ok else "[FAIL] ") + label + ("" if ok or not detail else "  :: " + str(detail)[:600]))
    return ok


# ===========================================================================
# GUI 线程信号记录器（模拟 shell 浮层的订阅者）
# ===========================================================================
class HubRecorder(QObject):
    def __init__(self):
        super().__init__()
        self.clear()

    def clear(self):
        self.started = []
        self.progress = []
        self.finished = []
        self.changed = []
        self.off_thread = []

    def _tid(self, what):
        if int(QThread.currentThreadId()) != MAIN_TID:
            self.off_thread.append(what)

    @pyqtSlot(str, str, str, int)
    def on_started(self, task_id, kind, label, total):
        self._tid("started")
        self.started.append({
            "task_id": str(task_id), "kind": str(kind), "label": str(label), "total": int(total),
        })

    @pyqtSlot(str, int, int, str, str)
    def on_progress(self, task_id, done, total, label, detail):
        self._tid("progress")
        self.progress.append({
            "task_id": str(task_id), "done": int(done), "total": int(total),
            "label": str(label), "detail": str(detail),
        })

    @pyqtSlot(str, str, bool)
    def on_finished(self, task_id, summary, ok):
        self._tid("finished")
        self.finished.append({"task_id": str(task_id), "summary": str(summary), "ok": bool(ok)})

    @pyqtSlot(dict)
    def on_changed(self, snap):
        self._tid("changed")
        self.changed.append(snap)


hub = progress_hub()
rec = HubRecorder()
hub.taskStarted.connect(rec.on_started)
hub.taskProgress.connect(rec.on_progress)
hub.taskFinished.connect(rec.on_finished)
hub.changed.connect(rec.on_changed)


def reset_singleton():
    hub.reset(emit=False)
    rec.clear()
    pump(30)


def increments(progress_list):
    """把 taskProgress 序列压缩成 done 真正增加的 (done, detail) 列表。

    首个请求批次开始时会发一条 done=0 的 detail 更新（不携带新完成量），不算增量；
    每次完成一条，done 严格 +1，detail 为刚完成的画师名。
    """
    out = []
    last = 0
    for p in progress_list:
        if p["done"] > last:
            out.append((p["done"], p["detail"]))
            last = p["done"]
    return out


def snapshot_task(snap, task_id):
    for t in (snap or {}).get("tasks") or []:
        if t.get("task_id") == task_id:
            return t
    return None


# ===========================================================================
# 一、ProgressHub 单元测试
# ===========================================================================
def run_unit_tests():
    h = ProgressHub()
    events = []
    h.taskStarted.connect(lambda tid, k, lab, tot: events.append(("started", tid, k, lab, tot)))
    h.taskProgress.connect(lambda tid, d, tot, lab, det: events.append(("progress", tid, d, tot, lab, det)))
    h.taskFinished.connect(lambda tid, sm, ok: events.append(("finished", tid, sm, ok)))
    h.changed.connect(lambda s: events.append(("changed", s["active"], s["running_count"])))

    tid = h.begin("refresh", "更新预览", 3, "画师A")
    snap = h.snapshot()
    task = snapshot_task(snap, tid)
    check("U1 begin 返回非空 task_id", isinstance(tid, str) and len(tid) > 0, tid)
    check(
        "U1 begin 快照：active/running_count/tasks/latest",
        snap["active"] is True and snap["running_count"] == 1 and len(snap["tasks"]) == 1
        and snap["latest"] is None,
        f"active={snap['active']} rc={snap['running_count']} latest={snap['latest']}",
    )
    check(
        "U1 任务字段：kind/label/total/done/detail/state/ok=null",
        task is not None and task["kind"] == "refresh" and task["label"] == "更新预览"
        and task["total"] == 3 and task["done"] == 0 and task["detail"] == "画师A"
        and task["state"] == "running" and task["ok"] is None and task["summary"] == "",
        task,
    )
    check("U1 begin 信号顺序 started→changed", [e[0] for e in events] == ["started", "changed"], events[:4])
    check("U1 active()/tasks()/latest()/get()", h.active() is True and len(h.tasks()) == 1
          and h.latest() is None and h.get(tid)["task_id"] == tid, (h.active(), h.latest()))

    events.clear()
    r = h.update(tid, done=1, detail="画师B")
    snap = h.snapshot()
    task = snapshot_task(snap, tid)
    check("U2 update(done=1, detail=画师B) 生效并可查询",
          task["done"] == 1 and task["detail"] == "画师B" and r["done"] == 1, task)
    check(
        "U2 taskProgress 携带 task_id/done/total/label/detail，顺序 progress→changed",
        len(events) == 2 and events[0] == ("progress", tid, 1, 3, "更新预览", "画师B")
        and events[1][0] == "changed",
        events,
    )

    h.update(tid, done=99)
    check("U3 done 超过 total 时夹到 total", snapshot_task(h.snapshot(), tid)["done"] == 3,
          snapshot_task(h.snapshot(), tid)["done"])
    h.update(tid, done=-5)
    check("U3 done 为负时夹到 0", snapshot_task(h.snapshot(), tid)["done"] == 0,
          snapshot_task(h.snapshot(), tid)["done"])
    h.update(tid, done=2)
    # total=0 不设上限
    tid_unbounded = h.begin("refresh", "更新预览", 0, "X")
    h.update(tid_unbounded, done=5)
    check("U3 total=0 时不设上限（done=5 保持 5）", h.get(tid_unbounded)["done"] == 5,
          h.get(tid_unbounded)["done"])
    h.finish(tid_unbounded, "无上限任务", True)

    events.clear()
    fin = h.finish(tid, "更新预览完成 · 已更新 2 位 · 失败 0 位", True)
    snap = h.snapshot()
    latest = snap["latest"]
    check("U4 finish 返回任务快照，state=finished/ok=True/summary/finished_at",
          fin is not None and fin["state"] == "finished" and fin["ok"] is True
          and "已更新 2 位" in fin["summary"] and fin["finished_at"] >= fin["started_at"],
          fin)
    check("U4 finish 后 active=False、running_count=0、tasks=[]、latest 保存汇总/done/total",
          snap["active"] is False and snap["running_count"] == 0 and snap["tasks"] == []
          and latest is not None and latest["task_id"] == tid and latest["done"] == 2
          and latest["total"] == 3 and latest["ok"] is True and latest["summary"].startswith("更新预览完成"),
          snap)
    check("U4 get() 在结束后仍可按 id 查到 latest", h.get(tid)["task_id"] == tid, h.get(tid))
    check("U4 finish 信号顺序 finished→changed",
          [e[0] for e in events][:2] == ["finished", "changed"]
          and events[0][3] is True and events[0][1] == tid,
          events)
    events.clear()
    fin_again = h.finish(tid, "重复 finish", True)
    upd_after = h.update(tid, done=3)
    check("U4 finish/update 幂等：结束后返回 None 且不再发信号",
          fin_again is None and upd_after is None and events == [], (fin_again, upd_after, events))

    # 多任务：并存的 started/changed 顺序、乱序结束、latest 跟随最近结束
    h2 = ProgressHub()
    t1 = h2.begin("refresh", "更新预览", 2, "甲")
    t2 = h2.begin("refresh", "更新预览", 1, "乙")
    s = h2.snapshot()
    check("U5 多任务：tasks 保持开始顺序，running_count=2",
          [t["task_id"] for t in s["tasks"]] == [t1, t2] and s["running_count"] == 2, s["tasks"])
    h2.update(t1, 1)
    h2.finish(t1, "甲完成", True)
    s = h2.snapshot()
    check("U5 乱序结束 t1 后：active 仍 True、tasks=[t2]、latest=t1",
          s["active"] is True and [t["task_id"] for t in s["tasks"]] == [t2]
          and s["latest"]["task_id"] == t1 and s["latest"]["summary"] == "甲完成",
          s)
    h2.finish(t2, "乙失败", False)
    s = h2.snapshot()
    check("U5 全部结束：active False、latest=t2 ok=False、tasks=[]",
          s["active"] is False and s["latest"]["task_id"] == t2 and s["latest"]["ok"] is False
          and s["tasks"] == [], s)

    # reset
    t3 = h2.begin("refresh", "更新预览", 1, "丙")
    reset_events = []
    h2.changed.connect(lambda s: reset_events.append(s.copy()))
    h2.reset(emit=False)
    s = h2.snapshot()
    check("U6 reset(emit=False)：清空任务与 latest，且不发 changed",
          s["active"] is False and s["tasks"] == [] and s["latest"] is None and reset_events == [],
          (s, reset_events))
    check("U6 reset 后 active()/latest()/get() 均为空", h2.active() is False and h2.latest() is None
          and h2.get(t3) is None, (h2.active(), h2.latest()))
    h2.begin("refresh", "更新预览", 2, "丁")
    reset_events.clear()
    h2.reset(emit=True)
    s = h2.snapshot()
    check("U6 reset(emit=True)：发 changed 空快照（active False/latest None）",
          len(reset_events) == 1 and reset_events[0]["active"] is False
          and reset_events[0]["latest"] is None and s["tasks"] == [],
          reset_events)

    # task_id 参数 / 重复 id 处理 / 默认 summary
    h3 = ProgressHub()
    x1 = h3.begin("refresh", "更新预览", 1, "X", task_id="fixed-id")
    x2 = h3.begin("refresh", "更新预览", 1, "X", task_id="fixed-id")
    check("U7 显式 task_id 被采用；重复 id 自动加后缀避免覆盖",
          x1 == "fixed-id" and x2 != x1 and x2.startswith("fixed-id"), (x1, x2))
    h3.finish(x1)
    lx1 = h3.latest()
    check("U7 finish 默认 summary='' / ok=True", lx1["summary"] == "" and lx1["ok"] is True, lx1)
    h3.finish(x2, "失败", False)
    check("U7 ok=False 被保留", h3.latest()["ok"] is False, h3.latest())

    # 信号按顺序：begin→update×2→finish
    h4 = ProgressHub()
    seq = []
    h4.taskStarted.connect(lambda *a: seq.append("started"))
    h4.taskProgress.connect(lambda *a: seq.append("progress"))
    h4.changed.connect(lambda *a: seq.append("changed"))
    h4.taskFinished.connect(lambda *a: seq.append("finished"))
    tq = h4.begin("refresh", "更新预览", 2, "甲")
    h4.update(tq, 1, detail="乙")
    h4.finish(tq, "done", True)
    check("U8 事件严格顺序 started,changed,progress,changed,finished,changed",
          seq == ["started", "changed", "progress", "changed", "finished", "changed"], seq)

    # 单例
    h_a = progress_hub()
    h_b = progress_hub()
    check("U9 progress_hub() 返回同一单例", h_a is h_b and isinstance(h_a, ProgressHub), (id(h_a), id(h_b)))


# ===========================================================================
# 二、跨线程：工作线程 emit，GUI 线程 QObject 槽按顺序收到
# ===========================================================================
class CrossThreadReceiver(QObject):
    def __init__(self):
        super().__init__()
        self.order = []
        self.started = []
        self.progress = []
        self.finished = []
        self.changed = []
        self.threads = []

    def _note(self, kind):
        self.threads.append((kind, int(QThread.currentThreadId())))

    @pyqtSlot(str, str, str, int)
    def on_started(self, tid, kind, label, total):
        self._note("started")
        self.order.append("started")
        self.started.append((tid, kind, label, int(total)))

    @pyqtSlot(str, int, int, str, str)
    def on_progress(self, tid, done, total, label, detail):
        self._note("progress")
        self.order.append("progress")
        self.progress.append((int(done), int(total), str(label), str(detail)))

    @pyqtSlot(str, str, bool)
    def on_finished(self, tid, summary, ok):
        self._note("finished")
        self.order.append("finished")
        self.finished.append((tid, str(summary), bool(ok)))

    @pyqtSlot(dict)
    def on_changed(self, snap):
        self._note("changed")
        self.order.append("changed")
        self.changed.append({"active": snap["active"], "latest": snap.get("latest"),
                             "tasks": snap.get("tasks")})


def run_cross_thread_test():
    h = ProgressHub()
    r = CrossThreadReceiver()
    h.taskStarted.connect(r.on_started)
    h.taskProgress.connect(r.on_progress)
    h.taskFinished.connect(r.on_finished)
    h.changed.connect(r.on_changed)

    seen = {}
    errors = []

    def worker():
        try:
            tid = h.begin("refresh", "更新预览", 2, "甲")
            seen["begin"] = h.snapshot()
            seen["tid"] = tid
            h.update(tid, 1, detail="乙")
            seen["mid"] = h.snapshot()
            time.sleep(0.03)
            h.update(tid, 2, detail="乙")
            h.finish(tid, "更新预览完成 · 已更新 2 位", True)
            seen["end"] = h.snapshot()
            seen["after_get"] = h.get(tid)
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    th = threading.Thread(target=worker, name="hub-worker", daemon=True)
    th.start()
    th.join(5.0)
    pump(220)

    check("T1 工作线程执行无异常", not errors and not th.is_alive(), errors)
    sb = seen.get("begin") or {}
    sm = seen.get("mid") or {}
    se = seen.get("end") or {}
    check("T2 工作线程内快照：begin active=True/done=0/total=2/detail=甲",
          sb.get("active") is True and sb.get("running_count") == 1
          and (sb.get("tasks") or [{}])[0].get("done") == 0
          and (sb.get("tasks") or [{}])[0].get("total") == 2
          and (sb.get("tasks") or [{}])[0].get("detail") == "甲", sb)
    check("T2 工作线程内快照：update 后 done=1/detail=乙",
          sm.get("active") is True and (sm.get("tasks") or [{}])[0].get("done") == 1
          and (sm.get("tasks") or [{}])[0].get("detail") == "乙", sm)
    check("T2 工作线程内快照：finish 后 active=False、latest ok=True/done=2/summary",
          se.get("active") is False and se.get("tasks") == []
          and (se.get("latest") or {}).get("ok") is True
          and (se.get("latest") or {}).get("done") == 2
          and (se.get("latest") or {}).get("summary") == "更新预览完成 · 已更新 2 位",
          se.get("latest"))
    check("T3 槽全部在 GUI 主线程执行（跨线程 queued 投递）",
          len(r.threads) >= 8 and all(tid_ == MAIN_TID for _, tid_ in r.threads),
          [(k, "main" if tid_ == MAIN_TID else "OTHER:%s" % tid_) for k, tid_ in r.threads])
    expected_order = ["started", "changed", "progress", "changed", "progress", "changed", "finished", "changed"]
    check("T4 接收顺序：started→progress×2→finished（每次后随 changed）",
          r.order == expected_order, r.order)
    check("T4 收到 2 条 progress：done 1→2、detail 乙、total 2、label 更新预览",
          [(d, det, tot, lab) for d, tot, lab, det in r.progress]
          == [(1, "乙", 2, "更新预览"), (2, "乙", 2, "更新预览")], r.progress)
    check("T4 收到 1 条 taskFinished：ok=True、summary 正确",
          len(r.finished) == 1 and r.finished[0][1] == "更新预览完成 · 已更新 2 位"
          and r.finished[0][2] is True and r.finished[0][0] == seen.get("tid"), r.finished)
    last_changed = r.changed[-1] if r.changed else {}
    check("T4 最后一条 changed 快照：active=False、latest ok=True/done=2、tasks=[]",
          last_changed.get("active") is False and last_changed.get("tasks") == []
          and (last_changed.get("latest") or {}).get("ok") is True
          and (last_changed.get("latest") or {}).get("done") == 2, last_changed.get("latest"))
    mid_changed = [c for c in r.changed if c.get("active") is True and c.get("tasks")]
    check("T4 中间 changed 快照含运行中任务（active True、tasks 非空）",
          len(mid_changed) >= 2 and any(
              (c["tasks"][0].get("done") == 1 and c["tasks"][0].get("detail") == "乙")
              for c in mid_changed), [c["tasks"][0].get("done") for c in mid_changed if c.get("tasks")])


# ===========================================================================
# 三、FollowingPage 集成（FakeApi / FakeShell / 真 QThreadPool）
# ===========================================================================
def _expected_names(pg, ids):
    return [str((pg._entry_map.get(cid) or {}).get("name") or cid) for cid in ids]


def scenario_batch_success():
    h = base.Harness()
    pg = h.pg
    try:
        names = {e["id"]: str(e["name"]) for e in pg._entries}
        expected = list(base.PENDING_SUPPORTED)
        quick = base.quick_click(pg, "new", ms=160)
        check("I0 待采集视图就绪：10 条可预览 + 1 条小红书", pg._rows_by_id and {
            cid for cid in expected if cid in pg._rows_by_id
        } == set(expected) and "xiaohongshu_new_01" in pg._rows_by_id, sorted(pg._rows_by_id.keys()))
        reset_singleton()
        check("I0 开始时 hub 为空", hub.snapshot()["active"] is False and hub.latest() is None
              and rec.started == [], hub.snapshot())
        pg.refresh_new_btn.click()
        started_ok = wait(lambda: len(rec.started) >= 1, 3.0)
        check("I1 批量启动后立刻收到 1 个 taskStarted", started_ok and len(rec.started) >= 1, rec.started)
        st = rec.started[0] if rec.started else {}
        tid = st.get("task_id")
        check("I1 started：kind=refresh、label=更新预览、total=10、task_id 非空",
              st.get("kind") == "refresh" and st.get("label") == "更新预览"
              and st.get("total") == 10 and isinstance(tid, str) and len(tid) > 0, st)
        first_snap = rec.changed[0] if rec.changed else {}
        f_task = snapshot_task(first_snap, tid) if first_snap else None
        check("I1 首个 changed 快照：active=True、tasks 含该任务 done=0/total=10/detail=首位画师名",
              first_snap.get("active") is True and first_snap.get("running_count") == 1
              and f_task is not None and f_task.get("done") == 0 and f_task.get("total") == 10
              and f_task.get("detail") == names[expected[0]], f_task)
        settled_ok = h.settle(20.0)
        check("I1 批量在超时内完成（进入空闲）", settled_ok, "settle timeout")
        check("I2 只上报 1 个 started、1 个 finished", len(rec.started) == 1 and len(rec.finished) == 1,
              (rec.started, rec.finished))
        fin = rec.finished[0] if rec.finished else {}
        check("I2 finished：task_id 与 started 相同、ok=True",
              fin.get("task_id") == tid and fin.get("ok") is True and len(tid or "") > 0, fin)
        summary = fin.get("summary") or ""
        check("I2 汇总包含 更新预览与信息完成 / 已更新 10 位（其中新建档 10 位） / 失败 0 位 / 跳过 0 位",
              summary.startswith("更新预览与信息完成")
              and "已更新 10 位" in summary and "其中新建档 10 位" in summary
              and "失败 0 位" in summary and "跳过 0 位" in summary, summary)
        exp_names = _expected_names(pg, expected)
        incs = increments(rec.progress)
        check("I3 进度增量恰好 10 次：done 1..10",
              [d for d, _ in incs] == list(range(1, 11)), [d for d, _ in incs])
        check("I3 每次增量携带对应画师名（第 k 条完成对应第 k 位画师）",
              [det for _, det in incs] == exp_names, list(zip([d for d, _ in incs], [det for _, det in incs])))
        check("I3 所有 taskProgress：task_id 一致、total=10、label=更新预览",
              len(rec.progress) >= 13 and all(
                  p["task_id"] == tid and p["total"] == 10 and p["label"] == "更新预览"
                  for p in rec.progress), rec.progress[:5])
        # 批量切换：done 不重置，detail 指向下一批首位（done=0/4/8）；完成一条后 detail=刚完成者（done-1）
        batch_starts = []
        prev_done = None
        for p in rec.progress:
            if prev_done is None or p["done"] == prev_done:
                batch_starts.append((p["done"], p["detail"]))
            prev_done = p["done"]
        check("I3 批次切换的 detail 更新：done=0/4/8 分别指向第 1/5/9 位画师，done 不回退",
              batch_starts == [(0, exp_names[0]), (4, exp_names[4]), (8, exp_names[8])], batch_starts)
        detail_ok = True
        bad = []
        prev_done = None
        for p in rec.progress:
            d = p["done"]
            if d == prev_done:
                want = exp_names[d] if d < len(exp_names) else exp_names[-1]
            else:
                want = exp_names[d - 1] if d > 0 else exp_names[0]
            prev_done = d
            if p["detail"] != want:
                detail_ok = False
                bad.append((d, p["detail"], want))
        check("I3 每条 taskProgress 的 detail 与 done 对应（批次切换时 detail=下批首位、done 不重置）",
              detail_ok, bad[:5])
        mid_active = [c for c in rec.changed
                      if c.get("active") is True and snapshot_task(c, tid) is not None
                      and 0 < snapshot_task(c, tid).get("done", 0) < 10]
        check("I4 changed 快照包含运行中中间态（0<done<10）",
              len(mid_active) >= 2, [snapshot_task(c, tid).get("done") for c in rec.changed
                                     if snapshot_task(c, tid) is not None])
        last = rec.changed[-1] if rec.changed else {}
        lt = last.get("latest") or {}
        check("I4 最后一条 changed 快照：active=False、running_count=0、tasks=[]、latest 字段完整",
              last.get("active") is False and last.get("running_count") == 0 and last.get("tasks") == []
              and lt.get("task_id") == tid and lt.get("state") == "finished" and lt.get("ok") is True
              and lt.get("done") == 10 and lt.get("total") == 10 and lt.get("label") == "更新预览"
              and lt.get("summary") == summary, lt)
        check("I4 信号槽都在 GUI 线程执行（off_thread 为空）", rec.off_thread == [], rec.off_thread)
        live = hub.snapshot()
        check("I5 hub.latest()/active() 与最后快照一致：latest ok=True/done=10、active=False",
              live["active"] is False and live["latest"] is not None
              and live["latest"]["task_id"] == tid and live["latest"]["done"] == 10
              and live["latest"]["ok"] is True and live["latest"]["summary"] == summary
              and live["tasks"] == [], live.get("latest"))
        # import 批量不上报
        reset_singleton()
        pg._start_batch("import", ["pixiv_arch_01", "twitter_arch_01"])
        imp_ok = h.settle(10.0)
        check("I6 import 批量完成但不产生任何进度中心信号/任务",
              imp_ok and rec.started == [] and rec.finished == [] and rec.progress == []
              and rec.changed == [] and hub.latest() is None and hub.active() is False,
              (rec.started, rec.finished, rec.progress, hub.snapshot()))
    finally:
        reset_singleton()
        h.close()


def scenario_batch_cancel():
    h = base.Harness()
    pg = h.pg
    try:
        base.quick_click(pg, "new", ms=140)
        names = {e["id"]: str(e["name"]) for e in pg._entries}
        expected = list(base.PENDING_SUPPORTED)
        reset_singleton()
        h.api.delays["/api/following/refresh"] = 0.38
        pg.refresh_new_btn.click()
        started_ok = wait(lambda: len(rec.started) >= 1 and hub.active(), 3.0)
        check("C1 批量启动：started total=10 且 hub.active()=True",
              started_ok and rec.started and rec.started[0]["total"] == 10, (rec.started, hub.snapshot()))
        tid = rec.started[0]["task_id"] if rec.started else ""
        mid = hub.snapshot()
        mt = snapshot_task(mid, tid) or {}
        check("C1 取消前运行中快照：active=True、done=0、total=10、detail=首位画师名",
              mid["active"] is True and mt.get("done") == 0 and mt.get("total") == 10
              and mt.get("detail") == names[expected[0]], mt)
        pg.cancel_btn.click()
        pump(40)
        check("C1 点击取消后当前批请求仍在途（hub 尚未 finished）",
              rec.finished == [] and len(rec.started) == 1, (rec.finished, rec.started))
        settled_ok = h.settle(15.0)
        check("C1 取消后在一个批次（4 条）完成时停止并回到空闲", settled_ok, "settle timeout")
        check("C2 只上报 1 个 started、1 个 finished", len(rec.started) == 1 and len(rec.finished) == 1,
              (rec.started, rec.finished))
        fin = rec.finished[0] if rec.finished else {}
        summary = fin.get("summary") or ""
        check("C2 finished：task_id 一致、ok=False", fin.get("task_id") == tid and fin.get("ok") is False, fin)
        check("C2 汇总：已取消：更新预览与信息 4/10 / 已处理 4/10 / 已更新 4（新建档 4） / 失败 0 / 跳过 0 / 已完成的结果已保留",
              summary.startswith("已取消：更新预览与信息 4/10") and "已处理 4/10" in summary
              and "已更新 4（新建档 4）" in summary and "失败 0" in summary
              and "跳过 0" in summary and "已完成的结果已保留" in summary, summary)
        incs = increments(rec.progress)
        check("C3 只上报 4 条完成：done 1..4（不出现 5..10）",
              [d for d, _ in incs] == [1, 2, 3, 4], [d for d, _ in incs])
        exp4 = _expected_names(pg, expected[:4])
        check("C3 前 4 位画师名逐一匹配（Pixiv待采集画师 01..04）",
              [det for _, det in incs] == exp4, [det for _, det in incs])
        check("C3 取消后没有第 2 批 refresh 请求（refresh_requests 仅 1 批）",
              len(h.api.refresh_requests) == 1 and len(h.api.refresh_calls) == 1,
              (h.api.refresh_calls, h.api.refresh_requests))
        last_c = rec.changed[-1] if rec.changed else {}
        lt = last_c.get("latest") or {}
        check("C3 最后 changed：active=False、latest ok=False/done=4/total=10/summary 一致",
              last_c.get("active") is False and lt.get("ok") is False and lt.get("done") == 4
              and lt.get("total") == 10 and lt.get("task_id") == tid and lt.get("summary") == summary, lt)
        lv = hub.snapshot()
        check("C3 hub 状态：active=False、latest ok=False/done=4、tasks=[]",
              lv["active"] is False and lv["tasks"] == [] and lv["latest"]["ok"] is False
              and lv["latest"]["done"] == 4, lv.get("latest"))
        check("C4 取消后 UI 回到可操作（无 _batch、无 _busy_ids，待采集按钮可用）",
              pg._batch is None and not pg._busy_ids and pg.refresh_new_btn.isEnabled(),
              (pg._batch, pg._busy_ids, pg.refresh_new_btn.isEnabled()))
        check("C4 信号都在 GUI 线程", rec.off_thread == [], rec.off_thread)
    finally:
        reset_singleton()
        h.close()


def scenario_partial_failure():
    h = base.Harness()
    pg = h.pg
    try:
        base.quick_click(pg, "new", ms=140)
        names = {e["id"]: str(e["name"]) for e in pg._entries}
        expected = list(base.PENDING_SUPPORTED)
        reset_singleton()
        h.api.refresh_fail_ids["pixiv_new_02"] = "模拟上游超时"
        pg.refresh_new_btn.click()
        wait(lambda: len(rec.started) >= 1, 3.0)
        settled_ok = h.settle(20.0)
        check("F1 部分失败批量完成（不中断其余条目）", settled_ok, "settle timeout")
        fin = rec.finished[0] if rec.finished else {}
        summary = fin.get("summary") or ""
        check("F1 finished：1 个任务、ok=False", len(rec.started) == 1 and len(rec.finished) == 1
              and fin.get("ok") is False, (rec.started, rec.finished))
        check("F1 汇总：更新预览与信息完成 / 已更新 9 位（其中新建档 9 位） / 失败 1 位 / 跳过 0 位",
              summary.startswith("更新预览与信息完成") and "已更新 9 位" in summary
              and "其中新建档 9 位" in summary and "失败 1 位" in summary
              and "跳过 0 位" in summary, summary)
        incs = increments(rec.progress)
        exp_names = _expected_names(pg, expected)
        check("F2 进度仍覆盖全部 10 位（含失败者）：done 1..10、detail 逐一对应",
              [d for d, _ in incs] == list(range(1, 11)) and [det for _, det in incs] == exp_names,
              ([d for d, _ in incs], [det for _, det in incs]))
        lt = hub.latest() or {}
        check("F2 hub.latest：ok=False、done=10、total=10、summary 一致、active=False",
              hub.active() is False and lt.get("ok") is False and lt.get("done") == 10
              and lt.get("total") == 10 and lt.get("summary") == summary, lt)
        check("F2 失败的条目留在待采集视图且可重试（pixiv_new_02 仍在），成功的移出",
              "pixiv_new_02" in pg._rows_by_id and "pixiv_new_01" not in pg._rows_by_id
              and len(pg._rows_by_id) == 2, sorted(pg._rows_by_id.keys()))
        check("F3 信号都在 GUI 线程", rec.off_thread == [], rec.off_thread)
    finally:
        reset_singleton()
        h.close()


def scenario_http_abort():
    h = base.Harness()
    pg = h.pg
    try:
        base.quick_click(pg, "new", ms=140)
        expected = list(base.PENDING_SUPPORTED)
        exp_names = _expected_names(pg, expected)
        reset_singleton()
        h.api.http_fail["/api/following/refresh"] = "服务暂时不可用（mock 503）"
        pg.refresh_new_btn.click()
        wait(lambda: len(rec.started) >= 1, 3.0)
        settled_ok = h.settle(15.0)
        check("H1 HTTP 失败后批量中断并回到空闲", settled_ok, "settle timeout")
        fin = rec.finished[0] if rec.finished else {}
        summary = fin.get("summary") or ""
        check("H1 仅 1 个任务、finished ok=False", len(rec.started) == 1 and len(rec.finished) == 1
              and fin.get("ok") is False, (rec.started, rec.finished))
        check("H1 汇总：更新预览与信息中断 4/10 / 已更新 0 / 失败 4 / 跳过 0 / 原因：服务暂时不可用（mock 503） / 已完成的结果已保留",
              summary.startswith("更新预览与信息中断 4/10") and "已更新 0" in summary
              and "失败 4" in summary and "跳过 0" in summary
              and "原因：服务暂时不可用（mock 503）" in summary
              and "已完成的结果已保留" in summary, summary)
        incs = increments(rec.progress)
        check("H2 仅上报失败批次的 4 条：done 1..4、detail 对应前 4 位画师",
              [d for d, _ in incs] == [1, 2, 3, 4] and [det for _, det in incs] == exp_names[:4],
              ([d for d, _ in incs], [det for _, det in incs]))
        check("H2 只发出 1 次 refresh 请求（失败即中断，不再继续后续批次）",
              len(h.api.refresh_calls) == 1, h.api.refresh_calls)
        lt = hub.latest() or {}
        check("H2 hub.latest：ok=False、done=4、total=10、summary 一致、active=False",
              hub.active() is False and lt.get("ok") is False and lt.get("done") == 4
              and lt.get("total") == 10 and lt.get("summary") == summary, lt)
        check("H3 失败后可操作：_batch 已清空、refresh_new_btn 可用",
              pg._batch is None and not pg._busy_ids and pg.refresh_new_btn.isEnabled(),
              (pg._batch, pg._busy_ids, pg.refresh_new_btn.isEnabled()))
        check("H3 信号都在 GUI 线程", rec.off_thread == [], rec.off_thread)
    finally:
        reset_singleton()
        h.close()


def scenario_single_rows():
    h = base.Harness()
    pg = h.pg
    try:
        base.quick_click(pg, "new", ms=140)
        names = {e["id"]: str(e["name"]) for e in pg._entries}
        # ---- 1) 成功：未入档行内「更新预览图」→ 自动导入并更新 ----
        reset_singleton()
        row = pg._rows_by_id.get("pixiv_new_01")
        check("S0 待采集行存在且「更新预览图」可用", row is not None and row.refresh_btn.isEnabled(),
              row)
        row.refresh_btn.click()
        started_ok = wait(lambda: len(rec.started) >= 1, 3.0)
        settled_ok = h.settle(12.0)
        check("S1 单条成功：在超时内完成", started_ok and settled_ok, (started_ok, settled_ok))
        st = rec.started[0] if rec.started else {}
        tid = st.get("task_id")
        check("S1 started：1 个任务、kind=refresh、label=更新预览、total=1、detail 未在 started 中（由快照/进度携带）",
              len(rec.started) == 1 and st.get("kind") == "refresh" and st.get("label") == "更新预览"
              and st.get("total") == 1 and len(tid or "") > 0, st)
        check("S1 首个 changed 快照的任务 detail=画师名、total=1、done=0",
              rec.changed and (snapshot_task(rec.changed[0], tid) or {}).get("detail") == names["pixiv_new_01"]
              and (snapshot_task(rec.changed[0], tid) or {}).get("total") == 1
              and (snapshot_task(rec.changed[0], tid) or {}).get("done") == 0,
              snapshot_task(rec.changed[0], tid) if rec.changed else None)
        check("S1 恰好 1 条 progress：done=1/total=1/label=更新预览/detail=画师名",
              len(rec.progress) == 1 and rec.progress[0]["done"] == 1 and rec.progress[0]["total"] == 1
              and rec.progress[0]["label"] == "更新预览"
              and rec.progress[0]["detail"] == names["pixiv_new_01"], rec.progress)
        fin = rec.finished[0] if rec.finished else {}
        summary = fin.get("summary") or ""
        check("S1 finished：ok=True、summary=已加入档案并更新预览：画师名 · 已更新 6 张预览图（mock）",
              len(rec.finished) == 1 and fin.get("ok") is True
              and fin.get("task_id") == tid
              and summary == "已加入档案并更新预览：Pixiv待采集画师 01 · 已更新 6 张预览图（mock）",
              summary)
        lt = hub.latest() or {}
        check("S1 hub.latest：ok=True、total=1、done=1、detail=画师名、state=finished、active=False",
              hub.active() is False and lt.get("ok") is True and lt.get("total") == 1
              and lt.get("done") == 1 and lt.get("detail") == names["pixiv_new_01"]
              and lt.get("state") == "finished" and lt.get("summary") == summary, lt)
        check("S1 成功后该行移出待采集视图、其余待采集仍在", "pixiv_new_01" not in pg._rows_by_id
              and "pixiv_new_02" in pg._rows_by_id, sorted(pg._rows_by_id.keys()))

        # ---- 2) HTTP 失败 ----
        reset_singleton()
        h.api.http_fail["/api/following/refresh"] = "服务暂时不可用（mock 503）"
        row2 = pg._rows_by_id.get("pixiv_new_02")
        row2.refresh_btn.click()
        wait(lambda: len(rec.started) >= 1, 3.0)
        settled_ok = h.settle(12.0)
        check("S2 单条 HTTP 失败：完成并回到空闲", settled_ok, "settle timeout")
        fin = rec.finished[0] if rec.finished else {}
        summary = fin.get("summary") or ""
        check("S2 started total=1；finished ok=False；summary=更新预览失败：画师名 · 服务暂时不可用（mock 503）",
              len(rec.started) == 1 and rec.started[0].get("total") == 1 and len(rec.finished) == 1
              and fin.get("ok") is False
              and summary == "更新预览失败：Pixiv待采集画师 02 · 服务暂时不可用（mock 503）", summary)
        check("S2 进度仍有 1 条完成（done=1/total=1）",
              len(rec.progress) == 1 and rec.progress[0]["done"] == 1 and rec.progress[0]["total"] == 1,
              rec.progress)
        lt = hub.latest() or {}
        check("S2 hub.latest：ok=False、done=1、total=1、summary 一致、active=False",
              hub.active() is False and lt.get("ok") is False and lt.get("done") == 1
              and lt.get("total") == 1 and lt.get("summary") == summary, lt)
        h.api.http_fail.pop("/api/following/refresh", None)

        # ---- 3) 200 内单条 error（上游错误） ----
        reset_singleton()
        h.api.refresh_fail_ids["pixiv_new_03"] = "模拟上游超时"
        row3 = pg._rows_by_id.get("pixiv_new_03")
        check("S3 失败后的行仍可重试：pixiv_new_03 行存在且刷新按钮可用",
              row3 is not None and row3.refresh_btn.isEnabled(), row3)
        row3.refresh_btn.click()
        wait(lambda: len(rec.started) >= 1, 3.0)
        settled_ok = h.settle(12.0)
        fin = rec.finished[0] if rec.finished else {}
        summary = fin.get("summary") or ""
        check("S3 上游错误：finished ok=False、summary=更新预览失败：画师名 · 模拟上游超时、done=1",
              settled_ok and len(rec.finished) == 1 and fin.get("ok") is False
              and summary == "更新预览失败：Pixiv待采集画师 03 · 模拟上游超时"
              and (hub.latest() or {}).get("done") == 1 and (hub.latest() or {}).get("ok") is False,
              summary)
        # ---- 4) XHS 不支持预览：直接调用也绝不上报 ----
        reset_singleton()
        xhs = pg._entry_map.get("xiaohongshu_new_01")
        xhs_row = pg._rows_by_id.get("xiaohongshu_new_01")
        check("S4 小红书行刷新按钮禁用", xhs is not None and xhs_row is not None
              and not xhs_row.refresh_btn.isEnabled(), xhs_row)
        if xhs is not None:
            pg._single_refresh(xhs)
        pump(120)
        check("S4 XHS 单条不产生任何 hub 信号/任务（begin 前 early return）",
              rec.started == [] and rec.progress == [] and rec.finished == [] and rec.changed == []
              and hub.latest() is None and hub.active() is False, hub.snapshot())
        check("S5 全部信号都在 GUI 线程", rec.off_thread == [], rec.off_thread)
    finally:
        reset_singleton()
        h.close()


# ===========================================================================
# main
# ===========================================================================
def main():
    print("=" * 78)
    print("ProgressHub 更新预览进度源测试（offscreen / FakeApi / 不读写真实数据）")
    print("=" * 78)
    sections = [
        ("单元", run_unit_tests),
        ("跨线程", run_cross_thread_test),
        ("集成：批量成功", scenario_batch_success),
        ("集成：批量取消", scenario_batch_cancel),
        ("集成：部分失败", scenario_partial_failure),
        ("集成：HTTP 中断", scenario_http_abort),
        ("集成：单条刷新", scenario_single_rows),
    ]
    for title, fn in sections:
        print("\n--- " + title + " ---")
        try:
            fn()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            check(title + " 场景未抛异常", False, "见上方 traceback")
        pump(80)
    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print("\n" + "=" * 78)
    print(f"TOTAL {passed}/{len(results)} PASS, {failed} FAIL")
    for label, ok, detail in results:
        if not ok:
            print("  [FAIL] " + label + ("  :: " + detail if detail else ""))
    print("=" * 78)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
