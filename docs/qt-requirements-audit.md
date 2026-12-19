# Qt 桌面版需求矩阵独立审计（2026-12-19）

> 审计任务：共享任务 **task-21**「Qt 需求矩阵独立审计（只读）：找未落地/回归/未验证项」  
> 审计人：`new-features-qa`（独立验收；未修改任何产品代码、真实 `data/**` 或真实 Eagle）  
> 审计窗口：**2026-12-19 10:05–10:57（Asia/Shanghai）**；动态探针时间 **10:14–10:40**，最终文档核对 **10:44–10:47**；**10:53–10:57 追记**：app-ui 修复网格标签后重跑审计，G6 关闭；核入 eagle-dev 10:50 的 task-23 收尾结论（G4/R23/G8）。  
> 被审计对象：真实后端 `http://127.0.0.1:8788`（PID 15252）只读 + 当前 `qt_app/` 源码 + 真实 Eagle `GET /api/folder/list`（只读）+ 既有测试/证据文档核验。  
> 写入边界：只写 `docs/qt-requirements-audit.md` 与 `app/screenshots/qt/requirements-audit/**`；所有 Qt 探针使用 `QT_QPA_PLATFORM=offscreen`，不弹窗、不抢焦点、不关闭用户桌面；未调用任何真实写接口、未触发真实抓取/DSH/登录/修复/同步；未重启 8788/15252。

---

## 0. 一句话结论

Qt 原生版的主壳、五个页面、三栏详情、Eagle 只读浏览、关注失败项展示、爬虫链接解析（修复后）均能真实加载且审计 `errors=0`；**最关键的未闭合项是「代表作仍在右栏底部、不在左栏下方」的回归/文档不一致**，其次是**分类筛选/详情分类编辑/DSH 仍在进行中**（10:53 重跑已见详情分类编辑器和首页 `DSH 自动分类 (171)` 入口，但 task-17/18/24 仍为 in_progress）、**原生视频实播不可用（回退可用）**，以及真实账号登录、真实 Eagle 绑定/解绑、真实失败重抓等写路径受只读约束**未验证**。G6 列表标签「插画师→画师」已在审计期间由 app-ui 修复，10:53 重跑截图确认已显示「画师」，关闭。

矩阵共 **34 项**：**通过 20 / 部分 5 / 未通过 1 / 进行中 3 / 未验证 4 / 不适用 1**。  
> “通过”含本轮独立只读实测，也含对 owner 既有证据（JSON/日志/截图/测试声明）的核验，逐条已注明；不把“既有 mock”写成“已真实验证”。

---

## 1. 审计快照与时间点

| 项目 | 10:15–10:47 观测 | 说明 |
|---|---|---|
| 真实 `/api/health` | `ok=true`, `pid=15252`, `time=2026-12-19 10:15:34`, `artists=462`, `generated_at=09:54:10`, sync disabled, scheduler alive | 只读；用户数据/服务在审计期间仍活跃，数量为时间点值，不作为缺陷 |
| 关注列表 | `679` 条，`failed_count=99`，全部 Pixiv；隔离关注页首屏 40 行、可见错误 badge 等由探针记录 | 10:22 只读；与 07:xx/09:xx 快照不同属用户数据动态 |
| 爬虫 | 画师 1 位（`pixiv_31874437`）、作品 154 件 | `audit_crawler_works.png` 显示完整作品/懒加载；真实 data 多数画师无爬虫作品，属数据状态 |
| Eagle | 859 文件夹、已关联 2、根内 10、根 `画师收集器` (`MXTHW8G7OPUXW`) | 真实列表只读；本轮未触发同步/修复/绑定 |
| 真实 2 条有效关联 | `pixiv_71670826` 砂锅鱼头 → `LUWCJCE319PKU` `按作者分类/主要参考/砂锅鱼头`；可乐米mi → `MXTL0UGKE5XPQ` `画师收集器/插画师/可乐米mi` | 另有 15 位带 `eagle_folder_id`，其中 13 个旧 ID 在真实 859 夹中找不到；详情/UI 友好降级 |
| DSH 数据 | 既有文档/任务：210 classified / 252 unclassified；最近 run done | 本轮未调用 `/api/classify/*`，不重复核其他 agent 正在验证的 DSH 逻辑 |
| 10:53 重跑快照 | 真实 8788 只读：462 位；首页右上 `DSH 自动分类 (171)`、左 rail 未分类 171；卡片首枚分类 chip 已显示「画师」；详情左栏分类编辑器完整可见（主分类下拉、内容题材/画风 chips、重抓信息、移出爬虫、删除画师）；`tools/qt_ui_audit.py` 10:53:23：5 页/**179 按钮**/0 low contrast/**12 disabled**/0 errors/3 交互 opened | 刷新了 `audit_*.png` 与 `qt_ui_audit.json`（旧 JSON 保留为 `qt_ui_audit_1015.json`）；task-17/18/24 仍 in_progress，属进行中快照；未点任何写操作 |

### 1.1 源码/文档 mtime（审计中仍在变动，结论归属快照）

| 文件 | 10:44–10:47 快照 | 对审计的影响 |
|---|---|---|
| `app/server.py` | 10:38:45，271,182 B | 链接解析后端已修复；task-18 仍在进行 |
| `qt_app/widgets/detail_parts.py` | 10:37:03，20,680 B | 链接解析客户端已修复；仅显示/解析，非布局 |
| `qt_app/widgets/artist_dialog.py` | 10:34:32，158,641 B | 代表作回归仍存在；分类编辑 UI 已出现但 task-17 未完成 |
| `qt_app/widgets/artist_grid.py` | 08:12:57，27,049 B | 列表卡仍直接绘制原始 `main_tag` |
| `qt_app/pages/artists_page.py` | 08:12:57，36,854 B | 主/二级分类筛选尚未集成；task-24 进行中 |
| `qt_app/widgets/category_filter.py` | 10:37 时不存在 | task-24 的独立 widget 尚未落到该路径 |
| `qt_app/pages/eagle_page.py` / `settings_page.py` | 09:09:46 / 09:21:57 | 本轮只读探测/代码核对 |
| `qt_app/pages/following_page.py` / `following_row.py` | 源码 10:22 只读核对 | 失败重试展示/按钮在；真实执行未测 |
| `README.md` | 10:41:34，56,283 B | 顶部视频追记已更新；详情/分类/DSH 段仍为旧口径（见 G7） |
| `docs/qt-verification.md` | 10:43:34，56,700 B | §10.4.1 真桌面视频复核已写入；§10.1 历史口径保留并标注 |

