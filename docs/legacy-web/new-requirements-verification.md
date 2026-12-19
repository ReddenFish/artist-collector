# 新一批 UI / 功能需求 — 独立验收报告（最终版）

> 验收人：docs-qa（独立验收，不改功能代码；仅维护 `README.md`、`docs/following.md`、本报告与 `tools/verify_new_requirements.py`）
> 最终更新：2026-12-19 06:41 首轮独立验收；**07:16 交付校准**（只读复核用户 06:44–07:13 的真实登录、DSH 运行与实时快照）；**07:25 最终交付校准**（只读复核用户 07:19–07:24 的 DSH 恢复运行与最新状态；不重跑真实写入）。**当前状态以 §5.2 为准**；§5.1 的 07:16 快照保留为历史。
> 验收入口：`tools/verify_new_requirements.py`；最终 JSON：`app/screenshots/new-requirements-qa/verify.json`；最终日志：`tools/_verify_nr_all_run.log`；截图：`app/screenshots/new-requirements-qa/`。
> 结论：**新需求独立验收全量 204 / 204 通过，0 失败**（85.5 秒，rc=0；2026-12-19 06:25–06:41 隔离副本）；另有 7 个单测套件独立复跑通过，1 个端口冲突首跑已用空闲端口复核（933/0），1 个 `test_launcher.py` 当前文件不存在（如实说明，不计通过）。
>
> **07:25 最终只读（交付时最新；覆盖 07:16 时点的“185 位/补标未完成”但不抹去历史）**：用户 07:19–07:24 又实际运行恢复任务 —— `20261219-071915-8bbf85`（`mode:"ids"`，07:19:15→07:20:08，53.1s）：**total 10 / processed 10 / written 10 / failed 0 / skipped 0**，结果正是 07:16 丢失的 10 个 id；07:25 逐 id 核对它们均 `main_tag:"插画师"`、`classified_by:"dsh"`、有 `sub_tags`（已找回）。`20261219-072051-a06298`（`mode:"missing_subtags"`，07:20:51→07:24:06，194.6s）：**done，total 15 / processed 15 / written 15 / failed 0 / skipped 0**（results 15 位均 ok，含 xhs 1 位与可乐米mi），只写 `sub_tags` 等标注未改主标签。**07:24:44 `/api/categories`：total 461 / 未分类 251 / 插画师 210 / with_subtags 210 / no_subtags 251 / missing_subtags 0；`/api/classify/status` 为 done（run a06298）**。`data/curated/artists.json`（mtime 07:24:27）461 位：`classified_by=="dsh"` **210**（全部插画师且带 `sub_tags`）、未分类 251（`185+10+15=210`）。`/api/stats.stats`：**461 位 / 1734 件**（pixiv 460 + xhs 1）；`/api/following`（updated 07:24:58）：**679 / new 219 / archived 460 / failed 153**；`/api/crawler` **1 位 / 154 件**；`/api/eagle/folders` **859 夹 / linked 2**（未写）；`auth` 未变（Pixiv 06:44:42、Twitter 06:46:06、Weibo 未配置；login success/twitter）。**结论：首次全量 195 written 被并发覆盖 10 位是真实发生的历史缺陷（07:16 时持久 185），但 10 位已由用户重跑找回、首次取消的补标已重跑 15/15 成功——当前不是“丢失 10 位/补标未完成/185”状态；仍不能把首次全量说成完美完成，也不应把恢复结果说成自动化通过。** `docs/new-features-qa.md`、`docs/subcategories-verification.md` 截至 07:25 仍未落盘，不预引用数字；`docs/` 另有其他成员落盘的 `artist-sort-verification.md`、`nav-verification.md`（本报告不重复其内容）。

> **07:16 交付校准（真实使用，不是自动化通过）**：真实 `8788` 已由用户实操 —— ① **软件内登录成功**：用户 06:44–06:46 在真实桌面浏览器窗口登录，`data/crawler_auth.json` 已存在（3,256 B，mtime 06:46:06），Pixiv `updated_at 06:44:42`、Twitter `06:46:06` 均 configured、登录接口终态 **success/twitter**，设置页显示 Pixiv/Twitter“已配置”；Weibo 未配置；`safe_mode=false`。**真实 R18 实际抓取仍未离线验证**。② **真实 DSH 全量自动分类** run `20261219-064517-a6ea58`（06:45:17–07:09:21）runner 终态 done：入口快照 218 位、processed 217、written 195、保留未分类 22、failed 0、skipped 1（`pixiv_22334948` 可乐米mi，被并发改成插画师+crawler_targets，未覆盖）；但期间用户批量导入并发写入以旧快照覆盖了 10 位写回，当前持久 `classified_by=="dsh"` 仅 **185** 位（218 = 185 + 10 丢失 + 22 保留 + 1 冲突）——**是部分成功/有并发覆盖缺陷，不能写成全量完美完成**；10 位已退回未分类，重新点自动分类可补。③ **真实 missing_subtags 补标** run `20261219-071202-7f3385` 07:12:02 启动（total 15）、07:12:41 因用户 bulk import 活跃被取消（`cancelled`，processed 0 / written 0 / failed 0），**真实补标未完成**。④ Lead 真实只读 UI smoke：`#/artists` 动态 280 卡、左栏“插画师”展开 `#artistSubpanel`、DSH 运行中按钮禁用、`#avDshClassifyMissingBtn` 显示 15、状态行“已处理 95/218 · 失败 0 · 跳过 1 / 当前：ごまぴよ / 停止”，无 pageerror；`#/following` 679 行、失败按钮 25；`#/settings` 三行 Cookie，Pixiv/Twitter 已配置；`#/home` 6 卡；三栏宽度 [432, 596, 363]。详见 §5.1 与 README §10。

## 1. 验收原则与环境

- **不写真实 `data/`、不写真实 Eagle、不重启/不操作真实 8788 服务、不写真实 `data/crawler_auth.json`**。所有会落盘的验收在临时隔离副本（临时 `data`/`media`/`control`/`tools`、mock Eagle 临时目录）进行；临时服务使用独立端口（`verify_new_requirements.py` 动态取空闲端口；本次实际使用如 8797/8798/8799/8802 等不与他人冲突；`test_following` 用 8813，`test_crawler_login` 用 8808，扩展用 14503/Chromium）。验收后脚本自动停止隔离进程并清理临时目录。
- 真实 `data/` 只做**只读快照**；真实 Eagle 文件夹列表只读（`GET /api/folder/list`，06:35 读到 856 夹/linked=0，未写入）。
- 真实数据在本轮验收期间持续被用户/实时服务修改：**本报告所有具体数字均为时间点观察，不是固定基线**。

