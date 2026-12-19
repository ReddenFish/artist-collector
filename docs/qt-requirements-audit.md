# Qt 桌面版需求矩阵独立审计（2026-12-19，最终版；含第 12 轮与第 28 轮最终复核）

> **最新终态（17:35，Asia/Shanghai，第 28 轮最终独立复核 + task-39 进度轮询复跑）**：在真实 8788（PID **41160**，17:26 只读快照：462 位 / 分类 365+97 / following 679+87 failed / Eagle 860+3 linked）与冻结源码（`artist_dialog.py` 16:50:51，sha256 `c48d10ea…504`；`detail_parts.py` 13:48:18；`folder_rail.py` 16:20:23）上，`data/logs/_nfqa_audit_round28_v2.py` 17:06:17 真 Windows QPA 自建 Qt 窗口独立完成 **N01–N10 + N00 = 95/95 PASS、0 FAIL、0 errors、0 monitor flash、29 张 1440×900 截图**；隔离副本真实 HTTP 写路径 **R10 = 21/21 PASS**（8817 克隆副本 + 8818 mock Eagle；真实 10 文件 sha256 前后一致、PID 41160 不变、副本已清理）；owner 进度/轮询套件 `tools/test_qt_artist_dialog_progress.py` 由 QA 独立在 offscreen + in-memory Fake 重跑 **263/263 PASS、RC=0**。中间跑 91/4（round28）与 21 项 R10 的 17/4 均为测试脚本口径/断言修正，已在 17:06:17 / 17:22:56 重跑转绿，**不是产品失败**。**最新最终口径以 §14 为准；§13 是第 12 轮（14:45，PID 46964/Qt 46052）的历史最终记录，保留追溯；§0–§12 是 task-21 历史正文。** 真实网络抓取、真实 Eagle 写/同步、真实账号登录、真实关注重试仍未执行；34 项历史需求矩阵截至 17:30 状态/计数不变（通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1）；真实写/外部站点等边界详见 §14.5。

> **以下为 task-21 历史元数据（10:05–12:02）；第 28 轮最新任务的被测快照、来源、写入边界与证据见 §14 开头及 §14.5–14.6。**
>
> 审计任务：共享任务 **task-21**「Qt 需求矩阵独立审计（只读）：找未落地/回归/未验证项」。  
> 审计人：`new-features-qa`（独立验收；未修改任何产品代码、真实 `data/**` 或真实 Eagle）。  
> 审计窗口：**2026-12-19 10:05–11:56（Asia/Shanghai）**；报告 11:58 落盘，**12:02 追记** owner `eagle-dev` 12:01 对 PID3036 的只读 dry-run 端到端结果（不改矩阵）。初轮 10:05–10:57 发现 1 个 P1 回归（代表作位置）和分类/DSH 未收尾；**11:10–11:56 按 Lead 11:05/11:47 最终门禁独立复核**：G1/G2 均已转绿，审计中发现的 DSH 完成 toast 误报已修复并复验。  
> 最终被审计快照：真实后端 `http://127.0.0.1:8788`，**PID 3036**（用户 11:38:46 重启后的最新进程；只读 GET）+ 最终在盘 `qt_app/`、`app/server.py` + 真实 Eagle 经服务只读列表 + owner 自动化/真实运行证据核验。  
> 写入边界：只写本报告与 `app/screenshots/qt/requirements-audit/**`。探针使用只读 GET 或纯函数；未调用任何真实写接口，未触发真实抓取/登录/DSH 运行/修复/同步，未写真实 data/Eagle，未启动、停止或重启 8788/用户桌面/Qt 主窗口。初轮网络探针为 offscreen；11:40 之后的 G1/G2/DSH 复核为独立进程真 Windows QPA（探针自行退出）。

---

## 0. 一句话结论

> **口径备注（17:35 更新）**：以下是 task-21 历史审计（10:05–12:02）的结论与 34 项矩阵；其中“最终”指当时 task-21 终态。截至第 28 轮复核（17:35），34 项状态/计数保持不变（通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1），另增第 28 轮独立检查 95/95、R10 隔离写路径 21/21、进度/轮询套件 263/263，详见 **§14**。

**最终无开放 P0/P1 缺口，审计通过（保留 P2 未验证/能力限制与 P3 数据卫生项）。** 34 项需求矩阵最终为：**通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**。

- **作品集位置回归 G1（初轮 P1）已关闭**：`artist_dialog.py` 11:05:14/11:11:23 版把代表作移到左栏档案/链接下方；11:46:58 最终独立探针在真实后端 3036 上确认 1440×900 与 960×700 两档均为左栏 6 张、右栏无重复、顶部「← 返回画师列表」固定左上且不随滚动。
- **分类筛选 / 详情分类编辑 / DSH 入口 G2（初轮进行中）已收尾并独立复验**：`artists_page.py` 11:44:06 最终代码上，11:46:28 新进程真 QPA 只读探针 **38/38 通过**；最终 11:53:54 全页只读审计 **5 页 / 185 按钮 / 0 low / 12 disabled / 0 errors / 3 交互 opened**，真实 `audit_artists.png` 实见「全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97」和「DSH 自动分类（97）」。
- **审计中新增发现的 DSH 终态 toast/刷新误报（P1/P2）已修复关闭**：新鲜页面打开时若任务早已 done，旧 `_dsh_refresh_for_run` 因 `prev_started == run_started` 误判“刚刚完成”，弹一次完成 toast 并静默重载；11:42 独立诊断并报 `app-ui`/Lead，11:44:06 修复后我复测 38/38 + 新鲜终态零 toast/零刷新，连续两次终态轮询不再触发。
- **爬虫目标解析初测边界缺陷已修复关闭**：`x.com/i/user/…`、`notx.com/victim`、`evil.example/twitter.com/…`、`evil.example/pixiv.net/…` 四类误放行，client 10:37 / server 10:38 修复；11:49 客户端 **37/37**、11:51 后端纯函数 **39/39** 独立复测通过。
- **真实 DSH 运行已完成**（非本次审计触发）：`20261219-105540-4048e3`，171/171 已尝试，written=74，**unclassified_kept=97**，failed/conflicts/skipped=0；最终 `/api/categories` = 462 位、classified 365、unclassified 97、missing_subtags 0。97 位是信息不足被 DSH 有意保留，不是遗漏，不应写“清零”。
- **剩余边界**：真实账号登录、真实 Eagle 绑定/解绑/同步、真实关注失败重抓、真实平台采集未由本次只读审计执行；原生 `.webm/.mp4` 实播仍失败（ffmpeg→GIF 回退可用，属能力限制）；2560/缩放极限与性能未测；13 个旧 `eagle_folder_id` 属数据卫生 P3。均不阻断本次 Qt 交付，但不可写成“已真实验证”。

---

## 1. 最终快照与时间线

### 1.1 最终只读状态（2026-12-19 11:54:55，真实 8788 PID 3036）

| 项目 | 观测值 | 说明 |
|---|---|---|
| `/api/health` | `ok=true`, `pid=3036`, `artists=462`, `generated_at=2026-12-19 09:54:10` | 最后核对 11:54:55；用户数据动态，不作为缺陷 |
| 分类统计 | total 462 / classified 365 / unclassified 97 / missing_subtags 0；主分类：画师365、穿搭0、Coser0、游戏/资讯0、未分类97 | 独立 G2 探针读 `/api/categories`，与 DOM 计数一致；与 docs-qa/Lead 11:12 结果一致 |
| DSH 最终 run | `20261219-105540-4048e3`，done；total/processed 171/171，written 74，unclassified_kept 97，failed 0，conflicts 0，skipped 0，elapsed 884.4s，10:55:40→11:10:24 | Lead 11:12 通报 + owner 证据；审计独立看到最终 done 对话框与持久 categories，未触发/取消该 run |
| 关注列表 | 679 条 / new 218 / archived 461 / failed 99（updated 09:54:10） | 初轮 10:22 独立只读：679 条、failed_count 99、首屏 40 行；末轮未重拍关注（无写入） |
| 爬虫 | 初轮 10:22 独立只读：1 位（`pixiv_31874437`）、154 件；后续真实数据动态增长（docs-qa 11:24 快照 2 位/172 件） | 用户操作导致动态变化；本审计未触发抓取 |
| Eagle | 初轮 10:36 独立只读：859 个文件夹、2 个已关联、未关联 857、根内 10；docs-qa 11:24 记录 860/3、根 `MXTHW8G7OPUXW`（动态） | 真实 GET 只读；未触发同步/修复/绑定 |
| 97 位未分类 | 信息不足被有意保留（如无简介/标签/代表图、仅有社交链接） | 产品/Lead 口径；不是 DSH 失败或遗漏 |

### 1.2 最终源码/文档 mtime（归属本轮结论）

| 文件 | 最终快照 | 说明 |
|---|---|---|
| `qt_app/widgets/artist_dialog.py` | **11:11:23，159,267 B** | `left_reps_host` 代表作在左栏底部，右栏无 `right_reps_host`；详情顶部 `dtTopBar` 固定 |
| `qt_app/widgets/detail_parts.py` | **10:37:03，20,680 B** | 客户端目标解析修复已落盘 |
| `qt_app/pages/artists_page.py` | **11:44:06，53,556 B** | 分类 tabs 集成 + `_closed=False`/`closeEvent` + DSH tracked 终态修复（`:1167-1169`） |
| `qt_app/widgets/category_filter.py` | 11:01:10 | 主分类 tabs + 二级分组多选 |
| `app/server.py` | 10:38:45，271,182 B | 后端解析 host 边界修复已落盘 |
| `qt_app/widgets/artist_grid.py` | 10:40:42 | 卡片显示 `main_tag_label` →「画师」 |
| `README.md` / `docs/qt-verification.md` | **11:41:27**（两者） | docs-qa 最终同步：G1 代表作左栏、G2 已接入、G5 关闭/返回口径、DSH 最终结果与测试口径；G7 关闭 |
| `tools/qt_ui_audit.py` | 08:55:23 | 最终全页审计未改工具，只指定独立输出目录 |

### 1.3 时间线（关键节点）

- **10:05–10:47 初轮只读审计**：5 页 167 按钮 / 0 low / 13 disabled / 0 errors；发现 G1 代表作在右栏、G2 分类/DSH 未收尾、G6 卡片 raw 标签、目标解析边界缺陷；Eagle/关注/爬虫/视频逐项只读核对。
- **10:40–10:57 初轮追记**：app-ui 修 G6；eagle-dev task-23 破图修复覆盖收尾；docs-qa 同步视频/G7 部分口径；10:53 全页重跑 179 按钮、0 errors，但 G1/G2 当时仍未完成。
- **11:01–11:12 产品侧收尾**：app-ui 集成分类 tabs；cate-frontend 代表作迁左栏；DSH 真实运行由 Lead/产品侧执行并完成（171/171，365 已分类/97 保留）；artifact 初版报告仍停在 10:57。
- **11:18–11:23**：Lead/app-ui 修 DSH 刷新 `_closed` AttributeError；我在 11:23 真 QPA 复核 0 Traceback；随后发现并复验 DSH **首开 done 误报完成 toast**（见 §2.2）。
- **11:38:46**：用户退出旧桌面后重启后端，**PID 3036**（不是本审计操作）；`artists_page.py` 11:44:06 最终修复落盘。
- **11:44–11:56 最终独立门禁复核**：G2 38/38、G1/G5 rc0、DSH 专项 3/3、target 37/37 + 后端 39/39、全页 185 按钮/0 errors/0 low；本报告落盘。

---

## 2. 缺口 / 回归 / 未验证项（初轮发现 → 最终状态）

严重度口径：**P1** 明确需求未达或有回归；**P2** 未验证/能力限制/口径需确认；**P3** 轻微一致性/数据卫生。**最终开放 P0 = 0，开放 P1 = 0。**

