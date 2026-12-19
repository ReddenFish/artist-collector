# -*- coding: utf-8 -*-
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
files = {n: (ROOT / n).read_text(encoding="utf-8") for n in [
    "README.md", "docs/architecture.md", "docs/qt-verification.md",
    "docs/manual-test.md", "docs/round31-notes.md"]}
log = []

def rep(name, old, new, count=1, label=""):
    t = files[name]
    n = t.count(old)
    if n < count:
        log.append(f"FAIL {name} {label}: found {n}, need {count}; prefix={old[:50]!r}")
        return
    files[name] = t.replace(old, new, count)
    log.append(f"OK {name} {label}: replaced {count} (was {n})")

def rep_line(name, prefix, new_line, label=""):
    lines = files[name].split("\n")
    idx = [i for i, l in enumerate(lines) if l.startswith(prefix)]
    if len(idx) != 1:
        log.append(f"FAIL {name} {label}: line hits {len(idx)} for {prefix[:50]!r}")
        return
    lines[idx[0]] = new_line
    files[name] = "\n".join(lines)
    log.append(f"OK {name} {label}: line {idx[0]+1} replaced")

# ---------------- README ----------------
rep_line("README.md", "> **当前用户进程（docs-qa 2026-12-19 22:41–22:42 只读；最终 PID 以 Lead 确认为准）**：",
"> **最终运行态（交付终版；Lead 23:10 确认、docs-qa 23:10 只读核对）**：真实 8788 `/api/health` → `ok=true`、PID **21800**（pythonw，23:07:43 启动，加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停），scheduler alive（last_tick 23:10:50），artists **709**（真实数据由用户继续实时写入，709 及计数可能继续增加）。22:41 历史时点快照：stats **709 位 / 3,708 件**（pixiv 679 + twitter 29 + xiaohongshu 1；主分类 插画师 679 / 游戏·资讯 1 / 未分类 29）；`/api/following` **3,184**（待采集 **2,476** / 已入档 **708** / 抓取失败 **78**）；`/api/folders` **39** 个节点（39/39 带 `color`，8 个设色），数据动态、仅作参考（详见 §8）。**最终 Qt 为 pythonw PID 6612**（23:08:56 由 `画师收集器.exe` 启动；`MainWindowTitle`「画师收集器」、Responding True；`data/logs/desktop.log` 23:08:56–57 记录 `reuse backend pid=21800`、`opening Qt window`；Lead 已抓 live 截图 `app/screenshots/qt/final_desktop_live.png`，23:09:44，3,350,062 B）。**这是交付的最终 PID，不再重启（除非发现阻断问题）**；此前 22:41–22:50 的 PID 1452 / Qt 39164 / 22:43:32 关闭及后续用户重启仅为历史时点。**边界**：真实网络登录、真实平台抓取/限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败；最终原生窗口由 Lead 截图确认、docs-qa 仅只读核对 health/进程，未进行真实交互点击或截图。", "line5-final")

rep("README.md", r"""> **Round 31 收尾终版（2026-12-19 23:05 更新；""", r"""> **Round 31 收尾终版（2026-12-19 23:12 更新；""", label="banner-time")

rep("README.md", r"""**未独立验证**：Lead 最终重启后的真实桌面 Qt/最终 PID（报告落盘时无 Qt 进程；39164 于 22:43:32 关闭）、真实账号登录、真实 Eagle 写入/解绑、真实平台抓取、全局限速与 X 关联链接（task-55）、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽。真实只读 23:02/23:04：PID 1452、709 位、generated_at 22:31:25；真实 curated hash 在窗口内因外部写入漂移，不声称全量 hash 不变。""",
r"""**QA 报告 §5.3 未独立验证（取证时点）**：真实账号登录、真实 Eagle 写入/解绑/同步、真实平台抓取/限速链路、全局限速与 X 关联链接（task-55）、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽；QA 报告落盘时未见桌面 Qt（39164 于 22:43:32 关闭），**随后最终 Qt PID 6612 于 23:08:56 启动，由 Lead 23:09 截图确认、docs-qa 23:10 只读核对 health/进程（不是 QA 独立 UI 点击验收）**。真实只读 23:02/23:04：PID 1452、709 位、generated_at 22:31:25；最终 23:10 为 PID 21800、artists 709（真实数据由用户实时写入，可能继续增加）；真实 curated hash 在窗口内因外部写入漂移，不声称全量 hash 不变。**网络边界**：真实登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。""", label="line440-unverified")