## 2. 真实数据只读快照（动态时间线）

| 时间（2026-12-19） | 观察 |
|---|---|
| 05:26 / 05:31–05:36（历史） | curated 227 位、1136 件；收件箱 215 条全部 Pixiv/全部入档；爬虫 4 位 145 件、3 个有图目录；Eagle 4 夹 145 件；Eagle 实时 856 夹；`check_data` 243 warnings；旧 `final_verify` 166/166 属 01:24 基线 |
| 05:53（Lead 观察） | curated 223 位（未分类 198 / 插画师 14 / 穿搭 8 / Coser 2 / 游戏资讯 1） |
| 06:25–06:33（docs-qa 只读） | curated **243** 位：未分类 218、插画师 14、穿搭 8、Coser 2、游戏·资讯 1；`sub_tags` 有值 0 位；`imported` 218；收件箱 **679** 条全 Pixiv（`imported_at` 234、`preview_error` 25）；`images/crawler` 目录 0；`eagle_state.folders=[]`、`items_imported=0`、`status=ok`；settings `{enabled:false,interval_hours:12,sources:[],sync_eagle:false,safe_mode:false}`；`crawler_auth.json` 不存在 |
| 06:34（Lead 观察 + `check_data`） | curated **243** / works **1211**；收件箱 **679**，new **448**（已入档约 234）；爬虫 **3 位**（06:25 曾 0，更早 4）；`check_data.py` → exit 0 / **ALL OK**，`images: 1513 files referenced=1429 unreferenced=84`，WARNINGS **266**（Eagle 待关联/头像待补/预览待刷新等 pending 待办 + 23 条 preview pending；不是结构失败）；`raw/pixiv_profiles.json` 计数校验已按真实 raw 修正（具体 raw 数实时以 check_data 输出为准，旧 xhs 12/pixiv 16/extra 7 是历史） |
| 06:35（Eagle 只读） | `GET /api/folder/list` → 856 夹、root_found=True、root_id `MXTHW8G7OPUXW`、linked=0；未写任何数据 |

> 不要把 27/155/85、227/1136/215、243/1211 或 14/0 当作永久当前值；实时以 `/api/health`、`/api/stats`、`/api/artists`、`/api/following`、`/api/crawler`、`/api/eagle/status`、`/api/categories` 与页面为准。`README.md` 已改为动态基线表述。

## 3. 自动化验收结果（均为 2026-12-19 06:25–06:41 docs-qa 独立复跑）

| 套件 | 命令 / 日志 | 结果 |
|---|---|---|
| **新需求独立验收 — 全量** | `python -X utf8 tools/verify_new_requirements.py --only all` → `tools/_verify_nr_all_run.log`、`verify.json` | **PASSED 204 / FAILED 0 / TOTAL 204**，rc=0，85.5s（06:33:25–06:34:50），`only=all` |
| backend 单跑 | `--only backend` → `tools/_verify_nr_backend_run2.log` | **127 / 127 通过，0 失败**，rc=0（06:29:54） |
| UI 单跑 | `--only ui` → `tools/_verify_nr_ui_run2.log` | **75 / 75 通过，0 失败**，rc=0（06:33:04）；首轮 72/72 日志 `tools/_verify_nr_ui_run1.log` |
| 截图 | `app/screenshots/new-requirements-qa/` | **18 张桌面 1440×1000 + 5 张移动 390×844**，见 §6 |
| `test_following.py` | `tools/_docsqa_final_test_following_r2.log` | **PASSED 933 checks, FAILED 0**，rc=0（06:37，`FOLLOWING_TEST_PORT=8813`；真实 data 指纹前后一致）。首跑用 8804 时该端口已被其他进程占用 → `port 8804 is still in use before starting server_plain`，rc=1（已过 84 项；环境端口冲突非产品失败，日志 `tools/_docsqa_final_test_following.log`） |
| `test_extension_adapters.py` | `tools/_docsqa_final_test_extension.log` | **22 通过 / 0 失败 / 0 跳过**，rc=0（真实 Chromium 加载、popup 商务风/宽度/状态、stub 本页/全部、Pixiv 分页、持久化、打开软件；无真实账号登录） |
| `test_crawler_login.py` | `tools/_docsqa_final_test_crawler_login.log` | **PASSED 833, FAILED 0**，rc=0；fake Playwright 状态机/保存/取消/busy/关窗/超时/启动失败/保存失败/重启 + 真实 Edge live launch→cancel smoke；未输入账号、真实 auth 未变、8808 已释放 |
| `test_media_fixes.py` | `tools/_docsqa_final_test_media.log` | **Ran 54 tests, OK**，rc=0（原图顺序、safe_mode/R18、Cookie 注入 mock 等） |
| `test_eagle_link.py` | `tools/_docsqa_final_test_eagle.log` | **Ran 19 tests, OK**，rc=0（真实 Eagle 只读 856 夹，无写入；隔离 19 项） |
| `test_subcategories.py` | `tools/_docsqa_final_test_subcategories.log` | **通过 547 / 失败 0 / 合计 547**，rc=0（含 `missing_subtags` 补标语义、真实 data hash 不变） |
| `test_dsh_classify.py` | `tools/_docsqa_final_test_dsh_classify.log` | **Ran 16 tests, OK**，rc=0（14.358s；runner/状态/取消/ids/limit/CLI，stub DSH、不写真实分类） |
| `test_launcher.py` | — | **当前仓库无此文件**（06:36 确认）；Lead 提及的 “test_launcher 28” 若不是此路径，需引用 exe-builder 侧脚本/日志；本验收不虚报。launcher/exe 基础由 `verify_new_requirements` 的 launcher 项（全量 204 内）与 `launcher/_build_run.log`、exe-builder 隔离/reuse 记录覆盖 |
| 旧 `tools/final_verify.py` | `app/screenshots/final/verify.json` | **仅历史**：01:24 的 166/166（22:56 的 161/161），当时 27/155/85 与旧 UI、空收件箱；真实数据和 UI 已变、8788 为新进程，未在新数据重跑，不能当当前通过结果。原 161 项断言未被弱化/删除；我们本轮不改该脚本 |
| 旧 `tools/verify_following.py` | `tools/_following_verify_result.json` | 历史 **1218/1218**（后端 1173 + 旧 UI 45，01:08）；UI 断言为旧“头像封面格”界面，本轮新 UI 验收以 `verify_new_requirements --only ui` 为准；旧脚本保留。 |
| **真实 8788 新后端只读 smoke**（Lead 06:42 切换后） | 06:43 docs-qa 直接 HTTP GET（只读） | PID **36060**、`/api/health` 200 ok；`/api/categories` 200：total 243 / unclassified 218 / **missing_subtags 14** / no_subtags 243 / with_subtags 0；`/api/crawler-auth/login` 200 扁平 idle（ok:true, running:false, platform:"", status:"idle", 各时间为空）；`/api/crawler-auth` 200 `{ok:true,platforms:{},updated_at:""}`（未保存真实 cookie）；`/api/following` 200 total **679** / new **448** / archived **231**（API 口径；文件里 `imported_at` 非空 234）/ failed **25**（pixiv 679/25，其余平台 0）；`/api/classify/status` 200 `{ok:true,running:false,mode:null,processed:0,total:0,error:null}`；`/api/eagle/status` 200 ok；`/api/eagle/folders` 200 available true / total **856** / root_exists true / linked 0。只读未写入、未重启、未启动登录或分类任务。 |
| 真实数据只读 | `tools/check_data.py` 06:34 → `tools/_check_data_docs_0634.log` | **exit 0 / ALL OK**（243 / 1211；1513 files / 1429 referenced / 84 unreferenced；WARNINGS 266） |