> 中间态提示：10:27 探针曾命中 `artist_dialog.py` 正在落盘时的 `AttributeError: '_render_taxonomy_section'`（详情未打开、主页面无模态）；10:32:44 重测已恢复、无错误。这是 task-17 编辑中间态，**不计最终缺陷**。分类/二级筛选/DSH 完成后需复测。

---

## 2. Top gaps / regressions / untested（按优先级）

严重度口径：**P1** 明确需求/目标未达或有回归；**P2** 未验证/能力限制/口径需确认；**P3** 轻微一致性/文案/数据卫生。

### G1 [P1 · 回归 + 文档不一致] 详情「代表作」仍在右栏底部，不在左栏档案/链接下方（目标 m13590；README 168–172 与实现不符）

- **独立证据（真实 8788，10:32:44）**：打开真实画师 `pixiv_31874437`（6 件代表作）的详情：
  - `scroll_max = {left: 611, mid: 0, right: 597}`；
  - `rep_works_count=6`，`right_rep_cards=6`，`representative_in_right_column=true`；
  - `left_has_representative_label=[]`，`right_has_representative_label=["代表作"]`；
  - `right_reps_host` 父链：`dtScrollContent → qt_scrollarea_viewport → dtRightScroll → dtRightColumn → dtBody`；
  - 滚到底右栏后截图可见：爬虫目标尾部 → Eagle 文件夹框 → 「代表作 6 件」网格；左栏是分类编辑/资料/链接，无代表作。
- **证据文件**：`probe_detail_reps.json`、`probe_detail_reps.log`、`audit_artist_detail_reps_right_scrolled_1440.png`；另 `audit_artist_detail_eagle_linked_1440.png` 中真实 `砂锅鱼头` 的 1 件代表作同样在右栏 Eagle 下方。
- **代码现状（10:34:32）**：`qt_app/widgets/artist_dialog.py` `right_reps_host`（约 1260 行）加入 `right_layout`；`_render_right_reps`（约 2686 行）docstring 写“**右下角「代表作」**”；文件头注释却写左栏含代表作。`README.md` 168–172 写“左栏…代表作；右栏：爬虫目标…删除”，与实际不符；`docs/qt-verification.md` 旧段仍沿用。
- **用户可见影响**：宽屏用户按目标应在左栏档案下方看到代表作，现在必须先滚到右栏底；三栏目标位置错位，且文档声称已达成。
- **复现**：`python -X utf8 app/screenshots/qt/requirements-audit/probe_detail_reps.py`（只读，读取真实 8788，offscreen 1440×900）。
- **建议 owner**：`cate-frontend`（把 `right_reps_host` 纳入左栏滚动布局的档案/链接之后、爬虫目标之前；≤1299 可保留回右栏末的逻辑需与当前桌面对称处理）；`docs-qa` 在其完成后同步 README/`qt-verification`。

### G2 [P1 · 进行中，不作为最终缺陷扣分] 主/二级分类筛选导航、详情分类编辑、DSH 自动分类入口尚未完成收尾（m13423）

- **现状快照（10:32–10:37 初测；10:53 重跑追记）**：
  - 详情：10:32 左栏已出现分类 UI（主分类 `画师` + 内容题材/画风 chips）；**10:53 重跑 `audit_artist_detail_1440.png` 可见完整编辑器**（主分类下拉、内容题材 11 项/画风多选 chips、说明文案、重抓信息/移出爬虫/删除画师；左栏自身滚动）。task-17 至报告落盘仍 `in_progress`（既有 272/281 项测试、960 布局、保存回滚由 owner 收尾），本轮只读未点保存/清除/失败回滚，未验证 960 布局；10:27 中间态异常 10:32:44 已恢复，不计缺陷。
  - 列表页：10:37 `qt_app/widgets/category_filter.py` 不存在、`artists_page.py` 为 08:12:57 旧版；**10:53 重跑**（`artists_page.py` 10:49:55）：顶部仍只有搜索/默认排序/标准网格/刷新，**无主分类 tabs/二级细分 chips**；左 rail 为全部/收藏/置顶/未分类 + 文件夹；task-24 `app-ui` 仍 `in_progress`。主分类筛选导航是 G2 当前最明确未落地入口。
  - DSH：**10:53 重跑** `audit_artists.png` 首页右上实见 `DSH 自动分类 (171)` 按钮、左 rail `未分类 171`；10:32 截图尚未见入口，说明审计期间已落盘；task-17 仍 `in_progress`；本轮未点按钮、未发任何 `/api/classify/*`（只读，且不得自动触发真实 DSH）；运行/取消/409/不可用/进度需 task-17 完成后复测。
  - 文档：`README.md` 83/172/359/412 仍写“Qt 不提供二级分类编辑/DSH、Qt 不调用 classify”——在本快照已落后于代码，见 G7。
- **影响**：截至 10:53，Qt 列表尚不能按主/二级分类筛选（task-24 进行中）；详情编辑器和 DSH 入口已可见但 task-17 未收尾，保存/DSH 运行未只读验证；其他 owner 正在做，**保持进行中并复测，不重复扣分**。
- **建议 owner**：`cate-frontend`（task-17 详情编辑/DSH 入口）、`app-ui`（task-24 筛选导航/整合）、`dsh-classify`（task-19 运行与安全）、`cate-backend`（task-18 API）；`docs-qa` 完成后统一改文档。

### G3 [P2 · 能力限制] `.webm/.mp4` 原生 Qt 播放本机不可用；ffmpeg→GIF→QMovie 回退已真桌面通过

- **结论（Lead 10:39 通报 + `README.md` 顶部/§7 + `docs/qt-verification.md` §10.4.1 只读核对）**：真 Windows QPA 可见窗口，Qt 5.15.2 `QMediaPlayer/QVideoWidget` 对 H.264 MP4（无声/带 AAC）与 VP9 WebM 均 `LoadingMedia → InvalidMedia(8) → NoMedia`，`error=1`、stderr `0x80040266`、无帧/无进度/像素差 0；**原生实播未通过，文档不能写通过**。实际可用为 ffmpeg→临时 GIF→QMovie 回退：真桌面 viewer probe **22/22 PASS、errors=0**（10:30:51）；静态回归 **59/59**；旧 offscreen 19/19 保留；真实库视频数据/真实抓取未验证；回退依赖本机 ffmpeg（缺 ffmpeg 中文指引已测）。
- **审计自身覆盖**：本轮静态查看器打开了代表作/爬虫作品（`audit_image_viewer_rep.png`、`audit_image_viewer_crawler.png`）；未自行重跑真实桌面视频探针，也未在真实库找到视频样本做端到端。证据采信 Lead 与 docs-qa 核验后的 owner 结果。
- **建议 owner**：`viewer-dev`（证据已完成；若用户坚持原生播放需更换媒体后端/环境评估）；`docs-qa` 保持“回退可用、原生未通过”的准确口径。