rep("README.md", r"""- **Round 31 收尾终版（23:05 更新）验收口径**：""", r"""- **Round 31 收尾终版（23:12 更新）验收口径**：""", label="line569-title")
rep("README.md", r"""且**未独立验证**：真实账号登录、真实 Eagle 写/绑定/解绑/同步、真实平台抓取/限速/X 关联链接（task-55）、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽、Lead 最终重启后的真实桌面 Qt 窗口/最终 PID（报告落盘时无 Qt 进程；39164 于 22:43:32 关闭，最终 PID 待 Lead 确认）。""",
r"""且**QA 报告 §5.3 取证时点未独立验证**：真实账号登录、真实 Eagle 写/绑定/解绑/同步、真实平台抓取/限速/X 关联链接（task-55）、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽；最终真实桌面 Qt 在 QA 落盘时尚未启动（39164 于 22:43:32 关闭），**随后最终 Qt PID 6612 已于 23:08:56 启动并由 Lead 23:09 截图确认、docs-qa 23:10 只读核对，非 QA 独立点击验收**。""", label="line569-unverified")
rep("README.md", r"""真实运行态只读：23:02/23:04 PID 1452、709 位、generated_at 22:31:25；真实 data 非静态""",
r"""QA 终版取证时 23:02/23:04 只读为 PID 1452、709 位、generated_at 22:31:25；**最终运行态 23:10：后端 PID 21800、artists 709（真实数据由用户实时写入，可能继续增加）**；真实 data 非静态""", label="line569-runtime")
rep("README.md", r"""P3 观察：爬虫站点下拉切换后「访问」href 要等输入/失焦才刷新。旧 fake 184/184、Web 117 条与 Early 回归 23/33 均不混入 586；""",
r"""P3 观察：爬虫站点下拉切换后「访问」href 要等输入/失焦才刷新。**网络边界**：真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。旧 fake 184/184、Web 117 条与 Early 回归 23/33 均不混入 586；""", label="line569-network")

rep("README.md", r"""爬虫限速 2.0s 已落盘但真实 8788 是否已加载须以重启时间/health 与实际复测为准。真实抓取/Eagle 写入/账号登录/DSH 重跑仍需用户或 Lead 实体冒烟，自动化仅 Fake/隔离/mock/只读。""",
r"""爬虫限速 2.0s 已落盘，最终后端 21800（23:07:43 起）已加载最新代码；但真实平台抓取/限速链路仍未真验（21:52 后未再由 QA/Lead 发起真实 Pixiv 抓取）。FxTwitter 上游限流已加熔断与 Jina 兜底，但 NINE/kanine41 仍可能失败。真实抓取/Eagle 写入/账号登录/DSH 重跑仍需用户或 Lead 实体冒烟，自动化仅 Fake/隔离/mock/只读。""", label="line570-network")

rep("README.md", r"""真实目录颜色、最终 PID/Qt PID、QA 终版矩阵与截图见 `docs/qt-verification.md` §14.5 回填。""",
r"""最终运行态（后端 21800 / Qt 6612）、QA 终版矩阵与截图见 `docs/qt-verification.md` §15 与 `docs/round31-notes.md`；§14.5 仅为 Round 31 中期回填槽位历史。""", label="line576-ref")

# ---------------- architecture ----------------
rep("docs/architecture.md", r"""> 更新：2026-12-19 23:05（Asia/Shanghai；""", r"""> 更新：2026-12-19 23:12（Asia/Shanghai；""", label="top-time")
rep("docs/architecture.md", r"""**Round 31 收尾 / Round 32 增补（2026-12-19 23:05 更新；当前结构口径）**""", r"""**Round 31 收尾 / Round 32 增补（2026-12-19 23:12 更新；当前结构口径）**""", label="top2-time")
rep("docs/architecture.md", r"""真实运行态只读快照见 §15.1。""", r"""真实运行态只读快照见 §15.2。""", label="top-ref")
rep("docs/architecture.md", r"""；真实登录/Eagle 写/抓取/task-55/Eagle 画廊 UI/22:59 后改动/最终桌面 Qt 未独立验证。""",
r"""；QA 报告取证时最终桌面 Qt 尚未启动，随后最终 Qt PID 6612 于 23:08:56 启动并由 Lead 23:09 截图确认、docs-qa 23:10 只读核对（非 QA 独立点击验收）；真实登录/Eagle 写/抓取/task-55/Eagle 画廊 UI/22:59 后改动/真实限速链路未独立验证；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。""", label="line161-unverified")