**全量 204 项构成**：静态/文件/文档检查 4 项；媒体/Cookie/safe_mode 本机 monkeypatch 探针（零外网）；真实只读核对；隔离副本/wrapper/控制；Eagle mock 6 组；Cookie API；safe_mode 设置经真实隔离 API 传递；关注失败重试 7 项；分类 API 冒烟 5 项；launcher/exe 基础；UI 75 项（见 §4）。

## 4. 新需求逐项验收

### A. 旧 `#/gallery` 移除、作品灯箱
- 路由/导航无 `#/gallery`；访问 `#/gallery` → `#/home` 并渲染首页；旧画廊视图不存在。
- 首页代表作卡点击 → `.lightbox[data-lightbox-scope="home"]`，标题非空、图片加载成功、可关闭；抽屉代表作灯箱 `scope="drawer"` 正常；爬虫独立查看器 `.cview-dialog` 正常（大图/复制/缩放平移/鸟瞰图/关闭）。
- 证据：`ui-desktop-home`、`ui-desktop-drawer`；截图 `nr-01`、`nr-02`、`nr-05`、`nr-06`。**通过。**

### B. 首页卡片不进画廊；封面只用代表作、头像在姓名区
- 首页卡片点击进档案/详情；封面无 `.cover-avatar-cell`/`.has-cover-avatar`；有代表作者为 `.cover-grid > .cover-cell`，无作品者为 `.cover-empty`（有头像加 `.cover-avatar`，无头像不加；数量由隔离副本实时算）。
- 头像在 `.artist-name-row .artist-name-avatar > img[data-avatar]`，`src` 指 `/media/images/.../avatar.*`、`alt` 为“X 的头像”；头像懒加载后 nw>0，加载失败数=隔离副本中实际缺失文件数（动态 `missing_avatar_ids`），缺图不导致 JS 错误；390 无横向溢出。
- 证据：`ui-desktop-home`、`ui-desktop-artists`、`ui-mobile`；截图 `nr-01`、`nr-03`、`nr-m1`、`nr-m2`。**通过。**

### C. ≥1300 三栏大详情（最新布局）
- 1440×1000 `.drawer-cols` 三栏同一行、x 递增、每栏宽 ≥300、总宽 ≥1100。
- **本轮新增断言并通过**：`#drawerWorks`（代表作）与 `#drawerCrawler`（爬虫作品列表）均在 `[data-testid="drawer-col-left"]`，且 `#drawerWorks.top >= #drawerCrawler.bottom - 2`（代表作位于左栏下方同一纵向流）；`#drawerCrawlerWorks` 在 `[data-testid="drawer-col-center"]`，不在左栏，中心 x > 左栏 x。
- 窄屏 390 单列大详情正常；证据 `ui-desktop-drawer`、`ui-mobile`；截图 `nr-04`、`nr-06`、`nr-m3`。**通过。**

### D. 爬虫行访问按钮与 URL 解析
- 爬虫列表行只打开大详情；抽屉爬虫行 `.crawler-row-visit` 按钮存在；9 类平台（Pixiv/Twitter/Weibo/ArtStation/米画师/Bilibili/微博/Gelbooru/XHS）URL 解析/生成正确（拦截验证，不真实离站；无访问按钮的旧行不回归）。
- 隔离数据删除了真实 crawler 状态、写入确定性夹具：为 1 位有头像/代表作的画师写 `crawler_targets`、`crawler/works/<id>.json`、3 张本机合成图（`images/crawler/<id>/fixture_*.png`）；不依赖真实爬虫数非空。
- 截图 `nr-07`、`nr-06`。**通过。**

### E. Cookie 设置卡与软件内登录
- 设置页 `[data-testid="crawler-auth-card"]`/登录 Cookie 卡：3 平台行、徽标/按钮/清除；手动高级区默认折叠（见 §5 已知限制/实现方 mock）；隔离 API 保存/清除/脱敏/校验/持久化通过；`GET /api/crawler-auth/login` idle 扁平状态断言通过；Cookie 无回显泄漏检查通过。
- 软件内登录真实窗口：后端 `app/crawler_login.py` + 路由（GET/POST `/api/crawler-auth/login`、POST `/api/crawler-auth/login/cancel`）；只保存成功登录后的 cookies；失败/取消/超时/关窗/保存失败不写；不暴露 cookie 值。
- `test_crawler_login.py` **833/0**：fake Playwright 端到端（成功/取消/busy 409/关窗/启动失败/API 确认/匿名保护/twitter/weibo/保存失败/超时/持久化/重启）+ 真实 Edge live launch→window→cancel→closed smoke；真实 `crawler_auth.json` 未变、8808 已释放。**自动化不输入真实账号**。
- 实现方 app-ui 在 `app/screenshots/new-requirements/ui-settings-cookie-login-*` 另有 404/等待/成功/取消/409/503 mock 截图与实测说明；本脚本的 UI 设置 Cookie 卡检查通过、全量 UI 无 console/pageerror/本地失败请求。
- **结论（06:41 隔离验收）**：隔离存储/UI 卡/状态机/取消 smoke 通过；当时真实账号登录→保存未由自动化覆盖。**07:16 交付校准更新**：真实应用内登录已由用户实操成功并保存 Pixiv（06:44:42）/Twitter（06:46:06）Cookie（`data/crawler_auth.json` 存在；`/api/crawler-auth/login` 终态 success/twitter；设置页已配置；`/api/crawler-auth` 只回配置状态与时间）；Weibo 未配置；**R18 实际抓取仍未离线验证**。自动化仍未用真实账号登录；此为“用户实操成功”不是自动化通过。