| 编号 | 初轮级别/问题 | 最终状态 | 最终证据/说明 |
|---|---|---|---|
| **G1** | P1 回归：代表作仍在右栏底部，不在左栏（README 168–172 与实现不符） | **已关闭** | 11:05:14/11:11:23 `artist_dialog.py` 改 `left_reps_host` 到左栏；11:46:58 独立真 QPA 只读探针在 PID3036 上 1440×900 与 960×700 均通过：左栏 6 张代表作、`right_reps_host/right_cards=False`、右栏无「代表作」、6 张全部可见；`audit_final_G1_left_reps_1440.png`、`..._960.png`、`audit_final_G1_desktop_*.png`、`probe_final_review.json` |
| **G2** | P1 进行中：列表主/二级筛选、详情分类编辑、DSH 入口未完成 | **已关闭** | 11:46:28 `probe_g2_classify.py` **38/38 PASS**（PID3036、artists_page 11:44:06）；最终全页审计 185 按钮/0 low/0 errors；真实 `final-ui/audit_artists.png` 实见分类条与 DSH（97）；`audit_G2_*.png` 全套。详见 §2.3 |
| **G2-DSH** | 审计中新发现（P1/P2）：新鲜页面首开已 done 时误弹「DSH 自动分类完成」并静默刷新；旧 `prev_started==run_started` 误判 | **已关闭** | 11:42 独立两帧复现（首帧 done/prev null/未亲见 running，次帧新增 toast success + 一次 `silent_load`）；报 app-ui/Lead；11:44:06 修复 `tracked`；11:46:28 复测：`startup_dsh.toasts=[]`、`load_events=[]`、`notified/refreshed=[]`、`seen_running=[]`；owner `test_qt_dsh_page_poll.py` 3/3（我复跑 rc=0）。详见 §2.2 |
| **G3** | P2 能力限制：`.webm/.mp4` 原生 Qt 播放本机不可用 | **仍开放（P2，不阻断）** | Qt 5.15.2 原生 QMediaPlayer 对 H.264 MP4/VP9 WebM `InvalidMedia`/`0x80040266`，不能写“原生实播通过”；ffmpeg→GIF→QMovie 回退真桌面 22/22、静态 59/59、旧 offscreen 19/19；真实库视频/真实抓取未验。证据来自 viewer-dev/Lead/docs-qa 既有材料，审计未重跑真桌面视频。owner：`viewer-dev` + `docs-qa` |
| **G4** | P2 未验证：真实写与真实账号路径受只读约束 | **仍开放（P2）** | 真实登录、Eagle 写、关注重试、真实采集均未由本审计执行；见 §5。owner 见下 |
| **G5** | P2 口径待确认：“关闭按钮左上” | **已关闭（口径敲定）** | Lead 11:47 口径：详情左上 `dtTopBar` 固定「← 返回画师列表」（tooltip 关闭详情/返回，Esc 关闭）；主窗口用系统标题栏右上关闭，不要求 frameless。11:46:58 独立探针：主窗口 `frameless=false/normal titlebar=true`，`dtTopBar` 顶部固定、`dtBackBtn` x≈14 y≈13，`first_dialog_back_click_closed=true`、`main_window_still_visible_after_back=true`、`second_dialog_esc_closed=true`；README 182 已写明。owner：`app-ui` + `cate-frontend` |
| **G6** | 列表卡显示原始「插画师」 | **已关闭** | app-ui 10:40:42 `artist_grid.py:246-250` 改 `main_tag_label`；10:53/11:54 截图卡片均为「画师」 |
| **G7** | P3 文档旧口径（README/qt-verification 称 Qt 无分类/DSH、详情只读等） | **已关闭** | docs-qa 11:41:27 同步 README/docs 最终口径；我 grep 核对：README 顶部/91/174/178–182/372/426/439 等已说明分类/DSH/代表作左栏/G5；docs/qt-verification §10.7.1 记录最终测试并声明早于 10:57 报告、以本报告最新追记为准。无残留“Qt 不提供分类/DSH”错误口径 |
| **G8** | P3 数据/迁移卫生：15 个旧 `eagle_folder_id` 仅 1 个在真实树，另 1 个来自 state root 映射 | **仍开放（P3，不阻断）** | 初轮 10:33 只读 API：linked_count=2；其余 13 位旧 ID 显示“文件夹列表未找到”并可重选/解除，不崩溃；不自动迁移，是否清理由 eagle-dev/Lead 决定并写入文档。`eagle-dev` 12:01 已对 PID3036 做只读 dry-run 端到端（2228/2228 healthy，0 broken），但未改 15 个旧 ID 数据；说明/清理仍待 Lead 决策。owner：`eagle-dev` + `docs-qa` |
| **T-PARSE** | 初测目标解析 4 类 host/保留路径边界错误放行 | **已关闭** | cate-frontend 10:37 / cate-backend 10:38 修复；11:49 客户端 37/37，11:51 后端纯函数 39/39 独立复测通过。详见 §2.4 |
| **T-MS** | 初轮中间态 `artist_dialog.py: _render_taxonomy_section` AttributeError（10:27） | 已于 10:32 恢复，不计缺陷 | 属 task-17 落盘中间态；最终态 G1/G2 探针均 0 errors/traceback |

### 2.1 G1 最终独立证据（代表作已到左栏）

- **快照**：真实 `http://127.0.0.1:8788` PID3036，`pixiv_31874437`（Komachan，6 件代表作）；独立 Qt 进程真 Windows QPA，只读打开详情。
- **1440×900**：实际 1440×900；三栏宽度 left 380 / right 420；`left_scroll_max=1098`, `right_scroll_max=83`；`right_has_representative_label=[]`、`right_rep_cards=False`、`rep_works_count=6`；左栏 `dtLeftReps` 位于 `dtBody→dtLeftColumn→dtLeftScroll` 内，滚到左栏底后 6 张卡片全部在视口内、2 列网格（≈169×139）；`dtTopBar` 在滚动后仍位于 y=0..62。
- **960×700**：实际 960×700（详情弹窗可缩至 960；主窗口最小宽 1020）；left 276 / right 326；左栏 6 张代表作 2 列（≈117×105）全部可见，右栏无代表作；顶部返回栏固定。
- **交互**：点击「← 返回画师列表」→详情关闭、主窗仍可见；第二次打开按 Esc →详情关闭；全程 `errors=[]`、`traceback=0`、stderr 空。
- **文件**：`probe_final_review.py/.json/.log/.err`（11:46:45–58）；截图 `audit_final_G1_left_reps_1440.png`、`audit_final_G1_left_reps_960.png`（widget 截图）、`audit_final_G1_desktop_1440.png`（1440×900）、`audit_final_G1_desktop_960.png`（960×700）。已目视复核左栏 6 张代表作位置、顶部返回按钮与右栏内容无重叠。
- 历史对照：初轮 10:32 `probe_detail_reps.json` + `audit_artist_detail_reps_right_scrolled_1440.png` 记录旧回归；仍保留作为修复前证据，不计当前状态。

### 2.2 G2-DSH 终态误报：发现、修复、复验

- **代码根因（11:44:06 之前）**：`_apply_dsh_snapshot` 在 `run_started == prev_started` 时也把 `run_started` 归入 tracked；新打开页面 `prev={}`，首帧 done 时记下 `run_started`，第二次轮询 `prev_started` 相同即误判“刚完成”，触发 `notify_done` 与 `_load_data(silent=True)`。
- **独立复现**：11:42 新进程真 QPA、独立 `MainWindow` 两帧诊断：首帧 `state=done, running=False, prev=None, seen_running=[], notified=[], refreshed=[]`；第二帧弹「DSH 自动分类完成：已处理 171 / 171。」success toast，并出现一次静默刷新，label「共 462 位画师」。即用户打开页面看到早已结束的任务被误报为“刚刚完成”。
- **修复**：11:42 报 `app-ui`/Lead；`artists_page.py` 11:44:06 改 `tracked = bool((run_started and run_started in self._dsh_seen_running) or prev_running)`；只有亲见 running 或上一帧 running 才触发完成反馈。此前 `_closed` 生命周期（`:59`, `closeEvent :976`）由 Lead/app-ui 11:19–11:21 修复。
- **独立复验（11:46:28，`probe_g2_classify.py` G2.D）**：新进程打开真实 artists 页，等待约 7.8s 覆盖两次轮询后 `startup_dsh`：`toasts=[]`、`load_events=[]`、`seen_running=[]`、`notified=[]`、`refreshed=[]`、`snap_state=done`、`snap_running=false`、`page_label=共 462 位画师`；`errors=[]`。
- **owner 专项（`tools/test_qt_dsh_page_poll.py`，我 11:47 独立复跑 rc=0）**：① fresh terminal：`artists_reads=1, toasts_added=0, notified=[]`；② running→done：`artists_reads 1→2→2, toasts=1, callback_errors=[]`；③ close lifecycle：`_closed=True`, late refresh skipped；输出 `DSH PAGE POLL REGRESSION: PASS`，日志 `probe_dsh_poll_owner_test.log`。app-ui 另报 fake 专项 `dsh_done_refresh.log` 同样通过。
- **边界**：审计只读、未调用 `/api/classify/run|cancel`；真实 run 是产品侧此前已触发并完成的任务，审计只观察终态。

### 2.3 G2 最终独立证据（分类 tabs / 二级筛选 / DSH）

- **最终快照**：PID3036、`artists_page.py` 11:44:06、1440×900（最小 1020×660、非 frameless）；`probe_g2_classify.py` rc=0、**38/38 PASS**、`errors=[]`（11:46:28），JSON 在 `probe_g2_classify.json`。
- **主分类**：全部462 / 画师365 / 穿搭0 / Coser0 / 游戏/资讯0 / 未分类97；summary 与结果集合/id 数一致；与 `/api/categories`（total 462, classified 365, unclassified 97, main_unclassified 97, missing_subtags 0）一致。
- **二级组合**：画师→人物插画 144（2 项）→ +日系（跨组 AND）135（3 项）→ +人物场景（同组 OR）158（4 项）；清细分保留画师 365（summary 画师·1 项，清细分按钮可见但无选中 disabled）；清空回全部 462。DOM 结果按集合与 API 过滤计算比对，不依赖默认 smart 排序。
- **搜索与空态**：搜索 `Komachan` → 1 条 / 共462位·当前显示1位；画师+日系+sentinel 空态：「没有找到画师」、detail 含搜索与「分类筛选：画师 · 日系 · 2 项」、result_hint 命中0位、label 共462位·当前显示0位；点「清除筛选」恢复全部/空搜索/main“”。清除按钮路径可用。**没有残留「加载失败」或旧 DSH toast**。
- **侧栏 rail**：全部462（集合同 API）、收藏2、置顶0（空态+清除筛选）、未分类97、回全部462；收藏∩画师集合一致；收藏夹筛选与分类互不干扰。
- **响应式边界**：1440 filter/rail/search 可见不重叠；请求 960×700 主窗口实际受最小宽限制为 **1020×700**，类别/搜索/rail/chips/网格仍无横向溢出（截图 `audit_G2_filters_1020.png`、真桌面 `audit_G2_real_desktop_filters_1020.png`）。主窗口无 960 档是已知 minWidth=1020 设计；详情弹窗 960 档另由 G1 验证。
- **DSH 对话框（只读打开）**：真实 `ClassifyDialog` 显示 `state=done`、badge「已完成」、`DSH 服务：可用`、`待分类：未分类 97 位 · 待补二级分类 0 位 · 已分类 365 / 462 位`、`分类完成：已处理 171 / 171，失败 0`、开始按钮「开始自动分类（97 位）」、错误隐藏；只点 `dshCloseBtn` 关闭（start/cancel/retry 均未点），关闭后无 modal。截图 `audit_G2_dsh_dialog_1440.png`（720×620）；按钮/进度/停止/取消/冲突/恢复由 owner `test_qt_taxonomy.py` classify 94 与 Lead 最终证据覆盖。
- **截图**：`audit_G2_initial_1440.png`、`audit_G2_main_illustrator_1440.png`、`audit_G2_subs_1440.png`、`audit_G2_real_desktop_subs_1440.png`、`audit_G2_search_1440.png`、`audit_G2_empty_1440.png`、`audit_G2_real_desktop_empty_1440.png`、`audit_G2_empty_cleared_1440.png`、`audit_G2_rail_favorite_1440.png`、`audit_G2_filters_1020.png`、`audit_G2_real_desktop_filters_1020.png`、`audit_G2_dsh_dialog_1440.png`。已目视 subs/filters/DSH 截图，布局、计数与按钮状态正常。
- **最终全页证据**：`final-ui/audit_artists.png`（1440×900，已目视：左 rail 全部462/收藏2/未分类97/收藏夹；顶部 tabs 全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97；右上 DSH 自动分类（97）；4 列卡片均显示「画师」chip；无 toast/错误条）。