rep_line("docs/architecture.md", "本章记录 2026-12-19 22:30 后落盘的结构与证据索引，", "本章记录 2026-12-19 22:30 后落盘的结构与证据索引，详细手册/验收见 [qt-verification.md](qt-verification.md) §15 与 [round31-notes.md](round31-notes.md)。QA 终版报告是 **`data/logs/qa_round31.md`**（沿用 round31 编号，包含 Round 32 收尾项）；旧 `docs/qt-requirements-audit.md` 17:35:46 版仅为 Round 28 历史。独立 QA 终版矩阵 **586 PASS / 0 FAIL**（22:59 前最后复跑）；证据 28 文件在 `app/screenshots/qt/round31-qa/`；三处中途 P2 已修复，无未解决 P0/P1、1 条 P3 观察；QA 报告落盘时未见桌面 Qt，随后 **最终后端 PID 21800 / 最终 Qt PID 6612** 于 23:07/23:08 启动，由 Lead 23:09 截图确认、docs-qa 23:10 只读核对（非 QA 独立点击验收）；真实登录/Eagle 写/抓取/限速链路/task-55/Eagle 画廊 UI 等未独立验证详见 qt-verification §15.4 与 QA 报告 §5.3。", "line291")
rep("docs/architecture.md", r"""### 15.2 只读运行态（时点快照，动态；终版 PID 以 Lead/QA 确认为准）""", r"""### 15.2 最终运行态与只读基线（时点快照，动态；终版 PID 已确认）""", label="15.2-title")

lines = files["docs/architecture.md"].split("\n")
i308 = [i for i,l in enumerate(lines) if l.startswith("- docs-qa 22:41–22:42 只读：")]
i309 = [i for i,l in enumerate(lines) if l.startswith("- 以上只读 GET，未写真实 data/Eagle；数量随用户操作实时变化")]
if len(i308)==1 and len(i309)==1 and i309[0]==i308[0]+1:
    new308 = r"""- **最终运行态（交付终版；Lead 23:10 确认、docs-qa 23:10 只读核对；不再重启）**：后端 **PID 21800**（pythonw，23:07:43 启动；加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停）；`/api/health` → `ok=true`、scheduler alive（last_tick 23:10:50）、artists **709**。最终 Qt **PID 6612**（pythonw，23:08:56 由 `画师收集器.exe` 启动，`MainWindowTitle`「画师收集器」、Responding True；`data/logs/desktop.log` 23:08:56–57 记录 `reuse backend pid=21800`、`opening Qt window`；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，23:09:44，3,350,062 B；docs-qa 只读核对进程与 health，未做真实 UI 点击/截图）。真实数据由用户实时写入，709 及后续计数可能继续增加，不作固定常量。"""
    new309 = r"""- **22:41–22:50 历史只读快照（QA 终版取证期，已被最终重启取代）**：后端 PID 1452（21:51:27 启动）时 `/api/stats` total 709 / total_works 3,708（pixiv 679、twitter 29、xiaohongshu 1；插画师 679 / 游戏·资讯 1 / 未分类 29）；`/api/following` 3,184（待采集 2,476 / 已入档 708 / 抓取失败 78，updated 22:41:39）；folders 39 节点（39/39 带 color，8 个设色）；Eagle available=true,total=860；当时桌面 Qt 39164（22:40:13 启动）于 22:43:32 关闭，22:50 复核无 Qt 进程；以上仅作历史。
- **QA 终版取证期与只读边界**：QA 终版（23:03:36 落盘，22,652 B，sha256 `176a0e…2bf277`）：23:02/23:04 真实 8788 只读仍 PID 1452 / 709 位、generated_at 22:31:25，报告落盘时无桌面 Qt 进程；之后 23:07:43 后端 21800、23:08:56 最终 Qt 6612 启动。QA 写路径只在隔离 8812（已停止清理）、真实只读，未写真实 data/Eagle；QA 记录真实 `artists.json` hash 因外部用户/其它 owner 写入从 `08b952…`（4,635,484 B）漂移到 `7e02d8…`（4,713,372 B），680→709，不声称全量 hash 不变；QSettings 已恢复基线。"""
    lines[i308[0]:i309[0]+1] = [new308, new309]
    files["docs/architecture.md"] = "\n".join(lines)
    log.append("OK architecture 15.2 bullets replaced")