### F. Eagle 关联弹窗与旧夹复用
- `GET /api/eagle/folders` 真实只读（850/856 夹随实时 Eagle 变化；只读不写）；弹窗按 path 显示/搜索/当前画师/已被占用锁定/新建不可用/stale 解绑再绑/旧夹复用全部通过隔离 mock 与 UI route mock；隔离绑定只写 clone 的 curated/imported/state，`eagle_write_attempt=0`；Eagle 503/bad_json 时列表回退 state/错误提示、不写盘。
- 真实 `eagle_state.folders` 06:33 为 0，已按动态口径断言；不把 4 夹/145 当当前。
- 截图 `nr-13`–`nr-17`；`test_eagle_link` 19 OK。**通过（真实 Eagle 写入未验收，仅只读/mock）。**

### G. 扩展 popup 商务风与宽度、Pixiv 关注分页
- `test_extension_adapters.py` **22/0/0**，含真实 Chromium 加载未打包扩展、popup 结构/商务风/宽度/状态、stub 站点本页/全部采集、Pixiv 分页 fixtures、持久化/打开软件 smoke；不登录真实社交站。`tools/pack_extension.py --check` 通过（13 白名单条目、顶层 manifest、87,220 B、SHA-256 `2f9d7d6ee3c4fcdf5312abc33773e458cf0b69357df4c3c351cec4b8b7df0114`）；`dist/` 两个 zip 与 SHA256SUMS。**通过（真实登录采集未覆盖）。**

### H. 原图抓取顺序、safe_mode/R18、Cookie 注入
- `test_media_fixes.py` **54 OK**：Pixiv/Twitter 原图优先、其它站原图/升级规则、safe_mode 默认与显式优先、safe_mode true 排除 R18 不下载、Cookie 注入到请求头（mock）、导入器顺序等。
- `verify_new_requirements` 的 `probe_media` 零外网探针（媒体/Cookie/safe_mode 本机 monkeypatch）+ `backend-safe-mode-e2e`（隔离真实 API 把 settings.safe_mode 传给 importer/crawler）+ Cookie API 隔离检查通过。R18 实际站点可访问性取决于账号/站点限制。**通过（真实 R18 抓取未执行）。**

### I. exe 启动器基础
- `画师收集器.exe` 54,272 B，SHA256 `11af65dd…b80a2`（完整见 `launcher/_build_run.log`）；`--check` 04:10 OK；`launcher/` 有 `Launcher.cs`、`app.manifest`、`build_launcher.py`、`README.md`（`test_launcher.py` 不在 tools）；`tools/build_launcher.py` 支持 `--verify-only`/`--skip-smoke`。
- `verify_new_requirements` 的 `backend-launcher-exe` 组通过（exe 存在/PE/大小、隔离根 `--check` 指向隔离 server、不启动真实进程），`--only all` 204 内计入。**通过（不验证真实自启注册/杀软/SmartScreen/签名）。**

### J. 关注列表「刷新抓取失败」（新增）
- 契约（following-backend 06:27 最终同步）：`GET /api/following` 顶层 `failed_count`、`platforms[]` 每行 `failed_count`（可自动抓取且 `preview_error` 非空；XHS 恒 0；和等于顶层）；`platforms[].count` 为收件箱总数；`POST /api/following/refresh {failed:true}|{only_failed:true}`（兼容 1/"true"/"yes"/"on"）；`{ids:[],failed:true}` 等同 failed；显式非空 ids 优先；响应增加 `selected`、`mode:"ids"|"failed"`；无失败时 HTTP 200 `{ok:true,selected:0,mode:"failed",updated:0,errors:0,skipped:0,results:[],message:"当前没有抓取失败的画师预览需要重试。"}`；`{ids:[]}` 仍 400 invalid_ids；失败保留旧档案/旧预览字节、inbox `preview_error` 非空；成功后清 `preview_error` 并更新 `preview_updated_at/last_preview_update`；失败结果 `preview_count`：未建档先 auto-import 后失败=0、已入档=当前档案旧 works 数、`artist_id` 为自动建档后实际 id。
- **后端隔离验收 7 项全过**（`backend-following-failed-retry`）：两条预览失败 → `failed_count=2`、仅失败项 marked；`{failed:true}` → 200/mode failed/selected=2/updated=2/errors=0/仅重试这两条；恢复后 `failed_count=0`、preview_error 清空、preview_count=2；再次 `{failed:true}` → 200/selected=0/results=[]/不触发抓取；另有修复后的 401/busy 等校验项通过。证据日志 `_verify_nr_backend_run2.log` / `verify.json`。
- **UI**：`following.js` 静态断言通过（`data-testid="following-refresh-failed"`、action `refresh-failed`、`{ failed: true }`、`failedRefreshEligible`；按钮仅 failed_count>0 显示带数量；进度 `data-failed-only="true"`；批量/行内失败提示）；实际桌面失败→按钮出现→点击重试→恢复→按钮消失由 Lead 桌面探针 `data/logs/_lead_follow_failed_ui.py` / `_lead_follow_failed_before.png` / `_lead_follow_failed_after.png` 见证（本自动化 UI 不触发真实外网抓取，故不把该桌面流程计为本脚本 UI 通过项）。
- **结论：后端隔离 E2E 与静态/UI 载荷检查通过；真实外网失败-恢复 UI 为 Lead 探针/用户冒烟覆盖。**