### G4 [P2 · 未验证] 真实写/真实账号路径受只读约束未验证；勿把 mock/fake 当真实成功

| 路径 | 已知证据 | 本轮边界 / 风险 | 建议 owner |
|---|---|---|---|
| 真实平台账号登录（Pixiv/X/微博，含验证码/会话有效期） | `settings_page.py` 有浏览器登录/取消/轮询/成功保存逻辑；09:10 前后 fake API；真实 `/api/crawler-auth/login` 只读 `idle`；用户此前真实配置状态在文档记录 | 本轮未发 login POST/未触发系统浏览器，不能用真实账号；Qt 由后端拉起系统浏览器窗口（非 Web 新版的软件内登录 modal），用户需自行完成登录；自动保存/失败恢复未本轮复现 | `Lead` + `app-ui` + `following-backend` |
| 真实 Eagle 绑定/解绑/同步写入 | 详情/弹窗 CTA 在；2 条有效映射在真实列表识别；task-7 测试/mock 与 Lead 10:39“fake 117/0” | 本轮未点保存/解除、未写真实 data/Eagle；真实写后的 `eagle_folder_id`/state 落盘与外部文件夹同步计划未独立复跑；13 个旧 ID 失效（G8） | `eagle-dev` |
| 关注失败行“重试抓取”/批量“重试失败”真实执行、预览刷新失败 | 真实只读见 679/99 failed，行按钮 enabled；Qt 单条/批量 `POST /api/following/refresh`（分别 `{"ids":[...]}`）；此前 Web 独立验收 mock 22/22 `{failed:true}`；09:40 媒体回滚补丁 67 tests | 本轮不点（会外网抓 Pixiv/写真实 data）；Qt 用显式 ids 与 Web `{failed:true}` body 不同，后端需同时支持；真实网络/rate-limit/失败回滚未由本轮复验 | `following-backend` + `following-frontend` |
| Chrome 真实采集（Pixiv 全量/X/其他/小红书限制） | 扩展适配器 25/25 fixture、Pixiv 分页修复（task-9）；小红书仅头像/无 token 拒绝在 Web 解析已验证 | 需真实登录/风控/页面结构，本轮未访问真实站点；真实账号下完整性未验证；小红书真实 DOM 采集未验证 | `extension-dev` + `following-frontend` |
| Eagle 破图修复真实覆盖/真实修复 | 入口已落盘；fake 117/0；task-23 已收尾：`tools/_eagle_repair_coverage_report.md` 记录直接只读 dry-run **checked=2228 healthy=2228 broken=0**（crawler 172 + profiles/curated·imported representative_works 2056），已补齐原仅扫 crawler 的盲区（avatar 不扫）；`tools.test_media_repair` 16/16、media 回归 54/54；Eagle 库副本只读探测根 152 + 外链砂锅鱼头 16 条目全部 healthy（`tools/_eagle_coverage_health_probe.log`） | 本轮未点检测/修复，也未向真实 8788 POST dry-run（PID 15252 是旧代码；待 Lead 重启后做只读端到端确认）；repair 不扫描/不改写 Eagle 库副本，属明确边界；live 根 152 vs 期望 154 的 5 缺/3 多需 `eagle_sync` 对账，不是 repair 问题 | `eagle-dev` |

### G5 [P2 · 口径待确认] “关闭按钮左上”（m13482）在 Qt 端的落点

- **代码事实**：`qt_app/shell.py:147-191` 顶部栏为 `brandMark("画")` + 标题 + 页面导航 + `statusPill` + 刷新按钮，无自绘关闭/退出按钮；窗口关闭由系统标题栏（右上）提供。`qt_app/widgets/artist_dialog.py:1052-1058` 详情左上为「← 返回画师列表」（`dtBackBtn`，行为 `reject`），并非“✕ 关闭”文字按钮；真实模态 QDialog 的 Esc/返回关闭行为由既有 281 项测试覆盖。
- **待确认**：若 m13482 指旧网页抽屉的关闭按钮左移，则 Qt 不适用；若要求 Qt 顶层或详情也把关闭控件置于左上，则为未落地（当前仅返回按钮在左上）。本轮只读未点关闭，不阻断。
- **建议 owner**：`app-ui`（顶层壳）+ `cate-frontend`（详情左上返回/关闭），请 Lead 确认口径。

### G6 [已关闭 · 审计期间修复] 列表卡显示原始 `插画师` → 已改为 `画师`（m14267）

- **初测证据（10:14）**：`audit_artists.png`（旧）中 Komachan、蕾克Rike、rucaco 等卡片 chip 为「插画师」；`artist_grid.py:246-249` 直接传 `main_tag`，未映射。
- **修复与复测（10:40:42 / 10:53）**：app-ui 已改 `artist_grid.py:246-250` 使用 `main_tag_label(main_tag)`（注释明确“内部 canonical 仍用插画师，卡片只展示面向用户的短标签画师”）；文件 mtime 10:40:42。10:53:23 重跑 `tools/qt_ui_audit.py`，新 `audit_artists.png` 实见 Po2y/可乐米mi/Komachan/蕾克Rike/rucaco/Aira 等卡片均为蓝色「画师」chip；`qt_ui_audit.json` 179 按钮/0 errors。**G6 关闭，R14 改为通过**。

### G7 [P3 · 文档同步] README / `qt-verification` 仍留有与实时 Qt 不一致的旧口径

截至 **10:44**，并复核到 **10:53**：`README.md` mtime 10:45:16、`docs/qt-verification.md` mtime 10:45:00。docs-qa 已写入 10:22–10:38 视频追记（§10.4.1 准确），但以下仍未同步（10:45 版 README 83/172/359/412 仍称 Qt 不提供分类编辑/DSH，而 10:53 实见详情编辑器与 DSH 入口；docs-qa task-22 已 completed，需 task-17/24 收尾后同步）：