else:
    log.append(f"FAIL architecture 15.2 bullets: {i308} {i309}")

rep("docs/architecture.md", r"""均仅由 Fake/隔离/mock/owner 证据覆盖；真实环境是否已加载最终代码以重启后 PID/health 与实体冒烟为准。""",
r"""均仅由 Fake/隔离/mock/owner 证据覆盖；最终重启后的后端 21800 / Qt 6612 已加载最终代码，但真实网络登录、真实平台抓取/限速链路仍未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败；真实数据由用户实时写入 709→可能更多。""", label="line314")

# ---------------- qt-verification ----------------
rep("docs/qt-verification.md", r"""> **Round 31 收尾 / Round 32 增补（2026-12-19 23:05 更新；当前有效，详见 §15）**：""", r"""> **Round 31 收尾 / Round 32 增补（2026-12-19 23:12 更新；当前有效，详见 §15）**：""", label="top-time")
rep("docs/qt-verification.md", r"""**Round 31 收尾结论/逐项证据以 QA 终版报告与 §15 为准**，旧 95/95 仅历史。**真实边界**：""",
r"""**Round 31 收尾结论/逐项证据以 QA 终版报告与 §15 为准**，旧 95/95 仅历史。**最终运行态（23:10 确认）**：最终后端 **PID 21800**（pythonw，23:07:43 起，加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 1452 已停）、最终 Qt **PID 6612**（pythonw，23:08:56 由 `画师收集器.exe` 启动，Lead 截图 `app/screenshots/qt/final_desktop_live.png`，docs-qa 23:10 只读核对 health/进程；不是 QA 独立 UI 点击验收）；真实数据由用户实时写入 709→可能更多。**真实边界**：""", label="top-final-runtime")
rep("docs/qt-verification.md", r"""真实目录颜色 PATCH/收藏夹删除/真实抓取/同步/登录未由 docs-qa 执行。""",
r"""真实目录颜色 PATCH/收藏夹删除/真实抓取/同步/登录未由 docs-qa 执行；真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。""", count=1, label="top-fxtwitter")

rep_line("docs/qt-verification.md", "- **未独立验证（QA 报告 §5.3，不得读作已真实验收）**：",
r"""- **QA 报告 §5.3 未独立验证（取证时点，不得读作已真实验收）**：真实账号登录；真实 Eagle 写入/解绑/同步；真实平台网络抓取/限速链路；task-55 全局限速与 X 关联链接；Eagle 画廊 UI 及其他 22:59 后落盘项；DSH 分类实际重抽；最终重启后的真实桌面 Qt 交互。QA 报告落盘时（23:02）与 23:04 均无桌面 Qt 进程（39164 于 22:43:32 退出），后端 PID 1452 仍只读健康；**随后最终 Qt PID 6612 于 23:08:56 启动，由 Lead 23:09 截图确认、docs-qa 23:10 只读核对 health/进程（非 QA 独立点击/截图验收）**；真实登录/Eagle 写/抓取均在隔离或 mock。**FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败**；真实数据由用户实时写入 709→可能更多。""", "line602-unverified")