### K. 二级分类 + DSH 智能分类 / 补标（新增）
- 契约（Lead 06:34 / cate-backend 06:27 / cate-frontend 06:34）：`sub_tags` 规范化 ≤10 个、单条 ≤16 字；内置 21 项（内容题材 11 + 画风 10）+ 自定义；仅主标签“插画师”适用；左栏“插画师”展开二级面板（多选 OR、计数、清除、再次点击收起、切主标签自动收起）；卡片/抽屉显示；抽屉编辑显式保存 `PATCH {sub_tags}` 且保留 `style_tags`。
- `GET /api/categories` 顶层含 `missing_subtags`（= `main_tag=="插画师"` 且无 `sub_tags` 的候选数）与 `no_subtags`（=全部 curated 无 sub_tags = total-with_subtags）；`unclassified/classified/with_subtags/total_artists` 等保持。`POST /api/classify/run {"mode":"missing_subtags"}` 只选插画师且无 sub_tags，只更新 `sub_tags` + `classification/classified_by/at`，不改 `main_tag/category/categories`；`unclassified` 模式只处理未分类；`ids` 模式按 ids/limit；非法 mode→400 `invalid_mode`、空 ids→400 `invalid_ids`、运行中→409；不自动全量运行；人工可改。
- **独立验收**：`backend-classify-smoke`（API 接线/缺参/非法 mode/不存在 mode/409/状态结构/categories 新字段等 5 项）通过，不启动真实 DSH、不写真实分类；`ui-desktop-subcats-dsh` 2 项通过（切“插画师”→`#artistSubpanel` 可见、`.av-subchip` loaded；DSH box/主按钮含未分类数/状态 idle hidden/note；**补标按钮严格按隔离 `/api/categories.missing_subtags` 动态值**：>0 存在且未禁用、文案含“自动补标”、title 含“sub_tags”；=0 不显示；不依赖未分类清零）；静态 subcats.js 检查通过。`test_subcategories.py` **547/0**；`test_dsh_classify.py` **16 OK**。截图 `nr-18-subcats-dsh-1440.png`（隔离：左栏 chips + DSH 卡片；本机 06:33 快照该隔离副本缺 `sub_tags` 的插画师数=14，动态）；subcat-qa 在 `app/screenshots/subcats/` 另有深测与最终报告（真实 DSH 运行/取消/补标等，以 subcat-qa 结论为准）。
- **真实 8788**：Lead 06:42 已切换新后端 PID 36060；06:43 只读 smoke 验证 `/api/categories` 200（total 243 / unclassified 218 / missing_subtags 14 / no_subtags 243 / with_subtags 0）、`/api/classify/status` 200（ok/running:false/processed 0）、`/api/crawler-auth/login` 200 idle 等（详见 §2/§3）；写入/契约验收仍用隔离副本（clone 后新 server 进程加载新代码）。未由我重启、未写真实 data。**真实 DSH 全量分类/真实分类写入未由我执行，属未覆盖项。**

### L. 软件内登录 Cookie 接入（最新）
- 见 E：`app/crawler_login.py` + `/api/crawler-auth/login*` 路由契约（following-backend 06:29 最终版）：GET 扁平 `{ok,running,platform,status,message,error,started_at,updated_at,finished_at}`，status 取值 idle/starting/waiting/saving/cancelling/success/error/cancelled/timeout/closed；终态 error/cancelled/timeout/closed 的 `ok=false`；POST 启动 → 200 `{ok:true,message,login}` 或 400 `invalid_platform`/409 `login_busy`/503 `crawler_login_unavailable`；cancel → 200 `{ok:true,message,login}`（运行中 status=cancelling/running true，无会话 200 “当前没有正在运行的登录会话。”）；未知子路径 404、非允许方法 405（Allow 头）；`GET/POST /api/crawler-auth` 保持。真实 Edge 可见窗口、用户手动登录/2FA；Pixiv 需 PHPSESSID 且 login_ever 或带 Cookie `/ajax/user/extra` 确认（匿名 PHPSESSID 不算）、Twitter 需 auth_token+ct0、微博需 weibo/weibo.cn 域 SUB；失败/取消/超时/关窗/保存失败不写；成功写当前实例 `data_dir/crawler_auth.json`（隔离为 clone），不泄漏 cookie 值。
- **测试**：`test_crawler_login.py` 833/0；`verify_new_requirements` UI 设置 Cookie 卡隔离 API 检查通过；app-ui 06:34 报告 mock 实测 404/成功/取消/409/503，截图 `app/screenshots/new-requirements/ui-settings-cookie-login-*`。说明：旧 69/69 快照已被本验收 75/75 替代；app-ui 建议补的最新折叠态/登录等待层 mock 断言未由我全部纳入（该部分以 app-ui 的 mock 测试截图与 `test_crawler_login` 后端状态机为主要证据）；**真实 8788 新后端只读 smoke（06:43）：`GET /api/crawler-auth/login` 200 扁平 idle、`GET /api/crawler-auth` 200 `{ok:true,platforms:{},updated_at:""}`（未保存 cookie）；真实登录窗口/保存流程未由我执行**。

### M. 扩展 popup 宽度修复
- Lead 04:xx 已修复；以 `extension/popup.css`（当前落盘）与 `test_extension_adapters.py` 22/0（含 popup 商务风/状态/宽度相关断言）为准。**通过（引用扩展测试；真实账号采集未覆盖）。**

### N. 数据/文档与快照口径
- `data/raw/pixiv_profiles.json` 计数校验已在 `check_data.py` 修正（06:34 ALL OK）；README 与手册改为动态快照：`06:34 curated 243 / works 1211 / inbox 679（new 448）/ 爬虫 3 位 / Eagle state 0 夹`；所有旧 227/215/145/856/4 夹等均标历史或时间点；不再写死旧 27/155 或 199。
- README 新增/更新：二级分类/DSH、刷新抓取失败、最新快照、测试命令/结果、`data/raw` 修正、已知边界（DSH 耗时/模型消耗、登录窗口、Cookies 明文、旧 `#/gallery` 已移除等）；`docs/following.md` 新增“刷新抓取失败”节、最新三栏布局、二级分类/DSH §7.2、登录 Cookie 当前 DOM/流程、隔离与未覆盖声明；本报告为新需求独立验收记录。**完成。**

## 5. 已知限制与未覆盖（诚实声明）