- `README.md:168-172`：详情三栏说明仍写“左栏…代表作 / 右栏：爬虫目标…删除”，与 G1 实测（右栏底部）及源码 docstring 不一致；右栏还含 Eagle 关联。
- `README.md:83`、`:172`、`:359`、`:412`：仍写“Qt 不提供二级分类编辑/DSH、`POST /api/classify/*` Qt 不调用、Qt 详情只读展示分类标签”；10:32 详情已有分类编辑 UI，task-17/24 正在收尾，应在最终态更新。`docs/qt-verification.md:124`、`:170` 等历史段同理（需注明时点）。
- `README.md:7`/`:84`/`:177`/`:307` 视频口径准确（原生未通过、回退真桌面 22/22、静态 59/59、旧 offscreen 19/19），保留即可；`docs/qt-verification.md` §10.4.1 已准确。
- `README.md:400` 仍引用 Lead 09:22 审计，本次 10:14 独立复跑为 5 页/167 按钮/0 low/0 errors/13 disabled/3 opened（结果目录 `app/screenshots/qt/requirements-audit/`）；文档可补最新快照但不必改历史 09:22 记录。
- **建议 owner**：`docs-qa`（已在 10:45 抄送；等 task-17/24 稳定后统一改，dev 未完成前 README 应标“进行中”避免误导）。

### G8 [P3 · 数据/迁移卫生，非新功能故障] 15 个 curated/imported `eagle_folder_id` 中仅 1 个在真实 859 树；另 1 个来自 state root 映射

- **证据**：eagle-dev 的 `tools/_eagle_coverage_links_summary.log` 只读探测：15 个不同 `eagle_folder_id` 中仅 `LUWCJCE319PKU`（`pixiv_71670826` 砂锅鱼头，外链 `按作者分类/主要参考/砂锅鱼头`）在真实 859 树；`MXTL0UGKE5XPQ` 是 `eagle_state` root 当前夹映射（可乐米mi，`画师收集器/插画师/可乐米mi`），由 API/详情显示为已关联。我 10:33–10:36 只读 API 侧看到 `linked_count=2`、已关联列表恰为这两位；其余 13 位旧 ID（如 Komachan、蕾克Rike 等）为历史死引用。
- **用户影响**：旧关联在详情显示“（文件夹列表未找到）”并可重新选择/解除，不崩溃；不算新绑定失败，但用户可能误以为仍关联。eagle-dev 建议保留友好未找到状态并在文档说明需逐位重新绑定，**不要自动迁移**。
- **建议 owner**：`eagle-dev` + `docs-qa`（文档说明逐位重新绑定；是否清理 13 个旧 ID 由 Lead 决定；解绑仅清映射不动 Eagle 内容）。

---

## 3. 审计过程中发现并已解决/已恢复的问题（不计入未闭合缺口）

1. **爬虫链接解析边界缺陷（已修复，10:39–10:40 复测通过）**
   - 10:18–10:20 初测发现 4 类错误放行：
     - Twitter `https://x.com/i/user/12345` → 旧结果 `user`（`i` 保留字/路径未拒绝）；`notx.com/victim` → `victim`（裸 host 未校验域名）；`https://evil.example/twitter.com/foo` → `foo`（只做子串/路径包含判断）。
     - Pixiv `https://evil.example/pixiv.net/users/123` → `123`（同样 host 边界问题）。
   - 已直接消息 `cate-frontend`（客户端 `detail_parts.py`）与 `cate-backend`（服务端 `app/server.py`），并抄送 Lead。
   - 10:39 重跑 `probe_targets.py`（37 条规则，覆盖 Pixiv 数字/URL/语言路径/插图子页/非法域、ArtStation handle/URL/作品页、B 站 UID/space、微博 UID、米画师、小红书 xsec_token/无 token 提示、Twitter handle/URL/保留路径）→ **TOTAL 37 PASS 37 FAIL 0**（`probe_targets.json`/`.log` 已更新 10:39）。
   - 10:40 对 `app/server.py`（10:38:45）直接调用 `_twitter_target_value`/`_pixiv_target_value` 复测 10 个边界：`x.com/i/user/12345`→空、`twitter.com/i/user/...`→空、`notx.com/victim`→空、`evil.example/twitter.com/foo`→空、`evil.example/pixiv.net/users/123`→空、`pixiv.net/users/123`→123、`www.pixiv.net/en/users/12345/illustrations`→12345、`x.com/foo_bar/status/123`→foo_bar、`@ArtistX`→ArtistX、`x.com/home`→空；与期望一致，结果 `probe_targets_backend.json`。
   - **结论**：原 P2 解析问题已解决，不再列开放 gap；最终建议客户端/后端保持同口径（已一致）。

2. **`artist_dialog.py` 中间态 `AttributeError: '_render_taxonomy_section'`**：10:27 首次重测时发生（文件 10:26:42），10:32:44 重测已恢复；属 task-17 落盘中间态，已消息 owner，不计最终缺陷。

3. **视频文档旧口径已更新**：docs-qa 在 10:22–10:38 写入 README 顶部 + `docs/qt-verification.md` §10.4.1；本次核对准确（原生未通过、回退真桌面 22/22、旧 offscreen 19/19 历史、未验证真库视频/抓取）。

4. **Eagle 破图修复覆盖已在 10:50 由 eagle-dev 收尾（task-23 completed）**：直接只读 dry-run 覆盖 **checked=2228 / healthy=2228 / broken=0**（原仅扫 crawler 172，已补 profiles/curated·imported 代表作本地预览 2056，avatar 不扫；`tools/_eagle_repair_coverage_report.md`）；`tools.test_media_repair` 16/16、media 回归 54/54；Eagle 库副本根 152 + 外链砂锅鱼头 16 条目只读探测全部 healthy（`tools/_eagle_coverage_health_probe.log`）；当前不是 Eagle 库文件损坏。本轮 Eagle 页只读探测未点“检测并修复图片”，不把真实修复写成已验。

5. **列表卡「插画师→画师」已修复（10:40:42；G6 关闭）**：10:14 初测卡片为原始 canonical「插画师」；app-ui 10:40:42 改 `artist_grid.py:246-250` 用 `main_tag_label(main_tag)`；10:53:23 重跑审计截图确认卡片显示「画师」，R14 已改为通过，不再计入开放 gap。