lines = files["docs/qt-verification.md"].split("\n")
i608 = [i for i,l in enumerate(lines) if l.startswith("- **22:41–22:42 只读快照（docs-qa，全部 GET）**：")]
i610 = [i for i,l in enumerate(lines) if l.startswith("- **docs-qa 本轮实际范围**：")]
if len(i608)==1 and len(i610)==1 and i608[0] < i610[0]:
    new = [
r"""- **最终运行态（交付终版；Lead 23:10 确认、docs-qa 23:10 只读核对；不再重启）**：后端 **PID 21800**（pythonw，23:07:43 启动；加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停）；docs-qa 23:10 GET `/api/health` → `ok=true`、PID 21800、version 1.0.0、scheduler alive（last_tick 23:10:50）、data.artists **709**；PowerShell `Get-Process`：PID 6612 `pythonw` StartTime 23:08:56、MainWindowTitle「画师收集器」、Responding True；PID 21800 `pythonw` StartTime 23:07:43、无窗口、Responding True。最终 Qt 由 `画师收集器.exe` 于 23:08:56 启动；`data/logs/desktop.log` 23:08:56–57 记录 `reuse backend pid=21800`、`opening Qt window`；Lead 截图 `app/screenshots/qt/final_desktop_live.png`（23:09:44，3,350,062 B）。**最终 PID 为交付版本，不再重启（除非发现阻断问题）**。真实数据由用户实时写入 709→可能更多，计数不作固定常量。""",
r"""- **22:41–22:50 历史只读快照（已被最终重启取代；仅时点参考）**：后端 PID 1452（21:51:27 启动）时 `/api/stats` total 709 / works 3,708（pixiv 679 + twitter 29 + xiaohongshu 1；插画师 679 / 游戏·资讯 1 / 未分类 29）；`/api/following` 3,184（待采集 2,476 / 已入档 708 / 抓取失败 78，updated 22:41:39）；`/api/folders` 39 节点、39/39 带 color、8 个设色；`/api/eagle/folders` available=true、total=860（只读不写）。当时桌面 Qt 39164（22:40:13 启动）于 22:43:32 `qt window closed rc=0` 退出；22:50 复核无 Qt 进程，后端 PID 1452 仍健康（22:50:11 last_tick）。""",
r"""- **docs-qa 本轮实际范围与边界**：只读 GET + 文档落盘；未写真实 `data/`/Eagle、未触发真实抓取/登录/同步/目录颜色 PATCH/收藏夹删除/重新抓取；未重启/停止真实服务或 Qt。未做独立 UI 自动化或真实 Qt 窗口操作/截图（本轮 QA 在 delegated 任务中尝试 CUA 读取真实窗口时被 `APP_APPROVAL_UNAVAILABLE` 拒绝，未绕过）。最终原生窗口存在性由 Lead 截图确认、docs-qa 仅只读核对进程/health，不等于真实交互逐项验收。**QA 终版取证时点**：23:02/23:04 无桌面 Qt 进程、后端 PID 1452、709 位、generated_at 22:31:25；之后 23:07/23:08 最终重启为 21800/6612。**网络边界**：真实网络登录、真实平台抓取/限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。""",
    ]
    lines[i608[0]:i610[0]+1] = new
    files["docs/qt-verification.md"] = "\n".join(lines)
    log.append(f"OK qt-verification 15.2 bullets replaced ({i608[0]+1}-{i610[0]+1})")
else:
    log.append(f"FAIL qt-verification 15.2 bullets: {i608} {i610}")

rep("docs/qt-verification.md", r"""真实 8788 生效与否待 Lead 重启后实体复测；**21:52 后未再由 QA/Lead 发起真实 Pixiv 抓取**。""",
r"""最终后端 21800 已于 23:07:43 重启并加载最新代码；真实公网抓取/限速链路仍未真验（**21:52 后未再由 QA/Lead 发起真实 Pixiv 抓取**）。""", label="line621")
rep_line("docs/qt-verification.md", "- **未验证/待用户或 Lead 实体冒烟**：",
r"""- **未验证/待用户或 Lead 实体冒烟**：真实目录颜色 PATCH 与重启保留；真实收藏夹删除/重命名迁移；真实重新抓取（爬虫直传 Eagle 写路径）；真实 2.0s 限速与真实公网抓取链路生效；真实 X 抓取 `linked_accounts` 落盘；真实最新 Qt 最终重启后的实际交互（瀑布流/分隔条/960 自动展开/大师筛选/Eagle 画廊）——仅由 Lead 最终截图与 docs-qa 只读核对进程/health 确认窗口存在，未做实体人工逐项点击；真实登录采集/同步/DSH 重跑。**QA 报告 §5.3 明确未独立验证**：真实账号登录、真实 Eagle 写/解绑/同步、真实平台抓取、task-55 全局限速/X 关联链接、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽；最终桌面 Qt 在 QA 取证时点尚未启动（39164 于 22:43:32 关闭）。**网络边界**：真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。**最终运行态**：后端 PID 21800、Qt PID 6612；真实数据由用户实时写入 709→可能更多。docs-qa 未执行任何真实写。""", "line628")
rep("docs/qt-verification.md", r"""（P2，app-ui 处理中，终版以报告为准）""", r"""（P2，app-ui 已修，QA 22:59:20 复跑 49/0）""", label="line629")