1. **真实社交登录采集（Chrome 扩展在真实登录页的采集）**：自动化只在 stub 站点/fixtures + 真实 Chromium 加载未打包扩展；不使用真实 Pixiv/Twitter/微博/小米/小红书账号，不绕过登录/验证码/风控。真实关注页采集需用户在 Chrome 手动操作/Lead 冒烟。
2. **软件内登录 Cookie 的真实登录→保存（07:16 校准：用户已实操成功）**：自动化不输入账号/2FA/验证码；只验证 fake Playwright 状态机、真实 Edge live launch→cancel、UI mock/隔离配置。**交付时用户已实际在真实桌面浏览器窗口完成登录并成功保存**：`data/crawler_auth.json` 真实存在（3,256 B，mtime 06:46:06）；`GET /api/crawler-auth` 返回 Pixiv configured true / updated_at 06:44:42、Twitter configured true / updated_at 06:46:06、Weibo configured false；`GET /api/crawler-auth/login`：ok true、running false、platform twitter、status **success**、message「Twitter / X 登录成功，Cookie 已保存（仅存于本机）。」、started 06:44:51、finished 06:46:06；设置页显示“已配置”；`/api/settings` safe_mode=false（07:16:44 只读）。**仍不虚报**：Weibo 未配置/未验证；**R18 实际受限作品抓取未离线验证**；扩展真实关注页登录采集未冒烟。
3. **真实平台预览更新/头像下载**：关注预览/头像在验收用 fixture 注入/本机 monkeypatch；未真实访问外网拉取（真实外网由用户操作时进行）；失败会保留并可重试（真实失败→恢复 UI 为 Lead 探针）。
4. **真实 Eagle 写入**：只读真实列表（856 夹），绑定/解绑/复用/搜索/stale 全在隔离 mock/clone；没有创建/移动/删除真实 Eagle 文件夹或真实 state 绑定；“立即同步 Eagle”未点击；真实 Eagle 不可用时只验证 mock 503/bad_json 行为。真实 Eagle 列表数量动态。
5. **真实 DSH 全量分类/补标任务（07:16 时点：首次全量 partial + 并发覆盖 10 位；07:25 复核：10 位已重跑找回、补标重跑 15/15，最终 210 位均有 sub_tags）**：用户 06:45–07:09 在真实数据上跑全量自动分类 run `20261219-064517-a6ea58`（mode unclassified，入口快照 218 位）：runner `result.json` state **done**，processed 217、**written 195**、unclassified_kept 22、failed 0、skipped 1（`pixiv_22334948` 可乐米mi，被并发改为插画师+crawler_targets，未覆盖）、attempts 全 1、images_checked 383、read_failures 0；证据 `data/logs/_dsh_real_run_stdout.txt`（末行 RC=0）、`data/logs/dsh_classify_runs/20261219-064517-a6ea58/`（20 份该 run `.bak-dsh-*`）。**并发覆盖**：用户 bulk import 运行期间以旧快照整文件写入 curated，覆盖了批次 13 的 10 位 DSH 写回；当前持久 `classified_by=="dsh"` 仅 185 位（07:15:21 逐 id 核对 10 位均为未分类，`classified_by/sub_tags/crawler_targets` 为空）：`pixiv_77234919,pixiv_11945252,pixiv_11512980,pixiv_17004139,pixiv_9662157,pixiv_73117898,pixiv_31257579,pixiv_11440557,pixiv_69328034,pixiv_15408136`；218 = 185 持久 + 10 丢失 + 22 保留未分类 + 1 冲突。**不要写成全量完美完成**；恢复建议：先完成导入/抓取再点 DSH，丢失的 10 位与新近未分类再点「用 DSH 自动分类未分类画师」即可补；并发写 curated 会丢写回需重跑。真实补标 run `20261219-071202-7f3385`（mode missing_subtags，total 15）07:12:02 启动、07:12:41 被用户/Lead 因 bulk import 活跃取消：state cancelled、processed 0、written 0、failed 0、skipped 0、attempts 0，无写入。**真实补标未完成**。隔离/单测（`test_dsh_classify` 16、`test_subcategories` 547、subcat-qa 深测）与 pilot 16/16 仍有效，但不能替代/混淆真实结果；证据目录 `data/logs/dsh_classify_runs/`。 **07:25 最终复核**：`20261219-071915-8bbf85`（ids 10/10 written）已找回上述 10 位（现均插画师+dsh+sub_tags）；`20261219-072051-a06298`（missing_subtags 15/15 written，07:24:06 done）补标成功；07:24:44 `/api/categories` 为 461 / 未分类 251 / 插画师 210 / with_subtags 210 / missing_subtags 0，`/api/classify/status` done；首次全量 195 written 中的 10 位被并发覆盖是历史缺陷与教训，但当前已恢复，不写成“当前丢失/未完成”。详见 §5.2。
6. **真实数据动态**：用户在验收期间持续修改（收件箱 215→679、curated 227→243、crawler 4→0→3、Eagle 4 夹→0、raw 计数漂移）；报告数字为时间点观察，不能用作固定基线；`check_data` 的 warnings 是待办，不是失败。
7. **旧脚本/旧基线**：`tools/final_verify.py` 161/166 断言基于 27/155/85 旧数据、旧画廊/旧侧栏/旧头像封面格，当前不可重跑也不可当作通过；未弱化/未删旧断言（未改动该文件），其结果只作历史。`tools/verify_following.py` 1218/1218 是旧 UI 历史结果；新 UI 验收用本脚本。`tools/verify_eagle.py` 旧 4 位/145 PASS 历史，在 06:33 state 0 夹时不可期待旧结果（未重跑旧 verify_eagle）。
8. **`test_launcher.py` 不存在**：Lead 提到 `test_launcher 28`，当前 `tools/` 无该文件（可能指 exe-builder 侧脚本）；本验收未跑；exe 只做存在/大小/`--check`/隔离根/脚本静态与 exe-builder 记录，不验证真实开机自启注册、Windows SmartScreen/签名/杀软拦截或真实桌面双击。
9. **耗时/资源限制**：未做 14 天/1GB 长时间浸泡、真实大量关注/大目录压力；DSH 全量耗时为分钟级可能；真实站点并发/风控不保证；测试循环应低频。
10. **UI 登录 mock 扩展断言**：app-ui 06:34 新增的折叠态/等待层/取消终态文案等 mock 自查在 app-ui 截图/说明中，本脚本尚未逐项纳入（时间盒原因），不把 app-ui 的 mock 通过数计为我方独立通过；我方独立通过的是全量 204 中本脚本实际断言。

### 5.1 交付校准：07:14–07:16 只读快照（真实使用，不计入 204 隔离通过；**07:25 恢复已完成，最新状态见 §5.2**）

> 本节为 07:16 追加；只读 HTTP GET / 文件与日志，未写真实 `data/`、未写真实 Eagle、未重启 8788/桌面进程、未触发登录/分类/爬取/同步。用户 06:44–07:13 持续操作，数字均为时间点观察。