### 2.4 T-PARSE 目标解析：初测缺陷与最终复验

- 初测（10:18–10:20）发现 4 类错误放行：`https://x.com/i/user/12345` 被提取为 `user`（保留路径未拒）；`notx.com/victim`→`victim`、`https://evil.example/twitter.com/foo`→`foo`、`https://evil.example/pixiv.net/users/123`→`123`（host 子串/边界未校验）。
- 已报 `cate-frontend`/`cate-backend` 抄送 Lead；client 10:37:03、server 10:38:45 修复。
- **11:49 独立客户端复测**：`probe_targets.py` **37/37 PASS**（Pixiv 数字/URL/语言路径/子页/非法域；ArtStation handle/URL/作品页；B 站 UID/space；微博 UID；米画师；小红书带 `xsec_token` 保留、无/空 token 拒；Twitter handle/URL/status/保留路径；Gelbooru）；旧两个 DIFF 已消失。
- **11:51 独立后端纯函数复测**：`probe_targets_backend.py` 直接 `import app.server` 调 `_normalize_crawler_targets`，覆盖 8 平台 **39/39 PASS**（含 `x.com/i/user/…`、`twitter.com/i/user/…`、`notx.com/victim`、`evil.example/twitter.com/foo`、`evil.example/pixiv.net` 全部拒；小红书带 token 保留原串、无/空 token 拒；Gelbooru；xhslink 短链按产品口径记录）。输出 `probe_targets_backend.json/.log/.err`，summary total39/passed39/failed0。
- **边界**：仅解析纯函数与客户端规则，不打开真实外链、不发 open-url，不验证真实平台页面/登录。

---

## 3. 最终独立动态证据（本轮）

证据目录：`app/screenshots/qt/requirements-audit/`（下称“目录”）。除注明 owner 证据外，均为本审计 11:40 后在 PID3036 上独立执行。

| 证据 | 时间 / 进程 | 结果 | 关键文件（目录下） |
|---|---|---|---|
| G1/G5 `probe_final_review.py` | 11:46:45–11:46:58 / 新进程真 QPA | rc=0，stderr 空，traceback 0，`errors=[]`；1440/960 代表作左栏、右栏无重复、顶部固定、返回/Esc 关闭 | `probe_final_review.py`, `.json`, `.log`, `.err`; `audit_final_G1_left_reps_1440.png`, `..._960.png`, `audit_final_G1_desktop_1440.png`, `..._960.png` |
| G2 `probe_g2_classify.py` | 11:46:28 / 新进程真 QPA | rc=0，**38/38 PASS**，`errors=[]`；分类 tab/二级 OR+AND/搜索/空态/清除/rail/1020 布局/DSH 终态零误报/只读打开 done 对话框 | `probe_g2_classify.py`, `.json`, `.log`, `.err`; `audit_G2_*.png` 12 张 |
| DSH owner 专项（我复跑） | 11:47 / 独立进程 | rc=0，3/3 PASS：fresh terminal 无 toast；running→done 一次 toast/一次刷新；closeEvent 迟到轮询跳过；`DSH PAGE POLL REGRESSION: PASS` | `probe_dsh_poll_owner_test.log`; 测试 `tools/test_qt_dsh_page_poll.py` |
| T-PARSE 客户端 `probe_targets.py` | 11:49 / 纯 UI 规则 | **37/37 PASS**，旧边界缺陷已消失 | `probe_targets.py`, `.json`, `.log` |
| T-PARSE 后端 `probe_targets_backend.py` | 11:51:33 / 纯函数 | **39/39 PASS**（8 平台，含非法域/保留段/xsec_token） | `probe_targets_backend.py`, `.json`, `.log`, `.err` |
| 最终全页只读审计 `tools/qt_ui_audit.py`（显式 `--out-dir final-ui --json final-ui/qt_ui_audit.json`） | **11:53:54 生成 / 11:54:38 完成** | **5 页 / 185 按钮 / 0 low contrast / 12 disabled / 0 errors**；交互 `artist_detail_rep_viewer=opened`, `crawler_works_view=opened`, `crawler_work_viewer=opened` | `final-ui/qt_ui_audit.json`, `.log`; `final-ui/audit_artists.png`, `audit_following.png`, `audit_following_bottom.png`, `audit_crawler.png`, `audit_crawler_works.png`, `audit_eagle.png`, `audit_settings.png`, `audit_settings_bottom.png`, `audit_artist_detail_1440.png`, `audit_image_viewer_rep.png`, `audit_image_viewer_crawler.png` |
| 初轮全页只读审计 `tools/qt_ui_audit.py` | 10:14:37–10:15:22 | 5 页 / **167** 按钮 / 0 low / 13 disabled / 0 errors / 3 opened（当时旧 UI，保留为修复前历史） | 根目录 `qt_ui_audit.json`（并保留 `qt_ui_audit_1015.json`）与 `audit_*.png` 11 张 |
| 初轮证据（历史，不全量重跑） | 10:22–10:40 | 详见 §4；覆盖 Eagle 页/详情已关联/关注失败/爬虫 154 件/查看器；当时 G1 回归与 G2 未收尾均被记录 | `probe_eagle_link_ui.*`, `probe_eagle_page.*`, `probe_following_failed.*`, `probe_detail_reps.*`, `audit_artist_detail_eagle_linked_1440.png`, `audit_eagle_filtered_linked_1440.png`, `audit_following_failed_filter_1440.png` 等 |

**owner 自动化/真实运行证据核验（非本审计独立重跑，不计入我的通过数）：**
- `tools/test_qt_taxonomy.py`：**270/270 PASS，exit 0**（links 28 + detail 111 + classify 94 + page 37；cate-frontend 11:48 最终跑，app-ui 11:49 交叉验证；日志 `tools/_task17_taxonomy_run11.log`、`app/screenshots/qt/subcats/dsh_fresh_page.log`）。
- `tools/test_qt_category_filter.py`：**151 pass / 0 fail，rc=0**（app-ui 11:26/11:30 重跑；18 张截图 `app/screenshots/qt/subcats/`）。
- `tools/test_qt_artist_dialog.py`：**287/287 PASS**（代表作左栏底部、960 窄栏无横向溢出、右栏无重复；Lead 11:30 汇总）。
- `qt_ui_audit.py --no-modals`（app-ui 11:27）：5 页 / 128 按钮 / low=0 / disabled=3 / errors=0；真实 `audit_artists.png` 含分类条。与我的 11:54 含交互结果（185/0/12/0）互证。
- DSH 真实 run：见 §1.1（Lead 11:12 通报、docs-qa 只读核对 `/api/classify/status` 与 `/api/categories`；本审计独立核对最终 categories/DOM 与 done 对话框）。

---

## 4. 逐条需求矩阵（34 项，task-21 最终；截至 17:30 状态未变）

> **最新更新（17:30）**：本轮新增/修复（G1 代表作左栏、G2/DSh、T-PARSE、task-39 进度轮询、task-40 文件夹树、task-41 Eagle 提速/结构规划等）经复测后，本 34 项逐条状态/计数保持不变：通过 25 / 部分 4（R15、R19、R28、R29）/ 未通过 0 / 进行中 0 / 未验证 4（R02、R22、R25、R31）/ 不适用 1（R04）。最新一轮独立检查矩阵、R10 隔离写路径与新增反馈证据见 **§14**；§14.1 给出最终矩阵汇总。

> 状态：**通过 / 部分 / 未通过 / 进行中 / 未验证 / 不适用**。“通过（证据核验）”或“通过（只读 + 证据）”表示有本轮只读实测或 owner 自动化/真实运行/截图日志核验，不等同于真实写/真实外网已验；边界见 §5。