# ---------------- manual-test ----------------
rep("docs/manual-test.md", r"""真实目录颜色 PATCH/收藏夹删除/真实抓取/同步/登录未由 docs-qa 执行。""",
r"""最终运行态：后端 PID 21800（23:07:43 起；原 1452 已停）/ Qt PID 6612（23:08:56 起；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，docs-qa 23:10 只读核对；非 QA 人工点击验收）；真实数据由用户实时写入 709→可能更多；真实网络登录/真实平台抓取限速链路未真验（FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败）；真实目录颜色 PATCH/收藏夹删除/真实抓取/同步/登录未由 docs-qa 执行。""", count=1, label="top-final")
rep("docs/manual-test.md", r"""最终真实 Qt PID/复核待 Lead 重启确认。详见 [qt-verification.md](qt-verification.md) §15.1 与 QA 报告 §5.3 未验证清单。""",
r"""最终运行态：后端 PID 21800（23:07:43 起，原 1452 已停）、Qt PID 6612（23:08:56 起；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，docs-qa 23:10 只读核对 health/进程，未做真实 UI 点击）；真实数据由用户实时写入 709→可能更多。详见 [qt-verification.md](qt-verification.md) §15.1/§15.2 与 QA 报告 §5.3 未验证清单。""", label="line395")
rep_line("docs/manual-test.md", "| 11-11 | 终版真实只读复核/最终进程 |",
r"""| 11-11 | 终版真实只读复核/最终进程 | Lead 确认最终后端 PID 21800（23:07:43 起；原 1452 已停）/ Qt PID 6612（23:08:56 起）；docs-qa 23:10 只读核对 `/api/health` ok、last_tick 23:10:50、artists 709，Get-Process 6612 标题「画师收集器」Responding True、21800 存在；Lead 截图 `app/screenshots/qt/final_desktop_live.png`（23:09:44）；真实数据用户实时写入 709→可能更多；最终原生窗口未由 docs-qa 交互。 | 通过（只读核对；人工交互未验） | 23:10 只读 health/进程；desktop.log 23:08:56–57 reuse backend 21800 / opening；取证时点（23:02）无 Qt 的历史见 QA 报告 §5.3 与 qt-verification §15.2 |""", "line423")

rep("docs/manual-test.md", r"""未独立验证（最终重启后真实桌面 Qt/最终 PID、真实账号登录/Eagle 写/抓取/全局限速与 X 关联链接/Eagle 画廊 UI 及 22:59 后新增项/DSH 实际重抽）保持待验证，由 Lead/用户实体签核。""",
r"""最终运行态（后端 21800 / Qt 6612）已由 Lead 23:09 截图确认、docs-qa 23:10 只读核对（非完整人工交互验收）；真实账号登录/Eagle 写/抓取/全局限速与 X 关联链接/Eagle 画廊 UI 及 22:59 后新增项/DSH 实际重抽等保持未验证/待用户实体签核；真实网络登录/真实平台抓取限速链路未真验，FxTwitter 上游限流已加熔断和 Jina 兜底但 NINE/kanine41 仍可能失败；真实数据由用户实时写入 709→可能更多。""", label="line431")
rep("docs/manual-test.md", r"""- 真实边界：唯一真实 Eagle 写为 Lead 22:11 前手动为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（旧 154 件本地爬虫图保留）；""",
r"""- **最终运行态与边界（23:12 更新）**：Lead 确认后端 PID 21800 / Qt PID 6612 为交付最终版（不再重启）；docs-qa 23:10 只读 health `ok=true`、scheduler alive（last_tick 23:10:50）、artists 709，Get-Process 6612「画师收集器」Responding True；Lead 截图 `app/screenshots/qt/final_desktop_live.png`（23:09:44）；真实数据由用户实时写入 709→可能更多；docs-qa 未做真实 UI 点击、未写真实 data/Eagle、未重启服务/Qt。
- 真实边界：唯一真实 Eagle 写为 Lead 22:11 前手动为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（旧 154 件本地爬虫图保留）；""", count=1, label="manual-boundary")