- **07:16:44 最终只读快照（动态）**：`/api/health` ok PID **36060**；`/api/stats` **460 位 / 1579 件**（Pixiv 459 + 小红书 1，07:14:26 曾 447/1543，07:15:21 曾 453）；`/api/categories` total **460** / 未分类 **260** / 已分类 **200**（均插画师）/ with_subtags **185** / no_subtags **275** / missing_subtags **15**（07:14:26：447/247/200/185/262/15；07:15:21：453/253/200/185/268/15；`missing_subtags` 是插画师中无 sub_tags 的候选数，故稳定在 15）；`/api/following` **679** / new **220** / archived **459** / failed **179**（updated_at 07:16:44；07:14:26 为 679/233/446/175，07:15:21 为 679/227/452/176；全为 pixiv，其他平台 0）；`/api/crawler` **1 位 / 154 件**（`pixiv_22334948 可乐米mi`、counts.works 154；07:14:50 已为 154，Lead 07:14 消息中的 33 是更早时刻）；`/api/eagle/folders` available true、**859 夹**、root_exists true、root `MXTHW8G7OPUXW` 画师收集器、**linked_count 2**；`data/eagle_state.json` folders 2（`MXTL0UGKE5XPQ`「插画师/可乐米mi」、`LUWCJCE319PKU`「按作者分类/主要参考/砂锅鱼头」）、items_imported 154、status **error**（failed 5、expected_items 231，是含 5 个失败项的同步汇总，`failures` 记录在 state；不是全成功）；`data/curated/artists.json` mtime 07:16:28 共 **460** 位、`classified_by=="dsh"` **185**（全部插画师、均有 sub_tags）、`.bak-dsh-*` 21 份（20 来自全量 run、1 来自取消的补标 run）；`data/crawler_state.json` mtime 07:09:14、`data/crawler_auth.json` 3,256 B mtime 06:46:06；`/api/settings` enabled:false, sync_eagle:false, safe_mode:false, sources:[]。
- **真实登录（用户实操，成功）**：`/api/crawler-auth` updated_at 06:46:06，pixiv configured true updated_at 06:44:42、twitter configured true updated_at 06:46:06、weibo configured false；`/api/crawler-auth/login`：ok true、running false、platform twitter、status **success**、message「Twitter / X 登录成功，Cookie 已保存（仅存于本机）。」、started 06:44:51、updated/finished 06:46:06；文件存在（不读取/不展示明文）。→ 真实软件内登录→保存已由用户验证；**R18 实际抓取仍未离线验证**；Weibo 未配置。
- **真实 DSH 全量（用户点击）**：`data/logs/dsh_classify_runs/20261219-064517-a6ea58/result.json`：state done、mode unclassified、total 218、processed 217、written 195、unclassified_kept 22、failed 0、skipped 1、attempts 1、images_checked 383、read_failures 0、skipped_ids `["pixiv_22334948"]`、started 06:45:17、finished 07:09:21、elapsed_seconds 1443.4；`data/logs/_dsh_real_run_stdout.txt` 末行 `RC=0`；同 run 备份 20 份。**并发覆盖**：持久仅 185 位 `classified_by=dsh`；10 个丢失 id 见已知限制 §5 第 5 条；冲突 `pixiv_22334948` 已为插画师且带 `crawler_targets`（非 DSH 写入，未覆盖）。原 218 = 185 持久 + 10 丢失 + 22 保留 + 1 冲突。**结论：runner 写入 195 但被并发覆盖 10，最终持久 185；不要表述为全量完美完成；先完成导入再点 DSH，丢失位重新点自动分类可补。**
- **真实 missing_subtags 补标**：`data/logs/dsh_classify_runs/20261219-071202-7f3385/result.json`：state cancelled、mode missing_subtags、total 15、processed 0、written 0、failed 0、skipped 0、attempts 0、images_checked 23、started 07:12:02、finished 07:12:41；`/api/classify/status` 07:16:44 显示同一 run（cancelled、running false、total 15、processed 0、written 0）与 `.bak-dsh-20261219-071202`；**真实补标未完成、无写入**。pilot/隔离由 subcat-qa 报告；`docs/subcategories-verification.md` 截至 07:16 未落盘，不预引用其数字。
- **Lead 真实只读 UI smoke（约 06:56–07:14，1440×900）**：`#/artists` 当时动态 280 卡，左栏点“插画师”展开 `#artistSubpanel`（内容题材/画风 chips+counts）；`#avDshClassifyBtn` 运行中禁用、文案“DSH 分类中…”；`#avDshClassifyMissingBtn`“自动补标次分类（15）”；状态行“已处理 95/218 · 失败 0 · 跳过 1 / 当前：ごまぴよ / 停止”，无 pageerror；`#/following` 679 行、失败按钮当时“刷新抓取失败 25”；`#/settings` Cookie 卡三行、Pixiv/Twitter 已配置；`#/home` 6 卡；抽屉三栏宽度 [432, 596, 363]、代表作在左栏、Eagle/操作在右栏。截图 `data/logs/_lead_dsh_live.png` 只读复制到 `app/screenshots/new-requirements-qa/_lead_real_dsh_live_0656.png`。这些是当时真实界面观察，不是隔离夹具；数字随用户操作变化。
- **报告落盘状态（07:16）**：`docs/new-features-qa.md`、`docs/subcategories-verification.md` 尚未出现在 `docs/`；README 测试表未引用 new-features-qa 通过数/subcat-qa 最终报告（Lead 汇总的 pilot 16/16、`verify_subcats` 等仅线索，正式待其报告）。`docs/following-verification.md` 为旧版独立验收（01:03–01:27），已加交付校准注记。代表/pilot 隔离验收数字（204/204、547/0、16 OK 等）为 06:25–06:41 的 docs-qa 复跑结果，与真实使用结果分开陈述。

### 5.2 07:25 最终交付复核：恢复运行完成（只读；晚于 §5.1 的 07:16 快照）

> 本节由 docs-qa 于 07:24:44–07:25 只读 HTTP GET、`result.json` 与 curated 文件复核；未写真实 `data/`/Eagle、未重启 8788/桌面、未触发任何任务。用户 07:19–07:24 在真实界面又跑了恢复任务，**§5.1 的“185 位/补标未完成”为 07:16 时点历史，不再是最新状态**；首次运行的并发覆盖仍如实保留为历史缺陷。