---

## 4. 逐条需求矩阵（34 项）

> 状态枚举：**通过 / 部分 / 未通过 / 进行中 / 未验证 / 不适用**。`通过（证据核验）`＝未由本轮重跑全部交互，但核对了代码/既有测试/截图/JSON 或对应 owner 已确认证据；不是“真实外网/真实写入已验”。引用 m 编号来自 task-21 描述与用户需求索引。

| # | 需求 / 引用 | 状态 | 本轮证据与边界 | 建议 owner |
|---|---|---|---|---|
| R01 | Qt 原生桌面替换旧 Web；五页 + 外壳（m14346） | 通过 | 本轮 offscreen 启动 `MainWindow`，5 页实际加载；`qt_ui_audit.json` 10:14:37：5 页/167 按钮/0 low/13 disabled/0 errors/3 交互 opened；**10:53:23 重跑**：5 页/179 按钮/0 low/12 disabled/0 errors/3 交互 opened（462 位时点）；Qt 无旧 WebView 页面；性能卡顿未量化基准 | app-ui / exe-builder |
| R02 | exe 启动器/任务栏图标（m13437） | 未验证 | `launcher/README.md`、docs 记录 exe 大小/hash/`--check`；本轮未独立启动 exe 或核对任务栏图标像素 | exe-builder / docs-qa |
| R03 | “关闭按钮左上”（m13482） | 部分（口径待确认） | `shell.py:147-191` 顶栏无关闭/退出；`artist_dialog.py:1052-1058` 左上为「← 返回画师列表」；顶层系统标题栏关闭在右上；详见 G5 | app-ui + cate-frontend / Lead 确认 |
| R04 | 旧网页导航/侧栏/独立画廊（m11607/m12087/m12338） | 不适用 | 旧网页专属；README 明确 Qt 无独立画廊，五页为 artists/following/crawler/eagle/settings；旧 Web 退为 fallback/历史归档。若产品要求 Qt 也保留画廊，请 Lead 另派 | docs-qa / Lead |
| R05 | 首页卡片：4 列、头像在姓名区、封面仅作品/占位（m10732） | 通过 | `audit_artists.png` 10:14 1440×900 实见 4 列卡、圆形头像+姓名独立；封面为作品/占位；无头像/无预览兜底来自代码与历史 mock，未逐态复测 | app-ui |
| R06 | 全页对比度/按钮可测/无审计错误（task-14） | 通过 | 本轮独立重跑 `tools/qt_ui_audit.py` 10:14:37：167 按钮/0 low/13 disabled/0 errors；**10:53:23 重跑**：179 按钮/0 low/12 disabled/0 errors；最小对比度满足阈值；非复用 Lead 09:22 结果 | app-ui |
| R07 | 宽屏三栏详情：左档案/中爬虫作品/右 Eagle+操作（m12364） | 通过 | 10:32:44 真实 8788 探针：三栏结构 `dtLeftColumn/dtMidColumn/dtRightColumn`；中栏完整作品/爬虫作品空态；右栏目标/Eagle；`scroll_max left=611 mid=0 right=597`；`audit_artist_detail_1440.png`、`audit_artist_detail_reps_right_scrolled_1440.png` | cate-frontend |
| R08 | 代表作置于左栏档案/链接下方（m13590；README 168–172） | **未通过（回归）** | 真实 pixiv_31874437：6 件代表作仍在右栏底（`right_reps_host` 在 `dtRightScroll`），左栏无“代表作”；代码 docstring 写“右下角”；详见 G1。| **cate-frontend** + docs-qa |
| R09 | 画师列表主分类 tabs + 二级细分多选筛选（m13423） | **进行中** | 10:37 `qt_app/widgets/category_filter.py` 不存在、`artists_page.py` mtime 08:12:57；`audit_artists.png` 无分类 tabs/细分；task-24 仍 in_progress；10:53 重跑（artists_page 10:49:55）顶部仍只有搜索/排序/刷新、无主分类 tabs 或细分 chips；未独立测同组 OR/跨组 AND/组合搜索 | app-ui |
| R10 | 详情主/二级分类编辑、清除、保存/失败回滚（m13423） | **进行中** | 10:32 截图实见左栏主分类下拉+内容题材/画风 chips（task-17 已部分落盘）；10:27 中间态异常已恢复；**10:53 重跑**切换至详情 `audit_artist_detail_1440.png`：左栏分类编辑器完整可见（主分类下拉=画师、内容题材 11 项/画风多选 chips、说明、重抓信息/移出爬虫/删除画师）；task-17 仍 in_progress；只读未点 PATCH 保存/回滚，未测 960 弹窗 | cate-frontend + cate-backend |
| R11 | DSH 自动分类入口/运行/进度/取消（m13423） | **进行中** | task-17/19 进行中；10:32 截图未见可确认入口；**10:53 重跑** `audit_artists.png` 实见首页右上 `DSH 自动分类 (171)` 按钮、左 rail 未分类 171（与当时 462-分类数一致）；未调用任何 `/api/classify/*`（未点按钮）；以 task-17 完成后复测为准 | cate-frontend + dsh-classify |
| R12 | 详情收藏/置顶/文件夹下拉/重抓信息/移出爬虫/删除画师（m142xx） | 通过（证据核验） | `audit_artist_detail_1440.png` 按钮清单含 `☆ 收藏`、`◇ 置顶`、`重抓信息`、`移出爬虫`、`删除画师` 等；task-17 既有 `test_qt_artist_dialog` 281 项、docs 285 项历史证据；本轮只读未点写 | cate-frontend |
| R13 | 拖拽入夹 / 右键/卡片夹变更（m142xx） | 通过（证据核验） | 源码路径与既有 285 mock 覆盖；本轮未实际拖拽（避免真实收藏夹写）。 | app-ui |
| R14 | 界面显示「画师」而非「插画师」（m14267） | 通过（修复后复测） | 详情显示主分类「画师」；列表卡初测为「插画师」，app-ui 10:40:42 已在 `artist_grid.py:250` 改用 `main_tag_label(main_tag)`，10:53 重跑 `audit_artists.png` 实见卡片 chip 为「画师」；G6 关闭 | app-ui |
| R15 | 侧栏恒宽 + 自适应列（m142xx） | 部分 | 1440×900 审计图：侧栏固定宽、主区 4 列、未见溢出；2560×1320、960、运行时缩放极限未由本轮独立复测；README 声明 Qt 无移动端 390 布局 | app-ui |
| R16 | 爬虫目标行「访问」按钮、新窗口、URL 粘贴解析各平台/xsec_token（m12367） | 通过 | 10:39 客户端 37/37、10:40 后端边界 10/10（详见 §3.1）；无 token 小红书前端提示+后端 400 `invalid_targets`（Web 侧已验）；静态代码：访问按钮校验错误禁用，点击 POST `/api/open-url`、失败降级 `window.open(_blank,noopener,noreferrer)`，真实外链未打开。 | cate-frontend + cate-backend |
| R17 | 爬虫列表页/154 作品/懒加载/查看器/开始抓取入口（task-15） | 通过（只读） | 本轮 10:14 审计打开 `crawler` 页与 `pixiv_31874437` 154 作品、viewer opened；`audit_crawler.png`、`audit_crawler_works.png`、`audit_image_viewer_crawler.png`；未点「开始抓取」（会真实抓取/写 data），真实抓取可用性不在本轮范围 | eagle-dev / cate-backend |
| R18 | 静态查看器：缩放/适配/切换/复制（m12340） | 通过 | 本轮 audit 打开代表作 viewer（6 张缩略图）与爬虫作品 viewer，`opened` 且无异常；既有 `probe_viewer.py` 59/59；本轮未重跑全部缩放/复制/键盘交互 | viewer-dev |
| R19 | `.webm/.mp4` 播放与回退（m14231） | **部分** | 原生 QMediaPlayer 在真 Windows QPA 全失败（InvalidMedia/0x80040266），**原生实播未通过**；ffmpeg→GIF 回退真桌面 22/22、静态 59/59、旧 offscreen 19/19；真实库视频数据/真实抓取未验；详见 G3 | viewer-dev + docs-qa |
| R20 | Eagle 页真实 859 夹只读列表、搜索、筛选（task-15） | 通过 | 10:36:42 probe：total 859 / rows 859；搜索「砂锅鱼头」→1（路径 `按作者分类/主要参考/砂锅鱼头`）；已关联→2（砂锅鱼头、可乐米mi）；未关联 857；根内 10；见 `probe_eagle_page.json`、`audit_eagle_filtered_linked_1440.png`；未点修复 | eagle-dev |
| R21 | 详情识别已有 Eagle 关联、显示路径/保存/解除 UI | 通过 | 10:34:38 probe 真实 `pixiv_71670826`（砂锅鱼头）：state ready、859 夹、combo currentData `LUWCJCE319PKU`、path_label `当前关联：按作者分类/主要参考/砂锅鱼头`、保存关联 disabled、解除关联 enabled；截图 `audit_artist_detail_eagle_linked_1440.png`；未写真实 data | eagle-dev |
| R22 | Eagle 真实新绑定/解绑/同步写入 | **未验证** | 只读约束下未点保存/解除；真实仅识别 2 条既有映射；隔离 mock/fake 117/0 为 Lead 10:39 转述，未真实回写验证；详见 G4 | eagle-dev |
| R23 | Eagle 破图检测/修复入口与覆盖（m14258） | 通过（证据核验；未真实修复） | 入口已落盘；task-23 已收尾：`tools/_eagle_repair_coverage_report.md` 直接只读 dry-run checked=2228 healthy=2228 broken=0（crawler 172 + profiles 2056；已补 curated/imported 代表作本地预览，不扫 avatar）；media_repair 16/16、media 回归 54/54；Eagle 库副本根 152+外链 16 条目全部 healthy；repair 不扫描/不改写 Eagle 库副本属边界；10:50 时真实 8788 旧进程未 POST，待 Lead 重启后只读端到端确认；真实修复/确认框未点 | eagle-dev |
| R24 | 关注失败项展示/筛选/重试按钮（m13583） | 通过（只读） | 10:22 probe：679 条、99 failed、首屏 40 行；工具栏「重试失败」enabled；失败行文本 `抓取失败` + 按钮 `重试抓取` enabled；截图 `audit_following.png`、`audit_following_bottom.png`、`audit_following_failed_filter_1440.png`；未点击（会真实外网/写数据） | following-frontend / Lead |
| R25 | 关注失败真实重试/预览刷新（m13583） | **未验证** | 只读未点击；Qt 源码：单条 `POST /api/following/refresh {"ids":[eid]}`、批量 `{"ids":[...]}`，与 Web mock `{failed:true}` 契约不同；真实网络/额度/失败回滚未本轮跑；详见 G4 | following-backend + following-frontend |
| R26 | Qt 关注列表加入档案/批量预览/移除等交互（m10732） | 通过（证据核验） | task-16 FakeApi **85/85**（09:05 版，09:10 前；之后登录入口由 Lead/app-ui 证据补充）；本轮只读筛选/按钮与真实 679 条；未点写 | following-frontend |
| R27 | Chrome popup 商务风 + 400px 无横向溢出（m12373） | 通过（此前独立 QA） | 新功能 QA 独立加载扩展临时 profile：body/scrollWidth=400（400×760）7/7，`app/screenshots/new-features/f-popup-400.png`；task-8/9；本轮 Qt 审计未重跑 | popup-ui / extension-dev |
| R28 | Pixiv 关注“全部”采集完整性修复（m12376） | 部分 | task-9 修分页（空页/上限/去重/本页语义），扩展自动化 25/25；真实登录账号下全量完整性未验证（自动化不能替代）；不在本轮只读范围复跑 | extension-dev |
| R29 | X/微博/小米等关注采集、小红书限制（m14269 等） | 部分 | 扩展适配器（含 X DOM、B 站 API 等）已实现；fixture 25/25；真实 X/微博/米画师登录、验证码、页面改版未验证；小红书仅头像/无 xsec_token 拒绝已在前序 QA/本轮后端解析覆盖；真实 DOM 采集未验 | extension-dev + following-backend |
| R30 | 设置页三平台「浏览器登录/取消登录」UI（m12378/m13385/m13490） | 通过（代码+既有证据） | `settings_page.py` 三平台 `settingsAuthLogin_<key>`、启动→轮询→成功自动保存/刷新/失败取消超时中文提示、不显示明文；09:10 后 fake API 由 Lead/app-ui 验；本轮仅代码/文档/只读状态核对，未发真实 login | app-ui / Lead |
| R31 | 真实平台账号登录/验证码/自动保存成功 | **未验证** | 真实登录需用户操作；docs 明确未宣称真实账号登录；Qt 走本地后端拉起系统浏览器窗口，而非 Web 新版的软件内 modal；口径见 G4 | Lead + app-ui + following-backend |
| R32 | 设置页手动粘贴 Cookie/保存/清除/状态 badge | 通过（证据核验） | `settings_page.py` 代码与 README 208；历史 fake/界面证据；本轮未实点保存/清除；不显示 Cookie 明文 | app-ui |
| R33 | 原图优先下载 / R18 safe_mode 开关 / Cookie 注入（m12377/m12378） | 通过（证据核验） | 既有 `tools/test_media_fixes.py` 等证据、task-6/22；未独立重跑测试或真实抓取；默认 safe_mode=false 过滤逻辑由测试覆盖 | crawl-media / cate-backend |
| R34 | 预览刷新失败不丢旧图回滚保护（09:40 事故后） | 通过（证据核验） | Lead snapshot/commit/rollback 修复；`test_fetch_preserves_existing_media` 等 67 tests；真实 `蕾克Rike` 7 图恢复、`check_data ALL OK`（docs 10:07–10:09）；本轮只读未重跑单测/check_data | Lead / crawl-media / docs-qa |