| # | 需求 | 最终状态 | 本轮证据与边界 | owner |
|---|---|---|---|---|
| R01 | Qt 原生桌面替换旧 Web；五页+外壳 | 通过 | 初轮与最终均对真实 8788 启动 `MainWindow` 并加载 5 页；**最终 11:53:54：5 页 / 185 按钮 / 0 errors / 3 交互 opened**；无旧 WebView；性能未量化基准。 | app-ui / exe-builder |
| R02 | exe 启动器/任务栏图标 | 未验证 | 文件/历史 `--check` 记录存在；本轮未独立启动 exe 或验证任务栏图标像素。 | exe-builder / docs-qa |
| R03 | “关闭按钮左上” | 通过（口径已确认） | Lead 11:47 明确：详情左上 `dtTopBar` 固定返回/关闭，Esc 可关；主窗系统标题栏右上；独立探针验证返回点击、Esc、主窗保留、`frameless=false`。见 G5。 | app-ui + cate-frontend |
| R04 | 旧网页导航/侧栏/独立画廊 | 不适用 | 旧 Web 专属；Qt 五页为 artists/following/crawler/eagle/settings；README 明确 Qt 无旧 hero/独立画廊/移动端。 | docs-qa / Lead |
| R05 | 首页卡片：4 列、头像在姓名区、封面仅作品/占位 | 通过 | 初轮与最终 `audit_artists.png` 1440 均见 4 列、圆形头像+姓名独立、封面为作品/占位；无头像/无预览兜底由代码/历史 mock 覆盖，未逐态重拍。 | app-ui |
| R06 | 全页对比度/按钮可测/无审计错误 | 通过 | **最终独立重跑 11:53:54：5 页/185 按钮/0 low/12 disabled/0 errors/3 opened**；初轮 167/0/13/0 为历史；最小对比度阈值 all pass；非复用 Lead 09:22。 | app-ui |
| R07 | 宽屏三栏：左档案/中爬虫作品/右 Eagle+操作 | 通过 | G1 最终探针：1440 三栏 `dtLeftColumn/dtMidColumn/dtRightColumn`；左档案/代表作上半+分类编辑下半、中完整作品空态、右爬虫目标/Eagle/操作；滚动互不重叠；截图 `audit_final_G1_desktop_1440.png`、最终 `final-ui/audit_artist_detail_1440.png`。 | cate-frontend |
| R08 | 代表作置于左栏档案/链接下方 | **通过（修复后复测）** | 11:46:58 真实 `pixiv_31874437`：1440 与 960 均 6 张代表作在左栏底部、右栏无重复、全部入视口、顶部固定；`probe_final_review.json` + `audit_final_G1_left_reps_*.png`。G1 关闭。 | cate-frontend + docs-qa |
| R09 | 列表主分类 tabs + 二级细分多选筛选（同组 OR/跨组 AND） | **通过（修复后复测）** | 11:46:28 独立 38/38：全部462/画师365/穿搭0/Coser0/游戏资讯0/未分类97；人物插画144→+日系135→+人物场景158；清除/空态/搜索/rail/集合比对；1020 实际无溢出。详细 §2.3。 | app-ui |
| R10 | 详情主/二级分类编辑、清除、保存/失败回滚 | 通过（只读 + 证据核验） | 10:53/最终详情 UI 实见主分类下拉+内容题材/画风 chips/保存/放弃/失败重试；owner `test_qt_taxonomy.py` detail 111 项（含保存/回滚/960）270/270；审计只读未点 PATCH/保存，真实写边界见 §5。 | cate-frontend + cate-backend |
| R11 | DSH 自动分类入口/运行/进度/取消 | 通过（只读 + 真实运行证据核验） | 独立打开真实 done 对话框，计数/按钮/进度正确，仅关闭不触发 POST；owner classify 94 与 Lead 最终门禁覆盖运行/取消；真实 run 171/171 完成、74 written、97 kept；`_closed` 与终态误报均修复复验。 | cate-frontend + dsh-classify |
| R12 | 详情收藏/置顶/文件夹下拉/重抓信息/移出爬虫/删除画师 | 通过（证据核验） | 最终详情截图/按钮清单可见；owner `test_qt_artist_dialog.py` 287/287 覆盖；审计只读未点写。 | cate-frontend |
| R13 | 拖拽入夹 / 右键 / 卡片夹变更 | 通过（证据核验） | 源码路径与 owner 287 项 mock 覆盖；审计未实际拖拽（避免真实收藏夹写）。 | app-ui |
| R14 | 界面显示「画师」而非「插画师」 | 通过（修复后复测） | 10:40:42 `artist_grid.py` 用 `main_tag_label`；10:53 与最终 11:54 `audit_artists.png`/`final-ui/audit_artists.png` 卡片 chip 均「画师」，详情主分类「画师」；G6 关闭。 | app-ui |
| R15 | 侧栏恒宽 + 自适应列 | 部分 | 1440×900 固定侧栏/4列无溢出；详情 960×700 左栏 2 列、无横向溢出；1020 主窗布局正常；**2560×1320 与运行时缩放极限未由本轮复测**；README 声明 Qt 无 390 移动端（属既定边界）。 | app-ui |
| R16 | 爬虫目标行「访问」按钮/新窗/URL 粘贴解析各平台/xsec_token | 通过（修复后复测） | 11:49 client 37/37、11:51 server 39/39（§2.4）；初轮与旧 Web 独立 QA 覆盖无 token 小红书前端提示+后端 400 `invalid_targets`；访问按钮校验错误禁用、点击走新窗口/失败降级；真实外链未打开。 | cate-frontend + cate-backend |
| R17 | 爬虫列表页/154 作品/懒加载/查看器/开始抓取入口 | 通过（只读） | 初轮打开 crawler 页与 `pixiv_31874437` 154 作品、viewer opened；最终全页审计 crawler 页/爬虫作品 viewer opened、无 errors；`audit_crawler.png`、`final-ui/audit_crawler_works.png`、`audit_image_viewer_crawler.png`；未点「开始抓取」。 | eagle-dev / cate-backend |
| R18 | 静态查看器：缩放/适配/切换/复制 | 通过 | 初轮与最终全页审计打开代表作 viewer（6 张）与爬虫作品 viewer 均 opened；历史 `probe_viewer.py` 59/59；审计未逐项重测缩放/复制/键盘。 | viewer-dev |
| R19 | `.webm/.mp4` 播放与回退 | 部分 | 原生 QMediaPlayer 真 Windows QPA 全失败（InvalidMedia/0x80040266，不能写原生通过）；ffmpeg→GIF→QMovie 回退真桌面 22/22、静态 59/59、旧 offscreen 19/19；真实库视频/真实抓取未验；详见 G3。 | viewer-dev + docs-qa |
| R20 | Eagle 页真实 859 夹只读列表/搜索/筛选 | 通过 | 初轮 10:36 独立 probe：total 859 / rows 859；搜索「砂锅鱼头」→1、已关联→2（砂锅鱼头、可乐米mi）、未关联 857、根内 10；最终全页审计 eagle 页正常；见 `probe_eagle_page.json`、`audit_eagle_filtered_linked_1440.png`、`final-ui/audit_eagle.png`；未点修复。 | eagle-dev |
| R21 | 详情识别已有 Eagle 关联、路径/保存/解除 UI | 通过 | 初轮 10:34 真实 `pixiv_71670826`（砂锅鱼头）：state ready、859 夹、combo currentData `LUWCJCE319PKU`、path_label 当前关联、保存 disabled、解除 enabled；截图 `audit_artist_detail_eagle_linked_1440.png`；未写真实 data。 | eagle-dev |
| R22 | Eagle 真实新绑定/解绑/同步写入 | 未验证 | 只读约束下未点保存/解除/同步；真实仅识别既有映射；隔离 mock/fake 属前序证据，未由本审计真实回写验证；见 G4/§5。 | eagle-dev |
| R23 | Eagle 破图检测/修复入口与覆盖 | 通过（证据核验；未真实修复） | 入口落盘；task-23 已收尾：直接只读 dry-run checked=2228 healthy=2228 broken=0（crawler 172 + profiles 2056，avatar 不扫）；media_repair 16/16、media 回归 54/54、路由 310/310（owner/docs-qa 11:10）；Eagle 库副本根 152+外链 16 条目只读 healthy；11:08 旧基线 113.9s，优化后 22–24s；**`eagle-dev` 12:01 在最新 PID3036 上只读端到端 POST `/api/eagle/repair-images {"dry_run":true}` → HTTP 200、21.34s、ok=true、checked=2228 healthy=2228 broken=0 would_repair=0 repaired=0 failed=0（crawler 172 / profiles 2056，avatar 不扫）**；该请求由 owner 发出、非本审计；repair 不扫描/不改写 Eagle 库副本属边界；真实修复确认仍未点。 | eagle-dev |
| R24 | 关注失败项展示/筛选/重试按钮 | 通过（只读） | 初轮 probe：679 条/99 failed/首屏 40 行；工具栏「重试失败」enabled；失败行 badges/「重试抓取」enabled；`audit_following.png`、`audit_following_bottom.png`、`audit_following_failed_filter_1440.png`；未点击会真实外网/写数据的重试。 | following-frontend / Lead |
| R25 | 关注失败真实重试/预览刷新 | 未验证 | 只读未点；Qt 单条/批量 `POST /api/following/refresh {"ids":[...]}` 与 Web mock `{failed:true}` body 不同，后端两模式均有既有支持/独立 Web QA；真实网络/额度/失败回滚/真实重抓未由本轮跑；见 G4/§5。 | following-backend + following-frontend |
| R26 | Qt 关注列表加入档案/批量预览/移除等交互 | 通过（证据核验） | owner FakeApi 85/85（09:05 版；之后设置登录入口另有证据）；本轮只读真实 679 条、最终全页关注页 0 errors；未点写。 | following-frontend |
| R27 | Chrome popup 商务风 + 400px 无横向溢出 | 通过（前序独立 QA） | 本审计人前序在独立 Web QA 用 Playwright 扩展临时 profile 实测 body/scrollWidth=400（400×760）7/7，`app/screenshots/new-features/f-popup-400.png`；本轮 Qt 审计未重跑。 | popup-ui / extension-dev |
| R28 | Pixiv 关注“全部”采集完整性修复 | 部分 | task-9 修分页（空页/上限/去重/本页语义），扩展自动化 25/25；真实登录账号全量完整性未验证；不在本轮只读范围复跑。 | extension-dev |
| R29 | X/微博/米画师等关注采集、小红书限制 | 部分 | 扩展适配器/fixture 25/25；真实 X/微博/米画师登录/验证码/改版未验证；小红书仅头像/无 xsec_token 拒绝已由前序 QA/本轮后端解析覆盖；真实 DOM 采集未验。 | extension-dev + following-backend |
| R30 | 设置页三平台「浏览器登录/取消登录」UI | 通过（代码+既有证据） | `settings_page.py` 三平台 `settingsAuthLogin_<key>`、启动→轮询→成功保存/失败取消超时中文提示、不显示明文；09:10 后 fake API 由 Lead/app-ui 验；本轮只读代码/测试/最终设置页 0 errors，未发真实 login。 | app-ui / Lead |
| R31 | 真实平台账号登录/验证码/自动保存成功 | 未验证 | 真实登录需用户操作；文档未宣称真实账号已通过；Qt 由后端拉起系统浏览器窗口而非 Web 软件内 modal；见 §5.1。 | Lead + app-ui + following-backend |
| R32 | 设置页手动粘贴 Cookie/保存/清除/状态 badge | 通过（证据核验） | `settings_page.py`/README 208 与既有界面/fake 证据；本轮未实点保存/清除；不显示 Cookie 明文；最终设置页审计 0 errors。 | app-ui |
| R33 | 原图优先下载 / R18 safe_mode / Cookie 注入 | 通过（证据核验） | 既有 `tools/test_media_fixes.py` 等证据、task-6/22；未独立重跑测试或真实抓取；默认 safe_mode=false 过滤逻辑由测试覆盖。 | crawl-media / cate-backend |
| R34 | 预览刷新失败不丢旧图回滚保护 | 通过（证据核验） | Lead snapshot/commit/rollback 修复；`test_fetch_preserves_existing_media` 等 67 tests；真实 `蕾克Rike` 7 图恢复、`check_data ALL OK`（文档 10:07–10:09）；本轮只读未重跑单测/check_data。 | Lead / crawl-media / docs-qa |

**最终计数核对**：通过 = R01,R03,R05,R06,R07,R08,R09,R10,R11,R12,R13,R14,R16,R17,R18,R20,R21,R23,R24,R26,R27,R30,R32,R33,R34 → **25**；部分 = R15,R19,R28,R29 → **4**；未通过 = 0；进行中 = 0；未验证 = R02,R22,R25,R31 → **4**；不适用 = R04 → **1**；合计 **34**。  
对照初轮（10:57）：通过 20 / 部分 5 / 未通过 1 / 进行中 3 / 未验证 4 / 不适用 1 → 最终 R08 未通过→通过，R09/R10/R11 进行中→通过，R03 部分→通过（G5 口径敲定），R15 仍部分。增值项全部来自修复后的独立复测/证据核验。

---

## 5. 明确未覆盖 / 风险边界（最终）

1. **真实账号登录（R31/G4，P2 未验证）**：未用任何真实账号登录 Pixiv/X/微博，未发 `/api/crawler-auth/login` 启动系统浏览器，未验证验证码/2FA/会话过期/成功自动保存真实流程；仅源码、fake/owner 证据与只读状态；Qt 走系统浏览器而非 Web 软件内 modal。owner：`Lead` + `app-ui` + `following-backend`。建议交付后由用户实操冒烟，文档继续明确标注未自动化。
2. **真实写入（R22/R25 等，P2 未验证）**：未在真实 data 点保存分类、收藏/置顶、拖拽夹、删除/移出、重抓信息、开始抓取、关注重试/加入档案/移除、Eagle 保存/解除/同步/修复、DSH run/cancel。隔离副本/mock 属前序证据；真实 Eagle 只读 GET 安全，绝不 POST bind/add/修图。owner：`eagle-dev`（Eagle 写）、`following-backend/frontend`、`cate-backend`、`Lead`。
3. **真实外网/平台采集（R28/R29，P2）**：未打开真实外链/真实站点/Eagle 写接口；真实 Chrome 登录、Pixiv 700+ 全量、X/微博/米画师/小红书真实 DOM 采集均未本轮验证；E4 解析通过仅代表规则/host 边界，不代表平台风控/页面结构可用。owner：`extension-dev` + `following-frontend/backend`。
4. **Eagle 修复与数据卫生（G8/R23，P2/P3）**：真实修复确认未点；审计只看到替身/owner 覆盖证据。`eagle-dev` 12:01 已对最新 PID3036 只读端到端 `POST {"dry_run":true}`：HTTP 200、21.34s、checked 2228 / healthy 2228 / broken 0 / would_repair 0 / repaired 0 / failed 0（crawler 172 + profiles 2056；旧进程基线 113.9s），本审计未发该请求。Eagle 库副本 152+16 条目 healthy；live 根 152 vs 期望 154 的缺 5/多 3 属 `eagle_sync` 对账。13 个旧 `eagle_folder_id` 仍为历史死引用，详情友好降级，但用户可能误以为仍关联；清理/迁移由 `eagle-dev` + Lead 决定，不自动迁移。
5. **视频（G3/R19，P2 能力限制）**：原生 Qt5 `QMediaPlayer` 本机对 H.264 MP4/VP9 WebM 均失败；真实可用是 ffmpeg→GIF→QMovie 回退（真桌面 22/22、静态 59/59、旧 offscreen 19/19）；缺 ffmpeg 的四语言提示已有证据；真实库视频条目/真实抓取视频未由本审计找到样本验证；不同 Qt/媒体环境未测。文档不可写“原生实播通过”，交付说明应写明回退。
6. **分类/DSH 只读边界**：本审计独立测了最终终态（done）对话框、tabs/二级/搜索/空态/布局/首开无 toast、二次轮询不再触发；保存分类的真实 PATCH、失败回滚、自定义标签、DSH 运行/取消/冲突 409/不可用/停止/重开恢复的真实交互未由我点（由 owner `test_qt_taxonomy.py` 270 项与 Lead 门禁覆盖）；未触发真实 DSH run；97 位有意保留不应当作未分类遗漏。owner：`cate-frontend` + `cate-backend` + `dsh-classify`。
7. **性能**：未做 462 人/2056 作品大列表点击/滚动延迟压测或用户“卡顿”主观对比基准；5 页只读加载 0 errors 不能替代性能结论。DSH 真实 run 884.4s、Eagle 修复扫描 22–24s 是 owner/前置数据，不是本审计基准。若交付说明涉及“更流畅”，建议标注未量化。
8. **Qt 390 移动端与旧 Web 专属能力**：README 明确 Qt 无移动端 390、无旧首页 hero/独立画廊、无 Excel 批量导入入口；旧网页仍保留 fallback。不按回归扣分，但属相较旧 Web 的既定差异；如需补齐请 Lead 另派。
9. **其他未逐项重跑**：exe 启动器/任务栏图标/`--check`（R02）、收藏/拖拽细节（R13）、B 站/微博/X 全量抓取（R28/R29）、原图优先/safe_mode/Cookie 注入（R33）、预览回滚单测（R34）、exe hash 等引用既有证据；不列为本轮独立通过。
10. **用户数据动态**：artists/crawler/following/Eagle 数量随用户实时操作变化；本报告只记录各时点快照，不作为缺陷。