- **恢复运行 A（`mode:"ids"` 找回 10 位）**：`data/logs/dsh_classify_runs/20261219-071915-8bbf85/result.json`（mtime 07:20:08）：state **done**、mode ids、total 10、processed 10、**written 10**、unclassified_kept 0、failed 0、skipped 0、images_checked 20、read_failures 0、attempts 1、elapsed_seconds 53.1、started 07:19:15、finished 07:20:08、message「已完成：已处理 10/10 位，写回 10 位，保留未分类 0 位，失败 0 位，跳过 0 位。」；`results` 10 位全 ok，ids：`pixiv_77234919`、`pixiv_11945252`、`pixiv_11512980`、`pixiv_17004139`、`pixiv_9662157`、`pixiv_73117898`、`pixiv_31257579`、`pixiv_11440557`、`pixiv_69328034`、`pixiv_15408136`（正是 §5.1 所列 10 个丢失 id）。07:25 逐 id 只读 `curated`：10 位均 `main_tag:"插画师"`、`classified_by:"dsh"`、有 `sub_tags`（已找回）。
- **恢复运行 B（`mode:"missing_subtags"` 补标 15 位）**：`.../20261219-072051-a06298/result.json`（mtime 07:24:06）：state **done**、mode missing_subtags、total 15、processed 15、**written 15**、unclassified_kept 0、failed 0、skipped 0、conflicts []、skipped_ids []、images_checked 29、read_failures 0、attempts 1、elapsed_seconds 194.6、started 07:20:51、finished 07:24:06、message「已完成：已处理 15/15 位，写回 15 位，保留未分类 0 位，失败 0 位，跳过 0 位。」；`results` 15 位全 ok：`pixiv_31874437`、`pixiv_43955344`、`pixiv_9155411`、`pixiv_59250885`、`pixiv_56048156`、`xhs_65c3bf18000000001101456c`（天乐）、`pixiv_126793148`、`pixiv_29267950`、`pixiv_22217394`、`pixiv_76128603`、`pixiv_71611452`、`pixiv_80347857`、`pixiv_9447971`、`pixiv_30560039`、`pixiv_22334948`（可乐米mi）。`/api/classify/status`（07:25）显示同 run、`state:"done"`、`running:false`、`written:15`、`failed:0`；`/api/categories` 07:24:44：`missing_subtags:0`、`no_subtags:251`、`with_subtags:210`、`classified:210`、`unclassified:251`、`total_artists:461`。
- **07:25 最终只读快照（动态）**：`/api/health` PID 36060 ok（version 1.0.0）；`/api/stats.stats` 461 位 / 1734 件（pixiv 460 + 小红书 1；generated 07:24:27）；`curated` 461 位（mtime 07:24:27）：未分类 251、插画师 210、`classified_by=dsh` 210、有 sub_tags 210；`/api/following`（updated 07:24:58）：679 / new 219 / archived 460 / failed 153，`following_inbox.json` mtime 07:25:19；`/api/crawler` 1 位 / 154 件（pixiv_22334948 可乐米mi）；`/api/eagle/folders` 859 夹 / linked 2 / root `MXTHW8G7OPUXW`；auth 与 login 未变（Pixiv 06:44:42、Twitter 06:46:06、Weibo false；login success/twitter、finished 06:46:06）；`.bak-dsh-*` 26 份（07:16 时 21 份，随后续运行增加）。`data/curated/artists.json` 只读统计 `classified_by=="dsh"` 共 **210**（185 + ids 找回 10 + 补标 15）。
- **口径**：最终状态是“**首次全量 195 written 中有 10 位被并发导入覆盖（07:16 持久 185），随后用户用 ids 重跑 10/10 找回、补标重跑 15/15 成功；07:25 共 210 位插画师均有 sub_tags、missing_subtags 0**”。首次全量不能写成完美完成；并发覆盖真实存在且是应保留的教训（先完成导入/抓取再点 DSH、运行中勿同时写 curated）；但当前已非丢失/未完成。R18 实际受限抓取、扩展真实关注页采集仍未验证；真实社交登录仅由用户实操验证 Pixiv/Twitter；Weibo 未配置。
- **报告落盘**：`docs/new-features-qa.md`、`docs/subcategories-verification.md` 07:25 仍未出现，不预引用其数字；`docs/artist-sort-verification.md`、`docs/nav-verification.md` 为其他成员落盘。`README.md`/`docs/following.md`/本报告/`docs/following-verification.md` 于 07:19–07:28 更新；docs-qa 未写真实 data/Eagle、未重启/触发任务。

## 6. 截图清单（`app/screenshots/new-requirements-qa/`，均为隔离副本，非真实馆藏）

**桌面 1440×1000（18 张）**：`nr-01-home-1440.png`、`nr-02-home-lightbox-1440.png`、`nr-03-artists-cover-avatar-1440.png`、`nr-04-drawer-three-cols-1440.png`、`nr-05-drawer-lightbox-1440.png`、`nr-06-drawer-crawler-viewer-1440.png`、`nr-07-crawler-list-1440.png`、`nr-08-settings-cookie-1440.png`、`nr-09-settings-extension-1440.png`、`nr-10-following-list-1440.png`、`nr-11-following-xhs-filter-1440.png`、`nr-12-following-open-artist-1440.png`、`nr-13-eagle-real-modal-1440.png`、`nr-14-eagle-mock-picked-1440.png`、`nr-15-eagle-mock-stale-1440.png`、`nr-16-eagle-mock-search-1440.png`、`nr-17-eagle-mock-rebind-picked-1440.png`、`nr-18-subcats-dsh-1440.png`（本轮新增：二级分类左栏面板 + DSH 自动分类/补标按钮只读）。

**移动 390×844（5 张）**：`nr-m1-home-390x844.png`、`nr-m2-artists-390x844.png`、`nr-m3-drawer-390x844.png`、`nr-m4-following-390x844.png`、`nr-m5-settings-390x844.png`。

- 其它证据：`app/screenshots/subcats/`（subcat-qa 的 DSH 运行/取消/补标等隔离截图）、`app/screenshots/new-requirements/ui-settings-cookie-login-*`（app-ui 登录 mock 截图）、`app/screenshots/following-docs/`（旧 UI 时代关注功能隔离截图，仅历史对照）、`app/screenshots/final/`（01:24 历史基线）。
- `_probe_*.png`、`_ui_server.log` 为探针/运行日志，不是交付截图。

## 7. 遗留 / 待定

- 真实冒烟状态（07:25 最终只读）：**软件内登录→保存已由用户实操成功**（Pixiv 06:44:42 / Twitter 06:46:06，见 §5.1）；**真实 DSH 已跑并已恢复**：首次全量 195 written 但 10 位被并发导入覆盖（07:16 时持久 185，历史缺陷），用户 07:19–07:20 `ids` 重跑 10/10 找回；首次补标 07:12 被取消无写入，用户 07:20:51–07:24:06 重跑 15/15 成功；**07:25 最终 461 位 / 未分类 251 / 插画师 210（均带 sub_tags）/ missing_subtags 0 / following 679（new 219、archived 460、failed 153）/ 爬虫 1 位 154 件 / Eagle 859 夹 linked 2**；**R18 实际抓取仍未离线验证**；Weibo 未配置。仍需用户/Lead：各社交平台真实登录态下的扩展关注采集与预览更新、R18 实际受限抓取、Weibo 登录、真实 Eagle 写入、真实失败-恢复长时观察；真实长时 14 天/1GB 未做。
- `test_launcher.py`（Lead 提及 28 项）：如为 exe-builder 侧新增，待落盘后引用其日志；当前不计入。
- 旧 `final_verify.py`（161 项历史）未在新数据/新 UI 上重跑；`verify_following.py` 旧 UI 断言未重跑；`verify_eagle.py` 旧 4 位/145 基线不重跑。
- 软件内登录 UI 最新 mock（app-ui 06:34 列的折叠态/等待层/终态等）未全部纳入本脚本；以 app-ui mock 截图/说明与 `test_crawler_login.py` 833/0 为证据。
- 真实数据继续变化；最终以实时 API/页面为准，`README.md` 与 `docs/following.md` 已用动态口径。本报告首轮由 docs-qa 于 06:41 收尾，07:16 按 Lead 07:14 只读复核校准交付状态（未重跑隔离验收）。