**计数核对**：通过 = R01,R05,R06,R07,R12,R13,R14,R16,R17,R18,R20,R21,R23,R24,R26,R27,R30,R32,R33,R34（20）；部分 = R03,R15,R19,R28,R29（5）；未通过 = R08（1）；进行中 = R09,R10,R11（3）；未验证 = R02,R22,R25,R31（4）；不适用 = R04（1）。合计 **34**。

---

## 5. 本轮独立动态证据（可复跑）

所有输出均在 `app/screenshots/qt/requirements-audit/`；Qt 画面由 `QWidget.grab()` 生成，offscreen 1440×900（真实 8788 只读 GET；未连接真实 Eagle 写接口、未触发真实网络抓取/登录/修复/DSH）。

| 探针/证据 | 时间 | 结果 | 关键文件 |
|---|---|---|---|
| `tools/qt_ui_audit.py`（写入 `requirements-audit` 目录） | 10:14:37–10:15:22 | 5 页 / 167 按钮 / 0 low / 13 disabled / 0 errors；打开代表作/爬虫作品 viewer；截图 11 张 | `qt_ui_audit.json`, `qt_ui_audit.log`, `audit_artists.png`, `audit_following.png`, `audit_following_bottom.png`, `audit_crawler.png`, `audit_crawler_works.png`, `audit_eagle.png`, `audit_settings.png`, `audit_settings_bottom.png`, `audit_artist_detail_1440.png`, `audit_image_viewer_rep.png`, `audit_image_viewer_crawler.png` |
| `probe_detail_reps.py` | 10:32:44 | 三栏 `scroll_max {left:611,mid:0,right:597}`；6 代表作在右栏（父链 dtRightScroll），左栏无“代表作”；errors=[] | `probe_detail_reps.json`, `.log`, `audit_artist_detail_reps_right_scrolled_1440.png` |
| `probe_eagle_link_ui.py` | 10:34:38 | pixiv_71670826 已关联路径识别；combo 859 项；保存 disabled/解除 enabled；errors=[] | `probe_eagle_link_ui.json`, `.log`, `audit_artist_detail_eagle_linked_1440.png` |
| `probe_eagle_page.py` | 10:36:42 | 859 夹；搜索→1；已关联→2；未关联 857；根内 10；errors=[] | `probe_eagle_page.json`, `.log`, `audit_eagle_filtered_linked_1440.png` |
| `probe_following_failed.py` | 10:22:40 | 679 条/99 failed/首屏 40 行；工具栏「重试失败」enabled；失败行「重试抓取」enabled；errors=[] | `probe_following_failed.json`, `.log`, `audit_following_failed_filter_1440.png` |
| `probe_targets.py` | 10:39 复测 | 37 条各平台/URL/xsec_token/保留路径/非法域：**PASS 37 / FAIL 0**（修复后；初测 10:18 发现 4 边界缺陷，见 §3） | `probe_targets.py`, `probe_targets.json`, `probe_targets.log` |
| 后端 `_twitter_target_value`/`_pixiv_target_value` 直接复测（`import app.server`，只读） | 10:40:42 | 10 个边界/正例全部符合预期（见 §3.1）；未启动/调用真实服务 | `probe_targets_backend.json` |
| 源码/文档只读核对 | 10:23–10:47 | README/docs/任务表/源码行号；Eagle 15 ids→2 matched；README 旧口径见 G7 | 本报告；任务表/`README.md`/`docs/qt-verification.md` |