---

## 6. 建议与剩余派单（按优先级）

**P0/P1：无。无需再为本次审计阻断 Qt 交付。** 以下是交付说明/后续冒烟建议，不是要求重开已修缺陷：

1. **交付口径**：写明最终独立复核通过（34 项：25 通过 / 4 部分 / 4 未验证 / 1 不适用；开放 P0/P1=0），同时列清 §5 的真实写/真实登录/原生视频/性能边界，不把证据核验写成真实账号或真实写入已验。
2. **用户实测建议**（不改代码）：交付后由用户用自己账号冒烟真实登录（Pixiv/X/微博），观察自动保存/Cookie 状态；需要时在隔离库验证一次关注失败重抓与真实 Eagle 绑定/解绑；视频以回退路径演示并说明原生不可用。
3. **`eagle-dev`**：G8 的 13 个旧 ID 说明/清理策略仍待与 Lead 决定（不自动迁移即可）；最新 PID3036 的只读 dry-run 已由你 12:01 复验（HTTP 200 / 21.34s / 2228 healthy / 0 broken / 0 would_repair；旧进程 113.9s），证据已追记本报告；保持不点真实修复；根 152 vs 期望 154 的缺 5/多 3 与 `eagle_sync` 对账由 owner 闭环（不阻断本审计）。
4. **`docs-qa`**：G7 已闭环；可选把 README/docs 中“new-features-qa 报告 10:57 / 10:53 快照”的引用补一句“最终版见本报告 11:56（25/4/4/1，G1/G2 已转绿）”。当前 README 已写明 10:57 报告早于 11:01–11:44 修复、以本报告最新追记为准，无错误口径。
5. **`viewer-dev` / `docs-qa`**：保持“原生未通过、GIF 回退可用”的准确表述；若后续更换媒体后端或 Qt 版本再单独复测视频。
6. **`app-ui` / `cate-frontend` / `cate-backend` / `dsh-classify`**：本次针对 G1/G2/DSH 终态/目标解析发现的问题均已修复并在 11:44:06 代码上复测通过，无需新增动作；若后续再改 `artists_page.py` / `artist_dialog.py` / `detail_parts.py` / `server.py`，请同步 `docs/qt-verification.md` 并通知 lead 重跑：`probe_g2_classify.py`、`probe_final_review.py`、`probe_targets.py` + `probe_targets_backend.py`。
7. **`following-backend` / `following-frontend`**（P2 可选）：真实失败重抓尚未在真实网络下验证；可在隔离副本+真实网络（允许外网且不影响真实 data）时由 owner 做一次，保留本次只读边界说明。
8. **`extension-dev`**（P2）：真实登录态全量采集不属本审计范围；后续如做用户实操验收，记录真实数据前备份/隔离并明确不是自动化结果。

---

## 7. 变更 / 清理声明

- 本审计仅写入：
  - `docs/qt-requirements-audit.md`（本报告）；
  - `app/screenshots/qt/requirements-audit/**`（本审计探针、JSON、日志、截图，含 `final-ui/` 新目录；`probe_targets_backend.py` 为本审计新建）。
- 未修改 `app/**`、`qt_app/**`、`tools/**`、`README.md`、`docs/**` 其他文件、extension/**、真实 `data/**`、真实 Eagle 或用户 Chrome/桌面。注：Python 运行探针时解释器可能按常规刷新 `__pycache__` 字节码缓存，不属产品源码/数据变更；未观察到本审计改动任何产品源码或数据文件。
- **工具默认输出披露**：初轮 10:53 重跑 `tools/qt_ui_audit.py` 时未显式传 `--out-dir`，其默认同时刷新了自身只读审计产物 `app/screenshots/qt/audit/qt_ui_audit.json`（及同目录 `audit_*.png`，非产品代码/真实数据；当时旧 JSON 已归档 `qt_ui_audit_1015.json`）。**最终 11:53 重跑显式 `--out-dir app/screenshots/qt/requirements-audit/final-ui --json .../final-ui/qt_ui_audit.json`，仅写本审计目录**；旧 `app/screenshots/qt/audit/` 的 10:53 产物未再动。
- 未启动、停止或重启真实 8788/用户桌面/Qt 主窗口/Chrome；用户 11:32 关闭旧 Qt、11:38 重启后端 PID3036 为用户操作，本审计只在其后重新只读连接。独立探针进程自行退出，offscreen/独立 QPA 窗口均关闭。
- 未调用任何写接口：`POST /api/open-url`、`/api/following/refresh`、`/api/eagle/sync`、`/api/eagle/repair-images`、`/api/artists/*/eagle-folder`、`/api/crawler-auth/login`、`/api/classify/run|cancel`、`/api/crawler/start`、PATCH/DELETE 等均未由本审计发送；未打开真实外链/真实站点/系统浏览器登录。
- 只读 GET：`/api/health`、`/api/artists`、`/api/artists/<id>`、`/api/categories`、`/api/classify/status`（DSH 对话框打开读取）、`/api/following`、`/api/crawler/status/works`、`/api/eagle/folders` 等；目标解析测试为纯函数/客户端规则。真实 Eagle 只读列表通过 8788/服务只读；未 POST bind/写状态。

---

---

## 13. 第 12 轮独立复核（14:20–14:50，N01–N10 新矩阵；上一轮，历史口径，已被 §14 取代）

> **历史记录（第 12 轮，14:20–14:50）**：本节是当时在 PID 46964 / Qt 46052 上的最终独立复核口径（95/95、隔离 17/17、owner 27/27）；**现已被第 28 轮 §14 取代（PID 41160 / Qt 39028，17:04–17:35）**，保留用于追溯。§13 仅代表第 12 轮的历史验证，不得单独引用为最新运行态。
>
> 本节由 `new-features-qa` 在 Lead 14:16–14:43 的运行时指令下完成；旧章节 §0–§12 保留用于追溯 10:05–12:02 的修复历史与证据。行文中的编号均为检查 ID，逐项 `desc/detail` 在 `data/logs/_nfqa_qt_round26.json`。

### 13.1 被测快照与边界

- **真实服务（只读）**：`http://127.0.0.1:8788`，**PID 46964**（用户 14:21 重启后的最终进程），健康检查 `artists=462`，档案 `generated_at=2026-12-19 12:12:45`，scheduler alive；全程未重启/停止 8788、用户桌面、用户 Qt 进程（PID 46052）或 Chrome。
- **被测源码 mtime（全部早于 14:43 最终运行，运行期间未再落盘）**：`qt_app/widgets/image_viewer.py` 12:51:19（126521 B，内嵌 viewer + 可见 prev/next）；`folder_rail.py` 12:51:02；`shell.py` 12:53:43；`artists_page.py` 12:54:20；`artist_dialog.py` 13:29:25（175373 B，含自由标签输入框/DSH 状态/逐平台抓取/全量保存/Eagle 关联）；`classify_dialog.py` 11:26:11；`app/server.py` 13:50:06；`app/crawler.py` 13:51:58；`app/dsh_classify.py` 13:00:25。
- **独立运行方式**：`QT_QPA_PLATFORM=windows python -X utf8 data/logs/nfqa_audit_round26.py`（本审计独立脚本，自建 MainWindow，不附着用户 PID 46052；非 offscreen，实际 grab 1440×900）。JSON `data/logs/_nfqa_qt_round26.json`，stdout `_nfqa_qt_round26.stdout.log`，证据副本 `app/screenshots/qt/requirements-audit/round27/`。
- **写边界**：脚本用 `RecApi` 拦截所有 `POST/PATCH/patch_artist`，并用 Fake 返回驱动成功/失败/回滚；`win.open_url` 打桩，未打开真实浏览器；真实 8788 仅只读 GET，**真实 data/Eagle 0 写**。真实后端写路径另在隔离副本 8817 实际执行（§13.3），不落真实 data。

### 13.2 最终矩阵：独立 N01–N10 + N00 = 95/95 PASS（0 FAIL，0 errors，0 monitor flash，29 截图）

| 领域 | 项数 | 通过 | 失败 | 覆盖与关键断言（逐项 ID 见 JSON） |
|---|---:|---:|---:|---|
| N01 主窗/嵌入式**详情 overlay** | 6 | 6 | 0 | N01-01..06：初始仅 MainWindow 顶层；系统标题栏保留；`show_artist` 后栈 `[ArtistDetailDialog]`、`overlay_active=True`、宿主内非独立顶层；全程 flash 监控 0；`← 返回画师列表` 后栈清空、仅主窗可见 |
| N02 详情三栏 + 代表作在左 | 9 | 9 | 0 | N02-01..09：1440×900 left/mid/right 命中区域；`left_reps_host` 在 `dtLeftScroll` 内（6 张卡片，滚到后全可见）、右栏无代表作 host/卡片；中栏完整作品 18 条切作品视图；Eagle 只读 860 项+当前关联；无 Eagle 写调用；右栏保存/解除/删除可见；无横向溢出 |
| N06 画廊/分类筛选 | 10 | 10 | 0 | N06-01..10：真实 462；`画师` tab canonical=插画师 → 365；`未分类` → 97；副标签 chips 单选点击 `人物插画` 后全部命中；搜索+副标签空态 `没有找到画师` + 说明 + `清除筛选` 复位 462；`已爬取` → 仅 2 位（`pixiv_126793148`、`pixiv_22334948`）；再点取消恢复 462 |
| N04 爬虫目标/抓取/保存 | 16 | 16 | 0 | N04-01..16：8 平台目标行；Pixiv 数字→126793148；**ArtStation `/artists/zoe` → `zoe` 且访问 `https://www.artstation.com/zoe`**；无 handle `/artists` 标红且访问禁用；小红书无 token 标红禁开、强开 warn；8 平台有效目标 tooltip/URL 全对；逐平台抓取 POST `/api/crawler` 含 `platform=artstation`、`artist_id`、`sync_eagle`、完整 8 平台 targets；成功后其它平台编辑保留（xhs 带 token 未丢）；无效 xhs 全量拦截无 POST；全量保存 Fake `{artist_id,targets,sync_eagle}`（无 platform）+ 成功 toast/notice/running=False/dirty=False |
| N05 Eagle 关联弹窗/绑定/解绑 | 14 | 14 | 0 | N05-01..14：真实只读 860 项、当前 `MXQEVO0194MDQ`、保存禁用/解绑可用；popup 可见含 860；搜索 `平面` 缩小且目标在；无结果不改选；清空恢复 860 仍原选；选新 id dirty/保存启用未发 API；保存 POST `/api/artists/pixiv_126793148/eagle-folder` body 恰 `{folder_id:<new>}`；Fake 成功 UI 切新 id/清 dirty/成功 toast；失败回滚原选择/禁保存/错 toast；解除 POST 同路径 `{folder_id:null}` + Fake 成功清空；最后只读核对真实 8788 仍原关联、`linked_count=3` |
| N07 目标保存/失败回滚 | 6 | 6 | 0 | N07-01..06：访问走 `open_url`（不启真实浏览器）；ArtStation `/artists/zoe` 与带 `xsec_token` 小红书有效且访问 URL 正确；点 xhs 访问保留 token；全量 POST body `{artist_id,targets,sync_eagle}` 含 `artstation=zoe` 与 xhs URL；成功 toast/notice ok；Fake 抛错时错误 toast/notice 含 `保存/抓取失败：QA 模拟抓取失败`、busy 清除、running=False、按钮恢复 |
| N08 分类编辑/DSH 只读 | 14 | 14 | 0 | N08-01..14：分类区单一自由文本 `dtTaxCustomEdit` 可见且可见 QLineEdit 数=1；初值 插画师/人物插画；换主分类 穿搭 dirty 且保存启用未发 API；输入 `QA验收标签` 添加为 chip；保存 PATCH `/api/artists/pixiv_126793148` body 仅 `main_tag`+`sub_tags`（不含 style_tags）；Fake 成功同步/清 dirty/成功 toast；再次修改+`QA回滚标签`；失败回滚至上版并显示错误且 toast error；`放弃更改` 不 PATCH 回 saved；真实 8788 只读核对 main=插画师/sub=人物插画/style=日系,原创,可爱 未被 Fake 写；DSH 按钮/未分类 97/已分类 365 / 462 done；打开嵌入 ClassifyDialog（栈顶、非独立顶层）；关闭清栈、清引用、仅主窗、无异常 |
| N03 代表作内嵌查看器 | 9 | 9 | 0 | N03-01..09：左栏卡片→栈 `[d,v]` 2 项、6 张；首张 `01 / 06`、上一张禁用/下一张启用；下一张→ `02 / 06` 两启用；上一张→ `01 / 06` 上一禁用；连续到末 `06 / 06`、下一禁用；上一→ `05 / 06`；关闭回嵌详情栈 1；重开 Esc 关闭回详情；再关详情栈 0 仅主窗、1440×900 |
| N09 查看器键盘导航 | 5 | 5 | 0 | N09-01..05：→ 第 2 张、← 第 1 张（应用级事件过滤器）；End 末张 `06 / 06` 下一禁用；Home 首张 `01 / 06` 上一禁用；Esc 关回到栈 1；关详情栈 0 仅主窗无残留 |
| N10 爬虫作品查看器 | 5 | 5 | 0 | N10-01..05：Po2y 真实爬虫作品 18 条入中栏作品视图；点首条开 ImageViewer、items 为 18 条、栈 `[d,v]`、`01 / 18`；下一张→ `02 / 18` 两启用无错；关闭回详情栈 1 仅主窗；关详情栈 0 无残留 |
| N00 全流程收尾 | 1 | 1 | 0 | N00-01：全程结束 overlay 栈空、仅 MainWindow 顶层可见、Python UI 栈无异常；最终 JSON `errors=[]`；flash 监控记录 0 |
| **合计** | **95** | **95** | **0** | `generated_at=2026-12-19 14:45:10`，`platform=windows`，`mode=real+fake-writeback`；`screens=29`（实际 29 张全部 1440×900，均 `MainWindow` grab）；stdout PASS=95/FAIL=0/Traceback=0 |