# ---------------- round31-notes ----------------
rep("docs/round31-notes.md", r"""# Round 31 文档更新工作底稿（2026-12-19 23:07 最终回填）""", r"""# Round 31 文档更新工作底稿（2026-12-19 23:12 最终 PID 回填）""", label="notes-title")
rep_line("docs/round31-notes.md", "> 维护者：docs-qa。**这是工作底稿与回填清单，不是验收结论。**",
r"""> 维护者：docs-qa。**这是工作底稿与回填清单，不是验收结论。** 独立 QA 终版已于 23:03:36 落盘；`README.md`、`docs/architecture.md`、`docs/qt-verification.md`、`docs/manual-test.md`（以及本文件）已于 23:05–23:12 按终版回填。最终后端 PID 21800 / 最终 Qt PID 6612 已由 Lead 23:10 确认、docs-qa 23:10 只读核对；不再有待确认的最终 PID。`docs/qt-requirements-audit.md` 归 new-features-qa，本文不修改它。""", "notes-line3")
rep_line("docs/round31-notes.md", "> **最终状态（2026-12-19 23:07，Asia/Shanghai）**：",
r"""> **最终状态（2026-12-19 23:12，Asia/Shanghai）**：独立 QA 报告 `data/logs/qa_round31.md` 已落盘（**23:03:36**，22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`；报告时间 23:02、证据冻结约 22:59），独立矩阵 **586 PASS / 0 FAIL** = A/B 76 + D 192 + E 50 + G 112 + H 49 + R32（master 后端 20、Eagle 只读 12、master UI 16、拼图 59）；三处中途 P2 均已修复复跑（D 遮挡 188/4→192/0、H clamp 45/4→49/0、拼图偏移→59/0），无未解决 P0/P1、1 条 P3 观察（站点切换后「访问」href 延迟）。截图 28 文件在 `app/screenshots/qt/round31-qa/`。四份收尾文档的 `@@QA_FINAL_*@@` 占位已全部按终版回填并清零；`docs/qt-requirements-audit.md` 17:35:46 版仍是 Round 28 历史，未同步。**最终运行态（Lead 23:10 确认、docs-qa 23:10 只读核对；交付终版，不再重启）**：后端 **PID 21800**（pythonw，23:07:43 启动；加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停），`/api/health` → `ok=true`、scheduler alive（last_tick 23:10:50）、artists **709**；最终 Qt **PID 6612**（pythonw，23:08:56 由 `画师收集器.exe` 启动，`MainWindowTitle`「画师收集器」、Responding True；`desktop.log` 23:08:56–57 记录 `reuse backend pid=21800` / `opening Qt window`；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，23:09:44，3,350,062 B）。真实数据由用户实时写入 709→可能更多；真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败；原生窗口由 Lead 截图确认、docs-qa 仅只读核对 health/进程，未做真实 UI 点击；真实账号登录/Eagle 写/解绑/同步、平台抓取、task-55、Eagle 画廊 UI 及 22:59 后新增项/DSH 实际重抽未独立验证；QA 报告取证时（23:02/23:04）无桌面 Qt，后端 PID 1452、709 位、generated_at 22:31:25，真实 `artists.json` 因外部写入漂移（680→709、4,635,484→4,713,372 B），不声称全量 hash 不变。以下 §1–§8 为 21:23–22:35 阶段记录（历史）；最终回填见 §9。""", "notes-line5")
rep("docs/round31-notes.md", r"""最终真实桌面 Qt/PID 与 22:59 后改动由 Lead 重启后另补；不阻塞当前回填。""",
r"""最终真实桌面 Qt/PID 与 22:59 后改动由 Lead 重启后另补（已由 Lead 23:10 确认、docs-qa 23:10 只读核对并回填，见下条与文首）；不阻塞当前回填。""", label="notes-line105")
files["docs/round31-notes.md"] = files["docs/round31-notes.md"].rstrip("\n") + "\n" + r"""- **最终 PID 回填（23:12）**：按 Lead m07112 与 docs-qa 23:10 只读核对，README/architecture/qt-verification/manual-test 及本文件已将当前结论改为最终后端 **PID 21800**（23:07:43 启动；原 1452 已停；health ok、last_tick 23:10:50、artists 709）/ 最终 Qt **PID 6612**（23:08:56 启动；标题「画师收集器」Responding True；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，23:09:44）；删除当前“最终 PID 待确认/待 Lead 重启”表述（历史 QA 取证时无 Qt 的句子保留并注明随后最终启动）。§9 的 23:10 规模为回填前旧值；最终 mtime/字节/sha 与链接校验另见交付汇报。
"""

for name, text in files.items():
    (ROOT / name).write_text(text, encoding="utf-8")

print("\n".join(log))