另有前序 `new-features-qa` 独立 Web QA 证据（不属于 Qt 探针，用于 R27 及爬虫解析对照）：`app/screenshots/new-features/`、`docs/new-features-qa.md`。

### 复跑示例（PowerShell，项目根 `G:\画师收集器`）

```powershell
# 全页只读审计（真实 8788；输出目录用独立 requirements-audit 以保留证据）
python -X utf8 tools/qt_ui_audit.py

# 详情代表作位置
python -X utf8 app/screenshots/qt/requirements-audit/probe_detail_reps.py

# 详情 Eagle 已有关联（只读）
python -X utf8 app/screenshots/qt/requirements-audit/probe_eagle_link_ui.py

# Eagle 页列表/搜索/筛选（只读，不点检测修复）
python -X utf8 app/screenshots/qt/requirements-audit/probe_eagle_page.py

# 关注失败列表（只读，不点重试）
python -X utf8 app/screenshots/qt/requirements-audit/probe_following_failed.py

# 链接解析客户端 37 条 + 日志
python -X utf8 app/screenshots/qt/requirements-audit/probe_targets.py
```

> 以上探针在 Windows 上设置 `QT_QPA_PLATFORM=offscreen`（脚本内已设置）；不修改真实 data。`probe_targets_backend.json` 为内联直接调用后端纯函数的结果，脚本未保存成 py；核心代码为 `sys.path.insert(0,'app'); import server; server._twitter_target_value(...)`/`_pixiv_target_value(...)`。

---

## 6. 明确未覆盖 / 风险边界