**关键交付复验点**

- **代表作位置（G1）**：N02-02/03/04 在 13:29:25 最终 `artist_dialog.py` 真实窗口 1440×900 下通过；11:46 的 1440/960 旧证据保留在 `requirements-audit/audit_final_G1_*`，本轮新证据 `app/screenshots/qt/new-round/nfqa_n02_three_columns_left_reps_1440.png`。
- **分类筛选（G2）**：N06-01..10 在最终 `artists_page.py`/`category_filter.py` 上通过，含 `已爬取 2` 与 `已爬取+无结果搜索` 空态。
- **ArtStation `/artists/zoe`（G3）**：cate-frontend 13:51 客户端修复后，N04-04 显示 `zoe`、访问 URL `https://www.artstation.com/zoe`；无 handle `/artists` N04-06 拒绝；后端纯函数测试 B-A01..03 同为 `zoe` 且非法拒绝。
- **DSH 终态 / manual 保护**：N08-12/13 只读真实 `/api/classify/status` 为 done（171/171），计数 `已分类 365 / 462 位`、`待分类：未分类 97 位 · 待补二级分类 0 位`；未触发任何 classify run/cancel。人工保护由隔离副本 PATCH 实测（§13.3）。
- **自由标签/保存回滚**：N08-01..11 通过，PATCH 仅 `main_tag`+`sub_tags`，失败回滚到已保存版本。
- **逐平台抓取/全量保存**：N04-11..16、N07-04..06 通过；`POST /api/crawler` 的 Fake 成功 `started=False`（不启动真实抓取）；任何真实网络抓取均未发生。
- **Eagle 弹窗/绑定/解绑**：N05-01..14 通过；860 项列表为真实只读 GET；所有 bind/unbind 请求仅到 `RecApi` Fake，未到 8788、真实 Eagle 或真实 data。最终 `real_eagle_before={total:860, linked_count:3, orig_eagle:'MXQEVO0194MDQ'}`。

### 13.3 隔离副本 8817 后端写路径：17/17 PASS（真实 data 未改）

- **隔离方式**：复制 `data/curated/artists.json`、`folders.json`、`settings.json`、`following_inbox.json`、`eagle_state.json`、`classify_state.json` 到 `data/logs/_nfqa_qt_r27_iso/`（原 `data` 只读复制，媒体目录指向真实 `data/images` 只读；settings enabled=false、sync_eagle=false）；启动 `python -X utf8 app/server.py --data-dir data/logs/_nfqa_qt_r27_iso --media-dir data/images --port 8817 --no-scheduler`，隔离 health PID **21216**、`scheduler.enabled=false`、`artists=462`。测试完已停隔离进程并清理副本；证据保留在 `data/logs/_nfqa_qt_round26_backend_iso.json` 与 `round27/` 副本。
- **真实 data 前后 hash 证明**：`_nfqa_qt_real_guard_before.json`（14:36:41 取）与 `_nfqa_qt_real_guard_after.json`（14:46:43 取）的 6 个文件 sha256 全部一致：`data/curated/artists.json e0d0a9a5160fee38…`（mtime 12:12:46）、`folders.json 3043198619e94be3…`、`settings.json 43ae5ba639176dcd…`、`following_inbox.json 3c63caae8b06f86c…`、`eagle_state.json edda26af97dabfad…`、`classify_state.json 87774163030c6b92…`；`changed=[]`。隔离副本 curated hash 则由 `e0d0a9a5160f…` 变为 `9a0ed770d50a…`，证明写只落在隔离副本。真实 8788 最终仍 PID 46964 / 462 位；真实 `pixiv_126793148` 只读仍 `main_tag=插画师`、`sub_tags=[人物插画]`、`classified_by=dsh`。
- **B-A01..03（cate-backend 13:50 新代码纯函数）**：`https://www.artstation.com/artists/zoe`、`https://www.artstation.com/zoe`、带尾斜杠、裸 `zoe` → 均规范为 `zoe`；`/artists`、`/artists/` 仍抛 `ValueError: ArtStation 目标格式不正确…`；`https://x.com/i/user/12345` 仍被 Twitter 校验拒绝（`ValueError: Twitter/X 目标格式不正确…`）。
- **B-M01..06（真实隔离 PATCH + DSH manual 保护）**：对隔离副本 `pixiv_126793148` 发送 `PATCH /api/artists/pixiv_126793148`，body `{"main_tag":"穿搭","sub_tags":["人物插画","QA验收标签"]}` → HTTP 200/`ok=True`；重新 GET 持久 `main_tag=穿搭`、`sub_tags=[人物插画,QA验收标签]`、**`classified_by=dsh → manual`**；`style_tags=['日系','原创','可爱']`、`classification` 元数据、`eagle_folder_id=MXQEVO0194MDQ`、`crawler_targets` 均保留。`_manual_lock_reason`：PATCH 前 `''`（干净 DSH 自动档不被锁）→ 后 `manual_source`；候选守卫另测干净自动档 `''`、改主标签 `main_tag_changed`、自定义子标签 `custom_subtags`、缺 classification 元数据 `missing_classification_metadata`。这些值都是非空锁，DSH 自动任务应跳过。
- **B-R01..04 / B-H01..04**：真实 8788 health PID46964/alive/462 只读；隔离 health PID21216；隔离 `/api/categories` 462 / classified 365 / unclassified 97 / missing_subtags 0；隔离 `/api/eagle/folders` 860 项、linked_count 3；写前/写后 hash 与真实只读核对见上。

### 13.4 owner 脚本 `tools/verify_new_round_qt.py --mode real` 复跑：27/27 PASS

- 命令：`QT_QPA_PLATFORM=windows python -X utf8 tools/verify_new_round_qt.py --mode real`（只读真实 8788，默认 core N01/N03/N06）；结果 `generated_at=2026-12-19 14:46:22`：**27/27 PASS、0 FAIL、errors=0、15 screens**（N01 13/13、N03 8/8、N06 6/6）；证据 `app/screenshots/qt/new-round/verify.json`（本次复跑覆盖该文件；副本在 `requirements-audit/round27/verify.json`）、日志 `data/logs/_nfqa_qt_verify_owner_real.log`。其中 N06-05 空态同时覆盖 `已爬取+无结果搜索`，N06-06 清除恢复 462。该脚本仅 core 三组，不替代本审计 N02/N04/N05/N07/N08/N09/N10 的 95 项独立矩阵。

### 13.5 本轮 QA 脚本假阴性（均已在 14:43–14:45 修脚本并重跑；非产品缺陷）

- **N04-16**：最终 14:40 的 94/95 唯一失败是脚本误断言 `"targets" in d.artist`。真实 `/api/artists` 的 artist payload 只有 `crawler_targets`/`crawler_count`/`crawler_last`/`crawler_active`，没有 `targets`。detail 当时已显示 toast success、notice=ok、running=False、dirty=False、busy=[]、8 平台 `crawler_targets` 齐全；改为 `"crawler_targets" in d.artist` 后 **14:45:10 重跑 95/95**。`_busy`/`isVisible` 非 offscreen/模态残留误报。
- **N04-09**：脚本最初把原始 URL `https://x.com/zoe` 直接传给 `target_url("twitter", …)`，但该 helper 需要先 `normalize_target("twitter", …)` 得到 handle `zoe`；修调用后 8 平台 tooltip/URL 断言全 PASS（非产品归一化问题，`edit.text()` 保留用户输入、tooltip 展示规范化 URL）。
- 其他脚本侧修正：toast 捕获包装函数未赋给 `win.toast` 导致 N05/N07/N08 取空；`_state_mode` 是内部残留值、用户可见空态以 `_state_btn/title` hidden 为准；`cf.crawled_only` 是 bool 属性非方法；`%q` 改 `%r`；N07-02 的 `target_url("artstation", …)` 应传 normalize 后的 `zoe`；N08-13 计数实际文案为 `已分类 365 / 462 位`（非 171 字样）。均只改 `data/logs/nfqa_audit_round26.py`，未改产品。
- 运行中脚本曾被早期版本（73→93→94/95）跑过，均为脚本自身迭代；**最终有效记录以 14:45:10 JSON 为准**。`N04-16` 与 `N04-09` 均不转为产品缺口，也无需 owner 动作。

### 13.6 真实限制与未覆盖（不得被读作“已真实执行”）

1. **真实写接口未调用**：真实 8788 仅只读 GET；`POST /api/crawler`（逐平台/全量保存）、`PATCH /api/artists/*`（分类）、`POST /api/artists/*/eagle-folder`（绑定/解绑）、分类保存、DSH 运行、Eagle sync/repair 全部只走 Fake/RecApi 拦截（N04/N05/N07/N08）或隔离副本（仅 PATCH 真实落盘在 8817 的副本）。未触发真实抓取、未开启真实浏览器、无真实账号登录。
2. **真实 Eagle 写/同步未执行**：只读真实 860 项列表、linked_count=3；未 POST 到真实 Eagle，未在真实 data 写 eagle state/关联；N05 绑定/解绑仅 Fake 成功/失败/回滚，last real check 原关联未变。
3. **DSH**：真实 DSH 运行是 10:55–11:10 用户/owner 已完成的 `20261219-105540-4048e3`（171/171，written=74，unclassified_kept=97），本轮只读其 done 状态与打开对话框，未重复运行；未验证长任务中取消、断网重试、again 运行。
4. **用户真实桌面/Qt PID 46052**：本审计自建独立 MainWindow（QPA windows，grab 1440×900），不操作、不关闭用户 Qt 进程/桌面；若用户同时使用真实窗口，截图与真实窗口可能重叠，但 `visibleTop` 只统计本进程 own 顶层，未发现额外自己的弹窗顶层/flash（monitor=0）。未在 960/2560 真实三栏重拍本轮（N02 仅 1440×900 新拍；960 旧证据见 §G1）。
5. **真实网络/外部站点/视频**：未访问外链、未登录 Pixiv/X/微博/ArtStation/小红书；未启动真实爬虫网络；未复测 `.webm/.mp4` 原生/回退、GIF 性能、exe 打包、旧 Web 端与 Chrome 扩展、手机 390；这些沿用历史报告边界或超本轮范围。真实账号登录、真实 Eagle 写、真实网络抓取、真实 DSH 运行均**未由第 12 轮独立验收执行**。
6. **数据动态**：真实库 462 位、365 classified / 97 unclassified、2 位有爬虫作品、Eagle 860/linked 3、following 218 等是该时点快照；真实 data 会被真实用户/调度改变（本审计只读证明自己未写，不保证用户/其他进程不写）。真实历史 hash 仅在 14:36:41–14:46:43 窗口内 6 文件一致。

### 13.7 本轮证据清单

- **连续 JSON（权威原始）**：`data/logs/_nfqa_qt_round26.json`（95 项，14:45:10，含 29 `screens`、`real_eagle_before`、`toast_calls_last`、`notes`）、`data/logs/_nfqa_qt_round26.stdout.log`；`data/logs/_nfqa_qt_round26_backend_iso.json`（17 项，14:43:48）、`_nfqa_qt_backend_iso.stdout.log`；`data/logs/_nfqa_qt_real_guard_before.json` / `_nfqa_qt_real_guard_after.json`；`data/logs/_nfqa_qt_verify_owner_real.log`；`app/screenshots/qt/new-round/verify.json`（owner 27/27，14:46:22）。
- **脚本**：`data/logs/nfqa_audit_round26.py`（本审计独立 95 项；不是 `tools/` 下 owner 脚本）、`data/logs/_nfqa_qt_backend_iso.py`（17 项隔离探针）。
- **截图（29 张本审计 `nfqa_*.png`，均在 `app/screenshots/qt/new-round/`；副本在 `app/screenshots/qt/requirements-audit/round27/`）**：N01 `nfqa_n01_detail_embedded_1440.png`、`_back_to_artists_1440.png`；N02 `nfqa_n02_three_columns_left_reps_1440.png`；N06 四张（`category_illustrator`、`category_empty_state`、`crawled_only…` 等）；N04 `target_errors`、`platform_crawl_fake`、`full_invalid`、`full_save_fake`；N05 `eagle_real_popup`、`eagle_search`、`eagle_selected_dirty`、`eagle_bound_fake`、`eagle_error_rollback`、`eagle_unbound_fake`；N07 `targets_saved_fake`、`targets_error_fake`；N08 `taxonomy_dirty`、`taxonomy_saved_fake`、`taxonomy_error_rollback`、`dsh_dialog_done`、`after_dsh_closed`；N03/N09/N10 共 8 张（`viewer_first/next/last`、`keyboard_home`、`viewer_crawler_work/next` 等）；完整文件名与 mtime/size 见 JSON `screens` 数组。
- **`verify_new_round_qt.py` 15 张 owner 截图**：`app/screenshots/qt/new-round/n01_*.png`、`n03_*.png`、`n06_*.png`（本轮复跑写入，历史 owner 文件同名覆盖；不属本审计 29 张独立证据）。
- **上一轮（10:05–12:02）证据**保留在 `app/screenshots/qt/requirements-audit/`（`audit_final_G1_*`、`probe_final_review.json` 等），未删除。

### 13.8 结论

**第 12 轮最终独立复核通过：N01–N10 + N00 = 95/95 PASS，0 FAIL，0 errors，0 monitor flash；隔离后端写路径 17/17 PASS；owner core 脚本 27/27 PASS；真实 data/Eagle 未被本审计写入；开放 P0/P1 = 0。** 无需再派单修复本轮问题；仅保留 §13.6 的真实边界与未覆盖项。此前历史轮发现的 G1/G2/G3/DSH manual 保护等均已在本轮最终源码上由独立检查通过；本轮无新增产品缺陷（N04 两处失败纯属 QA 断言，已重跑转绿）。

## 14. 第 28 轮最终独立复核（17:04–17:35，N01–N10 95 项 + R10 隔离写路径 + task-39 进度轮询复跑；最新最终口径）

> 由 `new-features-qa` 独立完成。**§14 是最新最终口径，取代 §13；§0–§12 为 task-21 历史正文，§13 为第 12 轮历史记录。** 本轮只写本报告与 QA 自己的日志/截图；真实 8788 仅只读 GET，真实 `data/**` 与 Eagle 未写，未重启/停止真实服务、用户桌面或真实 Qt 进程。所有数字为 2026-12-19 17:04–17:35（Asia/Shanghai）时点快照。

### 14.1 最终结论与最终矩阵

**第 28 轮最终独立验收通过；在本轮独立覆盖范围内，开放 P0/P1 = 0。** 真实只读 + 自建真 Windows QPA Qt 窗口（1440×900）的 N01–N10 + N00 为 **95/95 PASS、0 FAIL、0 errors、0 monitor flash**；隔离副本真实 HTTP 写路径 R10 为 **21/21 PASS**（真实库与 mock Eagle 零写入）；独立复跑 task-39 进度/轮询/重试/取消/不覆盖已有目标套件为 **263/263 PASS**。34 项历史需求矩阵截至 17:30 状态/计数保持不变（见下）。

| 矩阵/检查 | 通过 | 部分 | 未通过 | 进行中 | 未验证 | 不适用/其他 | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| task-21 需求矩阵（R01–R34，包含早期/中轮证据） | 25 | 4 | 0 | 0 | 4 | 1（不适用） | 34 |
| 第 28 轮独立 N01–N10 + N00（本 QA，17:06:17） | 95 | 0 | 0 | — | 0 | 0（errors=0、monitor_flash=0） | 95 |
| 第 28 轮 R10 隔离真实 HTTP 写路径（本 QA，17:22:56） | 21 | 0 | 0 | — | 0 | — | 21 |
| task-39 进度/轮询套件（QA 独立 offscreen + Fake 复跑，17:27:24） | 263 | 0 | 0 | — | 0 | — | 263 |

- **34 项状态不变**：通过 25 项；**部分 4 项** = R15（侧栏恒宽+自适应列；本 QA 独立轮仅 1440×900，未独立升格 960/2560 与缩放极限）、R19（原生视频仍失败、ffmpeg→GIF 回退可用）、R28/R29（扩展真实登录/采集未验）；**未验证 4 项** = R02（exe/taskbar 独立启动未验）、R22（真实 Eagle 写/同步）、R25（真实关注失败重抓）、R31（真实账号登录）；不适用 1 项 = R04（旧 Web 专属）。§14.3 的 R10 是 round-28 隔离写检查 ID，**不是** §4 的 R10 需求行。
- **G/I/J 与 task-40/41 等专项（队友/owner 证据，非本 QA 独立重跑）**：docs-qa 17:10 汇总的 iso-e2e G 59/59、I 45/45、J 10/10、R10(iso-e2e) 12/12、E 7/7，以及 visual-qa 960/1440/2560（143/143、143/143、142/142）、window-auditor 182/0、cate-frontend progress 263/0、new-round 205/0、旧 dialog 287/0 等均为对应 owner/队友报告；本 QA 独立复跑的只有 §14.2 的 95 项、§14.3 的 21 项、§14.4 的 263 项。**本 QA 的 34 项单列状态不因队友证据直接变更**；真实库写/外网/登录仍按下表边界保留。

### 14.2 独立 N01–N10 + N00 = 95/95（17:04:55–17:06:17）

- **脚本/证据**：`data/logs/_nfqa_audit_round28_v2.py`（76,192 B；sha256 `cf215916…5684`）、`data/logs/_nfqa_qt_round28_v2.json`（43,604 B，generated_at `2026-12-19 17:06:17`）、`data/logs/_nfqa_qt_round28_v2.stdout.log`（21,819 B）。JSON：`summary.total=95/pass=95/fail=0/errors=0/screens=29/monitor_flash=0`；真实 `Po2y` 597 作品 / 6 代表作 / Eagle 860 夹 / linked 3。
- **分项矩阵**：N01 嵌入详情/返回 6/6；N02 三栏/代表作 9/9；N03 图片查看器首/下/末/关闭 9/9；N04 爬虫目标/校验/平台抓取/全量保存/失败 16/16；N05 Eagle 只读弹窗/搜索/选择/绑定/解绑/错误回滚 14/14；N06 分类 tabs/二级/搜索/收藏夹/空态/爬取过滤 10/10；N07 目标保存/错误 6/6；N08 分类标签/单组细分/DSH done/关闭 14/14；N09 键盘翻页/Home/Esc 5/5；N10 爬虫作品查看器 5/5；N00 全流程后栈空/仅主窗/无异常 1/1。
- **窗口与边界**：本轮使用本 QA 进程自建 Qt `MainWindow`（真 Windows QPA，`platform=windows`，截图实际 1440×900，全部来自 `MainWindow` grab），不操作/不关闭用户 Qt PID 39028，也不把用户窗口截图冒充本轮证据；`visibleTop` 仅统计本进程 own 顶层，全程 `monitor_flash=0`。真实 8788 只读，写动作全部经 Fake/`RecApi` 拦截（N04/N05/N07/N08），不开真实浏览器/外链、不登录账号。
- **截图**：29 张本 QA 证据位于 `app/screenshots/qt/requirements-audit/round28/`（`nfqa_n01_*`、`nfqa_n02_*`、`nfqa_n03_*`、`nfqa_n04_*`、`nfqa_n05_*`、`nfqa_n06_*`、`nfqa_n07_*`、`nfqa_n08_*`、`nfqa_n09_*`、`nfqa_n10_*`）；文件名/实际尺寸记于 JSON `screens`/`notes`，与 owner 的 `app/screenshots/qt/new-round/` 分开。N08 单组「细分标签」21 chips + 自定义标签框/保存/回滚截图可见；N05 真实 Eagle 弹窗与 Fake 绑定/解绑/回滚截图可见；N03/N10 真实查看器计数为动态三位（如 `001 / 597`、`002 / 597`）。
- **中间跑说明**：首跑 91/4（N08 对实时旧分类假阴性、N10 计数 `01` vs `001` 文案）及早期脚本问题均为测试口径，修正后 v2 95/95；**首跑 91/4 不得引为产品失败或当前状态**。§13 的 14:45 第 12 轮 95/95（PID 46964/Qt 46052）为历史，数据/进程已变化。

### 14.3 R10 隔离副本真实 HTTP 写路径：21/21（17:22:56）