1. **真实账号登录**：未用任何真实账号登录 Pixiv/X/微博；未发 `/api/crawler-auth/login` 启动系统浏览器；未验证验证码、2FA、会话过期、成功自动保存真实流程；仅静态代码/fake/真实只读 `idle`。
2. **真实写入**：未在真实 data 上点保存分类、收藏/置顶、拖拽夹、删除/移出、重抓信息、开始抓取、关注重试/加入档案/移除、Eagle 保存/解除/同步/修复、DSH run/cancel。隔离副本/mock 的前序证据不等同真实写。
3. **真实外网与平台采集**：未打开任何真实外链/真实站点/真实 Eagle 写接口；扩展真实 Chrome 登录、Pixiv 700+ 全量、X/微博/米画师/小红书页面 DOM、ArtStation 等真实采集均未本轮验证。
4. **真实 Eagle 破损修复**：未点检测/确认，也未向真实 8788（旧进程 PID 15252）POST dry-run；task-23 已收尾，直接只读 dry-run 2228 healthy，Eagle 库副本 152+16 条目 healthy，但 repair 不扫描/不改写 Eagle 库副本属边界；live 根 152 vs 期望 154 的缺 5/多 3 属 `eagle_sync` 对账。待 Lead 重启 8788 后做只读 `{"dry_run":true}` 端到端确认。真实 Eagle 只读 GET 列表安全，无 POST bind/add/修图。
5. **视频**：未自行重跑真实 Windows QPA 探针；未在真实库寻找/播放视频；真实抓取 webm/mp4 未验证；ffmpeg 缺失/环境差异/其他 Qt 版本未验证。回退 22/22 来自 owner 证据 + Lead 10:39 通报 + 文档核对。
6. **分类/DSH**：进行中，只看到 10:32 分类编辑 UI 的中间态与 10:37 列表未集成；未测保存/失败回滚/自定义标签/清除/DSH 冲突 409/取消/不可用/960 弹窗/同组 OR与跨组 AND 组合；未触发真实 DSH run。
7. **性能**：未做 462 人/2056 works 大列表点击/滚动延迟压测或用户所述“卡顿”对比基准；不能以 5 页加载无错误代替性能结论。
8. **Qt 390 移动端**：README 明确 Qt 无移动端 390 布局；本轮 Qt 审计只做 1440×900（另有历史/旧 Web 390 证据）；不按回归扣分，但属已知相对旧 Web 的差异。
9. **exe 图标/启动器、收藏/拖拽细节、B 站/微博等全量抓取**：引用的既有测试/文档未逐项重跑；不列为本轮独立通过。

---

## 7. 建议 Lead 的收尾派单（按顺序）

1. **先修 G1**：`cate-frontend` 把代表作移回左栏档案/链接下方（保留 ≤1299 回右栏规则若适用）；完成后通知我/Lead 复测 1440，并修 docs（G7）中“左栏代表作/右栏删除”等描述。
2. **等 task-17/24 收尾后统一复测 G2**：详情分类编辑保存/回滚/清除、DSH 入口与冲突/取消、列表主分类+同组 OR/跨组 AND/搜索/文件夹组合、960/1440 布局；`docs-qa` 同步 README 83/172/359/412 等；不要把 10:32 中间态当最终缺陷，也不要让旧文档继续宣称“Qt 无分类/DSH”。
3. **G3 视频口径保持**：不写“原生实播通过”；若用户必须原生播放，另评估后端/媒体方案；文档保留 22/22 回退、59/59 静态、旧 offscreen 19/19。
4. **G4 人工冒烟/隔离写验**：真实账号登录（用户操作）、真实 Eagle 绑定/解绑/同步（隔离副本+mock 或允许的测试库）、Qt 失败重抓真实网络（隔离或人工）；Eagle 修复覆盖 task-23 已收尾（2228 healthy，Eagle 库 152+16 healthy），请 Lead 重启真实 8788 后做 `POST /api/eagle/repair-images {"dry_run":true}` 只读端到端确认，并交 `eagle-dev` 对账 live 根 152 vs 期望 154（缺 5/多 3，属 eagle_sync 非 repair）；报告保留“真实修复未点”边界。
5. **G5 口径确认**：向用户/Lead 确认 m13482 的“关闭按钮左上”作用域（旧 Web 抽屉 vs Qt 顶层/详情）；若含 Qt，交 `app-ui`/`cate-frontend` 设计左上关闭/返回位置并复测。
6. **P3**：`app-ui` 卡片 `插画师→画师` 已在 10:40:42 修复并复测关闭（G6 无需再派）；`eagle-dev` 决定 G8 的 13 个旧 ID 是否迁移/说明；`docs-qa` 补最新 10:53 审计快照（可选，保留 09:22/10:14 历史）。

---

## 8. 变更/清理声明

- 本审计新增/更新文件仅：
  - `docs/qt-requirements-audit.md`（本文件）
  - `app/screenshots/qt/requirements-audit/**`（截图、探针脚本、JSON、日志）
- 未修改 `app/**`、`qt_app/**`、`tools/**`、`README.md`、`docs/**` 其他文件、extension/**、真实 `data/**`、真实 Eagle。**补充说明**：10:53 重跑 `tools/qt_ui_audit.py` 时未显式传 `--json`，工具默认同时刷新了其自身生成的 `app/screenshots/qt/audit/qt_ui_audit.json`（同一只读审计的输出文件，非产品代码/数据；副本归档在 `requirements-audit/qt_ui_audit.json`，旧 10:14 JSON 另存 `qt_ui_audit_1015.json`）。
- 未启动/停止/重启真实 8788（PID 15252）；未关闭用户桌面/Qt 窗口/Chrome；所有 Qt 探针为独立 offscreen 进程自行退出。
- 探针只读接口为 `GET /api/health`、`/api/artists`、`/api/artists/<id>`、`/api/following`、`/api/crawler/status/works`（由 Qt 页面加载触发）、`/api/eagle/folders`、`/api/categories` 等读取；**未调用** `POST /api/open-url`、`/api/following/refresh`、`/api/eagle/sync`、`/api/artists/*/eagle-folder`、`/api/eagle/repair-images`、`/api/crawler-auth/login`、`/api/classify/*` 或任何 PATCH/DELETE。
- 未触碰真实 `data/**`；所有证据文件写入审计目录与报告。

---

*报告生成：2026-12-19 10:47；追记更新：2026-12-19 10:57（Asia/Shanghai）。快照后代码/文档仍可能被 owner 更新（task-17/18/24 报告落盘时仍 in_progress）；G1/G2/G7/G8 等请以各自完成后的最终复测为准。*