- **隔离环境与真实性**：从真实只读 `8788`（PID 41160）复制 curated/imported/raw/folders/state 等至 `data/logs/_nfqa_qt_r28_iso/data`，在 **8817** 启动独立真实 `app/server.py`；**8818** 为本地 mock Eagle。真实 8788 只发 GET `/api/health` 与 `/api/artists/pixiv_114638697`；`PATCH`/`POST` 与任何 crafter 写均只到 8817 克隆；mock Eagle 请求 `[]`、零真实 Eagle 写；未触真实 user Chrome/账号/外网。驱动 `data/logs/_nfqa_qt_round28_r10.py`（sha256 `3245a7c2…470c`）在 17:22:50–17:22:55 执行，**17:22:56 RC=0、summary total=21/pass=21/fail=0**。
- **验证的操作（全部经真实 HTTP，仅隔离副本落盘）**：
  1. **分类/风格 PATCH**（R10-02）：`{main_tag:'穿搭', sub_tags:[' 人物插画 ','日系','QA验收标签','人物插画'], style_tags:['厚涂','QA风格','厚涂']}` → 200；响应 `folder_id='f_root_outfit'`（主分类驱动文件夹），raw baseline 该字段为 `None`（隐式 baseline）；sub/style trim、去重、规矩化、manual/镜像与备份文件、`.bak` 状态均按契约，故 R10-02 通过。
  2. **新建子夹**（R10-03）：`POST /api/folders {"name":"QA-R28-隔离子夹","parent_id":"f_root_artist"}` → **201 Created**（不是 200）；新夹动态 id 不在 fresh clone 的 `folders_before`；fresh clone 每次完全重建，无同名残留。
  3. **移动到子夹**（R10-04）：`PATCH {"folder_id": <l2>}` → 200；`folder_id=l2`、`main_tag/category=插画师`、`classified_by=manual`；folders 根 `item=361`（基线 362-1）、`desc=365`（子夹移动不改变根后代数）、l2 `item=1, desc=1`；所以 root desc 期望为基线不变。
  4. **移回未分类**（R10-05）：`PATCH {"folder_id": ""}` → 200；`folder_id=''`、`main_tag=未分类`、`classified_by=manual`；根 `item=361`（基线-1）、`desc=364`（从子夹移除后根后代数基线-1）、l2 `0/0`。
  5. **非法值/回滚/残留**：6 个非法 PATCH 均 400 对应错误码；R10-07 写回后残留键仅 `classified_by`、`folder_id`（手动元数据/表示，无编辑字段残留）；R10-08 全部被跟踪的 13 个文件恢复至隔离基线（curated/imported 快照与镜像及 `.bak`、folders/eagle/classify 等），clone 状态回到隔离开始前；`clone_removed_after_pass=true`，8817/8818 已停，临时副本 `_nfqa_qt_r28_iso` 已清理。
- **真实库守卫（证明未写真实 data）**：`data/logs/_nfqa_qt_round28_r10_real_guard_start.json`（17:22:50.109，`real_health_pid=41160`）与 `..._end.json`（17:22:55.990，PID 仍 41160）各 10 个真实文件 sha256；`changed_vs_start` 全部 `false`（curated/artists.json + .bak、imported/artists.json + .bak、folders.json + .bak、settings.json、following_inbox.json、eagle_state.json、classify_state.json）。JSON `evidence.real_changed_vs_start` 同上；`evidence.mock_eagle_requests=[]`；非 GET 请求只发往 127.0.0.1:8817。
- **R10 脚本迭代说明**：早期 driver `.body` 取值 bug、以及 21 项版本首轮 `17 pass/4 fail`（R10-02 raw 隐式 folder、R10-03 POST 201、R10-04 root desc 不变、R10-05 移出后 desc-1）均为**测试断言与真实响应字段/子树语义不符**，只改 QA driver；17:22:56 的 JSON 为唯一有效 R10 结论。**不是产品失败，不记缺陷，也无需 owner 动作；不得把中间 17/4 引为当前失败。**
- **证据**：`_nfqa_qt_round28_r10.json`（32,876 B）、`_nfqa_qt_round28_r10.stdout.log`（11,585 B）、`_nfqa_qt_round28_r10_real_guard_start.json`、`..._end.json`、`_nfqa_qt_round28_r10_server.log`；隔离请求/响应摘要、rollback 字段、`metrics` 见 JSON `evidence`/`checks`。

### 14.4 task-39 进度轮询独立复跑与新增反馈边界

- **进度/轮询/重试/取消套件独立复跑（17:26:23–17:27:24）**：本 QA 用 `QT_QPA_PLATFORM=offscreen python -X utf8 tools/test_qt_artist_dialog_progress.py > data/logs/_nfqa_qt_task39_progress.log 2>&1` 实跑，**RC=0、263 个 PASS、0 FAIL**（`ALL TASK-39 PROGRESS/POLLING CHECKS PASSED: 263`）。脚本自述 offscreen + in-memory FakeAPI，不接 socket/真实服务/真实 data/Eagle；覆盖抓取进度可见/阶段文本、轻量轮询不整页重建、失败重试与取消、进度恢复、已有目标不覆盖且不标 dirty、非数字 Pixiv handle 自动填且不触发 PATCH 等。该套件使用 Fake API：**验证的是 Qt 前端进度/轮询状态机，不等同真实账号网络抓取**；真实只读 `tools/verify_task39_real.py` 的 owner 19/0（20 reads、mutations=0，16:54）属 owner 证据，本 QA 未独立复跑。复跑日志保存于 QA scope；脚本会写 owner 输出目录 `app/screenshots/qt/task39`（同名截图更新，不计入本 QA 的 29 张独立截图）。
- **冻结源码/测试证据对应**：`qt_app/widgets/artist_dialog.py` 16:50:51，sha256 `c48d10eab14c50591c3651d356b593fc8feb2bb5cc761320b8ee988b2885e504`（与 docs-qa 冻结版一致，QA 独立计算）；`detail_parts.py` sha256 `d0b00f70…c1a4`；`app/server.py` sha256 `62f389a6…91dd`（15:39:05）。新版轮询包仍以真实只读+Fake 为主；本报告不替代真实抓取验证。
- **task-40 文件夹树**（根级/子级 +、拖拽重挂/重排、行内双击重命名、三级缩进、包含子文件夹收藏）：docs-qa 17:10 汇总 owner `test_qt_folder_tree_new_round.py` 45/0、window-auditor `test_qt_folder_tree.py` 120/0、`test_qt_category_filter.py` 238/0，以及截图 `app/screenshots/qt/task28/`；本 QA 本轮 95 项包含原有收藏夹控件与布局检查，但**未独立重跑上述新交互套件/未真实拖拽或重命名真实收藏夹**，不把这些 owner 结果写成自己独立实测；也不改变 34 项矩阵计数。
- **task-41 Eagle 提速/结构同步**：eagle-dev 的 mock benchmark（80 items/2 位，workers=1 首轮 12.85s → workers=4 3.785s，约 3.39×）、`unittest tools.test_eagle_link tools.test_eagle_tree_sync` 34 tests OK、结构 dry-run 计划 create 9（local 8+root1）、rename/move/adopt/noop/conflict/orphans 0、`applied=false`、真实 Eagle 只读未写；这些是 owner 证据，**本 QA 未独立重跑 benchmark/树同步**；真实 Eagle 结构/图片写入仍未执行（R22 仍未验证）。本 QA 的 N05 只验证只读 860 夹弹窗、870/过滤选择与 Fake 绑定/解绑/回滚。
- **G/I/J/E 隔离专项**：docs-qa 17:10 汇总的 iso-e2e G 真 Qt 59/59（12/12 非数字自动填）、I 45/45、J 10/10、E 7/7 等为对应队友报告，本 QA 未独立重跑；本 QA 只独立重跑 §14.2 的 95 项、§14.3 的 21 项、本节进度套件 263 项。G/I/J 不新增/减少 34 项单列状态。

### 14.5 明确未覆盖 / 风险边界（不得读作已真实执行）

1. **真实写/真实外部站点未执行**：真实 8788 全程只读；真实 Eagle 绑定/解绑/同步/结构同步/图片修复写入均未执行；真实关注失败重抓、真实爬虫网络抓取、真实社交账号登录/验证码未执行。R10 的全部写仅发生在 8817 隔离克隆 + 8818 mock Eagle；真实库守卫仅覆盖 17:22:50–17:22:55 的 10 文件（不能排除用户/调度器在窗口外的写入）。
2. **真实 Qt 进程边界**：用户真实新版 Qt PID 39028（16:59:11 exe）未被本 QA 操作、关闭或截图；本轮 95 项来自独立进程 MainWindow（真 Windows QPA，1440×900）。本 QA 独立轮未重拍 960/2560 或真机缩放；docs-qa/visual-qa 的 960/1440/2560 143/143、143/143、142/142 是其独立结果，本报告不冒充。R15 仍按“部分（2560/缩放极限独立复测边界）”保留；R02 exe/taskbar 仍未验证。
3. **DSH/视频/早期边界**：DSH 只读打开真实 done 对话框（不触发 POST）；真实 run `20261219-105540-4048e3` 171/171、written 74、unclassified_kept 97、failed 0 为用户/owner 既有完成结果，本 QA 未重跑 DSH。原生 `.webm/.mp4` 限制与 ffmpeg→GIF 回退、`.webp`/R18/data hygiene 等历史边界不变（R19 仍部分）。真实关注失败重试/真实登录/真实 Eagle 写等见 R22/R25/R31。
4. **动态数据**：17:26:05 只读快照（PID 41160、462 位、generated 12:12:45、分类 365+97、missing_subtags 0、following 679/failed 87、Eagle 860/linked 3、folders 8）与 17:04–17:06 轮之间的用户操作可能变化；所有数量为时点快照，不作固定断言。真实 data 在 17:26 前也可能被用户/其他进程改变，本 QA 只对 §14.3 的守卫窗口及自身操作负责。

### 14.6 本轮最终证据清单

- **N01–N10 独立证据**：`data/logs/_nfqa_audit_round28_v2.py`；`data/logs/_nfqa_qt_round28_v2.json`（43,604 B，17:06:17）；`data/logs/_nfqa_qt_round28_v2.stdout.log`（21,819 B）；`app/screenshots/qt/requirements-audit/round28/` 下 29 张 `nfqa_*.png`（1440×900，实际尺寸/清单见 JSON）。
- **R10 隔离写路径证据**：`data/logs/_nfqa_qt_round28_r10.py`；`data/logs/_nfqa_qt_round28_r10.json`（32,876 B，17:22:56，21/21）；`data/logs/_nfqa_qt_round28_r10.stdout.log`；`data/logs/_nfqa_qt_round28_r10_real_guard_start.json` / `..._end.json`；`data/logs/_nfqa_qt_round28_r10_server.log`。
- **进度轮询独立复跑证据**：`data/logs/_nfqa_qt_task39_progress.log`（17:27:24，RC=0，263 PASS/0 FAIL）；被复跑脚本 `tools/test_qt_artist_dialog_progress.py`（16:39:58，37,594 B）。
- **文档/队友/真实状态证据**：`README.md` 17:12、`docs/qt-verification.md` 17:16 的 17:10 最新一轮口径；docs-qa 17:20/17:35 消息；本 QA 17:26:05 只读 health/categories/classify/following/eagle/folders/detail 快照；`docs/qt-requirements-audit.md` 本报告（17:35 更新）。
- **历史保留**：`app/screenshots/qt/requirements-audit/` 根与 `round27/` 的 task-21/第 12 轮证据、`app/screenshots/qt/new-round/` 的 owner 证据均未删除；早期 `data/logs/_nfqa_*` 保留供对照。

### 14.7 结论

**第 28 轮最终独立复核通过：N01–N10 + N00 = 95/95 PASS，0 FAIL，0 errors，0 monitor flash（29 张 1440×900 截图）；R10 隔离真实 HTTP 写路径 21/21 PASS，真实 10 文件前后一致、mock Eagle 零写入、PID 41160 未变、隔离副本已清理；task-39 进度/轮询套件 263/263 PASS（offscreen + Fake）。** 34 项需求矩阵截至 17:30 保持 **通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**，本轮未发现需转派的新产品缺陷（91/4、17/4、17/17 等中间数字均为脚本迭代，已由 95/95 与 21/21 最终记录取代）；新增/历史真实写、真实账号登录、真实外网抓取、真实 Eagle 写/结构同步、真实 Qt 桌面操作、960/2560 独立重拍等边界见 §14.5，不得写成已真实验证。

*报告更新：2026-12-19 17:35（Asia/Shanghai）。最新最终口径以 §14 为准；§13（第 12 轮，14:50，PID46964/Qt46052）为历史，§0–§12 为 task-21 历史正文。所有数量均为报告时点快照，真实 data 会随用户操作变化。*

*报告最终版生成/更新：2026-12-19 17:35（Asia/Shanghai）。**最新第 28 轮最终独立复核见 §14（17:06:17 95/95、17:22:56 R10 21/21、task-39 进度 263/263；真实 8788 PID 41160 只读）**；§13 为第 12 轮历史口径（14:50，PID 46964/Qt 46052），§0–§12 为 task-21 历史正文。修复前/中间证据保留用于对照；真实 data/Eagle 未被本 QA 写入，真实网络抓取、真实 Eagle 写/同步、真实账号登录仍未执行。所有数量为报告时点快照。*
