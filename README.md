# 画师收集器 · 本地画师档案库（Qt 原生桌面版）

> **2026-12-20 21:19 更新**：**托盘驻留 + 右键退出 + 卡顿看门狗**。关闭主窗口不再退出，而是隐藏到系统托盘（首次提示一次）；单击/双击托盘图标或右键「显示主窗口」恢复；右键「退出画师收集器」会先关闭窗口再调用本机 `POST /api/app/shutdown` 停掉后端（需确认头 `X-Artist-Collector: shutdown`，普通本机请求返回 403）。`tools/test_qt_tray.py` **13/0**、关闭/恢复/退出探针通过（不会关闭真实后端）。另为“点击前台图片卡死”加**主线程卡顿看门狗**：主线程超过 10 秒无响应会把线程栈写入 `data/logs/qt_hang.log`（`ARTIST_DISABLE_WATCHDOG=1` 可关闭；`ARTIST_DISABLE_TRAY=1` 可退回关窗即退出）。当前版本在 Windows 与 offscreen 探针中点击「Arknights / 雨と露」均正常打开查看器，**尚未复现卡死**；若再遇到请把 `data/logs/qt_hang.log` 发给开发者（或告诉我已出现），即可定位阻塞栈。详见 **§14.12**。当前运行态：Qt / 后端 PID 随重开变化（以 `/api/health` 为准）。  
> **2026-12-20 21:58 补充**：Eagle 历史条目里 `>`、`|` 等 Windows 非法字符同样会导致「找不到文件」；已修复 `可乐米mi` 画廊 2 件（`初月 suki ＞w＜~~`、`【约稿展示】捉住｜ ᐕ)⁾⁾`），并扫描 `画师收集器` 根目录 12 个文件夹 / 445 件，其余 0 处名称不符。详见 **§14.14**。  
> **2026-12-20 19:05 更新（最新）**：**空闲节能与采集桥开关**——扩展 `bridge.js` 原先固定每 8 秒心跳、每 1.2 秒查询一次任务；现在空闲时心跳降到 **25 秒**、Cookie 每 **3 分钟**刷新一次，任务轮询从 **1.5 秒逐步退避到 8 秒**，有任务时立即切回 700ms；扩展弹窗新增「**Chrome 登录态采集桥**」开关，关闭后停止后台心跳/轮询/Cookie 同步并显示「已暂停」，重新打开立即恢复。新增 `tools/test_bridge_idle.py`（真实 Chromium 扩展 + 本地 stub）**13/0**：空闲 13 秒 1 次轮询、关闭后 6 秒 0 请求、重开后立即恢复。**新代码已打包进 `dist/artist-collector-extension-1.2.0.zip`；当前已打开的 Chrome 需在 `chrome://extensions` 对「画师收集器 · 关注采集」点一次刷新图标才会生效**（旧进程仍按 8 秒心跳，未自动重载）；说明见 §13.1/§13.6 与 §14.10。  
> **2026-12-20 18:13 更新（最新）**：**作品画廊相册堆叠补到 Eagle 画廊**——此前只有“爬虫作品”视图按作品相册折叠，详情默认展示的 Eagle 画廊是平铺的。新增 `annotate_eagle_gallery`：复用爬虫作品的相册字段、合并“Eagle 条目已被清理但本地缓存仍在”的页面、把 Eagle 原生多图项目按作品 URL 归组，并按实际存在的页面数校正徽标（如 Novelance `57608263` 由 10 校正为 9）。真实数据 Novelance：Eagle 画廊 151 项（含 23 张本地缓存页），折叠为 82 张可见卡片、21 个多图相册；Eagle 新媒体 151/151、本地缓存 31/31 均可读；`test_eagle_album_gallery.py` 4/4、`test_album_fields.py` 18/18、`test_qt_eagle_gallery.py` 189/0、`test_qt_detail_ui_fixes.py` 556/0。另修复窄窗（<720px）详情头部两列横向溢出：改为纵向堆叠。后端 PID **1732**、Qt 窗口 pythonw PID **23856**（用户 18:13:59 重新打开，已加载新代码）。详见文末 **§14.9**。  
> **2026-12-20 17:55 更新（最新）**：**Eagle 画廊“找不到文件”已处理**——新增本地缓存兜底（Eagle 媒体缺失时自动按画师缓存补回）与详情中栏「重新下载缺失图」按钮 / `POST /api/artists/<id>/redownload-missing`（Pixiv 可按页面重新下载原图，其它平台先走本地缓存）。实测真实数据：Novelance 128/128、BORI DONGJA 19/19 媒体均恢复为 HTTP 200；`test_qt_detail_ui_fixes.py` 556/0。当前运行态：后端 PID **12728**、Qt 窗口 PID **41092**（17:52 重启加载按钮）。详见 **§14.8**。  

> **2026-12-20 16:10 更新（最新）**：**Pixiv 全量分页已修复**——此前只取作品页第一页（Novelance 48 件）；现先读登录态 `/ajax/user/<uid>/profile/all` 拿全部作品 ID，再逐条取详情/多页，并支持 `known_ids` 预过滤。实测 Novelance 由 86 件补全为 **107 件（67 个基础作品，补回 19 件 2015–2016 旧作）**，再次增量更新 0 下载。另修复：Eagle `get_items_by_ids` 批量 `ids` 查询漏掉长 ID 导致 21 条“已尝试从回收站恢复”误报（改用逐条 `{"id":...}` 兜底，`eagle_sync` 实跑 **292 件已存在、0 失败**）；本地缓存 + 自动补入库、增量更新（含定时）、Eagle 重复/空壳自愈均已实测。详见 **§14.7**；§13.5 的“尚未验证”为 01:00 时点记录。

> **Round 31 收尾终版（2026-12-19 23:12 更新；独立 QA 报告沿用 round31 编号，22:35 后新增项以 Round 32 记）**：本轮在 Round 31 基础上完成收尾：**首页封面改为按自然宽高比的瀑布流**（`MOSAIC_MAX_ROWS=3`；尺寸缺失/旧数据回退六格；不再把“最多 6 格”当默认版式）、**收藏夹分隔条可拖动拉伸**（默认 252px、220–420px、≤页宽 35%，双击复位，`artists/railWidth` 记忆）、**收藏夹目录颜色最终落盘**（目录右键指定/清除、行着色，`folder.color` GET/PATCH；画师卡颜色入口/色条已移除）、**详情中栏优先直读 Eagle 画廊**（`eagle_works`，相册按 `(source, album_id)` 折叠、来源切换、缺省回退爬虫作品/代表作）+ **大师评级 `is_master` 标记与筛选**、**960 抓取时自动展开底部并保留上浮进度条**、**爬虫默认直传 Eagle**（先关联 Eagle 文件夹；不落本地镜像，失败保留旧作品）、**全站爬虫共享 2.0s 最小间隔/串行**、**X 资料关联链接只读聚合（`linked_accounts`，不自动合并/抓取其他平台）**、**代表作预览体积压缩**（3281 文件，3225 压缩/56 跳过，8.93GB→1.82GB，-79.68%）。**验收**：QA 独立终版矩阵 **586 PASS / 0 FAIL**（A/B 76、D 192、E 50、G 112、H 49；Round 32 后端 20、Eagle 只读 12、大师 UI 16、拼图 59；22:59 前最后复跑，三处中途失败均已修复，无未解决 P0/P1、1 条 P3 观察）；独立报告 `data/logs/qa_round31.md`（23:03:36 落盘，22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`），证据 28 文件在 `app/screenshots/qt/round31-qa/`；`docs/qt-requirements-audit.md` 17:35:46 旧版仍是 Round 28 历史，未同步本轮。 QA 最终报告见 `data/logs/qa_round31.md`、§10“Round 31 收尾终版测试”与 [`docs/qt-verification.md`](docs/qt-verification.md) §15；QA 报告不改。**真实边界**：本轮真实 Eagle 唯一写入是 Lead 22:11 前在真实界面为「可乐米mi」绑定 Eagle 文件夹，属用户主动操作；真实只读 8788 全程未由 docs-qa 写入，真实目录颜色 PATCH/收藏夹删除/重新抓取/外部抓取/登录/同步未由 docs-qa 执行。22:41 起用户转来 Pixiv 过度访问提醒后停止真实 Pixiv 抓取；未再由 QA/Lead 发起真实 Pixiv 抓取。
>
> **最终运行态（交付终版；Lead 23:10 确认、docs-qa 23:10 只读核对）**：真实 8788 `/api/health` → `ok=true`、PID **21800**（pythonw，23:07:43 启动，加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停），scheduler alive（last_tick 23:10:50），artists **709**（真实数据由用户继续实时写入，709 及计数可能继续增加）。22:41 历史时点快照：stats **709 位 / 3,708 件**（pixiv 679 + twitter 29 + xiaohongshu 1；主分类 插画师 679 / 游戏·资讯 1 / 未分类 29）；`/api/following` **3,184**（待采集 **2,476** / 已入档 **708** / 抓取失败 **78**）；`/api/folders` **39** 个节点（39/39 带 `color`，8 个设色），数据动态、仅作参考（详见 §8）。**最终 Qt 为 pythonw PID 6612**（23:08:56 由 `画师收集器.exe` 启动；`MainWindowTitle`「画师收集器」、Responding True；`data/logs/desktop.log` 23:08:56–57 记录 `reuse backend pid=21800`、`opening Qt window`；Lead 已抓 live 截图 `app/screenshots/qt/final_desktop_live.png`，23:09:44，3,350,062 B）。**这是交付的最终 PID，不再重启（除非发现阻断问题）**；此前 22:41–22:50 的 PID 1452 / Qt 39164 / 22:43:32 关闭及后续用户重启仅为历史时点。**边界**：真实网络登录、真实平台抓取/限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败；最终原生窗口由 Lead 截图确认、docs-qa 仅只读核对 health/进程，未进行真实交互点击或截图。
> **交付时运行态（Lead 23:22 复核；PID 随时间点变化）**：最终后端仍为 **PID 21800**（23:07:43 启动；23:22 `/api/health` ok、artists 709，用户数据仍可增长）。Qt 窗口 **PID 6612**（23:08:56 启动）已被用户于 **23:16:41** 正常关闭（`desktop.log` `qt window closed rc=0`）；**23:16:43 已重新打开当前 Qt 窗口为 `pythonw` PID 30304**（`MainWindowTitle`「画师收集器」、Responding True、23:22 复核；`desktop.log` 23:16:43–44 记录 `reuse backend pid=21800` / `opening Qt window`）。用户可随时关闭/重开窗口（每次重开 Qt PID 会变，后端 PID 21800 复用）；旧 PID 6612 不再视为当前窗口。

> **Round 31 阶段记录（历史草稿；2026-12-19 19:00 后用户反馈，已被顶部 Round 31 收尾终版取代）**：本轮继续只改 **Qt 原生桌面 + 后端/爬虫工具**，旧网页仅作历史参考。用户新增要求与在盘改动：① 主窗**画师详情改右侧可拖动分栏**（可收起、头部横向信息、代表作移到中栏并在有爬虫作品后隐藏、底部「爬虫与图片管理」可折叠）；② **查看器居中面板**、左上+右上双关闭、黑区关闭、左右两侧中部悬浮箭头（旧底部上/下一张按钮移除）；③ 首页卡片封面优先爬虫最新 **最多 6 张不同作品**（`cover_works`），新增封面大小 70–150% 滑条、多选拖动、右键重新抓取、收藏夹右键删除（**4 个内置根**保护、子夹画师迁移父夹保留档案）、图标对齐、「包含子文件夹收藏」记忆；**20:19 用户修正颜色归属：颜色加在左侧收藏夹目录树——目录右键「指定颜色」+ 目录行着色（`folder.color`，cate-backend/app-ui 落盘与终验中）；此前中间态的画师卡右键 8 色/卡片色条已废弃移除（`artists.color` 仅保留后端字段、不显示）**；④ 关注页新增**「待采集 · 未入档」快捷分段**与「更新预览与信息」批量自动入档/移出，小红书/仅头像不支持时给出说明；⑤ 下拉/滑条滚轮防误触。**详细源码对照、证据/边界与待核项见 [`docs/round31-notes.md`](docs/round31-notes.md)；验收见 [`docs/qt-verification.md`](docs/qt-verification.md) Round 31 章与 [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md)。当前 QA Round 31 最终报告尚未落盘，不把历史 Round 28 的 95/95 当作本轮结论；独立回归 33 套中 23 套 rc=0、10 套 rc!=0（详见 §10/§11 与 `data/logs/_regression_round31_report.md`）；真实写（真实 Eagle/同步/外网抓取/登录）未由 docs-qa 执行，真实 8788 仅只读。** 下文 17:10/14:55/12:10 等章节均为历史，保留用于追溯；实时以 `GET /api/health`、`/api/stats`、`/api/following` 为准。

> **Round 31 阶段进程（历史；docs-qa 2026-12-19 21:23 只读快照）**：真实 8788 `/api/health` → `ok=true`、PID **6520**、version 1.0.0、scheduler alive（last_tick 21:23:03）；`/api/stats` facets total **680** 位 / total_works **3,666** 件（平台 pixiv 679 + 小红书 1；主分类 插画师 482 / 游戏·资讯 1 / 未分类 197）；`/api/following` **679**（待采集 0 / 已入档 679 / 抓取失败 58，updated 21:20:33）；`/api/folders` 返回 37 个节点、37/37 均带 `color` 字段（当前均空字符串，未设色；只读，未写真实库）。当前桌面 Qt 为 **pythonw PID 42412**（StartTime 21:17:26，标题「画师收集器」，Responding）。该进程**不是最终轮版本**：cate-frontend/app-ui/cate-backend 仍有落盘中的收尾修改，Lead 最终重启后以终版 PID/Qt PID、QA 最终矩阵与截图回填。以上为时间点快照，用户在持续操作，数量会变化。


> **Round 28 历史（17:10 版；已被顶部 Round 31 取代）——原更新：** 2026-12-19 17:10（Asia/Shanghai；**最新一轮（抓取进度/闪烁小窗修复/文件夹树/Eagle 提速）独立 QA round-28 于 17:06:17 用真实只读 8788（后端 PID 41160）+ 新版 Qt（PID 39028，16:59:11 exe）重跑 N01–N10 + N00：95/95 PASS、0 FAIL、0 errors、0 monitor flash，29 张 1440×900 截图（`data/logs/_nfqa_qt_round28_v2.stdout.log`）；QA 独立报告 `docs/qt-requirements-audit.md` 已于 17:35:46 更新（84,092 B；sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 + §14 为最终口径）：QA 独立 R10 隔离真实 HTTP 写路径 **21/21 PASS**（17:22:56，8817 克隆 + 8818 mock Eagle；真实 10 文件 sha 未变、PID 41160 未变、副本已清）与 task-39 进度/轮询 **263/263 PASS**（17:35 台账）；最终矩阵 25 通过 / 4 部分 / 0 未通过 / 0 进行中 / 4 未验证 / 1 不适用。** window-auditor `test_qt_popup_audit.py` 182/0；visual-qa 冻结后 960/1440/2560 分别 143/143、143/143、142/142（43/43/42 截图），无 P0/P1；iso-e2e 隔离真实 HTTP 40/40、G 真 Qt 59/59（12/12 非数字自动填）、I 45/45、J 10/10、R10 12/12、E 7/7，真实库 73 文件 changed=0，1 个 P2 已修复并关闭。** 真实写（真实 Eagle/同步/外网抓取/真实登录）未由 QA 或本报告执行；R10 仅在隔离副本。上一轮 14:55（round-27，PID 46964/Qt 46052）与更早记录为历史，不再代表当前运行态；详见下文「17:10 最新一轮」、§8 17:05 快照、§10 新命令与证据。**
> 适用：Windows 10/11 · Python 3.10+ · PyQt5  
> 本版日常界面是 **Qt 5 原生桌面窗口**（`qt_app/`），不再通过 WebView2 或 Chrome 承载应用页面。

> **视频复核补充（2026-12-19 10:22–10:38）**：真 Windows QPA（`QT_QPA_PLATFORM=windows`、真实可见窗口，非 offscreen）实测，本机 Qt 5.15.2 原生 `QMediaPlayer/QVideoWidget` 对测试 H.264 MP4（无声/带 AAC）与 VP9 WebM 仍全部解码失败（`InvalidMedia`、`0x80040266`，无帧、无进度、真实屏幕像素差 0.0）；**原生实播未通过**。实际可用的是 **ffmpeg→临时 GIF→QMovie 回退**：真桌面可见窗口 viewer probe **22/22 PASS、errors=0**（含坏片错误页、无 ffmpeg 中文提示、重试、切回静态、关闭清理临时目录 0 残留）；静态回归 **59/59**，旧 offscreen 视频 **19/19** 保留。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.4.1 与 [`tools/_probe/qt_viewer/README.md`](tools/_probe/qt_viewer/README.md)。

> **Eagle 破图修复覆盖补齐与复核（2026-12-19 10:45 报告；docs-qa 10:50–10:55 独立复核）**：`POST /api/eagle/repair-images` 的 `repair_images` 现不只扫描 `data/crawler/works/*.json`，还扫描 `data/curated/artists.json`、`data/imported/artists.json` 中 `representative_works[].image/thumb` 指向的本地预览（按唯一本地路径去重；avatar 不纳入）；真实只读离线 dry-run（10:42，直接调用 `repair_images(dry_run=True)`、非 HTTP 写入）为 `checked=2228, healthy=2228, broken=0, would_repair=0, failed=0`（crawler 172 + profiles 2056）。真实数据仍在变化，不写死该数量；**Eagle 库副本/缩略图不在修复器扫描或回写范围**（只读探测根 152 + 外链「砂锅鱼头」16 条目媒体均健康；根 152 vs 期望 154 的结构差异属 `eagle_sync` 对账、不是图片损坏，真实清理前需人工确认 3 个 extra）。测试：eagle-dev 报 `test_media_repair` **16/16**（新增 7 项 Profile 用例）+ `test_media_fixes` **54/54**；docs-qa **10:50 独立实跑两者共 70/70 OK**（20.072s，`tools/_docsqa_task23_media_tests.log`）。**但 docs-qa 10:51 独立跑 `tools/test_media_routes.py` 为 PASSED=82 / FAILED=1 / TOTAL=83：空 body 默认全量修复 POST 超过测试 30s 超时而失败**（`TimeoutError: timed out`，`test_media_routes.py:622`；日志 `tools/_docsqa_task23_media_routes.log`，隔离 8806/临时目录已清理）；该问题已报 eagle-dev + cate-backend + Lead，当时等待修复/复测；**11:09–11:10 已修复 fixture 并独立复测 310/310，见本段末；旧 82/1 仅 10:51 历史**；docs-qa 未对真实 8788 发 `POST /api/eagle/repair-images`，未写真实 `data/`/Eagle。详见 [`docs/media-repair.md`](docs/media-repair.md) §1.1 与 [`tools/_eagle_repair_coverage_report.md`](tools/_eagle_repair_coverage_report.md)。**Lead 11:08 补充只读实测**：真实 8788（重启后 PID 21800）`POST /api/eagle/repair-images {"dry_run":true}` HTTP 200 成功，耗时 **113.9s**，`checked=2228, healthy=2228, broken=0, would_repair=0, repaired=0, failed=0, items=[]`；真实修复（`dry_run=false`）未执行。该耗时印证全量扫描性能问题；eagle-dev 定位 `test_media_routes.py` fixture 未复制 media 树、30s 超时下会尝试外网下载 912 张且旧断言不成立；**cate-backend 11:09 修复隔离 fixture（只清空隔离副本 `representative_works`，未放宽 timeout、未改生产），docs-qa 11:10 独立复跑 `tools/test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0（约 30s；日志 `tools/_docsqa_task23_media_routes_retest.log`；8806 已关闭、8788 未动）**；**11:17–11:19 性能优化与独立复测**：eagle-dev 对检测阶段加入有界线程池（默认 ≤16 线程、小 fixture 串行、`MEDIA_REPAIR_SCAN_THREADS` 可覆盖，仍保留完整 Pillow 解码；不做 JPEG verify 快路径以免漏检 7/120 损坏），报直接真实只读扫描 **109.56s → 22.25s（≈4.9×）、checked/healthy=2228/2228、broken=0**；Qt `eagle_page.py` dry-run 客户端超时 120s→330s、真实修复 900s，fake UI **118 checks / 0 failed**。**docs-qa 11:18 独立直接调用 `repair_images(dry_run=True)` → 24.21s（`ok=true`、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]，crawler 172 + profiles 2056）；11:19 独立复测 `test_media_repair + test_media_fixes` → 70 tests OK（20.277s），`test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0**（日志 `tools/_docsqa_task23_real_dryrun_after_perf.log`、`tools/_docsqa_task23_media_tests_after_perf.log`、`tools/_docsqa_task23_media_routes_after_perf.log`）。**（历史阶段，已被 11:38 最终重启取代；最新交付状态见下文与 §8）Lead 11:21 核对、11:27 初步定稿**：当时决定保留在线 PID 21800（10:50 启动、未加载 22s 优化）、不动用户桌面 PID 35060；在盘代码已含并发优化。随后用户 11:32:59 自行退出 Qt，Lead 11:38:46 完成最终重启（PID 3036），并于 11:39:41 只读 dry-run 实测 32.58s；113.9s 为优化前历史，22–24s 为新代码直接只读基准，32.58s 为最终重启后 HTTP 首扫。详见 [`docs/media-repair.md`](docs/media-repair.md) §1.1。

> **Qt 分类/DSH/代表作当时源码核对（2026-12-19 11:03–11:07，docs-qa；不是一次新的 UI 审计；历史阶段，详情分类/DSH 入口/Eagle 关联后续已改动，最新以顶部、§4.1 与 QA 报告 §13 为准）**：源码已集成——① 详情左栏下半部含「分类与标签」编辑（主分类下拉 + 内容题材/画风 chips；显式「保存分类」PATCH `main_tag`/`sub_tags`，不改 `style_tags`；失败回滚、放弃更改）；② 代表作已由 cate-frontend 于 11:05:14 移到**左栏底部**（`artist_dialog.py` `left_reps_host`，缩略图网格，点击看大图）；右栏为爬虫目标/抓取状态/Eagle 文件夹；③ 画师档案页右上方「DSH 自动分类（N）」打开 Qt `ClassifyDialog`，可选模式「自动分类未分类画师」或「只补齐二级分类」，由用户点「开始自动分类」后调用后端 `POST /api/classify/run`，可轮询/停止/刷新/重试，关闭窗口不取消后台；④ 列表已集成主分类 tabs 与二级细分的多选筛选（`category_filter.py` 11:01:10、`artists_page.py` 10:58:45）。**动态范围**：new-features-qa 的只读 UI 审计截至 10:57（10:53 快照 5 页/179 按钮/0 low/12 disabled/0 errors/3 opened，DSH 未分类 171）；11:01/11:05 新增/搬迁后的 UI 交互、分类保存、DSH 启动/停止/恢复尚未由 docs-qa 重新动态验收，须以 Lead/owner 最终复跑为准。**DSH 真实 run 已完成（11:12 Lead 通报；docs-qa 只读核对）**：`run_id=20261219-105540-4048e3`，state=done，171/171 已尝试，written=74，unclassified_kept=97，failed=0，conflicts=0，skipped=0，elapsed=884.4s，finished_at 11:10:24；真实 `/api/categories` 为 total 462、classified 365、unclassified 97、missing_subtags 0。**97 位是 DSH 有意保留未分类**（简介/标签/代表图等信息不足，如“无简介、标签及代表图，信息不足”“仅有社交链接”），不是遗漏，更不是“未分类清零”；docs-qa 未触发/停止/写真实库。**DSH 刷新 bug 修复与复验（Lead 11:19:43 + app-ui 11:21:17；nfqa 11:23 复验）**：`qt_app/pages/artists_page.py:1118` `_dsh_refresh_for_run` 因 `_closed` 属性在运行早期缺失触发 AttributeError，Lead 11:19:43 修为 `getattr(self, "_closed", False)`；app-ui 11:21:17 在 `__init__`（`:59`）设 `self._closed = False`、新增 `closeEvent`（`:975-981`，置 True 并停 `_dsh_timer`；`hideEvent` 不置 True 以保导航返回可用），`py_compile` 通过。**nfqa 11:23 真 Windows QPA 只读复验：0 Traceback / 0 AttributeError，done 二次静默刷新 `_load_data(silent=True)` 触发一次**；app-ui fake 专项（`app/screenshots/qt/subcats/dsh_done_refresh.log`）：running→done 后 `GET /api/artists` 1→2、按钮归「DSH 自动分类（0）」、完成 toast 一次，再连续两次 `_poll_dsh_status` 仍为 2、`callback_errors=[]`。**最终套件（Lead 11:30 定稿）**：cate-frontend `test_qt_taxonomy.py` **270/270 PASS，exit 0**（links 28 + detail 111 + classify 94 + page 37；11:27:35，日志 `tools/_task17_taxonomy_run11.log`；期间修了 classify 重开旧快照/取消后 fake status 同步/重试清旧轮询错误，并加连续两次终态轮询无 `_closed`/无回调异常断言）；`test_qt_artist_dialog.py` **287/287 PASS**（代表作在左栏底部、960 窄栏无横向溢出、右栏无重复）；app-ui `test_qt_category_filter.py` **151 pass / 0 fail，rc=0**（11:26/11:30 重跑；日志 `app/screenshots/qt/subcats/test_qt_category_filter.log`；18 张截图在 `app/screenshots/qt/subcats/`）；`qt_ui_audit.py --no-modals` **5 页 / 128 按钮 / low=0 / disabled=3 / errors=0**（app-ui 11:27，`app/screenshots/qt/audit/qt_ui_audit_run.log`、`qt_ui_audit.json`；真实 `audit_artists.png` 分类条「全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97」）。详见 `docs/qt-verification.md` §10.7.1。

> **源码仓库说明**：GitHub 私有仓库仅含源码/文档/测试（tracked 文件数以 `git ls-files` 实时结果为准；新增 `tools/test_qt_*`、`tools/bench_eagle_sync.py` 等由 Git 随最终提交包含）；`data/`、`app/screenshots/`、`tools/_probe/`、`tools/_` 私有证据与日志不随仓库，本地验收证据保留在对应路径。

> **上一轮最终交付状态（历史；Lead 11:42–11:49 定稿；docs-qa 11:43–11:54 只读核对/落盘；已被 14:18:58 重启 PID 46964 取代）**：**11:38:46 Lead 最终重启已完成，当前真实 8788 为 PID 3036**（用户 11:32:59 自行关闭旧 Qt 后、由 Lead detached 重启；`data/logs/server_final_1138.out.log`、`desktop.log`）；health `ok=true`（当时 462 位 / 2056 件），scheduler alive。**11:42:06** `画师收集器.exe` 启动新 Qt 窗口（当时 `pythonw` **PID 14348**，desktop.log `reuse backend pid=3036`），加载在盘最终代码；**该窗口已由用户于 11:46:05 正常关闭（`qt window closed rc=0`）**，不写成当前运行中；Lead 最终审阅后重新启动的 Qt 窗口/PID 以交付说明为准。**在盘最终代码**含 `app/media_repair.py` 11:10 并发优化（owner 22.25s、docs-qa 11:18 独立直接只读 24.21s，均 2228/2228/0）与 `qt_app/pages/artists_page.py` 生命周期/G2 修复（Lead 11:19 + app-ui 11:21 `_closed`；11:44:06 G2 首次打开 done 不再误 toast/静默刷新；11:50–11:53 核验 `test_qt_dsh_page_poll.py` PASS）。**最终重启后实测（Lead 11:39:41，只读 dry_run）**：真实 8788 `POST /api/eagle/repair-images {"dry_run":true}` **HTTP 200、耗时 32.58s**（首扫含磁盘缓存；`data/logs/server_final_dryrun.json`）：checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]；并发优化已生效。113.9s 为优化前历史，22–24s 为直接只读基准，32.58s 为最终重启后 HTTP 实测。**最终测试（owner 11:39–11:48 在最终代码复跑）**：`test_qt_taxonomy.py` **270/270 PASS，exit 0**（links 28 + detail 111 + classify 94 + page 37；`tools/_task17_final_taxonomy.log` 11:47 更新；links 28 + detail 111 + classify 94 + page 37）、`test_qt_artist_dialog.py` **287/287 PASS**（`tools/_task17_final_artist_dialog.log` 11:39:57/11:40:03）、`test_qt_category_filter.py` **151 pass / 0 fail**（1.42s；`app/screenshots/qt/subcats/test_qt_category_filter.log`）、`tools/test_qt_dsh_page_poll.py` **PASS**（`app/screenshots/qt/subcats/dsh_fresh_page.log`）；`qt_ui_audit.py --no-modals` 最近记录为 5 页 / 128 按钮 / low=0 / disabled=3 / errors=0（app-ui 11:27；nfqa 最终审计计数以其报告为准）。真实只读重拍 `app/screenshots/qt/taxonomy/artists_page_real_1440.png`（11:47:33，1440×1000）已无底部绿色误报 toast，`MUTATIONS []`、`ERRORS 0`。**11:24:23 快照、PID 21800/35060 为重启前历史**。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.7.1 与 [`docs/architecture.md`](docs/architecture.md)（架构/模块地图，239 行）。

> **交付前最后追记（12:01–12:05；docs-qa 12:05 只读同步，未代发真实请求）**：eagle-dev 12:01 对已在线的真实 8788（PID 3036）做只读端到端 `POST /api/eagle/repair-images {"dry_run":true}` → **HTTP 200、21.34s、checked 2228 / healthy 2228 / broken 0 / would_repair 0 / repaired 0 / failed 0**（crawler 172 + profiles 2056）；32.58s 是 Lead 11:39:41 最终重启后首次 HTTP 实测，耗时随磁盘缓存/负载不同，两者均为只读 dry-run、**真实修复仍未执行**。`docs/qt-requirements-audit.md` 已追记至 12:02（45,681 B；报告 11:56/11:58 落盘）；最终矩阵仍 **通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**；R23 通过（证据核验，未真实修复）、R22 仍 P2 未验证、G8 P3 13 个旧 `eagle_folder_id` 仍待 eagle-dev 决策。以上为 owner/auditor 证据同步，docs-qa 未执行该真实 POST。

> **Round 28（历史；原「17:10 最新一轮」，已被 Round 31 取代）：（2026-12-19 15:14 后用户反馈：抓取进度 / 闪烁极小窗 / 文件夹树 / Eagle 提速与收藏集结构同步；docs-qa 17:10 同步；docs-qa 17:38 按 QA 17:35 最终报告 §14 对齐）**：本轮仍只改 Qt 原生桌面与相关后端/爬虫工具；旧网页只作历史参考。**QA round-28（冻结版 `artist_dialog.py` sha256 `c48d10ea…e504`，真实只读后端 PID 41160 + 新版 Qt PID 39028；写仅隔离 8817）**：`data/logs/_nfqa_qt_round28_v2.stdout.log` 17:06:17 → **N01–N10 + N00 95/95 PASS、0 FAIL、0 errors、0 monitor flash，29 张 1440×900 截图**；首跑 91/4 为脚本对实时旧分类值/计数格式的假阴性，已由 QA 修脚本后重跑。**该次 QA 只做真实只读与 Fake/隔离写；真实 Eagle 绑定/解绑/同步、真实外网抓取、真实登录、真实 DSH 重跑未执行。** QA 最终报告 [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md)（mtime **17:35:46**，**84,092 B**，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 banner + **§14 最终口径**，§13 已标为第 12 轮历史，§0–§12 为 task-21 历史）独立口径：round-28 **95/95**、R10 隔离真实 HTTP **21/21**、task-39 进度轮询 **263/263**；34 项矩阵不变（通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1）。队友专项证据（window 182/0、visual 三档、iso-e2e 40/40 与 G/I/J/E、owner progress 263/0 等）为单列补充，不写成 QA 独立通过。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §13。
>
> | 本轮用户反馈/新增 | 冻结实现与证据 | 边界/未验证 |
> | --- | --- | --- |
> | 详情加载 Eagle 爬虫图/抓取时闪极小原生窗 | 根因：尚未显示的父窗下的子 `QLabel`/子 Widget 被短暂提升为顶层，`clear_layout` 未 `hide`；window-auditor 修复 `qt_app/widgets/common.py:224-231` 与 `artist_dialog` 多处 label/quiet-clear；`test_qt_popup_audit.py` **182/0**（`data/logs/_window_audit_popup_audit_final.log`）；广域全路径探针非 Popup 顶层 Show=0（`_window_audit_full_paths_probe2.log`）；动态 watch 记录 237 HEARTBEAT / 224 空（watcher 约 17:21 到期，之后需重新启动只读观察，不写成永久驻留）。 | 修复后 QA round-28 记录 0 monitor_flash；真实 Elgato/系统级窗口监控仍只能观察，不可自动断言所有第三方弹窗。 |
> | 抓取进度不可见、轮询整页重绘闪烁 | cate-frontend `qt_app/widgets/artist_dialog.py` 补抓取进度/阶段文本、2.5s 轻量轮询与失败重试/取消；`tools/test_qt_artist_dialog_progress.py` **263 PASS/0 FAIL**（进度/阶段/自动填/不覆盖已有目标/不触发 PATCH；`_task39_progress_1651.log`）；`test_qt_artist_dialog_new_round.py` **205/0**、旧 `test_qt_artist_dialog.py` **287/0**（`tools/_task39_new_round.log`、`_task39_old_1652.log`）；`verify_task39_real.py` 真只读 **19 PASS/0 FAIL**（20 reads、mutations=0；`_task39_real_1654.log`、`app/screenshots/qt/task39-real/`）。 | true 抓取由用户点选；真只读验证明细见 `_task39_real_1654.log`，不把 Fake 进度断言写成真实抓取。 |
> | 文件夹树：新增顶层收藏夹、拖动重挂/重排、原地双击重命名、三级缩进、包含子文件夹收藏 | app-ui task-40 更新 `qt_app/widgets/folder_rail.py`、`qt_app/pages/artists_page.py`、`qt_app/widgets/category_filter.py`；`test_qt_folder_tree_new_round.py` **45/0**（页面创建/截图）、`test_qt_folder_tree.py` **120/0**（根创建/重名拦截）、`test_qt_category_filter.py` **238/0**（`_window_audit_test_qt_folder_tree_new_round.log`、`_window_audit_test_qt_folder_tree.log`、`_window_audit_test_qt_category_filter.log`）；真实 8788 仅只读。 | 真实新建/重命名/拖动/删除未在真实库点选（均 Fake/隔离）；第 4 层由后端 400 拒绝；旧 `test_qt_category_filter` 151/0 为历史。 |
> | Eagle 同步提速 + 收藏集文件夹结构同步（不大规模改图片） | eagle-dev task-41：`tools/eagle_sync.py` 瓶颈优化（并发差量、复用树、缓存/跳过未变化项），mock loopback 基准（80 items、2 位、40 items/位、read 20ms/add 80ms/update 30ms）baseline workers=1 首轮 12.85s → workers=4 **3.785s（3.39×）**，次轮 0.384→0.352s（`_t41_eagle_bench_80.json`，非真实 Eagle 实测）。结构同步 `tools/eagle_tree_sync.py`：dry-run 读到本地 8 夹 → 计划在 Eagle 根「收藏集」创建 9 夹（1 根 + 8 本地夹），`eagle_writes=9` 仅计划、`dry_run=true/applied=false/available=true`，rename/move/adopt/conflict/orphan 均 0（`_t41_tree_dryrun_final.json`，16:41:29；状态 `data/eagle_tree_state.json`）；`python -X utf8 -m unittest tools.test_eagle_link tools.test_eagle_tree_sync` **34 tests OK**（`_t41_final_unittest.log`）。 | 仅工具 + 只读/dry-run；**未接 Qt 入口/API、未真实写入 Eagle**，真实同步/回滚待 Lead 决策；图片条目不被结构同步重传/替换。 |
>
> **视觉/布局已知问题（visual-qa task-38，17:30 终版；不阻断验收）**：960/1440/2560 三档 **143/143、143/143、142/142**，0 error、无 P0/P1；203 张截图 `app/screenshots/qt/visual-audit-2/`，报告 `data/logs/_visualqa_report.md`（约 68 KB）。**P2-①** 960×700 Eagle 档案右说明卡第 3 步文字垂直裁切（`qt_app/pages/eagle_page.py:491-540/568-588`；1440/2560 正常）。**P2-②** 仅 FakeAPI 极端长分组/标签名 + 960 触发芯片重叠及窗口宽 960→973（真实数据未触发；edge-long 960 59/62、1440/2560 62/62，不计入三档数字）。**P3**：960 标签保存按钮在首屏下方、Eagle 选择器 960 较窄、theme dim/placeholder 对比度 3.40/2.94/3.07/3.25:1、2560 固定 292 说明卡/DSH 720 偏小、已爬取“1 项/命中 2 位”文案。**失效绑定已知边界**：Po2y `pixiv_126793148` 的 `eagle_folder_id=MXQEVO0194MDQ` 不在当前 Eagle 860 夹快照中，详情 960 显示“文件夹列表未找到”；`linked=3` 实为 2 有效 + 1 失效，用户可在详情重选/解除，真实写不代做。
>
> **Round 28 文档同步（历史；docs-qa task-32，17:10；17:31 追记视觉终版；17:38 按 QA 17:35 最终报告 §14 对齐）**：[`docs/architecture.md`](docs/architecture.md) 顶部新增 17:10 注记，§5 补抓取进度/轮询、内嵌弹窗/文件夹树/原地重命名结构，§9.4 补 Eagle 提速/结构同步 dry-run；[`docs/qt-verification.md`](docs/qt-verification.md) 顶部与 §13 补 round-28 与 task-33/34/38/39/40/41 证据、边界与未验证项；[`docs/manual-test.md`](docs/manual-test.md) 顶部与新 §9 补本轮手工核对清单与记录模板（14:55 版保留为历史）；[`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 由 new-features-qa 主写（17:35:46 最终版，84,092 B，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；§14 最终口径，§13 为历史；docs-qa 未改）。旧 14:55 段落的 PID 46964/46052、QA round-27 95/95 为上一轮历史，不再代表当前进程。

> **上一轮：12:10 十项体验补齐 + 单窗口内嵌（2026-12-19 12:28 起实现，14:55 终版；历史记录，已被 17:06 QA round-28 取代；当前结论见顶部与下方 17:10 最新一轮）**：本轮仍只改 **Qt 原生桌面界面**与相关后端/爬虫；旧网页参考实现仅作对照，仍归档在 [`docs/legacy-web/`](docs/legacy-web/)，不恢复旧 Web 运行路径。**QA 终版结论：第 12 轮独立复核通过、开放 P0/P1=0；真实写接口、真实 Eagle 写/同步、真实网络抓取与真实账号登录未由 QA 执行（仅 Fake/RecApi、隔离副本或只读），故不写成“全项真实操作已验收”。** viewer-dev（task-27）、app-ui（task-28）、crawl-media（task-29）、cate-backend（task-30）已收尾并给最终口径/测试（cate-backend 14:08 追加 PATCH manual 标记与 ArtStation 修复、10 tests OK；crawl-media ArtStation 两解析器已修）；cate-frontend（task-26）已于 14:19 收尾并回传最终证据：新轮 `tools/test_qt_artist_dialog_new_round.py` **205 PASS / 0 FAIL**（owner 首跑 14:05:41，`tools/_task26_new_round.log`；**`app/screenshots/qt/new-round/test-result.json` 已被 Lead 14:23:58 最终复跑覆盖，现为 205/0 最终结果**；16 张截图为 offscreen + FakeAPI，未触真实服务），旧 artist_dialog **287/287**、旧 taxonomy **270/270**（`tools/_task26_old_*.log`）；真实 8788 只读 `tools/verify_task26_real.py` **47 PASS / 0 FAIL / 0 mutations / 28 GET reads**（`tools/_task26_real.log`、`app/screenshots/qt/task26-real/result.json`，14:16；6 张 `task26_real_*.png`，对 `pixiv_126793148` 只读且前后字段不变）。Lead 已于 **14:18:58 重启 8788 为 PID 46964**，新版 Qt **PID 46052（14:21:07）**、旧 42396 已关闭（14:21 live desktop 截图 `app/screenshots/qt/final/desktop_live_1422.png`；数据见 §8）。 **Lead 14:23–14:24 最终套件复跑（docs-qa 14:26–14:27 只读日志尾部）**：新轮 `test_qt_artist_dialog_new_round.py` **205**（`_lead_final_new_round_qt.log`）、后端 `test_new_round_backend.py` **13 tests OK（19.254s，`_lead_final_new_round_backend.log`）**、`test_qt_category_filter.py` **238 pass / 0 fail**、`test_qt_taxonomy.py` **270**、`test_qt_artist_dialog.py` **287**（后 3 项日志 `_lead_final_test_qt_*.log`；详见 §12）。这些是 Lead/docs-qa 阶段与 owner 证据；**最终独立复核由 new-features-qa 于 14:45:10 完成：N01–N10 + N00 共 95/95 PASS、0 FAIL、0 errors、0 monitor flash、29 张 1440×900 截图（N01 6、N02 9、N06 10、N04 16、N05 14、N07 6、N08 14、N03 9、N09 5、N10 5、N00 1）；隔离 8817 后端写路径 17/17 PASS 且真实 data 6 文件 sha256 在 14:36:41–14:46:43 未变；真实 Eagle 仅只读 860 项/linked 3**。`app/screenshots/qt/new-round/verify.json` 的 owner core 27/27 为 14:46:22 复跑（N01 13/N03 8/N06 6，非全量）；最终口径以 new-features-qa 的 [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 顶部终态 + §13 为准，历史 §0–§12 的旧 34 项矩阵仅作追溯；[`docs/qt-verification.md`](docs/qt-verification.md) §12 已同步。
>
> | 用户 12:10 要求 | 源码落点/当前口径 | 截至 14:45 的证据/边界（QA 终版已通过；真实写边界保留） |
> | --- | --- | --- |
> | 单窗口完成详情/看图/分类，不再新开顶层小窗或闪小窗 | Lead `qt_app/shell.py:464` `open_embedded(dialog, fill=True, on_closed=None, refresh_on_close=False)`（`push_overlay` 同义，`:532`）；`overlayHost` 为 `contentRoot` 子控件，逻辑栈；详情/查看器 `fill=True`、分类 `fill=False` 居中，栈清空才隐藏 host；`_closed` 防迟到回调 | shell 源码 12:53 已在盘；docs-qa **未**独立完成真机全栈验收。**QA 终版 N01 6/6、N00 1/1 通过**（嵌入式详情 overlay 栈/返回/全程 0 flash/无额外顶层；13:06 的 27/27 仅 N01/N03/N06 部分快照，已被终版 95/95 取代）。overlay 架构见 [`docs/architecture.md`](docs/architecture.md) §5.1。 |
> | 查看器明显可见的上/下一张 | `qt_app/widgets/image_viewer.py:1846-1847` `viewerPrev` `‹ 上一张` / `viewerNext` `下一张 ›` 位于底部鸟瞰 caption 行最右（不遮图/关闭钮），高 34px、最小宽 92px；边界禁用不回绕，与 `←/→` 共用 `go_prev/go_next`；embedded 由 `show()` 嵌入 host，`hide()` 不销毁，×/Esc 才幂等 `_shutdown` → `closed` 一次 | viewer-dev 13:11 定稿；docs-qa 13:10 独立 `tools/test_qt_image_viewer_embed.py` **61/61 PASS, errors=0**（`tools/_docsqa_task27_viewer_embed.log`；`tools/_probe/qt_viewer/embed/results.json`）；owner 旧静态 59/59、旧视频 22/22、真 MainWindow 集成 12/12（`tools/_probe/qt_viewer/round27/report.md`）。截图 [`viewer_embedded_1440.png`](app/screenshots/qt/viewer_embedded_1440.png)、[`viewer_embedded_960.png`](app/screenshots/qt/viewer_embedded_960.png)（FakeShell overlay host，非完整主窗外框；QA 终版 N03 9/9（代表作内嵌查看器）、N09 5/5（键盘）、N10 5/5（爬虫作品）通过（1440×900 真 QPA））。 |
> | 侧栏像 Eagle 一样创建子文件夹 | `qt_app/widgets/folder_rail.py`（最终 12:51:02）文件夹行 `+`（`railChildAddBtn`，22×22，常态/悬停可见）发 `addChildRequested(folder_id)`、右键「新建子文件夹」保留；`artists_page._create_folder(parent_id)` 调 `/api/folders`。`MAX_FOLDER_DEPTH=3`：第 1 层（根）与第 2 层行有「＋」可再建下一级，第 3 层最深无「＋」且后端 400；根级「＋」在侧栏「浏览」标题右端并始终显示。新建成功后父级自动展开并显示新夹；**未实现自动选中/滚动到新夹**（原任务不要求）。 | app-ui 13:21 收尾口径：`tools/test_qt_folder_tree_new_round.py` **45/0**（owner 12:59；docs-qa 13:00 独立复跑 **45 pass / 0 fail**，`tools/_docsqa_task28_folder_tree.log`）；截图 `app/screenshots/qt/task28/folder_rail_child_add_buttons.png`、`folder_rail_after_create.png`、`artists_page_folder_add_1440.png`（13:20:36 重拍）。 | **QA 第 12 轮 95 项矩阵未单列子夹创建；保留此前 owner/docs-qa 独立 45/0 与此处只读证据，不把它写成 QA 新矩阵通过。**
> | 画师档案「已爬取」筛选 | `qt_app/widgets/category_filter.py:110` `is_crawled_artist` 只认 `int(crawler_count or 0) > 0`；仅有 `crawler_active`/`crawler_targets`/`crawler_work_count`/`crawler_state` 不算。筛选条右端 `crawled_btn` 初始「已爬取 N」禁用（当前基础集无命中时），点击启用；激活 `is-active`/`aria-pressed=true`/可访问名「已爬取筛选，已启用，N 位画师」；摘要追加「已爬取 · 1 项」，空态可清除；与主/二级分类、侧栏文件夹、搜索、平台为 AND，`set_artists` 重算数字。 | app-ui 13:21 收尾口径：`tools/test_qt_category_filter.py` **238/0**（owner 13:16；docs-qa 13:16 独立复跑 **pass=238 / fail=0，rc=0，1.72s**，`tools/_docsqa_task28_category_filter.log`）；真实 8788 只读 13:19 左右 462 位中仅 Po2y（18 件）与 可乐米mi（154 件）命中=2（旧「有目标/有作品/成功记录」口径作废）。截图 `app/screenshots/qt/task28/task28_real_artists_1440.png`、`task28_real_crawled_on_1440.png`。 | **QA 终版 N06 10/10 含「已爬取」→2 位、空态与清除恢复 462。**
> | DSH 分类弹窗也内嵌 | `artists_page._open_dsh_classify` 经 shell `open_embedded(fill=False)` 内嵌，不再 `exec_()` 顶层窗；`ClassifyDialog` 720×620 居中、`isWindow=False`/`isModal=False`/`parent=overlayHost`，`_overlay_stack` 长度 1，无新增顶层窗；关闭只停本地轮询、后台继续，Esc 后 `_dsh_dialog=None`、栈 0、host 隐藏、仍回画师页；再次打开/再 Esc 正常；保留独立 `exec_()` 兼容 | app-ui 13:21 最终口径：`tools/test_qt_classify_embed.py` **41/0**（owner）；docs-qa 13:11 独立复跑 **pass=41 / fail=0，rc=0**（`tools/_docsqa_task28_classify_embed.log`；日志中的 `overlay host not initialized` 是被明确断言的预期失败分支，不是失败）。真 MainWindow 只读（8788，未运行分类任务）截图 `app/screenshots/qt/task28/task28_real_dsh_embedded_1440.png`、`task28_real_after_dsh_closed_1440.png`。 | **QA 终版 N08 14/14 含嵌入 ClassifyDialog 打开/关闭、只读 done 状态；未触发真实 DSH 运行。**
> | Pixiv 多图帖抓全 | `app/crawler.py`（12:59:17）：`_pixiv_detail` 读 `pageCount`（上限 200）逐页候选；多页 `key=pixiv_<id>_p<0基>`、`work_id=<id>_p<页码>`、`media_index` 1 基；单页仍旧键；逐页并发下载，单页失败只记错误并 `partial=True`，cleanup 保留全部 works 引用；`safe_mode=True` 整帖排除 R18，`limit` 按插帖数 | crawl-media 13:01 定稿；docs-qa 13:00 独立 `tools/test_pixiv_multiimage.py` **18 OK**（`tools/_docsqa_task29_pixiv_multiimage.log`）；mock/隔离 HTTP，**未真实登录 Pixiv 冒烟**、ugoira zip 不展开。详见 [`docs/architecture.md`](docs/architecture.md) §9.2 与 Qt 验收报告。 | **QA 第 12 轮 95 项未单列多图抓全/真实爬虫；保留 docs-qa 13:00 独立 18 OK 与 owner mock 45/45，未真实登录冒烟。**
> | 详情逐平台抓取（不误触其他平台） | `artist_dialog.py` `_start_platform_crawl(platform)` 调 `POST /api/crawler {artist_id,targets,platform,sync_eagle:true}`（server 支持 `platform` 过滤）；只该平台有目标才可点 | **cate-frontend 14:05 新轮证据**：`tools/test_qt_artist_dialog_new_round.py` **205 PASS / 0 FAIL**（owner 首跑 14:05:41，`tools/_task26_new_round.log`；`test-result.json` 现为 Lead 14:23:58 最终复跑覆盖；16 张 offscreen + FakeAPI 截图，含逐平台只送所选平台/保留其它平台编辑值/忙态/错误 toast）；旧 `tools/test_qt_artist_dialog.py` **287/287**、旧 `tools/test_qt_taxonomy.py` **270/270**（`tools/_task26_old_artist_dialog.log`、`tools/_task26_old_taxonomy.log`，14:06）；ArtStation `/artists`→空、`/artists/<handle>`→handle 回归已含。**QA 终版 N04 16/16、N07 6/6 通过**（逐平台/全量保存、ArtStation `/artists/zoe`→`zoe`、失败回滚、ArtStation 后端归一化）；真实抓取/保存仅 Fake/RecApi 拦截，真实 8788 未执行写。 |
> | 详情 Eagle 关联文件夹可搜索 | 旧超长 `QComboBox` 改为带搜索框的匹配选择器（匹配名称/路径/已关联画师），保留刷新/保存/解除/dirty 语义；861 个只读夹名在 FakeAPI 中模拟，未真实写 Eagle | **cate-frontend 14:05 新轮证据**：同轮 **205/0**，覆盖 861 夹加载、搜索/无匹配/键盘/选择/保存/解除关联/dirty/失败回滚；截图 `new_round_eagle_*.png`（16 张之一）；旧 artist_dialog **287/287**。**QA 终版 N05 14/14 通过**（真实只读 860 项弹窗/搜索/选择/保存/解除；绑定/解绑成功与失败回滚仅 Fake/RecApi，真实 Eagle 未写、原关联仍 `MXQEVO0194MDQ`、linked 3）。 |
> | 标签改单一自由集合、手动优先于自动 | 详情分类面板改为单一可自定义 `sub_tags` 集合（≤16 字/个、≤10 个；可增删改），保留主分类下拉，保存 PATCH `main_tag`+`sub_tags` 不改 `style_tags`；DSH 补标保护已有 tag/手动分类。cate-backend 13:28 最终：手动保护 `manual_skipped`（`classified_by=manual/user`、无来源非空 tags、无来源非“未分类” main、dsh 改 main/加自定义/缺 classification、未知来源）；`missing_subtags` 仅补人工空 tags；`classification` dict 本身不算人工（legacy 可重跑）；已知盲区：dsh 记录上把原内置标签整组换成另一套内置标签无法与人工区分（产品层待确认）。 | 前端 **cate-frontend 14:05 新轮证据**：同轮 **205/0**，覆盖单一「细分标签」集合、自定义标签、仅 PATCH `sub_tags`、`style_tags` 不变、错误 toast、非插画师 960/1440；旧 taxonomy **270/270**。后端保护 **cate-backend（task-30）已收尾**：docs-qa 13:29–13:30 独立 `tools/test_new_round_backend.py -v` **8/8 OK（17.833s）**（含 DSH 保护 4 + API 合同 4）、`tools/test_dsh_classify.py -v` **18/18 OK（35.685s）**，均隔离 temp/8813–8825、不调用真实 DSH；日志 `tools/_docsqa_task30_backend.log`、`tools/_docsqa_task30_dsh_classify.log`（owner 自跑 8 tests 17.952s / 18 tests 35.426s）。Lead 14:08 口径：cate-backend 追加 PATCH manual 标记与 ArtStation 修复（10 tests OK，folders 389/0）；**Lead 14:23 最终套件复跑 backend 13 tests OK（19.254s；`data/logs/_lead_final_new_round_backend.log`，覆盖 PATCH manual/ArtStation）**；另见只读日志 `data/logs/test_dsh_classify_manual_lock.log`（18 OK）与 `test_curated_lock_manual_lock.log`（8 OK，13:56），docs-qa 未独立复跑；**QA 终版 N08 14/14（自由标签/保存/失败回滚/DSH 只读）与隔离 17/17（PATCH manual 保护、真实 data 未变）通过**；真实 8788 未执行分类/DSH 写。 |
> | Pixiv 导入画师 ID 自动填爬虫输入 | 详情加载时仅当目标为空，由 `pixiv_<digits>`/`pixiv_id` 推数字 ID；不覆盖已有/用户清空 | **cate-frontend 14:05 新轮证据**：同轮 **205/0** 覆盖自动填、已有非空不覆盖、已有值不标 dirty、非 Pixiv 不填/不标 dirty、清空后可再填；旧 artist_dialog **287/287**。**QA 第 12 轮 95 项矩阵未单列自动填项；保留 owner 205/0 与此前 docs-qa 只读 smoke 证据，不写成 QA 新矩阵通过。** |
>
> **上一轮文档同步状态（docs-qa task-32，14:55 终版同步；历史，见顶部 17:10 新状态）**：[`docs/architecture.md`](docs/architecture.md) 已加 §5.1 单窗口 overlay、更新 §9.2 Pixiv 多图并修正查看器按钮位置，末尾补 14:55 终版运行态/验收注记；[`docs/manual-test.md`](docs/manual-test.md) 新列 10 项 + 单窗口的手工验收表（§4 已按 QA §13 逐项回填、§8 证据索引）与 §7 历史阶段证据；[`docs/qt-verification.md`](docs/qt-verification.md) §12 已同步 QA 终版（14:45:10 95/95、隔离 17/17、owner core 27/27，PID 46964/Qt 46052）；[`docs/manual-test.md`](docs/manual-test.md) §4 对照 QA §13 逐项回填、§8 记终版证据与未单列边界；[`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 顶部终态 + §13 为 QA 主写终版（docs-qa 未改）。QA 95 项未单列的文件夹/自动填/多图/真实写等仍保留 owner/前序证据与边界，不混成“全项真实操作已验收”。旧 README 页首“12:05 上一轮交付状态/交付前追记”仅描述上一轮历史；真实服务/数据随用户操作变化，不把只读数字写死为断言。

画师收集器把分散在各平台的画师资料、代表作、关注列表和 Eagle 归档集中到本机：浏览已建档画师、查看作品原图、从八个来源抓取模型、采集各平台关注列表并手动预览、按需同步到 Eagle。所有应用数据都在本项目的 `data/` 目录中，默认不依赖云端账号。

**历史说明**：旧「冷色网页版」的完整 README、关注手册和验收报告已原样归档到 [`docs/legacy-web/`](docs/legacy-web/)。其中的 27 位、155 预览、85 爬虫快照、Eagle 2 个文件夹，以及网页版 `verify_new_requirements 204/204`、`verify_following 1218/1218`、`final_verify 166/166` 等，都是**历史版本证据，不是当前状态**。当前请以本文件、实时 API 和 [`docs/qt-verification.md`](docs/qt-verification.md) 为准。

> **源码结构**：程序如何从 exe/desktop 到 Qt 与本地后端、模块/数据布局、锁与并发、测试分层、新增功能落点及边界，见 [docs/architecture.md](docs/architecture.md)（架构与维护地图）。

![画师档案页（1440×900）](app/screenshots/qt/audit/audit_artists.png)

## 交付后数据安全补丁（2026-12-19 10:00 前后）

> 这是 09:34 交付文档后的**最新追记**；下文数字与截图均保留各自时间点，不把历史快照改写成当前值。

### 事故与根因

- **现象**：Lead 于 2026-12-19 09:48–09:57 复查发现，真实库已建档画师 **蕾克Rike（`pixiv_43955344`）** 的 `avatar` 与 `work_1..6` 共 7 张图，在 09:40 的一次关注预览刷新失败后被清空。这不是旧网页 27 位/155 预览/85 爬虫的历史问题，也不是用户手工删除。
- **根因**：原先 `app/importers.py` 的抓取失败清理路径（Lead 定位为 `_cleanup_empty_dir`）在刷新失败时把**已建档的媒体目录**当成新建目录清理；Pixiv、Twitter(X)、小红书三处 fetch 路径均存在同类风险。失败时旧媒体没有可回滚副本，导致“刷新失败”连带丢失上次成功的数据。当前 `app/importers.py` 已无该清理助手，失败清理改由回滚接管。

### 修复机制（已落地，10:00 前后）

- `app/importers.py:527` `_snapshot_media_dir(dest_dir)`：抓取前，若目标媒体目录已存在，先把其中旧文件复制到临时备份；若原先不存在，记录 `existed: false`。
- `app/importers.py:548` `_commit_media_dir(snapshot)`：新数据成功写入后提交，清除临时备份。
- `app/importers.py:554` `_rollback_media_dir(dest_dir, snapshot)`：失败时清理半成品/多余文件并恢复备份旧文件；若原先不存在该目录，则移除本次失败新建的半成品目录，并在最后清理备份。
- 三类 fetch 已接入同一模式：`app/importers.py:771 _fetch_twitter`、`:1031 _fetch_pixiv`、`:1372 _fetch_xhs_once`（`:1597 _fetch_xhs` 最多 2 次尝试/失败后重试一次，每次尝试各自 snapshot）；成功路径提交，失败路径回滚后重新抛错。结果是**失败保留旧图、不留半成品；成功才替换旧图**，旧的失败清理助手不再连带删掉已建档的有效媒体目录。

### 新增回归测试与独立复核

- 新增 `tools/test_fetch_preserves_existing_media.py`（**4 tests**，离线临时目录 + mock）：① 下载尚未开始就失败，旧预览保留；② 部分覆盖+残留文件后失败，旧字节完整回滚且只留下旧文件；③ 新画师失败时移除半成品目录；④ 成功写入新 `work_1` 并保留头像等无关旧文件。
- docs-qa **10:07:48** 在隔离临时目录独立实跑（不连接真实抓取、不写真实 `data/`/Eagle）：

```powershell
python -X utf8 -m unittest tools.test_fetch_preserves_existing_media tools.test_media_fixes tools.test_media_repair
```

  结果 **Ran 67 tests in 14.347s，OK，exit 0**（4 项新增 + `test_media_fixes` 54 项 + `test_media_repair` 9 项）；日志 `tools/_docsqa_data_safety_tests_1007.log`。

### 真实恢复与只读证据（时间点）

- Lead 已从 Pixiv 恢复 `data/images/imported/pixiv_43955344/` 的 `avatar.jpg` 和 `work_1.jpg`…`work_6.jpg`。docs-qa 于 **10:08–10:09** 只读核对：目录内为 7 个 JPEG（`FFD8` 起始，mtime 09:55:55–58）；`GET /api/artists/pixiv_43955344` 返回名称「蕾克Rike」、头像 `images/imported/pixiv_43955344/avatar.jpg` 与 6 个 `representative_works`（`work_1..work_6`）。
- `/api/health` 在 **10:09:16** 只读返回 HTTP 200：`ok=true`、`version=1.0.0`、`pid=15252`、`data.artists=462`。PID 15252 是 Lead 修复期间重启后的真实后端（原 11312）；docs-qa 只发 GET，未写真实数据/Eagle，未启动、停止或重启真实服务。
- 逐个 `GET /media/images/imported/pixiv_43955344/<文件名>` 共 7 次：**7/7 HTTP 200、`Content-Type: image/jpeg`、响应体与本地文件 SHA-256 完全一致**，累计响应体 **4,426,270 字节**。证据 `tools/_docsqa_rike_media_probe_1008.json`：

| 文件 | 响应大小 |
| --- | ---: |
| `avatar.jpg` | 24,618 B |
| `work_1.jpg` | 481,180 B |
| `work_2.jpg` | 850,936 B |
| `work_3.jpg` | 1,017,806 B |
| `work_4.jpg` | 959,563 B |
| `work_5.jpg` | 415,613 B |
| `work_6.jpg` | 676,554 B |
| **合计（7/7 HTTP 200）** | **4,426,270 B** |

- **真实 `check_data` 最新（docs-qa 10:07:48 只读）**：`python -X utf8 tools/check_data.py` → **exit 0**，末行 `ALL OK: curated 图片/字段完整，raw 结构完整`；首行 `curated: 462 artists, 2056 works`，`images: 2658 files referenced=2418 unreferenced=240`，`xhs raw: 1 users, updated 2026-12-17 10:31:51; pixiv raw: 11, extra: 7`，`WARNINGS (646)`，无 `PROBLEMS`。日志 `tools/_docsqa_check_data_final_1007.log`。`ALL OK` 仅表示 curated 图片/字段与 raw 结构完整；warning 包含待刷新关注/头像 pending/Eagle 文件夹 pending 等用户未完成项，不代表全部抓取/Eagle 同步完成。**09:25 的 461 位/1869 works、09:18 前 `PROBLEMS(3)` 是历史时间点记录**（见 §10/§11）；当前真实库由用户继续操作，数值会变，以实时 API 与最新日志为准。

### 边界与未覆盖

- 回滚保护的是**上一次可用媒体**，并不表示本次刷新成功；刷新失败仍应显示失败/可重试。新功能测试使用离线 fixture/mock；真实外网刷新、Twitter(X)/小红书失败路径与修复下载仍需人工冒烟，不能由 67 项离线测试替代。
- 快照只复制当时目标媒体目录下的顶层旧文件；不覆盖人工删库、磁盘/文件系统故障、多进程同时写同一目录/单写者约定被破坏等场景。“刷新失败不丢旧图”不等于所有数据风险都已消除。仍需保持单写者、不要在运行中手工清 `data/`，批量导入/DSH/Eagle 写入尽量错峰。

---

## 1. 本版能做什么

| 区域 | 你能做什么 |
| --- | --- |
| **画师档案**（首页） | 卡片网格浏览档案；封面优先显示爬虫最新最多 6 张不同作品（`cover_works`，不足/无爬虫时回退代表作，仍无则占位），头像在姓名区独立显示。左栏收藏夹可新建/重命名、拖动移动或重排、右键删除（内置根保护，画师迁移保留）；**Round 31 追加：收藏夹目录可右键「指定颜色」，按目录着色（20:19 用户修正；QA 终版 G 112/0，真实目录写未独立验证）**；顶部搜索/平台/排序、封面大小 70–150% 滑条、「包含子文件夹收藏」按筛选记忆。卡片支持 Ctrl/Shift 多选、拖动归类/重排、右键重新抓取等；详见 §4.1。 |
| **关注列表** | Chrome 插件从已登录的平台关注页采集（本页/全部）；Qt 内统计卡、平台/搜索筛选，新增「待采集 · 未入档」快捷分段；单行或批量「加入档案」「更新预览与信息」「重试抓取」「移除记录」；小红书仅保留头像、排除预览更新。详见 §4.3、第 5 节。 |
| **爬虫** | 按平台/目标抓取更多作品（Pixiv、X/Twitter、Gelbooru、ArtStation、Bilibili、米画师、微博、小红书）；查看目标、上次抓取结果、作品格；打开档案或查看作品。 |
| **Eagle** | 查看本机 Eagle 文件夹数、已关联与根目录内文件夹；在画师详情把某位画师关联到已有/新建文件夹；手动同步已将作品导入 Eagle；维护时在 Eagle 页手动「检测并修复图片」（先只读检测，确认后才修复）。 |
| **设置** | 自动同步/自动抓取的开关、间隔、来源；安全模式；Pixiv/Twitter/微博 Cookie（进阶，仅本机保存）：每平台提供「浏览器登录/取消登录」获取 Cookie，也可手动粘贴；复制 Chrome 插件路径；打开关注列表；关于信息。 |

### 主要变化（相对旧网页版）

- 启动入口改为 `画师收集器.exe` → `app/desktop.py` → **Qt 原生窗口**；`app/server.py` 继续作为本地后端运行在 `127.0.0.1:8788`。
- 移除旧 `#/gallery` 独立画廊页；代表作与作品仍在档案卡片格、详情面板/弹窗、爬虫灯箱中查看。
- 首页不再是网页式 hero/画廊：关注列表、爬虫、Eagle、设置等页面由 Qt 外壳导航。当前 Qt 版**没有移动端 390 px 布局**；旧 390 截图只属于旧网页历史。
- **Qt 设置页已提供浏览器登录获取 Cookie**：Pixiv / Twitter(X) / 微博每行有「浏览器登录/取消登录」，窗口由本地后端拉起并轮询 `/api/crawler-auth/login`（成功自动保存并刷新状态、不显示 Cookie），也可手动粘贴 Cookie。真实登录窗口必须由你在浏览器中用**自己的账号**操作，自动化只验证过 fake API 流程与真实后端只读 idle 状态，不代表已完成真实账号登录。二级分类筛选/编辑与 DSH 自动补标现已接入 Qt（见 §4.1 与顶部 11:03–11:07 核对）；Excel 批量导入等其余旧网页专属能力未在 Qt 中复核到入口，仍以旧网页/API 为准，历史验收见归档。
- 媒体层：爬虫/媒体修复支持把视频作品转存为 `.webm`，后端静态服务支持 `video/webm` 与 Range/206，并新增损坏媒体检测/修复（`POST /api/eagle/repair-images`、`tools/test_media_repair.py`、`tools/test_media_routes.py`）；Qt Eagle 页已提供「检测并修复图片」入口（先只读检测，确认后才修复）。**10:45 起修复器还覆盖 curated/imported 画师档案的代表作本地预览（去重），真实只读 dry-run 扫描 2228 个本地文件全部健康；路由 fixture 修复后 docs-qa 11:10 独立复测 310/310；真实只读 dry-run 旧基线 113.9s / 2228 healthy / 0 broken（Lead 11:08）；**11:17–11:19 扫描并发优化后 eagle-dev 报 22.25s（109.56→22.25s），docs-qa 11:18 独立复测直接真实只读 24.21s、2228 healthy / 0 broken，11:19 复测 70 tests OK 与路由 310/310；在盘最终代码已含并发优化；**11:38:46 Lead 最终重启后真实 8788 当前 PID 3036，Lead 11:39:41 只读 dry-run HTTP 200 / 32.58s / 2228 healthy / 0 broken；11:18 前 PID 21800 与“不重启”仅为重启前历史**；113.9s 为优化前历史、22–24s 为直接只读基准、32.58s 为最终重启后 HTTP 首扫**（详见顶部与 [`docs/media-repair.md`](docs/media-repair.md) §1.1）。** **Qt 查看器支持 `.webm/.mp4` 视频条目**：默认接好 Qt 原生 `QMediaPlayer/QVideoWidget`，并有 ffmpeg→临时 GIF→`QMovie` 备用解码。**最新实测（viewer-dev 10:22–10:32；docs-qa 10:38–10:40 只读核对 JSON/日志/截图）**：真 Windows QPA、真实可见窗口下，Qt 5.15.2 原生播放器对本地 H.264 MP4（无声与带 AAC）和 VP9 WebM **仍全部失败**（`LoadingMedia→InvalidMedia(8)→NoMedia`，`error=1`、`errorString=''`、`duration=0`、position 无进度、`QVideoProbe` 0 帧、真实屏幕三帧像素差 0.0；stderr `DirectShowPlayerService::doRender: Unresolved error code 0x80040266 (IDispatch error #102)`），**原生没有实播通过，不可写成通过**。实际可用的是 **ffmpeg→GIF→QMovie 回退**：真桌面可见窗口 viewer probe **22/22 PASS、errors=0**（10:30:51；动画 frame 5→12、真实桌面两帧像素平均差 2.517，含坏片错误页、缺 ffmpeg 中文提示、重试、切回静态、关闭清理临时目录 0 残留）；静态回归 **59/59**；旧 09:24–09:27 offscreen **19/19** 保留为历史证据。见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.4/§10.4.1、[`tools/_probe/qt_viewer/README.md`](tools/_probe/qt_viewer/README.md)。详见第 7 节与 [`docs/media-repair.md`](docs/media-repair.md)。

---

## 2. 安装

### 2.1 一键包（exe 已随包提供）

解压项目到不含系统保护权限的目录（例如 `G:\画师收集器`），双击根目录的 **`画师收集器.exe`**。exe 会在后台确保本地服务已启动，然后打开 Qt 原生桌面窗口。

- `画师收集器.exe` **不是独立便携程序**：它依赖同目录的 Python、`app/`、`qt_app/` 等文件，整包移动时请移动整个目录。
- 从源码构建：`python -X utf8 tools\build_launcher.py`；校验：`python -X utf8 tools\build_launcher.py --verify-only`；跳过冒烟构建：`--skip-smoke`。详见 [`launcher/README.md`](launcher/README.md)。
- 快捷方式/自启动脚本：`start.ps1` 转发到 exe；`stop.ps1` 停止后端（按 `data/server.pid` 与 `python app/server.py` 命令行匹配；无 pid 文件时命令行兜底；不关闭 Qt 窗口或你的 Chrome）；`install_autostart.ps1` 可创建登录自启任务和快捷方式（本项目未替你执行安装）。

### 2.2 从 Python 启动

要求 **Windows、Python 3.10+（64 位）**。推荐在项目根目录安装依赖：

```powershell
python -m pip install -r requirements.txt
```

`requirements.txt` 说明：

- `PyQt5>=5.15,<6`：**当前 Qt 主入口必需**，同时用于作品查看器。
- `requests==2.32.3`：后端 HTTP 抓取。
- `pywebview==6.2.1`：仅旧网页版回退/历史验收使用，Qt 日常运行不需要。
- `playwright>=1.40`：仅旧 `final_verify.py`、旧网页验收和需要浏览器自动化的后端功能使用；Qt 窗口本身不需要浏览器。

只运行 Qt 界面也可最小安装：

```powershell
python -m pip install "PyQt5>=5.15,<6" requests==2.32.3
```

启动方式（任选其一）：

```powershell
# 推荐：自动确保后端在 8788，再打开 Qt 原生窗口
python -X utf8 app\desktop.py

# 直接以模块启动 Qt 前端（需后端已运行；开发/验收常用）
python -X utf8 -m qt_app.main --api http://127.0.0.1:8788 --data-dir data
```

常用入口参数：

| 命令 | 作用 |
| --- | --- |
| `画师收集器.exe`（无参数） | 隐藏启动 `app\desktop.py`，确认后端后打开 Qt 原生桌面窗口。 |
| `画师收集器.exe --backend-only` | 只启动/复用后端，不打开窗口；自启动任务使用。 |
| `画师收集器.exe --debug` | 兼容参数，透传给 `desktop.py`；**Qt 不提供网页 devtools**。 |
| `画师收集器.exe --check` | 检查后端是否健康并回报状态（不打开窗口）。 |
| `app\desktop.py --port 8788` | 指定服务端口；默认 8788。 |
| `app\desktop.py --backend-only` | 同 exe `--backend-only`。 |
| `python -X utf8 -m qt_app.main --smoke` | 内部冒烟入口（隐藏窗口，自动退出）。 |

> 当前发布 exe（文件 mtime **2026-12-19 08:39:55**，构建记录约 08:40）：54,272 字节，SHA256 `bb2023c6db2ca53655bec0311da58046af6ff3e797dc0e20266391abdb01e228`（docs-qa 09:24 实测 `sha256sum`/`stat` 与 launcher/README.md 一致）；`--check` 输出 `HEALTHY`（当时后端 PID 46340、461 位）。`--debug` 为兼容透传参数，Qt 窗口不提供网页 devtools。哈希与用法以 [`launcher/README.md`](launcher/README.md) 最新记录为准。

---

## 3. 启动、停止与故障排查

- 应用启动时先检查 `http://127.0.0.1:8788/api/health`：若已有本服务健康运行则复用；若端口被其他程序占用会给出明确的错误/提示，不会强行杀掉别的进程。
- 通过 `app/desktop.py` 自行启动后端的日志在 `data/logs/`：`desktop.log`、`server.out.log`、`server.err.log`。窗口启动失败时先看这三个文件。
- 想彻底重启软件：若界面仍响应，先关闭 Qt 窗口（活动抓取/同步会尽量收尾），再运行根目录 `stop.ps1`（或 `powershell -ExecutionPolicy Bypass -File .\stop.ps1`）停止后端；脚本按 `data/server.pid` 与控制台命令行匹配兜底（`data/server.pid` 不存在时也能识别 `app/server.py`），然后重新双击 exe。**不要对正在执行的重要导入/同步强行杀进程**。
- 只想重启 Qt 前端而保留后端：关闭窗口，再执行 `python -X utf8 -m qt_app.main` 或双击 exe（会复用健康后端）。
- 后端健康检查：`Invoke-RestMethod http://127.0.0.1:8788/api/health`，应返回 `ok: true`、`service: 画师档案库`。
- 若 PyQt5 缺失，`desktop.py` 会弹窗提示安装 `PyQt5`；安装后重新启动。

---

## 4. 界面导览

顶部固定导航（从左到右）：**画师档案 / 关注列表 / 爬虫抓取 / Eagle 归档 / 设置**。右上角是后端状态与刷新。快捷键：`Ctrl+1..5` 切换页面，`Ctrl+R` 或 `F5` 刷新当前页。

### 4.1 画师档案（首页）

![画师档案（1440×900）](app/screenshots/qt/audit/audit_artists.png)

- **左侧栏**：收藏夹树（内置根「画师 / 穿搭 / Coser / 游戏/资讯」与自定义根/子夹，带计数徽标）；「新建收藏夹」、子夹「＋」与右键新建子文件夹、行内/右键重命名；拖动可移动或同级重排（最多 3 级）。「内置根」不可删除；自定义夹/子夹右键删除需确认，其中的画师会迁移到父夹并保留档案。**「包含子文件夹收藏」**默认勾选并记忆，关闭后只统计当前夹；与搜索/分类/平台/已爬取条件叠加。**目录颜色**：目录行右键「指定颜色」调色板可选色/清除，选定后目录行着色并持久化 `folder.color`（`GET/PATCH /api/folders/<id>`）；画师卡不带颜色入口/色条。**收藏夹拉伸**：左侧目录树与右侧内容之间有 14px 可拖动分隔条，拖动即时调宽（默认 252px、最小 220px、最大 420px 且不超过页面宽 35%），松手写 `QSettings artists/railWidth`，双击复位；窗口变窄只钳制显示、不改写保存值。
- **顶部工具条**：搜索、平台筛选、排序、总数/筛选数；新增 **封面大小** 滑条（70–150%，默认 100%；双击滑条或「重置」回 100%，拖动即时重排并保留滚动位置）。
- **主/二级分类筛选（保留）**：主分类「全部 / 插画师 / 穿搭 / Coser / 游戏/资讯 / 未分类」单选；主分类=插画师时显示「内容题材 / 画风」多选（同组 OR、跨组 AND）；切换主分类会清空已选细分。计数与结果口径一致，并可与左栏收藏夹、搜索、平台、已爬取筛选叠加。
- **卡片**：封面区优先 `cover_works`（爬虫最新最多 6 张不同作品的首图）。**默认按自然宽高比做瀑布流**（justified rows，最多 3 行；保持原图比例、不再裁成统一六宫格）；封面宽高缺失的旧数据/不足时回退原 3×2 六格；无爬虫作品时回退代表作（仍无则占位）。姓名区独立圆形头像、姓名、平台徽标与作品数。左键点选，Ctrl/Shift 多选、Ctrl+A；可拖动多张到左侧收藏夹归类，或同级拖动重排。右键菜单：打开画师档案、重新抓取、收藏/置顶、移动到收藏夹、打开原平台主页、删除画师档案。选「重新抓取」会用该画师已保存的抓取目标启动抓取（`sync_eagle: true`，真实环境会写 Eagle；无目标时提示先填目标）。
- **颜色归属（Round 31 用户修正，20:19；终版已落盘）**：颜色加在**左侧目录树（收藏夹）**上——目录行右键「指定颜色」选择颜色后目录行着色（可清除、失败回滚/提示、重启保留）；不是画师卡片。20:19 之前本轮曾实现的画师卡片右键「指定颜色」/卡片左缘色条已按用户要求移除（属于 Round 31 中间态、已废弃）；后端 `artists.color` 字段保留兼容但不作界面显示。目录颜色由 cate-backend/app-ui 落盘（`folder.color` GET/PATCH、目录右键调色板与行着色），QA Round 31 收尾专项与终验见 [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 与 `data/logs/qa_round31.md`；预览/验收不得对真实库写颜色，docs-qa 未写真实目录颜色。
- **详情改为右侧分栏（Round 31；旧三栏弹窗/覆盖整窗已过时）**：打开画师档案时，详情出现在主窗口右侧 `detailHost`，与左侧列表之间是可拖动的分隔条（比例 0.25–0.80 并记忆）；详情内「收起」、左上「← 返回画师列表」或 `Esc` 收起，切换顶部页面前自动收起。
  - 顶部横向区：头像/姓名、平台账号与社交/自定义链接、简介、所属收藏夹、分类与标签编辑（主分类下拉 + 单一自由细分标签集合，最多 10 个、每个 ≤16 字；「保存分类」PATCH `main_tag`/`sub_tags`，不改 `style_tags`，支持「放弃更改」与失败回滚）、收藏/置顶/**大师评级**（`is_master` 独立标记，可叠加；首页左侧有「大师评级」筛选行，详情头/列表按接口返回显示）。
  - 中部全宽：**优先显示后端直读 Eagle 文件夹的 `eagle_works` 画廊**（`GET /api/artists/<id>?include_eagle_works=1`；缩略图/原图走后端 `/api/eagle/media/<item_id>?kind=...` 直读，不写 Eagle）；同一相册 `(source, album_id)` 默认折叠为首卡 + 「相册 · N」徽标，可展开/收起；支持来源切换（Eagle / 爬虫作品 / 代表作）；Eagle 不可用或为空回退爬虫作品，仍无则回退代表作。**无完整作品时在中栏显示「代表作」**，抓到作品后自动切换；左栏不再有代表作区。
  - 底部可折叠「爬虫与图片管理」：逐平台抓取目标与状态（可单抓该平台/保存并全量，保留其它平台目标；ArtStation `/artists`→handle 归一化）、移出爬虫、删除画师（确认）、可搜索的 Eagle 文件夹关联选择器（刷新/保存/解除/失败回滚）。高度 <1000 且未手动切换时默认折叠；点标题区按钮展开/收起并记住偏好。**抓取开始/轮询中自动展开底部，并保留全局上浮进度条**（用户手动收起后仍可看上浮条进度；960×700 不再只能看到折叠面板）。
  - **DSH 自动分类**：画师档案页右上角 `DSH 自动分类 (N)` 打开原生对话框；默认「自动分类未分类画师」，可改选「只补齐二级分类」；打开时只读状态，点「开始自动分类」才 `POST /api/classify/run`，可轮询/停止/刷新/重试；关闭不取消后台。登录 Cookie 在「设置」页。
  - **关闭/返回口径**：详情用「收起」/返回按钮或 `Esc`；主窗口系统标题栏关闭按钮仍关闭整个应用。旧网页“详情抽屉右上 X”不适用。

### 4.2 作品查看器

- **视图与关闭（Round 31）**：查看器在主窗口内居中显示为约 72%×78% 的面板（最小 900×580；外圈半透明黑色遮罩），不再铺满整个宿主。**左上 `viewerCloseLeft` 与右上 `viewerClose` 两个 × 均可关闭**；点击查看器外的黑色遮罩也关闭；`Esc` 关闭并回到下层（从详情打开则回详情）。
- **切换**：左右方向键，或**图片左右两侧中部的悬浮 `‹` / `›` 箭头**（46×46；宿主较窄时自动内缩，避开关闭钮/底部栏）切换同组作品；首尾禁用不回绕。**旧版底部 caption 行右端的「‹ 上一张 / 下一张 ›」按钮已移除**，底部只保留鸟瞰缩略图/缩放等；仍支持缩放、平移、复制、鸟瞰条。静态原图缺失/损坏显示可理解占位；`.webm/.mp4` 视频走 **ffmpeg→临时 GIF→QMovie 备用解码**（Qt 5.15 原生 QMediaPlayer 实测仍解码失败；真桌面 probe 22/22、静态 59/59 为 10:30 历史证据，详见 §10.4.1）。独立顶层 `exec_()` 仅保留旧测试/兼容调用。

### 4.3 关注列表

![关注列表（1440×900）](app/screenshots/qt/audit/audit_following.png)

- 顶部四个统计卡：**总关注、新采集（待入档）、已入档、抓取失败**；下方为快捷分段「全部 / 待采集 · 未入档 / 已入档 / 抓取失败」、平台标签页（仅显示有数据的平台）、状态筛选（全部 / 未入档 / 已入档 / 抓取失败）与搜索框。
- **待采集快捷视图（Round 31）**：选「待采集 · 未入档」（`followingQuick_new`）只列 `in_archive=false` 的记录，可在其之上叠加平台/搜索；横幅显示待采集数与提示，可一键清除筛选回到全部。此视图的批量区显示专属 **「更新预览与信息」**（隐藏普通「更新预览」）；行内仍是「更新预览图」/「重试抓取」。见下。
- 每页 40 位；行内显示头像、姓名、平台、账号、简介/更新时间及状态按钮；批量区提供 **重试失败**、**更新预览**（普通视图，或待采集视图的 **更新预览与信息**）、**加入档案**（未入档），右侧「刷新」重读列表。

### 4.4 爬虫抓取

![爬虫抓取（1440×900）](app/screenshots/qt/audit/audit_crawler.png)

- 顶部平台筛选条给出八个来源及抓取数量；下方列出已建档的爬虫目标（头像、姓名、平台账号、作品数、上次抓取时间/状态、目标标签）。
- 点击卡片/「打开档案」进入画师详情；「查看作品」打开该画师作品灯箱；顶部「开始抓取」重跑抓取，完成后会触发 Eagle 同步（若启用/已有同步状态，可在 Eagle 页面查看）；抓取进度/错误在页面状态条显示。
- **爬虫直接上传 Eagle（Round 31 收尾起默认）**：抓取前必须先在详情为画师关联 Eagle 文件夹；后端抓取完成后经 `eagle_media.upload_crawler_works` 把新作品写入 Eagle，并把作品图的 `image/thumb` 改为 `/api/eagle/media/<item_id>?kind=...` 直读 URL，成功后清理本次本地临时图片，**不再把新抓取图片长期保存到本地镜像**。未关联文件夹时返回 400 `eagle_folder_missing`（“该画师尚未关联 Eagle 文件夹…”）；Eagle 写入失败/异常时**保留旧作品与旧图**、清理新增临时图并返回可读错误，不把失败说成成功。已带 `eagle_item_id` 且图片已是 http(s) 的旧条目不会重复上传；旧本地图片仍可只读展示。真实 Eagle 写入只能由用户主动抓取触发，docs-qa/QA 不代操作。
- **全站公网限速/串行**：所有爬虫与导入器的公网请求共享进程级最小间隔 **2.0s**，可用环境变量 `ARTIST_COLLECTOR_CRAWL_INTERVAL` 覆盖（非法值回退 2.0；0/负数关闭；loopback 本机地址不等待）。爬虫强制单 worker；米画师/微博下载 worker=1；importers 的 Pixiv 详情改为串行。说明见 [`docs/architecture.md`](docs/architecture.md) §9.2 与 `app/crawl_policy.py`。
- **X 资料关联链接**：抓取 X/Twitter 资料成功后，从 bio/website/entities 提取并归一化关联链接，保存到 `data/crawler/profiles/<artist_id>.json` sidecar，`GET /api/artists/<id>` 顶层返回 `linked_accounts`（列表接口不返回；`crawl_artist` 非空才带）。只读展示/聚合，不自动抓取其他平台、不自动合并档案、不改 curated；没有合并 UI/自动清理。详见 [`docs/architecture.md`](docs/architecture.md) §9.2 与 `app/crawl_links.py`。
- 抓取规则、各平台限制见第 6 节与 [`docs/following.md`](docs/following.md)、归档说明。

### 4.5 Eagle 归档

![Eagle 归档（1440×900）](app/screenshots/qt/audit/audit_eagle.png)

- 顶部统计：Eagle 文件夹总数、已关联画师数、根目录内数量（如已绑定根文件夹）；下方只读说明、绑定根 ID、筛选芯片（全部 / 已关联 / 未关联 / 根内）、搜索与文件夹列表，显示每个 Eagle 文件夹名、是否已关联到某位画师、作品数等。
- **可读而不强制写**：浏览/关联画师不会自动把作品写入真实 Eagle；真正写 Eagle 发生在「同步」操作。Eagle 页页头另有「检测并修复图片」：先调用 `POST /api/eagle/repair-images {"dry_run": true}` 只读检测；仅当发现破损且你在确认框中明确同意后，才发送 `{"dry_run": false}` 重新下载修复。检测/修复失败保留失败项并可重试，不会把未修复说成成功；修复也不等于同步到 Eagle。同步记录在 `data/eagle_state.json`。**10:45 起检测/修复扫描范围还包括已建档画师的本地代表作预览（curated/imported，去重；avatar 不纳入）；Eagle 库内副本/缩略图不在范围内。** 另：详情中栏已支持**只读 Eagle 画廊**（`GET /api/eagle/folders/<id>/works` 列文件夹作品、`GET /api/eagle/media/<item_id>?kind=thumb|...` 直读并支持 HEAD/Range），这是直读，不是同步写入；已关联画师详情优先展示 `eagle_works`。

### 4.6 设置

![设置（1440×900）](app/screenshots/qt/audit/audit_settings.png)

- **自动同步与自动抓取**：启用自动同步、启用自动抓取（来源复选框）、间隔（小时）等；保存后生效。后端由 `--no-scheduler` 启动时不会自动跑。
- **安全模式**：勾选后过滤可能含 R18 的媒体；红利/敏感平台（如 Pixiv R18）能否抓到还取决于你的平台账号/设置与来源。
- **登录 Cookie（进阶）**：Pixiv、Twitter/X、微博三行各有「浏览器登录」按钮（进行中显示「取消登录」），调用 `POST /api/crawler-auth/login` 并由后端打开真实浏览器登录窗口；页面按约 1 秒间隔查询 `GET /api/crawler-auth/login`，成功自动保存并刷新「已配置」状态，取消/失败/超时会给出中文提示，不显示 Cookie 明文。仍可手动粘贴 Cookie 后保存；全部只存本机 `<data>/crawler_auth.json`。**真实账号登录需你自己在浏览器窗口完成**；自动化仅覆盖 fake API 的启动/轮询/成功/取消/忙时禁用与真实 8788 只读登录状态 `idle`，未宣称已完成真实账号登录。
- **Chrome 关注采集插件卡**：展示扩展/打包路径、安装步骤、复制路径与「打开关注列表」（在浏览器打开本地关注页，不是唤起 Qt 窗口）；注明支持的平台与小红书仅头像限制。真实采集仍需你在 Chrome 中登录平台并打开关注页。
- **关于/数据**：显示项目路径、数据位置、版本等；README/API 见本文件。

---

## 5. Chrome 关注采集插件与关注列表

关注列表解决的场景：某个平台里你关注了一长串画师，但只想把其中一部分收进本地档案，或想先生成预览再决定。浏览器插件负责「**在你已经登录的 Chrome 页面里采集当前页/全部关注**」，采集结果发给本机服务，Qt 内的关注列表负责「预览、加入档案、更新、移除」。

### 5.1 安装插件（一次性）

1. 解压/保留项目的 `extension/` 目录；如使用打包产物，可在 `dist/画师收集器-关注采集插件.zip` 找到扩展（由 `python -X utf8 tools/pack_extension.py` 生成，SHA 见发布记录）。
2. 在 Chrome/Edge 打开 `chrome://extensions`，开启右上角「开发者模式」。
3. 点「加载已解压的扩展程序」，选择 `extension/` 目录（不要选择 zip 内部；请先解压）。
4. 建议把扩展固定到工具栏。弹窗底部「本地服务地址」默认 `http://127.0.0.1:8788`，点「保存并检测」确认连接；「打开关注列表」会在浏览器新标签页打开本地服务的 `/#/following` 页面（旧网页关注页，仍由后端提供），**不会唤起 Qt 窗口**；日常请在 Qt 的「关注列表」页查看/操作。
5. 扩展权限与字段说明见 [`extension/README.md`](extension/README.md)；它不发广告、不上传云端、不主动导出你的浏览器 Cookie；只读取你当前打开的关注页面的公开/可见资料，并把采集结果 POST 给 `http://127.0.0.1:8788/api/following/collect`。

### 5.2 采集步骤

1. 先启动画师收集器（exe 或 `python app\desktop.py`），确认后端健康。
2. 在 **Chrome** 中登录你想采集的平台（例如 Pixiv、X/Twitter、Bilibili、微博、小红书、ArtStation、米画师）。**真实登录必须由你在 Chrome 里亲自操作**；本项目不代你登录，也不保存你的平台密码。
3. 打开该平台的「关注/正在关注」页面（如 Pixiv 的关注用户列表、X 的 Following）。让列表滚动加载出你想采集的人。
4. 点扩展工具栏图标：
   - **获取本页**：采集当前已加载到页面里的关注用户，适合先试一位或当前视口/当前页；
   - **获取全部**：插件会按平台适配器翻页/滚动采集关注列表（受平台实际分页、登录状态、限流影响；失败会给出可读提示，不会无限重试）。
5. 成功提示会包含新增/更新/去重后的数量；随后在 Qt 的**关注列表**页点「刷新」即可看到。采集是增量的：同一用户按平台 + 用户 ID 去重，重复采集不会产生重复行，已入档/归档标记不会因再次采集丢失。
6. 平台支持与限制：

| 平台 | 关注采集支持 | 说明 / 限制 |
| --- | --- | --- |
| Pixiv | ✅ 本页 / 全部 | 使用已登录会话读取关注用户分页；分页修复后支持多页。遇登录失效/验证码需在 Chrome 重新登录/完成验证。 |
| Twitter / X | ✅ 本页 / 全部 | 受 X 页面结构与限流影响；未登录/受保护账号可能只能采到部分。 |
| Bilibili | ✅ 本页 / 全部 | 以实际适配器可读页面为准；接口变更可能影响。 |
| 微博 | ✅ 本页 / 全部 | 需已登录；关注页动态加载/反爬可能使「全部」不完整，可多次获取本页。 |
| 小红书 | ✅ 仅采集关注/用户资料；**预览仅头像** | 采集器会把小红书条目送入列表，但更新预览时自动排除（`skipped`），不会从主页批量抓作品；只能先用「加入档案」保留头像与资料。作品展示请用爬虫/手动添加。 |
| ArtStation | ✅ 本页 / 全部（以扩展适配器支持为准） | 站点结构/反爬变化可能导致抓取不全。 |
| 米画师 | ✅ 本页 / 全部（以扩展适配器支持为准） | 同上；受限页面可能需要重新登录。 |
| **Gelbooru** | ❌ 不支持关注列表 | Gelbooru 没有“关注用户列表”概念（账号收藏夹/标签订阅不是关注列表）；不要期待插件在 Gelbooru 上采集关注。Gelbooru 仅作为作品爬虫来源，且需要本机 Grabber CLI（见第 6 节）。 |

> 提醒：真实平台登录采集的最终可用性依赖平台当时页面/风控/账号状态，**自动化测试只能覆盖适配器逻辑、模拟页面与本机接口，不等于任意真实账号都能无阻采集**。真实冒烟由你/Lead 在浏览器中完成，结果与限制记录在 [`docs/following-verification.md`](docs/following-verification.md)。

### 5.3 在 Qt 关注列表中操作

| 你想做的事 | 操作 |
| --- | --- |
| 查看新采集的人 | 进入「关注列表」，点右上「刷新」。新采集的通常处于「待采集 · 未入档」。 |
| 只看待采集 | 点快捷分段「待采集 · 未入档」（只列未入档），可叠加平台/搜索；横幅可清除筛选。 |
| 筛选 | 快捷分段（全部 / 待采集 · 未入档 / 已入档 / 抓取失败）、状态下拉（全部 / 未入档 / 已入档 / 抓取失败）、平台标签和搜索框可叠加；右侧显示命中数。 |
| **加入档案** | 行内「加入档案」加入单个（只保存头像与基本资料）；批量「加入档案」按当前筛选把未入档者分批加入（每批 40 位顺序执行，可取消）；成功后该行显示「打开档案」，状态变已入档，计数更新并从待采集移出。 |
| **更新预览图 / 更新预览** | 行内按钮文字是 **「更新预览图」**（失败项显示「重试抓取」），普通视图批量按钮是 **「更新预览」**；它们生成/刷新预览，**未入档者会先自动建档**（仅头像/基本资料仍可用「加入档案」）。每批最多 4 位顺序执行，可取消；失败保留旧预览并标抓取失败，之后变为「重试抓取」。批量「重试失败」只重试当前筛选内失败者。 |
| **更新预览与信息**（待采集专属批量） | 在「待采集 · 未入档」视图的专用批量按钮：只处理当前筛选内未入档且支持预览者，每批 4 位；后端自动导入建档并更新预览，完成后自动从待采集移出。仅小红书或仅头像条目会提示不支持自动更新，可逐行「加入档案」移出。单行仍点「更新预览图」，同样会自动建档。 |
| 查看已入档画师 | 行内「打开档案」（或爬虫页卡片）打开详情（Round 31 为右侧分栏）；仍可返回关注列表。 |
| 移除关注记录 | 行内「移除记录」。**只删关注列表里的这一条，不会删除已创建的画师档案、作品或预览图**；如需删画师请在画师档案里另行删除。 |
| 取消批量 | 批量进行中可在进度区域取消当前批次；已完成的批次不回滚，未开始的停止。 |
| 刷新失败 | 失败行保留上次成功预览与资料，错误信息可读；点「重试抓取」；若平台登录过期，先在 Chrome 重新登录再采一次/重试。 |

- 手动更新预览时若失败：原条目仍在，不会丢头像/关注记录；后台会保留上一次可用的预览与 `preview_error` 供重试；未入档自动建档失败/预览完全无图时可能仅保留头像占位并可重试。
- 真实后端会调用平台抓取/公开页面；**离线验收用隔离副本与 mock，不依赖外网**。若平台要求登录，预览可能失败并在界面提示；这不是把记录删掉的理由，先重试或先加入档案。

### 5.4 关注数据文件

- 关注列表存于 `data/following_inbox.json`（统一 JSON，不再依赖旧版零散缓存）。每条含平台/用户 ID/姓名/头像 URL/简介/关注页来源/采集时间/是否已入档/关联 `artist_id`/预览更新时间/预览错误等字段。迁移/损坏时的恢复策略见后端模块与 [`docs/following.md`](docs/following.md)「数据与排障」。请勿手工编辑正在运行的文件；备份后再改。

### 5.5 关注 API 摘要

- `POST /api/following/collect`：接收扩展采集的条目，按平台+用户 ID 去重合并，返回新增/更新/跳过计数；无效单条会跳过并报告，不让整批失败。
- `GET /api/following`：读取收件箱（含条目、统计、更新时间；支持筛选参数由后端定义）。
- `POST /api/following/import`：将关注条目加入档案（单条/批量，返回结果）；不做重复建档。
- `POST /api/following/refresh`：手动更新预览（可指定 ID；未入档先自动入档；失败保留旧预览并记录错误；小红书 `skipped`）。
- `POST /api/following/remove`：只移除关注记录，不删档案/媒体。
- 具体字段与错误码以 [`docs/following-verification.md`](docs/following-verification.md) 和 `app/following.py` 为准；不要从未经校验的响应猜测字段名。

---

## 6. 八个来源与抓取边界

后端 `app/crawlers/` 支持八站。插件关注采集与爬虫作品抓取是两套逻辑，不要混用：

| 来源 | 用途与说明 |
| --- | --- |
| **Pixiv** | 画师档案/作品、爬虫与预览；R18 内容需账号设置/R18 开关，并由 `safe_mode` 进一步过滤。 |
| **Twitter / X** | 画师资料、媒体推文与预览；受实例风控/限流影响。 |
| **Gelbooru** | 仅作品爬虫；依赖本机 Grabber CLI（Grabber.exe 路径配置/自动查找），以 `--ignore-error --no-login --json` 调用，超时约 240 秒；**没有关注列表**。 |
| **ArtStation** | 仅公开封面/资料，不做详情全量；若需更多内容用其公开链接或手动。 |
| **Bilibili** | 公开动态/opus、账号信息与媒体；以当时接口可达为准。 |
| **米画师** | 浏览器辅助/公开页面解析；受登录与页面变更影响。 |
| **微博** | 浏览器辅助/公开页面；需登录 Cookie 时可在设置（或旧网页）保存；可能触发验证。 |
| **小红书** | 仅带 `xsec_token` 的公开单篇作品可抓；**不支持主页全量**；关注条目预览仅保留头像（自动跳过）。 |

- 抓取需要网络；离线环境可在隔离副本用注入/mock 验收。
- `safe_mode` 开启后会过滤可能含 R18 的媒体，但无法保证平台把 R18 正确标注；请自行判断访问与保存合法性，遵守各平台条款与当地法律。
- 抓取结果/失败会记录状态；不要把平台临时验证码/限流误认为程序崩溃。具体排障见 `docs/following.md` 与归档。

---

## 7. Eagle 归档

- 数据：`data/eagle_state.json` 记录已绑定根文件夹、画师关联文件夹与导入结果；真实 Eagle 文件夹/条目由本机 Eagle 应用提供，本软件不强行创建/修改真实文件夹（关联操作只在用户主动保存时写入状态；Eagle 同步按你的设置执行）。
- 同步完成后，界面/状态显示已导入数量、失败项和上次时间。遇到 Eagle 未运行、目录无权限、文件夹被删等，会报告错误并保留待重试状态；重新同步不会重复导入已有条目（按状态与去重规则）。
- 媒体修复：当作品索引/预览文件损坏或缺失时，可在 Qt Eagle 页点「检测并修复图片」（先只读检测，确认后才修复），或直接使用后端媒体修复接口 `POST /api/eagle/repair-images`（`app/media_repair.py`，契约见 [`docs/media-repair.md`](docs/media-repair.md)）。`{"dry_run": true}` 只读报告、不落盘不发下载；真实修复只重建可修复的媒体文件并保留失败项供重试，不会把损坏伪装成修复成功。真实执行恒返回 HTTP 200，是否成功看响应 `ok`/`repaired`/`failed`。修复与 Eagle 同步是分开的，修复后按需手动同步。**覆盖范围（10:45 起）：crawler 完整作品 + curated/imported 档案的本地代表作预览；不修 Eagle 库副本/缩略图。全量扫描已做并发优化：旧基线真实只读 113.9s → eagle-dev 报 22.25s（109.56→22.25s，≈4.9×），docs-qa 11:18 独立直接调用 dry-run **24.21s**、checked/healthy=2228/2228、broken=0；docs-qa 11:19 复测 70 tests OK、路由 310/310；Qt dry-run 客户端超时 330s / 真实修复 900s（eagle-dev，fake UI 118 checks）。在盘代码已含优化；**11:38:46 Lead 重启后、当时真实 8788 为 PID 3036（历史；14:18:58 起曾为 PID 46964（历史；后续 17:05 只读为 PID 41160，实时以只读 health 为准））；Lead 11:39:41 只读 dry-run HTTP 200 / 32.58s / 2228 healthy / 0 broken（11:xx 时点快照，数据动态）；11:18 前 PID 21800 与“不重启”为重启前历史**；113.9s 为优化前历史、22–24s 为直接只读基准、32.58s 为最终重启后 HTTP 实测；详见 §交付后补丁追记与 `docs/media-repair.md` §1.1。真实 `data/` 不应在验收中写入；验收使用隔离副本。**
- `.webm` 媒体：爬虫/媒体修复的存储与静态服务支持（`.webm` 白名单、`video/webm`、单段 Range→206、不可满足→416）。Qt 查看器支持 `.webm/.mp4` 条目：**真 Windows QPA 实测（10:30）原生 QMediaPlayer 仍解码失败（InvalidMedia / 0x80040266，无帧、无进度、屏幕像素差 0）**；实际可用为 **ffmpeg→GIF→QMovie 备用解码，真桌面真 QPA 22/22 PASS**（暂停/恢复/坏片错误/无 ffmpeg 中文提示/重试/切回静态/退出清理），静态回归 59/59，旧 offscreen 19/19 保留；详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.4.1 与 [`tools/_probe/qt_viewer/README.md`](tools/_probe/qt_viewer/README.md)。

---

## 8. 数据与目录

运行时数据默认位于项目 `data/`（服务器可用 `--data-dir`、`--media-dir` 指向隔离目录）。常用：

| 路径 | 内容 |
| --- | --- |
| `data/curated/artists.json` | 已建档画师（档案、分类、收藏夹/置顶、代表作索引等）；**手工编辑前备份并停服务**。 |
| `data/following_inbox.json` | 关注列表收件箱（见第 5 节）。 |
| `data/crawler_state.json` | 爬虫目标与抓取状态。 |
| `data/settings.json` | 设置；`enabled` 控制自动同步、`sync_eagle` 控制自动写 Eagle、`safe_mode` 安全模式、`sources` 抓取来源、间隔等。隔离验收中务必设为 `enabled=false, sync_eagle=false`。 |
| `data/crawler_auth.json` | 三个平台的 Cookie（仅本机，敏感，勿分享/勿提交）；服务只回报是否已配置。 |
| `data/eagle_state.json` | Eagle 根/关联/同步状态。 |
| `data/images/` | 原图、头像、预览图等媒体（按作品/哈希/画师分层；不要随意移动）；媒体根可用 `--media-dir` 覆盖，以隔离验收或备份迁移。 |
| `data/logs/` | 桌面启动、抓取、DSH 分类运行等日志；可能含 URL/平台账号但不应含明文 Cookie。 |
| `app/screenshots/qt/` | Qt 最终界面与查看器截图（主证据）。 |
| `app/screenshots/following-docs/`、`app/screenshots/new-requirements-qa/` 等 | 旧网页/following 验收历史截图，仅作历史参考。 |
| `dist/画师收集器-关注采集插件.zip` | 扩展打包产物。 |
| `tools/pack_extension.py` | 重新打包扩展并做白名单/体积校验。 |
| `tools/build_launcher.py` | 重建/校验 exe。 |

备份建议：停后端后复制整个 `data/`（至少 `curated/artists.json`、`folders.json`、`following_inbox.json`、`eagle_state.json`、`settings.json`、`crawler_state.json` 与 `crawler_auth.json` 若需要）；恢复时整目录还原并检查 Eagle 关联路径。项目不代你上传/同步到云端。

**动态数据提醒**：真实库正在被你持续使用，本文不写死画师/作品数量。需要时读取 `/api/stats`、`/api/following`、`/api/eagle/folders`。例如：

- 2026-12-19 07:16:44 只读快照：461 位 / 1,579 件；关注 679（新 220 / 已入档 459 / 失败 179）；爬虫 1 位 154 件；Eagle 859 个文件夹、2 个已关联；DSH 全量写回 195、持久 `classified_by=dsh` 185 位；媒体同步 `error` 状态（failed 5）。当日较早的旧网页版曾只有 27 位/155 预览/85 爬虫件/Eagle 2 夹，均已过时。
- 2026-12-19 08:42:50 只读快照（用户仍在操作）：**461 位 / 1,869 件**；categories 未分类 251 / 已分类 210（with_subtags 210, missing_subtags 0）；following 679（新 219 / 已入档 460 / 失败 130，updated 07:30:41）；爬虫 1 位 154 件；Eagle 859 夹、已关联 2；Crawler Auth Pixiv/Twitter 已配置、Weibo 未配置；分类状态 done（mode missing_subtags，15/15）。数值只作时间点快照，交付时以实时接口为准。
- 2026-12-19 09:15:04 交付前只读复核（健康 PID 11312，`ok=true`，用户仍可能继续操作）：**461 位 / 1,869 件**（last_updated 07:30:18）；categories 未分类 251 / 已分类 210 / with_subtags 210 / missing_subtags 0；following **679**（`new_count=219`、`archived_count=460`、`failed_count=130`，updated 07:30:41；全部 Pixiv）；爬虫 1 位 154 件、running=false（started 06:50:05 / finished 06:50:56）；Eagle 859 夹、linked_count=2、root `MXTHW8G7OPUXW`；Crawler Auth：Pixiv/Twitter 已配置（06:44:42 / 06:46:06）、Weibo 未配置；最近分类 run `20261219-072051-a06298` done、15/15。只读 GET，未写真实库/Eagle。
- 2026-12-19 10:42 媒体覆盖只读 dry-run（eagle-dev 任务报告，docs-qa 只读核对日志；直接调用 `repair_images(dry_run=True)`，非 HTTP、未写文件）：**checked=2228 / healthy=2228 / broken=0 / would_repair=0 / failed=0**（crawler 172 + profiles 2056）。真实数据在任务期间仍在变化（10:38 新增 `pixiv_126793148` 的 18 件爬虫作品，故 crawler 由 154→172）；该时间点数字不应当作固定断言。证据 `tools/_eagle_repair_real_offline_dryrun.log`、`tools/_eagle_repair_coverage_report.md`。
- 历史中间态：2026-12-19 11:03–11:04 只读快照（真实 8788 PID 21800，10:50 启动；全部 GET）：**462 位 / 2056 件**（pixiv 461 + xiaohongshu 1）；categories total 462 / unclassified 147 / classified 315 / with_subtags 315 / no_subtags 147 / missing_subtags 0；classify status 当时 running（run `20261219-105540-4048e3`，中间态 processed 96/171、written 24）；following 679 / new 218 / archived 461 / failed 99（updated 09:54:10）；crawler 2 位 / 172 件（running=false；started 10:38:14 / finished 10:38:17）；Eagle total 860、linked_count 3、root `MXTHW8G7OPUXW`。DSH 最终结果见顶部与 `docs/qt-verification.md` §10.7.1；11:18 后真实只读扫描 2228 healthy / 0 broken（docs-qa 直接调用，24.21s）。
- **重启前在线快照（历史；2026-12-19 11:24:23 只读；PID 21800，当时用户桌面 PID 35060 仍打开；Lead 11:27 的“不重启”决定已被 11:38:46 最终重启取代）**：真实 8788 运行中仍为 **PID 21800**（health `ok=true`，version 1.0.0），是 11:18 前加载的进程（未加载 11:10 并发优化；不写“已重启”）。**462 位 / 2056 件**（动态）；categories total 462 / classified 365 / unclassified 97 / with_subtags 365 / no_subtags 97 / missing_subtags 0；DSH run `20261219-105540-4048e3` **done**，mode unclassified，total 171 / processed 171 / written 74 / unclassified_kept 97 / failed 0 / skipped 0 / conflicts []，10:55:40→11:10:24；following **679 / new 218 / archived 461 / failed 99**（updated 09:54:10）；Eagle total 860 / linked_count 3 / root `MXTHW8G7OPUXW`。数据随用户操作实时变化，以上仅该时点；未执行真实修复写入、未触碰真实 data/Eagle。
- **上一轮交付时在线快照（历史；2026-12-19 11:38:46 重启后，docs-qa 11:43 只读核对 PID 3036，Lead 11:45 定稿；已被 14:18:58 重启取代）**：health `ok=true`、`pid=3036`（当时 462 位 / 2056 件，scheduler alive）；categories total 462 / classified **365** / unclassified **97** / with_subtags 365 / missing_subtags **0**；DSH run `20261219-105540-4048e3` **done**：171/171 已尝试，written **74**，unclassified_kept **97**，failed **0**，skipped **0**，conflicts []（10:55:40→11:10:24；97 位是信息不足有意保留，不是失败）；following **679 / new 218 / archived 461 / failed 99**（updated 09:54:10）；Eagle **total 860 / linked_count 3 / root `MXTHW8G7OPUXW`**；最终重启后只读 dry-run **32.58s / 2228 checked、2228 healthy、0 broken**（Lead 11:39:41；`data/logs/server_final_dryrun.json`）。Qt 11:42:06→11:46:05 打开后已由用户正常关闭；最终窗口以 Lead 交付说明为准。数据随用户操作实时变化，以上仅该时点；docs-qa 全程未写真实 data/Eagle、未重启真实服务（最终重启与 dry-run POST 由 Lead 执行）。
- **上一轮交付时在线快照（历史；12:10 轮最终重启后；docs-qa 2026-12-19 14:20:45–14:21:29 只读，Lead 14:20–14:23 定稿；已被 17:05 PID 41160 / Qt 39028 取代，最新见上一条；当时数据动态变化）**：真实 8788 后端 **PID 46964（14:18:58 重启）**；新版 Qt **PID 46052（14:21:07，`desktop.log reuse backend pid=46964`；旧 42396 已关闭）**，Lead 14:21 捕获 live desktop `app/screenshots/qt/final/desktop_live_1422.png`（4 列/侧栏 5 根/关注 218/爬虫 2；用户正在使用，动态值）。docs-qa 只读 API（PID 46964）：health `ok=true`、**462 位**（`generated_at 12:12:45`）；stats **2128 件**（pixiv 461 + 小红书 1；较 11:24 的 2056 件增加，变化属用户操作）；categories classified **365** / unclassified **97** / with_subtags 365 / missing_subtags **0**；DSH run `20261219-105540-4048e3` **done**：171/171 已尝试、written 74、unclassified_kept 97、failed 0、skipped 0；following **679 / new 218 / archived 461 / failed 87**（updated 12:14:30；new_count 为动态值）；crawler **2 位 / 172 件**（154+18，running=false）；folders **5**（画师、穿搭、Coser、游戏/资讯、萝莉）；Eagle **total 860 / linked_count 3 / root `MXTHW8G7OPUXW`**；`/api/crawler-auth` Pixiv/Twitter 已配置、Weibo 未配置。**PID 46964 / Qt PID 46052、14:21 捕获；数据随用户操作实时变化，以上仅该时点；docs-qa 全程 GET，未写真实 data/Eagle。**
- **17:05 新一轮交付时在线快照（docs-qa 2026-12-19 17:05 只读，用户仍在操作，动态）**：真实 8788 后端 **PID 41160**（health `ok=true`、version 1.0.0）；新版 Qt **PID 39028（16:59:11 由 `画师收集器.exe` 启动，Lead 17:08 口径）**。docs-qa 只读 GET：`/api/categories` classified **365** / unclassified **97** / missing_subtags **0**；`/api/following` **679 / new 218 / archived 461 / failed 87**（updated 12:14:30）；`/api/crawler` running=false；`/api/eagle/folders` **860 夹 / linked 3**（root `MXTHW8G7OPUXW` 画师收集器）；`/api/folders` `count=8`（该时点，含根重名情况由用户操作产生）；`/api/classify/status` **done**，run `20261219-105540-4048e3`：total/processed **171/171**、written **74**、unclassified_kept **97**、failed/skipped 0，10:55:40→11:10:24（elapsed 884.4s）；`/api/stats` 的计数在 `stats` 字段（动态读取；17:00 Lead 口径为 461 位）。只读 GET，未写真实库/Eagle。
- **Round 31 只读快照（docs-qa 2026-12-19 20:06:03–20:06:04；用户仍在持续操作，动态）**：真实 8788 `/api/health` → `ok=true`、`pid=35244`、`version=1.0.0`、scheduler alive、data available、artists **647**（generated_at 20:05:49）。`/api/stats` → **2,699 件**（pixiv 646 + 小红书 1），主分类 facets：插画师 369 / 游戏/资讯 1 / 未分类 277；`/api/following` → **679**（待采集 `new_count=33`、已入档 646、抓取失败 186，updated 20:05:49；平台当前仅 Pixiv 679 条）。仅 GET，未写真实库/Eagle；数值随用户操作变化，最终交付以届时实时接口为准。

---

## 9. 主要 API 摘要

本地服务默认 `http://127.0.0.1:8788`，JSON API（`GET /api/health` 无需鉴权；仅本机，不对外暴露）。常用端点：

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 服务健康/版本/PID（桌面复用判断用 `service: 画师档案库`）。 |
| `GET /api/stats` | 画师/作品/平台等总数。 |
| `GET /api/categories` | 分类统计（total_artists、unclassified、classified、with_subtags、no_subtags、missing_subtags）。 |
| `GET /api/folders` | 浏览收藏夹及数量。 |
| `GET/POST/PATCH/DELETE /api/artists…` | 档案列表/详情/导入/修改/收藏夹/删除等（按后端路由；Qt 通过 `qt_app/api.py` 调用）。 |
| `GET/POST /api/import` | 导入（旧网页批量导入入口仍属后端能力）。 |
| `GET /api/feed` | 作品流/浏览辅助。 |
| `GET/POST /api/settings` | 读取/保存设置（自动任务、安全模式、来源等）。 |
| `GET /api/crawler`、`GET /api/crawler/status`、`POST /api/crawler/run` | 爬虫目标/状态/启动抓取。 |
| `GET/POST /api/crawler-auth`、`POST /api/crawler-auth/login`（GET 状态/取消 POST …/cancel） | 平台 Cookie 配置；Qt 设置页「浏览器登录/取消登录」与旧网页登录窗口均调用这些接口，Qt 约 1 秒轮询状态，成功后自动保存并刷新；界面不回显明文。 |
| `GET /api/eagle/status`、`GET /api/eagle/folders`、`POST /api/eagle/sync`、`POST /api/artists/<id>/eagle-folder` | Eagle 状态/只读文件夹/关联/同步。 |
| `GET /api/sync/status`、`POST /api/sync` | 旧同步任务/触发。 |
| `POST /api/classify/run`、`GET /api/classify/status`、`POST /api/classify/cancel` | 分类统计/DSH 自动补标：**Qt `ClassifyDialog` 已调用**（打开读 categories/status，点击「开始自动分类」才 POST run；支持 `unclassified` 与 `missing_subtags` 两种模式、轮询、停止、恢复；关闭对话框不取消后台任务）；旧网页入口仍保留。 |
| `POST /api/eagle/repair-images` | 媒体损坏修复 dry-run/真实修复（已接线；仅 POST，业务失败仍返回 HTTP 200 并在 `ok/items` 中体现）；参数、状态与安全边界见 [`docs/media-repair.md`](docs/media-repair.md)。 |
| `POST /api/following/collect`、`GET /api/following`、`POST /api/following/{import,refresh,remove}` | Chrome 扩展关注采集与关注列表操作（见第 5.5 节）。 |
| `POST /api/open-url` | 在系统浏览器打开链接（仅 http/https 白名单）。 |

- 后端默认只监听本机回环；`--host` 若放开需自行承担安全风险（Cookie/档案是明文本机数据，不要暴露到不可信网络）。
- API 完整方法/错误码以 `app/server.py` 分派与对应模块为准；旧网页接口仍可能保留，但 UI 不再以旧页面为主。

---

## 10. 测试、验收与截图

先在项目根目录、使用 `python -X utf8` 运行；只读数据检查可以直连真实库，任何**写入/抓取/Eagle/修复**验收必须使用隔离 data 副本与独立端口（例如 8797；不要碰正在使用的 8788）。

### 10.0 当前轮（Round 31 收尾 / Round 32 增补）测试与验收

- **独立 QA 终版**：`data/logs/qa_round31.md`（沿用 round31 编号，含 Round 32 收尾项）；截图 `app/screenshots/qt/round31-qa/`。QA 终版矩阵 **586 PASS / 0 FAIL**：A/B 76、D 192、E 50、G 112、H 49、R32 后端 20 + Eagle 只读 12 + 大师 UI 16 + 拼图 59；最终复跑 22:59 前，三处中途失败（D 遮挡 188/4→192/0、H 单次缩窄夹 1090 的 45/4→49/0、拼图 tile 偏移→59/0）均已修复；无未解决 P0/P1，1 条 P3 观察（站点切换后「访问」href 要等输入/失焦才刷新）。证据：`data/logs/qa_round31.md`（23:03:36，22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`）与 `app/screenshots/qt/round31-qa/` 28 文件。**QA 报告 §5.3 未独立验证（取证时点）**：真实账号登录、真实 Eagle 写入/解绑/同步、真实平台抓取/限速链路、全局限速与 X 关联链接（task-55）、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽；QA 报告落盘时未见桌面 Qt（39164 于 22:43:32 关闭），**随后最终 Qt PID 6612 于 23:08:56 启动，由 Lead 23:09 截图确认、docs-qa 23:10 只读核对 health/进程（不是 QA 独立 UI 点击验收）**。真实只读 23:02/23:04：PID 1452、709 位、generated_at 22:31:25；最终 23:10 为 PID 21800、artists 709（真实数据由用户实时写入，可能继续增加）；真实 curated hash 在窗口内因外部写入漂移，不声称全量 hash 不变。**网络边界**：真实登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。Web 基线另见 [`docs/new-features-qa.md`](docs/new-features-qa.md)（历史 06:22 版本，117 条全部 PASS 不等于本轮 Qt 构建）。
- **docs-qa 本轮只读核对（非独立 UI 自动化）**：22:41 与 22:50 只读 GET 快照；本地 markdown 链接校验；文档 mtime/字节统计；未写真实 `data/`、Eagle 或触发抓取。工作底稿见 [`docs/round31-notes.md`](docs/round31-notes.md)。
- **历史保留**：本节以下为 Round 31 中期、Round 28 及更早的命令/结果/截图索引，保留原样；其中旧 PID、95/95、184/184、旧 Web 1218/1218/166/166/934 等均不是当前轮终版结论，当前终版以 `data/logs/qa_round31.md`、§10.0 与 [docs/qt-verification.md](docs/qt-verification.md) §15 为准。

```powershell
# 数据一致性（只读；脚本实际位于 tools/）
python -X utf8 tools\check_data.py

# 扩展
python -X utf8 tools\pack_extension.py --check
python -X utf8 tools\test_extension_adapters.py
python -X utf8 tools\test_following.py

# Qt 原生界面：只读全页审计（默认只读真实 8788，写截图/JSON 到 app/screenshots/qt/；不要点写按钮）
python -X utf8 tools\qt_ui_audit.py

# Qt 详情弹窗功能验收（offscreen + 内存 Fake API，不连真实 8788、不写 data）
python -X utf8 tools\test_qt_artist_dialog.py

# Qt 分类/DSH/筛选扩展验收（offscreen/mock）；14:45:10 为上一轮历史（Lead 14:24 复跑）；最新验收见 README 顶部、docs/qt-verification.md §13 与 QA 报告 §14
$env:QT_QPA_PLATFORM='offscreen'; python -X utf8 tools\test_qt_taxonomy.py   # 270/270 PASS，exit 0（links 28/detail 111/classify 94/page 37）
python -X utf8 tools\test_qt_category_filter.py   # pass=238 fail=0，rc=0；最新日志 data/logs/_lead_final_test_qt_category_filter.log（14:24；docs-qa 13:16 复跑 238/0）；app/screenshots/qt/subcats/ 下同名日志为 11:45 的 151 旧轮
python -X utf8 tools\test_qt_dsh_page_poll.py   # PASS（G2 首开 done 无误 toast/无静默刷新；running→done 仅一次刷新；关闭生命周期）；日志 app/screenshots/qt/subcats/dsh_fresh_page.log
# 最终代码复跑日志（11:39–11:48）：tools/_task17_final_taxonomy.log（270/270）、tools/_task17_final_artist_dialog.log（287/287）

# 只读全页审计（不弹模态）；app-ui 11:27：5 页/128 按钮/low=0/disabled=3/errors=0；QA 11:53:54 独立审计：5 页/185 按钮/0 low/12 disabled/0 errors/3 opened
python -X utf8 tools\qt_ui_audit.py --no-modals

# 媒体修复（10:45 起 16 项；临时目录 + 本机 127.0.0.1 HTTP fixture + mock，不碰真实 data）
python -X utf8 tools\test_media_repair.py

# 媒体修复覆盖回归（docs-qa 10:50 独立：test_media_repair 16 + test_media_fixes 54 = 70 tests OK，20.072s；日志 tools/_docsqa_task23_media_tests.log）
python -X utf8 -m unittest tools.test_media_repair tools.test_media_fixes

# 交付后媒体安全补丁（10:07 历史：当时新增 4 + 原 media_fixes 54 + 原 media_repair 9 = 67 OK；media_repair 已扩至 16，现命令为 74 tests）
python -X utf8 -m unittest tools.test_fetch_preserves_existing_media tools.test_media_fixes tools.test_media_repair

# 媒体路由回归（docs-qa 11:10 独立复跑修复后 fixture：PASSED=310 FAILED=0 TOTAL=310，exit 0，约 30s；日志 tools/_docsqa_task23_media_routes_retest.log；10:51 的 82/1 仅历史）
python -X utf8 tools/test_media_routes.py

# 可选：历史网页版验收脚本（旧版 UI/断言，仅归档参考；不要对真实 8788 运行）
# python -X utf8 tools\verify_following.py
# python -X utf8 tools\verify_new_requirements.py
# 旧 final_verify.py 绑定旧数据/旧网页断言，当前真实库不适用；详见归档
```

### Round 31 测试命令与证据（2026-12-19 19:00 后；当前轮，QA 终版已于 23:05 回填）

> **当前状态（docs-qa 20:26 草稿）**：Round 31 的 `new-features-qa` 最终报告**尚未落盘**（20:17 QA 告知预计 20:35–20:45；中间 fake 172/178、184/184 都不作为最终报告数字）。以下命令与数字是 owner 专项/回归记录，**不是 QA 最终矩阵，也不抵消旧套件 10 个红灯**；最终 QA 口径以 `docs/qt-requirements-audit.md` Round 31 版 + QA 最终消息为准，随后回填本节与 `docs/qt-verification.md` §14。**本轮独立回归 33 套中 23 rc=0 / 10 rc!=0，禁止写成全绿**（完整报告 `data/logs/_regression_round31_report.md`，20:16:18；红灯先分类见 §11）。

- **代表作预览压缩（执行约 20:49–21:02；Lead 21:05 核验）**：`tools/compress_representative_previews.py` 对 `data/images/imported/` 中的代表作预览做全量体积优化——**3281 个文件，3225 压缩、56 跳过（33 `not_smaller`、23 `format_or_small`）**，总大小 **8,931,507,753 B → 1,815,285,292 B**，节省 **7,116,224,461 B（79.68%）**。全部 3281 个文件经 PIL 校验通过，3504 个本地代表作引用 **0 缺失**；**仅覆盖 `data/images/imported` 中原文件名/格式**（最长边 1600，JPG q85、PNG 无损优化，GIF 跳过），不改 curated 数据与 Eagle。报告 `data/logs/representative_compress_report.json`。该数字是本次压缩任务的完成结果，不代表真实库其他媒体/目录也已压缩。

```powershell
# Round 31 关键套件（按模块，offscreen/Fake 或真 QPA；均不写真实 data/Eagle；命令前按需设置）
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 tools\\test_qt_grid_zoom.py             # 回归 runner：177/0（封面大小 70–150%、重置、滚动保持）
python -X utf8 tools\\test_qt_folder_align.py          # 440/0（目录图标对齐）
python -X utf8 tools\\test_qt_folder_tree.py           # 126/0
python -X utf8 tools\\test_qt_folder_tree_new_round.py # 45/0
python -X utf8 tools\\test_qt_following_new_round.py   # following-frontend：127/0（待采集快捷分段/批量4位自动入档移出/取消/部分失败/XHS）；旧 85 项 fake 85/85
python -X utf8 tools\\test_qt_category_filter.py       # 238/0
python -X utf8 tools\\test_qt_taxonomy.py              # 270/0
python -X utf8 tools\\test_qt_wheel_guard.py           # 11/0
python -X utf8 tools\\test_qt_image_viewer_embed.py    # viewer-dev：100/100（round31 版本；旧 61/61 为历史）
python -X utf8 tools\\test_artist_color.py             # 回归 9/0：仅历史 artist.color 后端字段；20:19 起卡片颜色 UI 废弃，不代表目录颜色已验收

# viewer-dev 真 MainWindow / 真 Windows QPA 专项（见 tools/_probe/qt_viewer/round31/REPORT.md；截图在 app/screenshots/qt/viewer_shell_*.png）
python -X utf8 tools\\test_qt_image_viewer_shell.py    # 50/50；静态 59/59、视频 offscreen 19/19 + 真 QPA 22/22
```

- **QA Round 31 最终报告（已落盘 23:03:36）**：`data/logs/qa_round31.md`（22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`；报告时间 23:02、证据冻结约 22:59），独立矩阵 **586 PASS / 0 FAIL**（A/B 76 + D 192 + E 50 + G 112 + H 49 + R32 后端 20 / Eagle 只读 12 / master UI 16 / 拼图 59）；截图 28 文件在 `app/screenshots/qt/round31-qa/`；三处中途 P2（D 遮挡、H clamp、拼图偏移）已修复复跑，无未解决 P0/P1、1 条 P3（站点切换后「访问」href 延迟）；未验证项/真实边界见 §11 与 QA 报告 §5.3。**不要把 `docs/qt-requirements-audit.md` 17:35:46 的 Round 28 历史版（84,092 B）当作本轮终版**；20:16 fake 184/0、20:14 只读 PID 35244/680 等为历史阶段，不混入 586。
- **独立回归（regression-runner）**：`data/logs/_regression_round31_report.md`（20:16:18；19:45:57–19:51:30 串行 33 套）**23 rc=0 / 10 rc!=0**，不能写全绿。全过项含 `test_qt_grid_zoom` 177、`test_qt_folder_align` 440、`test_qt_following_new_round` 127、`test_qt_image_viewer_embed` 100、`test_qt_taxonomy` 270、`test_qt_category_filter` 238、`test_qt_wheel_guard` 11 等；10 红灯按原因分类见 §11（真实 data 并发写守护 3、真实数据夹具 1、相册字段旧契约 1、旧三栏/覆盖层 Qt 断言 4+1 崩溃、真实 QSettings 未隔离 1；**无独立可归因的新功能回归，但按口径如实计红灯**）。
- **viewer-dev 专项（真逐项）**：真 MainWindow **50/50**（`tools/test_qt_image_viewer_shell.py`）、embed **100/100**、静态 **59/59**、视频 offscreen **19/19** + 真 QPA **22/22**；截图 `app/screenshots/qt/viewer_shell_{960,1440,1920,2560}.png`（公共别名 `viewer_panel_1440.png` 等）。真桌面原生 QMediaPlayer 仍失败，实际是 ffmpeg→GIF→QMovie 回退；`tools/test_qt_image_viewer_webm.py` 不存在（不是一条可运行套件）。
- **following-frontend 专项（owner）**：`test_qt_following_new_round.py` 127/0、旧 85 项 85/85；真实只读证据 19:24 13/13（当时 total 679/new 153/archived 526/failed 121，仅 GET、0 写入），当前数据已变（20:14 约 680）；截图 `app/screenshots/qt/round30/round30_01..21_*.png`、`round31/round31_01..04_*.png`（1440 fake 滚动）、`round31_real_01..05_1440.png`，说明 `app/screenshots/qt/round30/README_round30.md`。已知限制：提示文案在 1360 右端略贴边。
- **20:19 用户修正（目录带颜色，task-53/54）**：颜色归收藏夹目录树（`folder.color` GET/PATCH；目录右键调色板 + 行着色）；画师卡右键 8 色/左缘色条移除、`artists.color` 仅保留兼容不显示。**QA 终版：G 112/0（目录颜色/内联新建/includeSubfolders）、D 192/0（详情布局），仅隔离/Fake；真实目录写不在 QA 独立验证内；真实只读 22:41 目录 39/39 带 `color`、8 个设色。** 20:19–21:16 的“尚未验收/落盘中”为历史阶段。
- **960×700（高 <1000）抓取进度（Lead 20:19 定调；阶段记录）**：默认折叠「爬虫与图片管理」是设计取舍；旧 `test_qt_artist_dialog_progress.py` 的“默认可见进度文字”45/1 是旧断言未同步，保留在 `data/logs/_regression_round31_report.md`。自动展开底栏并保留上浮进度条的实现已落盘；QA 终版 D 192/0 覆盖 960/640 布局遮挡，但**未单列“抓取自动展开”独立复验**，需真实抓捕/实体复核，不写成 QA 通过。
- **视觉专项 / 其他 owner**：截至 23:05 未见 visual-qa / window-auditor 单独终版报告落盘；QA 终版矩阵（586/0）含 D 布局、master UI、Eagle 只读、拼图与真实只读截图等，未将 Round 28 的 visual 143/143/142、window 182/0 等混入；视觉观感由 QA 截图与 Lead 真实截图佐证，不另列独立 visual 通过数。

### Round 28 测试命令与证据（历史；2026-12-19 15:14 后冻结版，已被 Round 31 取代）

```powershell
# QA round-28 独立真机只读 + Fake/隔离写（真实只读 8788 PID 41160 + 新版 Qt PID 39028；不要对真实库点写）
# 复核用脚本与原始证据（QA 主写，docs-qa 未改）：data/logs/_nfqa_audit_round28_v2.py
# 结果：data/logs/_nfqa_qt_round28_v2.json、_nfqa_qt_round28_v2.stdout.log、_nfqa_qt_round28_v2.log
# 首跑 91/4 为旧脚本实时值/计数格式假阴性；17:06:17 v2 为 95/95 PASS、0 FAIL/errors/flash、29 shots

# 详情抓取进度/闪烁修复（offscreen + 内存 FakeAPI，不连真实 8788、不写 data）
$env:QT_QPA_PLATFORM='offscreen'; python -X utf8 tools\test_qt_artist_dialog_progress.py  # 263 PASS / 0 FAIL
python -X utf8 tools\test_qt_artist_dialog_new_round.py   # 205 PASS / 0 FAIL（旧 287/287 不回归）
python -X utf8 tools\test_qt_artist_dialog.py             # 287/287 PASS（历史基线回归）

# 文件夹树 task-40（FakeAPI/offscreen）
python -X utf8 tools\test_qt_folder_tree_new_round.py     # 45/0（页面创建/截图）
python -X utf8 tools\test_qt_folder_tree.py               # 120/0（根创建/重名拦截；旧日志见 app/screenshots/qt/task28）
python -X utf8 tools\test_qt_category_filter.py           # 238/0（已爬取/分类/搜索/文件夹组合）

# 窗口与弹窗审计（window-auditor task-33；真实只读探针不改库）
python -X utf8 tools\test_qt_popup_audit.py               # 182 pass / 0 fail
# 动态只读探针：data/logs/_window_audit_full_paths_probe2.py（非 Popup 顶层 Show=0）；watch 约 17:21 到期

# Eagle 提速/结构同步工具（eagle-dev task-41；未接 Qt、不真实写 Eagle）
python -X utf8 -m unittest tools.test_eagle_link tools.test_eagle_tree_sync  # 34 tests OK
python -X utf8 tools\bench_eagle_sync.py                  # mock loopback 基准；日志 tools/_t41_eagle_bench_80.json（12.85s→3.785s）
# 结构同步 dry-run：tools/eagle_tree_sync.py；日志 tools/_t41_tree_dryrun_final.json（applied=false, planned create 9）
```

- **本轮终态证据（docs-qa 17:38 按 QA 17:35:46 最终报告 §14 对齐；QA 报告为独立口径，队友专项单列）**：
  - **new-features-qa 最终报告** [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md)：mtime **17:35:46**、**84,092 B**、sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；§14 为最新最终口径、§13 为第 12 轮历史、§0–§12 为 task-21 历史。QA 独立口径：round-28 **95/95**（0 FAIL/errors/monitor_flash，29 张 1440×900，`data/logs/_nfqa_qt_round28_v2.stdout.log` 17:06:17、`_nfqa_qt_round28_v2.json` 43,604 B，截图 `app/screenshots/qt/requirements-audit/round28/`）；**R10 隔离真实 HTTP 写路径 21/21 PASS**（17:22:56 为唯一最终记录；8817 克隆副本 + 8818 mock Eagle；真实 10 文件 sha256 前后一致、真实 8788 PID 41160 未变、mock Eagle 零写、副本已清、8817/8818 已关）；**task-39 进度/轮询独立 offscreen+Fake 复跑 263/263 PASS、RC=0**（`_nfqa_qt_task39_progress.log`）。QA 未单列 G/I/J/E、未操作真实 Qt PID 39028、独立轮仅 1440×900；34 项矩阵：通过 25 / 部分 4（R15、R19、R28、R29）/ 未通过 0 / 进行中 0 / 未验证 4（R02、R22、R25、R31）/ 不适用 1（R04）。首跑 91/4、R10 中间 17/4 及 17/17 均为脚本断言/字段口径迭代，不是产品失败，不引为当前失败。真实网络抓取、真实 Eagle 写/同步/结构同步、真实账号登录、真实关注重试未执行；真实 8788 17:36 只读仍 PID 41160、462 位、scheduler alive。
  - window-auditor task-33：`test_qt_popup_audit.py` **182/0**（`data/logs/_window_audit_popup_audit_final.log`）；广域全路径探针非 Popup 顶层 Show=0（`_window_audit_full_paths_probe2.log`）；动态 watch 237 HEARTBEAT / 224 空（watcher 约 17:21 到期，届时需重启观察，非永久证据）。
  - visual-qa task-38（**17:30 终版**）：960×700 **143/143**（43 shots）、1440×900 **143/143**（43）、2560×1440 **142/142**（42），0 error、无 P0/P1；203 张截图 `app/screenshots/qt/visual-audit-2/`，报告 `data/logs/_visualqa_report.md`（68,136 B）。**P2-①** 960×700 Eagle 档案右说明卡第 3 步文字垂直裁切（`qt_app/pages/eagle_page.py:491-540/568-588`；1440/2560 正常）；**P2-②** 仅 FakeAPI 极端长分组/标签名 + 960 触发芯片重叠/窗口 960→973（真实数据未触发；edge-long 960 59/62、1440/2560 62/62，不计入三档）；**P3** 960 标签保存按钮在首屏下方、Eagle 选择器 960 较窄、theme dim/placeholder 对比度 3.40/2.94/3.07/3.25:1、2560 固定 292 说明卡/DSH 720 偏小、已爬取“1 项/命中 2 位”文案。**失效绑定**：Po2y `pixiv_126793148` 的 `eagle_folder_id=MXQEVO0194MDQ` 不在当前 Eagle 860 夹快照中，详情 960 显示“文件夹列表未找到”；`linked=3` 实为 2 有效 + 1 失效，用户可重选/解除，真实写不代做。
  - iso-e2e task-34：真实 HTTP 隔离 **40/40**（G 自动填 59/59、I 10/10、J 10/10、R10 12/12、E 7/7；真实库 73 文件 changed=0；isolated 8826/mock Eagle 8827/mock Pixiv 8828 已收尾清理）；G 真 Qt 最终 **59/59**（55 Qt + 4 parser，12/12 非数字 handle 自动填，P2 `ISO-G-01` 已由 cate-frontend 修并在冻结源码复验）；I UI rail fake **45/45**；报告 `data/logs/_iso_e2e_report.md`（17:06:22，64,586 B）与 `_iso_e2e_summary.json`；Eagle 绑定/解绑仅 mock 8827 未写真实 Eagle。
  - Lead core 回归与 owner 日志：`test_qt_artist_dialog_new_round.py` 205/0、旧 artist_dialog 287/0、taxonomy 270/0、category_filter 238/0、popup 182/0、folder tree 45/0+120/0、eagle 118 checks 0 failed、viewer 61/61、classify embed 41/0；`tools/_task39_*`、`tools/_t41_*`、`_window_audit_regress.log` 可复核。docs-qa 本轮仅文档/只读核对，未独立重跑全部套件、未写真实 data/Eagle、未重启真实服务/桌面。
  - **QA 汇报 17:37 已最终落盘，不再更新**：`docs/qt-requirements-audit.md` 17:35:46 / 84,092 B / 上述 sha256；最终矩阵、R10 21/21、progress 263/263 与真实边界以 §14 为准。G/I/J/E（iso-e2e 40/40；G 59/59、I 45/45、J 10/10、R10(iso-e2e) 12/12、E 7/7）、task-40/41（Eagle 34 tests、bench 3.39×、tree dry-run 仅计划）与 visual/window/owner 结果为队友/owner 专项证据，QA 未独立复跑，不写入 QA 独立通过数，不改变 34 项单列状态；真实 Eagle/同步/结构同步/抓取/登录/关注重试未执行，R10 写仅隔离 8817/8818。

- **当前 Qt 验收与截图**：实际工具是 `tools/qt_ui_audit.py`（只读全页审计）与 `tools/test_qt_artist_dialog.py`（offscreen 弹窗功能）；另有 following-frontend 的内存 mock 证据在 `app/screenshots/qt/frontend/following_mock_evidence/`。最终页面审计图是 `audit_artists.png`、`audit_following.png`、`audit_crawler.png`、`audit_eagle.png`、`audit_settings.png`（1440×900），查看器是 `viewer_1440.png`、`viewer_zoomed.png`、`viewer_video.png` 及 10:30 真 Windows QPA 截图 `viewer_video_windows*.png`。**历史只读 UI 审计（new-features-qa 10:57 报告 / 10:53 快照，已被 11:56 最终报告取代；见下条最终审计）：5 页、179 按钮、0 low、12 disabled、0 errors、3 opened；当时 462 位 / DSH 未分类 171；汇总为通过 20 / 部分 5 / 未通过 1 / 进行中 3 / 未验证 4 / 不适用 1（G6 已关闭；G1 代表作位置当时列为未通过，**11:05:14 源码已将代表作迁至左栏底部**；G2/task-24 列表分类筛选在 10:53 仍为进行中，**11:01:10 源码已集成**；11:01/11:05 之后的变化未包含在 10:57 报告与 10:53 快照中；**最终动态验收（Lead 11:30 定稿，owner 执行）**：`test_qt_taxonomy.py` 270/270 PASS、`test_qt_artist_dialog.py` 287/287 PASS、`test_qt_category_filter.py` 151 pass/0 fail、`qt_ui_audit.py --no-modals` 5 页/128 按钮/0 low/3 disabled/0 errors，真实 `audit_artists.png` 含分类条「全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97」；docs-qa 未重新动态验收，仅记录/复核）。详见 `docs/qt-requirements-audit.md` 与本文件顶部 11:07 核对。** 修复前历史：Lead 09:22:14 复跑 5 页 167 按钮 / 0 low / 13 disabled / 3 opened（`app/screenshots/qt/audit-lead/`、JSON `data/logs/qt_ui_audit_lead.json`、日志 `data/logs/qt_ui_audit_lead.out`；`generated_at=09:22:11`）；docs-qa 09:17:51 为 2 low（`eagleFilter_in_root` 4.2、`settingsReset` 3.21），Lead 09:21 复跑仍为 2 low；Lead 09:22 改 `theme.py` tab 默认色 `#aeb6c4`、`settingsReset` 改 `#b6becb` 后归零。关注/设置 FakeApi mock 85/85 为 09:05 版本（09:10 后设置页新增浏览器登录未重跑该 mock，由 Lead/UI 证据与只读审计补充）；另有 Qt 详情 offscreen 281（Lead 09:25 复跑 281/281 exit0）、Lead 59/59+外壳 5/5 等不同口径，来源、时间戳与未覆盖项见 [`docs/qt-verification.md`](docs/qt-verification.md) §3/§10。**视频/静态查看器探针（viewer-dev，docs-qa 10:38–10:40 只读核对 JSON/日志/截图）：真 Windows QPA 回退 `video_probe_results.json` 22/22 PASS、errors=0（10:30:51）；静态回归 `probe_results.json` 59/59 PASS、errors=0（10:31:58）；旧 offscreen 视频 `offscreen/video_probe_results.json` 19/19（10:32:13）；原生 QMediaPlayer 在真 Windows QPA `native_raw_results.json` 仍全部失败（10:22:28）。证据在 `tools/_probe/qt_viewer/`，截图 `app/screenshots/qt/viewer_video_windows*.png`；旧 09:24 `probe_video.py` 19/19 与 `data/logs/_probe/qt_viewer/` 属历史 offscreen 证据，保留。**
- **上一轮收尾复跑与 G2（Lead 11:44–11:49；cate-frontend/app-ui 11:39–11:48；docs-qa 只读核对日志/截图/源码；历史阶段：当时 category filter 151/0，13:16 扩至 238/0）**：在最终代码上 `tools/test_qt_artist_dialog.py` **287/287**（`tools/_task17_final_artist_dialog.log`，11:39:57/11:40:03）、`tools/test_qt_taxonomy.py` **270/270**（links 28 + detail 111 + classify 94 + page 37；`tools/_task17_final_taxonomy.log` 11:47 更新，exit 0）、`test_qt_category_filter.py` **151 pass / 0 fail**（1.42s，11:34/11:40 复跑）、`tools/test_qt_dsh_page_poll.py` **PASS**（`app/screenshots/qt/subcats/dsh_fresh_page.log`：fresh terminal frames artists_reads=1 toasts_added=0 notified=[]；running→done artists_reads 1→2→2 toasts=1；close 后 `_closed=True` 迟到刷新跳过）。**G2 修复**：`qt_app/pages/artists_page.py` 11:44:06（`_apply_dsh_snapshot` `:1167-1169` 去掉 `run_started == prev_started` 误判，只对本次 run 由 running→done 或新观察到的 running 刷新/toast）；Lead 11:47:33 只读重拍 `app/screenshots/qt/taxonomy/artists_page_real_1440.png` 已无底部绿色误报 toast，`MUTATIONS []`、`ERRORS 0`。真实关注/截图/旧 toast 属旧代码历史，不作为当前 UI 行为。
- **new-features-qa 上一轮审计（报告 11:56；docs-qa 12:01 只读同步；11:xx 旧 34 项矩阵阶段，已被 14:45 第 12 轮 QA 终版与 §12.7 取代）**：`docs/qt-requirements-audit.md` 最终矩阵 **通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**；最终全页审计 11:53:54 **5 页 / 185 按钮 / 0 low / 12 disabled / 0 errors / 3 opened**（`app/screenshots/qt/requirements-audit/final-ui/audit_artists.png` 实见分类条+DSH97）；G2 独立复测 **38/38**（11:46:28）、G1/G5 11:46:58 rc0（1440+960 代表作左栏无重复）；target client 37/37、backend 39/39；**G7 当时已关闭**（11:56 阶段口径；后续以 §12.7/QA §13 为最新口径）。P2 未验证仅：真实登录、真实写、真实采集、原生视频、2560 与性能；G8 P3 旧 ID 由 eagle-dev 决策。报告证据目录 `app/screenshots/qt/requirements-audit/`（含 `final-ui/`）；原 10:57 报告/10:53 快照（5 页/179/通过20/部分5/未通过1/进行中3）仅为历史阶段。docs-qa 未改该报告。
- **关注/扩展当前结果（docs-qa 09:14 独立复跑）**：`tools\test_following.py` → **PASSED 934 checks, FAILED 0，exit 0**（隔离副本/端口；日志 `tools/_docsqa_test_following.log`；三处旧基线阈值已由 following-backend 改为动态断言后全绿）；`tools\test_extension_adapters.py` → **25 通过 / 0 失败 / 0 跳过**（含本地 stub Chromium 扩展 smoke，不是真实平台登录采集）。注意这两个脚本是独立 CLI，**不要用 `python -m unittest` 调用**（会误报 Ran 0 tests）。详见 [`docs/following-verification.md`](docs/following-verification.md)。
- **旧网页版历史**（仅归档参考，不代表当前）：`verify_new_requirements 204/204`、`verify_following 1218/1218`、`test_following 933/0`、`test_extension_adapters 22/0/0`、`test_crawler_login 833/0`、`test_media_fixes 54 OK`、`test_eagle_link 19 OK`、`test_subcategories 547/0`、`test_dsh_classify 16 OK`、旧 `final_verify 166/166`（基于 27 位/155 预览/85 爬虫/2 夹旧库与旧 UI）。完整命令/结果与旧截图路径见 [`docs/legacy-web/README.md`](docs/legacy-web/README.md) 与 `docs/legacy-web/*-verification.md`。
- 旧 `tools/final_verify.py` 写死了旧库数值/旧网页 DOM，并会对真实 8788 做恢复式写操作；**当前不要对真实库运行**。是否保留/改成 Qt 版本以实际脚本与 `docs/qt-verification.md` 为准。
- 真实外部采集（登录、验证码、限流、Eagle 桌面交互）不在可重复自动化覆盖范围内；需要人工冒烟，已知限制与未覆盖项须随验收报告更新。
- **真实 `tools/check_data.py` 09:25 时点为 ALL OK（历史快照；最新 10:07:48 复核见下文补丁项）**：docs-qa 09:25 只读实跑 `python -X utf8 tools/check_data.py` → **exit 0**，末行 `ALL OK: curated 图片/字段完整，raw 结构完整`（日志 `tools/_docsqa_check_data_final.log`）。Lead 09:18 修同名不同 id 的伴生 warning 并同步 raw count 元数据（xhs 1、pixiv 11、extra 7），真实库同时点 461 位/1869 works。仍有 129 位 following 待刷新/头像 pending 等 warning（用户未完成条目的正常提示，不是 problem）。**历史**：09:17 曾 exit 1、`PROBLEMS (3)`（重名「柊」两个不同 Pixiv id 32344906/32013381 + xhs/pixiv raw count 陈旧），已由 Lead 修复；不要把历史 3 problems 当现状，也不要把 ALL OK 解读为所有 following 都已抓取/Eagle 已同步。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.6。
- **交付后数据安全补丁（10:00 前后，晚于 09:34 的 09:xx 结果；最新口径）**：Lead 已修复 09:40 预览刷新失败清空 `蕾克Rike` 媒体目录的问题并恢复 7 图（§上文补丁小节）；docs-qa 10:07:48 独立复跑媒体安全测试 **67/67 OK**，10:07:48 真实 `check_data` **ALL OK（462 位 / 2056 件）**，10:08–10:09 只读确认 7/7 媒体 HTTP 200（4,426,270 B）且哈希与本地一致，真实健康接口 PID **15252**（10:09:16）。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §11。
- **Eagle 破图修复覆盖扩展（10:45–10:55，晚于 10:07；最新媒体修复口径）**：`repair_images` 覆盖 crawler 完整作品 + curated/imported 的本地代表作预览（去重，avatar 排除）；真实只读离线 dry-run 10:42 为 **2228 checked / 2228 healthy / 0 broken**（crawler 172 + profiles 2056；真实数据仍动态变化）。owner 报 16/16 + 54/54；docs-qa **10:50 独立 unittest 70/70 OK**；10:51 独立 `test_media_routes.py` 曾为 82 PASS / 1 FAIL（TimeoutError，默认全量修复超 30s，仅历史）；eagle-dev 定位 fixture 未复制 media 树且旧断言失效，cate-backend 11:09 修复隔离 fixture 后 docs-qa **11:10 独立复测 310/310 OK**；Lead 11:08 真实只读 `POST {"dry_run":true}` HTTP 200、113.9s、2228 checked/healthy/0 broken（优化前基线，真实修复未执行）；**11:17–11:19 并发优化后**：eagle-dev 报 109.56→22.25s、70/70 OK、310/310、Qt fake UI 118 checks/0，**docs-qa 11:18 独立直接真实只读 dry-run 24.21s、2228 healthy、0 broken；11:19 独立复测 70 tests OK（20.277s）与路由 310/310 PASS**；在盘最终代码已含优化；**11:38:46 Lead 最终重启后，真实 8788 在线为 PID 3036**，加载在盘最终代码；Lead 11:39:41 对真实 8788 只读 `POST {"dry_run":true}` → **HTTP 200、32.58s**（首扫含磁盘缓存）、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]（`data/logs/server_final_dryrun.json`、`server_final_1138.out.log`）；113.9s 为优化前历史、22–24s 为新代码直接只读基准、32.58s 为最终重启后 HTTP 实测。docs-qa 未向真实 8788 发 repair POST、未写真实 data/Eagle（最终重启与 dry-run POST 由 Lead 执行）。Eagle 库副本/缩略图不在修复范围（只读探测 152+16 条目均健康；根 152 与期望 154 的结构差异属同步对账，不是坏图）；docs-qa 未向真实 8788 发 repair POST、未写真实 data/Eagle。详见 [`docs/media-repair.md`](docs/media-repair.md) §1.1 与 [`docs/qt-verification.md`](docs/qt-verification.md) §10.3.1。

---

## 11. 已知限制与注意事项

- **Round 31 收尾终版（23:12 更新）验收口径**：QA 独立终版报告为 `data/logs/qa_round31.md`（沿用 round31 编号，含 Round 32 收尾项；`docs/qt-requirements-audit.md` 的更新以 QA 实际落盘为准）；QA 独立终版 **586/0**（22:59 前最后复跑；三处中途 P2 修复后复跑），且**QA 报告 §5.3 取证时点未独立验证**：真实账号登录、真实 Eagle 写/绑定/解绑/同步、真实平台抓取/限速/X 关联链接（task-55）、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽；最终真实桌面 Qt 在 QA 落盘时尚未启动（39164 于 22:43:32 关闭），**随后最终 Qt PID 6612 已于 23:08:56 启动并由 Lead 23:09 截图确认、docs-qa 23:10 只读核对，非 QA 独立点击验收**。QA 终版取证时 23:02/23:04 只读为 PID 1452、709 位、generated_at 22:31:25；**最终运行态 23:10：后端 PID 21800、artists 709（真实数据由用户实时写入，可能继续增加）**；真实 data 非静态（22:02→22:49 `artists.json` 4,635,484→4,713,372 B、680→709，外部写入、非 QA），不声称全量 hash 不变；QA 隔离 8812 已停止清理。P3 观察：爬虫站点下拉切换后「访问」href 要等输入/失焦才刷新。**网络边界**：真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。旧 fake 184/184、Web 117 条与 Early 回归 23/33 均不混入 586； 独立回归与中途红灯（Round 31 草稿阶段的 23/33、10 个红灯）保留在 §10 历史小节与 `data/logs/_regression_round31_report.md`，不得用新结果抹掉历史；独立 regression-runner 是否在最终代码复跑以实际回归日志为准；其初轮 10 红未复跑不消除。
- **Round 31 收尾真实边界**：docs-qa 全程只读真实 8788，未写真实 `data/`/Eagle，也未触发真实抓取、真实目录颜色 PATCH、真实收藏夹删除、真实重新抓取、真实同步或真实登录。真实 Eagle 唯一写入为 Lead 22:11 前在真实界面为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（用户主动操作，旧 154 件本地爬虫图保留）；唯一真实只读 Eagle 直读由 Lead 验证（砂锅鱼头 16 张缩略图/原图 HEAD 200）。21:52 用户转来 Pixiv 过度访问警告后停止真实 Pixiv 抓取，未再由 QA/Lead 发起真实 Pixiv 抓取；爬虫限速 2.0s 已落盘，最终后端 21800（23:07:43 起）已加载最新代码；但真实平台抓取/限速链路仍未真验（21:52 后未再由 QA/Lead 发起真实 Pixiv 抓取）。FxTwitter 上游限流已加熔断与 Jina 兜底，但 NINE/kanine41 仍可能失败。真实抓取/Eagle 写入/账号登录/DSH 重跑仍需用户或 Lead 实体冒烟，自动化仅 Fake/隔离/mock/只读。
- **Round 31 收尾功能边界（22:35 源码/owner 口径；QA 终版 586/0 已完成，未独立验证项见上）**：目录颜色写操作只验证于隔离/Fake，真实目录为只读快照（39/39 节点带 `color`）；瀑布流在尺寸缺失时回退六格，实际布局随封面比例/工具栏缩放（70–150%）变化；960 抓取自动展开仅在 Fake/offscreen 复验，真实 8788 只读；爬虫直传 Eagle/限速/关联链接的 owner 回归（`test_crawl_policy_links.py` 14/14、合计 85/85）与 Eagle 直读 owner 证据不等同于真实外网或真实 Eagle 写入验收；QA 独立结果以终版报告为准。
- **Round 31 阶段草稿（历史；20:30）**：Round 31 的独立 QA 最终报告**尚未落盘**，`docs/qt-requirements-audit.md` 仍是 17:35:46 的 Round 28 历史版；不得把旧 95/95 或中间 fake 184/184 当作本轮终版。独立回归 **33 套中 23 rc=0 / 10 rc!=0**（`data/logs/_regression_round31_report.md`），必须如实写成未全绿；红灯来自真实 data 并发写保护 3、真实数据夹具 1、`crawler_works` 新相册字段旧契约 1、旧三栏/覆盖层/960 进度 Qt 断言 4 + `test_qt_popup_audit` 断言后 `0xC0000005` 崩溃、真实 QSettings 未隔离 1（分类详见报告 §5 与 `docs/qt-verification.md` §14.3）。其中 960 默认折叠「爬虫与图片管理」是设计取舍、旧进度断言未同步；自动展开与上浮进度条已由 cate 落盘，最终以 QA 复验为准。`test_qt_popup_audit` 的退出崩溃待排查/更新。

- **Round 31 阶段验收状态（历史草稿；详见 §10 与顶部终版）**：Round 31 的独立 QA 最终报告**尚未落盘**，`docs/qt-requirements-audit.md` 仍是 17:35:46 的 Round 28 历史版；不得把旧 95/95 或 QA 阶段 fake 184/184 当作本轮终版。独立回归 **33 套中 23 rc=0 / 10 rc!=0**（`data/logs/_regression_round31_report.md`），必须如实写成未全绿；红灯来自真实 data 并发写保护 3、真实数据夹具 1、`crawler_works` 新相册字段旧契约 1、旧三栏/覆盖层/960 进度 Qt 断言 4 + `test_qt_popup_audit` 断言后 `0xC0000005` 崩溃、真实 QSettings 未隔离 1（分类详见报告 §5 与 `docs/qt-verification.md` §14.3）。其中 960 默认折叠「爬虫与图片管理」是设计取舍、旧进度断言未同步；Lead 20:19 要求改为抓取中自动展开并保留上浮进度条，落盘/复验前不写已通过。`test_qt_popup_audit` 的退出崩溃待排查。
- **Round 31 颜色归属修正（历史阶段记录；20:19 用户反馈，终版已落盘）**：颜色应加在**左侧收藏夹目录树**，不是画师卡。20:30 阶段状态：`folder.color` 后端（`app/folders.py` + `PATCH /api/folders/<id>`）20:26 已落盘；app-ui 的目录右键「指定颜色」调色板/目录行着色**落盘中**；此前画师卡右键 8 色与左缘色条属 Round 31 中间态、**已废弃/移除**，`artists.color` 仅保留后端字段不显示。真实 8788 当时 PID 35244 为旧代码、20:25 只读 `folders_with_color` 为空是版本差异而非验收失败；待 cate 落盘 + Lead 重启后由 QA/Lead 终验，**不得写成目录颜色已通过**；`test_artist_color.py` 9/0 只覆盖历史 artist.color 后端字段。
- **Round 31 真实写/网络/登录边界**：docs-qa 全程只读真实 8788，未单击真实右键重新抓取（会触网并 `sync_eagle=True`）、真实 Eagle 写/同步、真实收藏夹删除/目录颜色 PATCH、真实关注批量更新/自动入档、真实账号登录或 Chrome 采集；这些仅在 Fake/隔离/mock 或需用户/Lead 实体复核。`test_following`/`test_media_routes`/`test_new_round_backend` 回归窗口内真实 `data/` 确有用户/app 并发写入（回归报告 §4），不能写“真实库全部 hash 不变”。Round 31 的 visual-qa/window 最终结果截至 20:30 未落盘，旧 Round 28 的 143/143/142、182/0 等只作历史。最终运行态（后端 21800 / Qt 6612）、QA 终版矩阵与截图见 `docs/qt-verification.md` §15 与 `docs/round31-notes.md`；§14.5 仅为 Round 31 中期回填槽位历史。
- **Qt 版缺口与边界（历史阶段口径，最新能力见顶部与 §4）**：无移动端响应式（原 390×844 仅旧网页有）；无旧首页 hero/独立画廊；**Qt 现已提供详情主分类/细分标签编辑、列表分类筛选与 DSH 自动分类入口**（11:03–11:07 源码核对；**14:45:10 QA 终版：95/95 PASS，N01 6/6、N06 10/10、N08 14/14；Lead 14:24 复跑 taxonomy 270/270、category filter 238/0、artist_dialog 287/287；QA 全页审计 5 页/185 按钮/0 low/12 disabled/0 errors/3 opened**；见顶部、§4.1、§10 与 §12.7。11:30/11:56 的 151/0、128 按钮等为前序阶段记录）；Excel 批量导入等旧网页专属能力未复核到 Qt 入口，仍以旧网页/API 为准。Qt 设置页已支持浏览器登录（见 §4.6），但真实平台登录/验证码/会话有效期仍需用户自行完成，且不能通过自动化冒烟替代。旧网页入口和后端仍在，历史页面不随 Qt 重做。
- **Qt 视频播放限制**：真 Windows QPA（10:22–10:32）实测原生 `QMediaPlayer` 对测试 H.264 MP4（无声/带 AAC）与 VP9 WebM 仍全部解码失败（`InvalidMedia` / `0x80040266`，无帧/无进度/真实屏幕像素差 0），**原生实播未通过**；实际可用的是 **ffmpeg→临时 GIF→QMovie** 回退（本机依赖 ffmpeg；真桌面 viewer probe **22/22**，坏片/无 ffmpeg 中文提示/远程失效/无媒体错误、重试、切静态、退出清理均已测；旧 offscreen 19/19 保留为历史）。没有宣称原生视频实播通过；真实库视频数据/真实抓取未做；旧网页 `<video>` 只属历史归档。详见 §10.4.1。
- **真实关注采集**：必须由用户在 Chrome 登录的平台关注页操作；插件采集的是页面已渲染/可翻页的数据，平台改版、验证码、限流、私密账号会导致部分或全部失败；X、微博、米画师、ArtStation 等页面变化快，适配器需随站点更新。Gelbooru 无关注列表；小红书预览仅头像且不做主页全量。
- **平台合规与内容**：R18/敏感内容取决于平台设置与 `safe_mode`，不保证全部过滤；请遵守平台条款与当地法律，不抓取/保存无权内容。
- **Eagle**：Qt 页面可读文件夹与状态，真实写入依赖已安装并运行的 Eagle 与正确根目录；关联/同步可能因 Eagle 目录不存在/权限/版本失败，需人工处理失败项。真实 Eagle 写入在验收中已隔离/mock，除用户主动操作外不代表已验证真实同步。
- **隐私**：`data/`、`crawler_auth.json`、日志、Eagle 路径均为本机敏感数据；不要打包分享 `data/` 或 Cookie。扩展不应导出浏览器 Cookie；若看到包含明文 Cookie 的日志请報告。
- **浏览器登录**：Qt 设置页发起的是本机真实浏览器登录窗口（只使用你自己账号），后端只在成功后保存 Cookie；自动化验证了 fake API 流程，真实窗口登录需用户实操。若登录失败/取消/超时，界面会中文提示且不会把旧状态伪装成成功。
- **性能**：大量关注/预览更新为分批顺序执行（每批约 4 位）可取消；中途取消不会回滚已完成项；抓取与平台网络速度相关，等待时不要重复点击。
- **旧数据/快照**：旧文档的数字、截图（含 27 位/155 预览/85 爬虫/Eagle 2 夹、旧 390 移动界面、网页验收计数）只保存在 `docs/legacy-web/`；不要拼成当前结论。
- **真实库并发/DSH**：历史上曾出现用户批量导入与 DSH 分类同时运行导致旧快照覆盖 10 位分类结果（07:16 只读快照持久 185 位、后续 07:24 已确认全量补齐到 210/215 相关记录见验收历史）；运行批量导入/Eagle 同步/分类时建议先后进行，完成前不要强行关闭应用。真实当日补标任务 `20261219-072051-a06298` 最终 15/15 done（07:24:06）。
- **交付后数据安全补丁的边界（10:00 前后）**：`app/importers.py` 快照/提交/回滚只保护当时目标媒体目录顶层的旧文件，保护的是“上一次可用媒体”；刷新失败本身仍可能失败，不保证拿到新预览。它不防人工删库、磁盘损坏或多写者并发；Pixiv/Twitter/XHS 的离线回归不能替代真实外网与账号冒烟。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §11。
- **上一轮 12:10 终版边界（历史；14:55 同步 QA 终版，已被 17:10 round-28 / PID 41160 / Qt 39028 取代，最新见上一条与顶部）**：真实运行态为后端 **PID 46964（14:18:58 重启）**、新版 Qt **PID 46052（14:21:07）**，用户仍在使用（14:20–14:21 只读快照见 §8；数据动态变化）。**new-features-qa 独立终版（14:45:10）：N01–N10 + N00 95/95 PASS、0 FAIL、0 errors、0 monitor flash、29 张 1440×900 截图；隔离 8817 写路径 17/17 PASS、真实 data 6 文件 sha256 未变；owner core 脚本复跑 27/27；报告 `docs/qt-requirements-audit.md` 顶部终态 + §13。** 真实写接口、真实 Eagle 写/同步、真实网络抓取、真实账号登录未由 QA 执行：N04/N05/N07/N08 写由 Fake/RecApi 拦截，仅隔离副本执行 PATCH（manual 保护生效），真实绑定 `MXQEVO0194MDQ` 与 linked 3 只读未变。已知边界：真实 Eagle 列表缺少旧绑定 `MXQEVO0194MDQ` 时 UI 走 fallback 行（未写真实 Eagle）；Pixiv 多图、逐平台真实抓取与子夹创建/自动填等未由终版 95 项逐项覆盖，保留此前 owner/docs-qa 测试（45/0、205/0、18 OK 等）与前序证据，不写成 QA 全矩阵通过；ArtStation `/artists/<handle>` 后端归一化与真机访问已由 QA N04/N07 及隔离 17/17 复验。
- **桌面/端口**：一个数据目录只应有一个写入服务；`--no-scheduler` 仅用于隔离验收；验收结束请停止临时服务并清理临时目录，勿留下端口占用。

---

## 12. 文档索引

- **本文 §13（2026-12-20 增补）**：Chrome 登录态采集 —— 扩展 1.2.0 重载/登录步骤、X/Pixiv 页面采集与其他站点 Cookie 直连、设置页状态卡、后端路由/数据文件与如实验收边界；**不计入既有 Round 31 QA 586/0**。
- [`docs/architecture.md`](docs/architecture.md)：源码架构与维护地图（进程/目录职责、API/数据布局、锁与并发、关键数据流、测试分层、新增功能落点、非目标）；**§16**（2026-12-20 增补）说明 Chrome 登录态采集桥链路与边界。
- [`docs/qt-verification.md`](docs/qt-verification.md)：Qt 原生版验收；顶部 banner 与 **§15** 为 Round 31 收尾终版（2026-12-19 23:05，QA 终版报告/逐项证据/真实只读快照/边界），§14 为 Round 31 中期草稿（历史），§13 及以前为 Round 28 及更早历史（QA 95/95、R10 21/21、window 182/0、visual 143/143/142 等保留追溯）。
- [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md)：new-features-qa 的旧独立审计；**Round 31 收尾终版正文已由 QA 落盘在 `data/logs/qa_round31.md`（沿用 round31 编号，含 Round 32 收尾项）；截至 23:05 本审计仍是 17:35:46 的 Round 28 历史版（84,092 B），未同步本轮，旧 95/95 等不得当作本轮结论。**
- [`docs/manual-test.md`](docs/manual-test.md)：手工验收清单；**§11** 为 Round 31 收尾/Round 32 增补的手工核对模板（Eagle 画廊、大师评级、封面瀑布流、收藏夹拉伸、目录颜色、爬虫限速/关联链接/直传 Eagle、960 自动展开、代表作压缩）；§10 为 Round 31 中期草稿（历史），§9 及以前为 Round 28 等历史。
- [`docs/round31-notes.md`](docs/round31-notes.md)：Round 31 收尾/Round 32 增补的文档更新工作底稿（源码/进度/证据记录、旧语句→源码事实对照、回填清单；**工作底稿，非验收结论**；最终口径见 QA 报告与 `qt-verification.md` §15）。
- [`docs/following.md`](docs/following.md)：Chrome 插件关注采集 + Qt 关注列表用户手册/排障/平台限制。
- [`docs/following-verification.md`](docs/following-verification.md)：关注功能独立验收（含旧网页版历史归档指引；当前 Qt 验收见上）。
- [`docs/new-requirements-verification.md`](docs/new-requirements-verification.md)：旧网页新需求验收报告（历史归档副本在 `docs/legacy-web/`）。
- [`docs/media-repair.md`](docs/media-repair.md)：媒体损坏修复与 `.webm` 动图说明、API、验证。
- [`docs/legacy-web/`](docs/legacy-web/)：旧网页版完整 README、following 手册、following/new-requirements 验收报告（历史）。
- [`extension/README.md`](extension/README.md)：Chrome 扩展安装/权限/平台适配/开发。
- [`launcher/README.md`](launcher/README.md)：exe 构建、哈希、自启动、`--check`/`--debug`、故障排查。
- [`docs/following-extension-spec.md`](docs/following-extension-spec.md)：关注采集契约（开发规格；用户无需读）。
- 代码入口：`app/desktop.py`（桌面启动）、`app/server.py`（本地 API）、`qt_app/`（Qt 界面）、`app/following.py`、`app/media_repair.py`、`extension/`、`tools/`。

---

## 13. Chrome 登录态采集（2026-12-20 增补）

> **适用范围**：本节说明 Chrome 扩展 **1.2.0** 新增的登录态采集能力及其接入软件后的行为。既有 Round 31/32 验收结论（含独立 QA **586 PASS / 0 FAIL**、PID/只读快照与真实边界）保持不变；**586/0 不包含 Chrome 登录态采集**。Chrome 桥由 new-features-qa 另行验收并已落盘：**独立 QA 558 PASS / 0 FAIL**（A 后端 44 + B 设置页卡片 UI 136 + C 弹窗审计 378；owner UI 254 另列，未重复计入），报告见 `data/logs/qa_chrome_bridge.md`（2026-12-20 01:07:39，16,275 B）与 `data/logs/qa_round32_chrome_ui.md`（16,737 B，01:07:51）。**真实已登录 Chrome 的端到端采集尚未验证**，证据边界和待确认项见 13.5。**01:20 后续 task-60** 已新增 ArtStation/B站/微博/米画师/小红书 Cookie 接入（仅 owner 隔离 mock 13/13，Gelbooru 未接入，待真实登录验收），是在 558/0 之后的新改动，不并入该 QA 数字，详见 13.2/13.5。

### 13.1 用户操作：更新扩展并连接 Chrome 登录态

1. **重新加载扩展**：Chrome 打开 `chrome://extensions`，开启右上角“开发者模式”，找到 **画师收集器 · 关注采集**，点卡片上的刷新/重新加载按钮；首次安装则点“加载已解压的扩展程序”并选择 `extension/` 目录。确认版本显示 **1.2.0**。
   - 1.2.0 新增 `cookies`、`alarms` 权限与 Gelbooru 站点权限（manifest 权限为 `activeTab, scripting, storage, tabs, cookies, alarms`）。若 Chrome 提示确认新增权限，请允许并确认扩展处于启用状态。
2. **保持 Chrome 运行，并在 Chrome 中登录**：用你自己的账号在 Chrome 登录 `x.com`、`pixiv.net`（需要在其他平台使用登录态的，也先在 Chrome 登录对应站点）。扩展默认开启采集桥：空闲时每 **25 秒**心跳一次（Cookie 每 **3 分钟**刷新一次），把各平台可读取到的登录 Cookie 同步给本机后端；Chrome 关闭或扩展未加载后不会再有新心跳。可在扩展弹窗顶部「Chrome 登录态采集桥」开关暂停/恢复（关闭后不心跳、不轮询、不同步 Cookie；有任务时仍会自动加速）。
3. **打开软件并确认连接**：启动画师收集器（本机服务运行在 `127.0.0.1:8788`），进入 **设置 → Chrome 登录态采集**。绿色 `● 已连接`、最近心跳时间和“已同步登录态站点”出现即就绪；刚重启服务后心跳有效期为约 40 秒，等 25–30 秒（或到扩展弹窗点一下检测）即可；未连接可点“立即检查”，或点“复制 chrome://extensions”重新打开扩展页检查是否已重载/启用。状态卡每 2 秒自动刷新。
4. **照常使用**：关注列表的预览/更新预览、详情“重新抓取”和完整爬虫中，X/Twitter 与 Pixiv 会优先走 Chrome 登录态页面采集。扩展同步的 **ArtStation、B站、微博、米画师、小红书** Cookie（task-60 新增）也会被对应站点爬虫按 host 白名单只读使用：无 Cookie 时保持原匿名/访客方式，有 Cookie 但请求失败时按真实错误返回，不静默改走匿名重试。**Gelbooru 仍走原 Grabber/公开页路径，尚未接入 Chrome Cookie**（详见 13.2）。详细关注流程见 [`docs/following.md`](docs/following.md)。

> 不要在画师收集器里填写账号密码来“登录 Chrome”；登录动作只在 Chrome 中完成。扩展不向第三方发送 Cookie，仅在本机扩展与本机 127.0.0.1 后端之间传递。`data/` 下 Cookie 文件属于本机敏感数据，不要打包或分享。

### 13.2 各平台实际采集路径

| 平台 | 登录态采集方式 | 行为与边界 |
| --- | --- | --- |
| X / Twitter | Chrome 登录态页面采集：扩展轮询到任务后打开后台不可见标签，注入 `extension/content/browser_collect.js` 读取已登录页面 | 用于关注预览、重抓与完整爬虫；当前页面采集覆盖静态图（视频/动图等不在此保证范围）。Chrome 在线时采集失败直接报错，不回退匿名旧接口。 |
| Pixiv | Chrome 登录态页面采集（同上）；低频请求 | 用于关注预览、重抓与完整爬虫；预览至多 6 件，完整采集单次上限 96 张（同时尊重 `max_works`/`limit`）。遇到 401/403/429、验证码/登录墙会停止后续请求并给出中文错误。Pixiv 已出现过访问过度提醒，请低频使用，不要连续重试。 |
| B站 / 微博 / 小红书 / ArtStation / 米画师（task-60 已接入 Chrome Cookie） | 扩展在心跳中同步这些站点的 Chrome Cookie 到本机（`chrome_bridge_cookies.json`，其中部分同步 `crawler_auth.json`）；`app/crawler_auth.py` 只读 helper 仅对对应站点 API host 附带 Cookie：B站/ArtStation 列表与详情请求走带 Cookie 的公开接口，微博写入 `m.weibo.cn` host-only 浏览器上下文并合并到接口请求头，米画师以 CDP `Network.setCookie` 写入 `www.mihuashi.com` host-only，小红书仅对站点笔记 HTML 请求附带。图片 CDN 下载保持匿名；无 Cookie 时分别回退匿名公开接口/访客 Cookie/临时匿名 profile/公开笔记。 | **仅 owner 隔离 mock 测试（13/13）通过，真实已登录站点采集尚未验收**。B站带 Cookie 后若仍要求 WBI/buvid 等参数会如实报错、不伪造成功；微博 Cookie 注入失败会回退匿名访客并在 note 明示；米画师 `--dump-dom` 回退仍匿名。小红书作品仍不支持自动采集（关注预览仍仅头像）。 |
| Gelbooru | 扩展会同步 Chrome Cookie（`SITE_COOKIE_HOSTS` 含 gelbooru），但当前无站点爬虫模块读取；仍走原 Grabber/公开页 | **尚未接入 Chrome Cookie**；Gelbooru 没有登录关注列表，不能做关注采集，作品仍按原站点路径处理。 |

- **Chrome 已连接但失败**：心跳在有效期内（约 40 秒）视为已连接；X/Twitter、Pixiv 只走登录态通道，失败时直接返回/显示 `Chrome 登录态采集失败：…`，**不会静默回退匿名旧接口**。先按 13.6 排查登录、验证码、限速或页面改版。
- **Chrome 未连接**：没有有效心跳（未装/未重载/Chrome 关闭/扩展禁用）时，X/Twitter、Pixiv 才回退旧公开接口，并在结果里带提示“Chrome 登录态采集通道未连接，使用旧采集方式。”；回退路径仍受平台匿名访问限制。
- **Cookie 只同步实际取到的站点**：未在 Chrome 登录的站点不会出现在“已同步登录态站点”列表；同步的 Cookie 可由桥/`crawler_auth` 读取，ArtStation/B站/微博/米画师/小红书站点模块已按上表读取；Gelbooru 尚未接入。

### 13.3 设置页「Chrome 登录态采集」卡

- 位置：设置页“登录 Cookie”之后、“Chrome 关注采集插件”之前（5 张卡：自动同步与抓取 → 登录 Cookie → Chrome 登录态采集 → Chrome 关注采集插件 → 关于与服务状态）。
- 展示：`● 已连接` / `● 未连接` 徽标、最近心跳（本地时间 HH:MM:SS）、“登录态同步”时间、已同步站点中文列表、扩展版本及待处理/进行中队列摘要；未连接时显示重连指引。
- 按钮：**立即检查**（手动 GET 一次状态）、**复制 chrome://extensions**（复制地址）；打开设置页且可见时每 2 秒自动轮询。
- 失败处理：接口/网络异常时保留上次成功状态并显示错误条，不把失败显示为成功刷新；旧后端没有该路由时提示“本机服务暂未提供该接口（重启软件后可用）”。卡片不会请求或显示 Cookie 值，只展示站点名。

### 13.4 后端契约、数据文件与源码落点（开发者/排障）

**本地 HTTP 路由（`app/server.py`）**

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/chrome-bridge/status` | 返回 `connected`、`last_seen`、`version`、`pending`、`inflight`、`cookie_platforms`、`cookie_sync_at` 等；**不返回 Cookie 值**。 |
| `POST /api/chrome-bridge/heartbeat` | 扩展上报 `worker_id`、`version`、`cookies`（按平台打包）；服务端记录心跳并保存登录态。 |
| `GET /api/chrome-bridge/poll?worker_id=chrome-extension` | 扩展领取待处理的 X/Pixiv 采集任务；无任务返回 `job: null`，一次只派发一个 inflight 任务。 |
| `POST /api/chrome-bridge/result` | 扩展回传任务结果（成功/失败/作品数据）；服务端唤醒等待中的采集。 |

- 仅本机使用：路由**无认证**且返回 `Access-Control-Allow-Origin: *`，扩展只访问 `127.0.0.1`/`localhost`；不要把 8788 暴露到公网/局域网，也不要让不可信页面调用。
- `worker_id` 缺省为 `chrome-extension`。扩展端空闲心跳 **25 秒**、Cookie 刷新 **3 分钟**、空闲轮询 **1.5→3→6→8 秒**退避，领取任务时立即加速到 700ms；`chrome.alarms` 约 30 秒保活（关闭采集桥后清除）。后台标签页加载最多等 28 秒，preview 预算 55 秒、crawl 预算 240 秒（后端等待超时 90/300 秒）；任务执行期间每 25 秒心跳会被任务轮询/心跳续期，服务端连接有效期约 40 秒。任务队列、inflight 与等待者为进程内状态；重启后清空，只从状态文件恢复心跳元数据。

**本机数据文件（均在 `data/`，勿外传）**

| 文件 | 内容 / 说明 |
| --- | --- |
| `data/chrome_bridge_cookies.json` | 最近心跳同步的 8 站点 Cookie 快照；服务端以 0600 权限写入（目录 0700）。 |
| `data/crawler_auth.json` | Pixiv/X/微博的同步项同时写入既有采集鉴权文件，与手动登录 Cookie 机制衔接。 |
| `data/chrome_bridge_state.json` | 采集桥状态：worker/version/最近心跳/登录态同步时间等元数据；不保存 Cookie 值。 |

**数据流与源码**

- 链路：Chrome 登录 Cookie → `extension/bridge.js` heartbeat（空闲 25 秒；弹窗可暂停）→ `app/chrome_bridge.py`；X/Pixiv 任务 → 扩展 poll（空闲 1.5→8 秒退避，有任务立即 700ms）→ 后台标签页内 `extension/content/browser_collect.js` → result → `app/importers.py`/`app/crawler.py`。其他平台 Cookie 由 `app/crawler_auth.py` 只读 helper 读取并仅对对应站点 API host 附带，已接入 ArtStation/B站/微博/米画师/小红书站点模块（见 §13.2）；Gelbooru 尚未接入。总览见 [`docs/architecture.md`](docs/architecture.md) §16。
- 扩展：`extension/manifest.json`（1.2.0；`cookies`、`alarms`、Gelbooru host 权限）、`extension/bridge.js`（心跳/轮询/后台标签/结果回传）、`extension/background.js`（加载 bridge）、`extension/content/browser_collect.js`（X/Pixiv 页内采集；不读取/打印/存储 Cookie）、`extension/popup_bridge.js`。
- 后端：`app/chrome_bridge.py`（状态、Cookie/私密文件、任务队列、`collect` 等待）、`app/server.py`（4 路由 + CORS、启动时 `configure(data_dir=...)`）、`app/importers.py`（关注预览/重抓与导入的 Chrome 优先及非回退边界）、`app/crawler.py`（完整爬虫 Chrome 来源、复用统一限速队列）、`app/crawler_auth.py`（其他站点 Cookie 只读 helper + host 白名单）、`app/crawler_sites_art_bili.py` / `app/crawler_sites_mihuashi_weibo.py` / `app/crawler_sites_xhs.py`（ArtStation/B站/微博/米画师/小红书 Cookie 接入）。隔离单测 `tools/test_cookie_sites.py`（13/13 PASS，mock 无外网）。
- 桌面：`qt_app/widgets/chrome_bridge_card.py`、`qt_app/pages/settings_page.py`。

### 13.5 验收边界与自测

- **隔离 / mock 自测（owner）**：`python -X utf8 tools/test_chrome_bridge.py` → **8/8 PASS**；`QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts python -X utf8 tools/test_qt_chrome_bridge_ui.py` → **254 checks PASS / 0 failed**。两者是隔离/mock 自测，不替代独立 QA。
- **独立 QA（new-features-qa，2026-12-20 01:07 报告落盘）**：**558 PASS / 0 FAIL** —— A 后端 44/44（QA 亲自执行桥 8/8、链路策略 14/14、抓取保留旧媒体 4/4、Pixiv 多图 18/18）、B 设置页卡片 UI 136/136（fake transport 下的多分辨率、状态、错误保留、真实轮询）、C 弹窗审计 378/378（内联新建/右侧详情适配）；owner 的 254 项另列，不并入 558。报告 `data/logs/qa_chrome_bridge.md`（16,275 B，01:07:39，sha256 `59d1306d…`）；配套 `data/logs/qa_round32_chrome_ui.md`（16,737 B，01:07:51，sha256 `950ae11a…`）。
- **真实只读证据与数据边界**：QA 在 00:43 对真实设置页做 6 次 GET，卡片显示 `connected=true`、8 个平台、v1.2.0、待处理 0，截图 `app/screenshots/qt/round32-chrome-qa/qa_chrome_bridge_real_settings_1440.png`；QA 观测真实后端 PID 31372、artists=711。QA 只发 GET、无写请求；但 00:32→01:05 真实 `data/` 被外部扩展/后端运行时改变（`crawler_auth`、`chrome_bridge_state/cookies` 等），**不能据此写“真实 data hash 未变”**。
- **Lead 端到端**：已用 Playwright + 扩展 bridge 验证本地心跳与 X 未登录失败路径（fixture 的失败信息能正确回传）。这仍不是真实已登录 Chrome 的成功采集。
- **尚未验证（不得写成已通过）**：
  - 真实已登录 Chrome 的 X/Pixiv 成功采集；
  - 真实的 Pixiv 限速/429/登录墙处理与长时间稳定性（Pixiv 已收到过度访问警告，需低频使用）；
  - 其他平台（ArtStation/B站/微博/米画师/小红书）的 Chrome Cookie 直连真实效果：task-60 已接入并通过 13/13 隔离 mock 单测，但尚未用真实已登录 Chrome 验收；
  - 真实 Chrome 中重新加载 1.2.0、权限确认后的完整流程；
  - QA 报告列出的 D 类真实登录采集端到端、真实任务队列端到端、真实 Eagle 写入、真实 2.0 秒限速节奏与 Windows 0600 ACL 语义。
- **QA 已知问题（不阻塞验收）**：无 P0/P1；**1 条 P2 待产品确认** —— `app/server.py` 的 Chrome 桥 CORS 为 `Access-Control-Allow-Origin: *`，无 Origin 校验/无 token，任意 localhost 页面理论上可调用 status/poll/heartbeat/result，建议限制 Origin 或加 token。P3：超长版本号截断无省略号、错误保留后缀全角空格造成视觉粘连、状态/Cookie 写盘 `OSError` 被静默忽略。
- **与 Round 31 QA 的关系**：Round 31 独立 QA 终版 **586 PASS / 0 FAIL** 覆盖的是 Round 31/32 主体，**不包含 Chrome 登录态采集**；Chrome 桥由 new-features-qa 另出 `data/logs/qa_chrome_bridge.md`（2026-12-20 01:07 落盘，独立 **558 PASS / 0 FAIL**），两组数字分列，不能加入 586/0 或互相替换。
- **其他平台 Cookie 接入进展（task-60，已实现、待真实验收）**：cate-backend 于 2026-12-20 01:20 落盘 `app/crawler_auth.py` 只读 helper，并接入 ArtStation/B站/微博/米画师/小红书；owner 隔离 mock 测试 `python -X utf8 tools/test_cookie_sites.py` **13/13 PASS**（无外网、无真实浏览器、无真实 data 写入），覆盖 Cookie 头、无 Cookie 匿名回退、CDN 不附带、不泄漏到 notes/errors。**尚无真实已登录 Chrome 的其他平台抓取验收**；此前独立 QA 558/0 早于本改动，不包含站点 Cookie 接入，不能计为已验证。`app/crawler.py` 的 Chrome 页面来源仍只选 X/Pixiv，`app/importers.py` 的 Chrome 预览仍仅 Pixiv/X；Gelbooru 仍走原路径、未接入 Cookie。不得由 13/13 或 558/0 推导“其他平台真实登录采集已通过”。
- docs-qa 本次仅做文档增补与只读核对；未写真实 `data/`/Eagle、未重启真实服务、未引用真实 Cookie。

### 13.6 常见问题

- **状态卡一直 `● 未连接`**：确认 Chrome 正在运行、扩展 1.2.0 已启用并重新加载过；打开 `chrome://extensions` 看扩展是否有报错；确认画师收集器后端 8788 在运行；等 25–30 秒或点“立即检查”。若提示旧后端无该接口，重启软件。
- **弹窗显示「采集桥 · 已暂停」/想省资源**：在扩展弹窗顶部切换「Chrome 登录态采集桥」开关即可。关闭后停止后台心跳、任务轮询和 Cookie 同步（不占网络/CPU），重新打开后几秒内恢复「已连接」；关闭期间 X/Pixiv 任务不会走 Chrome 通道。
- **X/Pixiv 提示 `Chrome 登录态采集失败：…`**：Chrome 在线但采集失败不会回退匿名接口。按提示在 Chrome 打开对应站点确认登录/验证码/访问限制；`x.com` 需能打开目标主页；Pixiv 遇 429 或“访问频率受限”时停止连续重试、稍后再试。详见 [`docs/following.md`](docs/following.md)。
- **提示“Chrome 登录态采集通道未连接，使用旧采集方式。”**：说明扩展没有有效心跳（未重载、Chrome 关闭或扩展被禁用），旧公开接口可能受匿名限制/限流。
- **“已同步站点”缺少某平台**：该平台在当前 Chrome 配置里没有登录 Cookie，或 Cookie 已过期；在 Chrome 重新登录后等下一次心跳（最多约 25 秒；Cookie 3 分钟刷新一次，重新打开开关可立即刷新）。
- **隐私**：状态卡、`GET /api/chrome-bridge/status` 只返回站点名/时间/队列摘要，不回显 Cookie 值；请勿分享 `data/chrome_bridge_cookies.json`、`crawler_auth.json` 或日志。

---

## 14. 2026-12-20 凌晨更新：Chrome 登录态实测、本地缓存、Eagle 幂等与增量更新

> 记录时间：2026-12-20 04:30（Asia/Shanghai）。本节与 §13.5 的「01:00 尚未验证」冲突时，以本节为准；真实账号内容、Cookie 与个人截图不在仓库。

### 14.1 Chrome 登录态采集：从“已接入”到实测通过

- 用户在 Chrome 内重新加载扩展 **1.2.0**、允许站点访问后，桥自动连接并同步 8 个站点的 Cookie；此后不再依赖 FxTwitter 匿名接口抓 X。
- **X（实测）**：`@kanine41` 关注预览通过 Chrome 媒体页取得 6 张图（约 17 秒）；`@DMFSXQ` 完整抓取 13 件、`@boridongja` 19 件，全部由 Chrome 登录态页面采集并入库 Eagle。X 只采集**静态图片**：视频/GIF 跳过，多图推文目前可能只取首图。
- **Pixiv（实测）**：打开 `/users/<uid>/artworks?r18=1`，在已登录页面上下文请求 `/ajax/illust/<id>` 与 `/ajax/illust/<id>/pages`，间隔约 380ms 低频读取；遇到 429/访问限制立即停止。真实增量测试（可乐米mi，154 件）0 下载、约 7 秒完成。
- **其他平台**：ArtStation/B站/微博/米画师/小红书走 Chrome 同步 Cookie 直连（`app/crawler_auth.py` 只读 helper，按 host 白名单附带）；Gelbooru 仍未接入；小红书仍不自动抓作品。**其他平台的真实已登录 E2E 尚未验收**。
- 采集失败时不会静默回退到匿名接口；会返回明确中文原因（如未连接、未登录、无作品、限流）。

### 14.2 增量更新：只抓「上次之后」的新作品

- 入口：详情「开始抓取/更新作品」、右键重新抓取、定时自动抓取默认 `incremental: true`；`POST /api/crawler/run` 可传 `{"incremental": true|false}`。`重抓信息` 仍是刷新资料/预览，不是作品增量。
- 逻辑：首次（无旧作品）全量；之后取旧作品 `created_at` 的最大值（UTC）为截止日，仅保留**晚于截止日**的新作品（同一时刻仅当作品身份是新的才保留）；旧作品清单、`eagle_item_id`、已归档媒体全部保留，**只下载/只上传新增作品**；无新增时 0 下载快速返回“增量更新：未发现新作品，当前共 N 件作品”。
- 日期来源：Pixiv 作品带 `created_at`；X 缺失日期时由 tweet id（snowflake）推导 UTC；Chrome Pixiv 侧把 `since` 下传做预过滤，后端再做一次过滤，直连来源也会过滤。
- `crawl_artist` 结果新增 `incremental / new_count / previous_count / total_count`，各来源新增 `new_count / previous / total`；Eagle 上传列表只包含本次新增作品。
- **定时自动更新**：启用「自动同步」并到点后，先执行原 `tools/sync_all.py`（资料/预览同步），完成后 `Scheduler` 自动对 `crawler_targets` 非空、且平台在「同步来源」中的画师启动增量抓取（`trigger=schedule`），抓完入 Eagle。设置页原有“按设定间隔自动抓取已配置画师的新作品”的说明从此真正生效。单测：`tools/test_scheduler_auto_crawl.py` **29 pass / 0 fail**。

### 14.3 本地缓存 + Eagle 自动补入库（幂等 / 自愈）

- 爬虫下载的图片保留在 `data/images/crawler/<artist_id>/`。Eagle 新增超时、被重复提示阻塞或暂不可用时，**不再丢弃本轮作品**：`works` 记录保留本地相对路径（`storage: "local"`、`eagle_pending: true`、`eagle_error: "..."`），状态显示“已本地缓存，将自动重试入库”；软件内仍可查看这些作品。
- **自动重试**：`CrawlerManager` 每约 5 分钟对 pending 画师重试补入库（由调度线程触发，不阻塞界面）；也可 `POST /api/crawler/retry-eagle`（`{"force": true}` 重试全部本地缓存；可带 `artist_id`）。成功后 `works` 改写为 Eagle URL、清掉 pending 标记。
- **Eagle 幂等/自愈**（`app/eagle_media.py`、`tools/eagle_sync.py`）：
  - 上传前查同 ID、全库同作品 URL（`/api/item/list?url=...`）及文件哈希；命中健康旧条目则**复用**并更新所属文件夹（解决 Eagle 原生旧条目导致的“重复添加提示”卡死）；
  - DB 里 live 但 metadata 滞后（`isDeleted: true`）时自动 `isDeleted: false` 修复并复用，不再无谓回收/重建；
  - 只有确认条目已进回收站或 DB 不存在时才清 `.info`；等 `.info` 真正落盘才算成功；本轮新增失败会回滚；
  - 抓取期间写 `data/eagle_crawler_protect.json` 保护名单，`eagle_sync` 不回收这些条目；
  - 已修复真实案例：DMFSXQ 13 件（曾缺 7 件媒体/EEXIST）→ 13/13 可显示；BORI DONGJA 19 件（多次入库超时）→ 本地缓存后自动补入库 19/19。
- 失败状态不再被误报成成功：来源有数据但 Eagle 入库失败时，状态为失败并展示真实错误；`POST /api/crawler/cancel` 可即时取消下载/等待中的 Eagle 入库。

### 14.4 验证记录（2026-12-20 凌晨）

- **真实链路**：X 关注预览（NINE 6 图，16.9 秒）；X 完整抓取 DMFSXQ 13 件、BORI 19 件；Eagle 超时→本地缓存→自动补入库（BORI 19/19）；X 增量 13 件 / 0 下载；Pixiv 增量 154 件 / 0 下载；取消接口（`/api/crawler/cancel`，00:52）；扩展重载与 8 站点 Cookie 同步。
- **自动测试**（均为隔离/mock 或 fake UI，不代表全部真实 E2E）：`tools/test_browser_collect_fixture.py` 18/18（276 断言）；`tools/test_chrome_bridge.py` 8/8；`tools/test_eagle_media.py` 7/7；`tools/test_scheduler_auto_crawl.py` 29/0；`tools/test_qt_detail_ui_fixes.py` 556/0；`tools/test_qt_chrome_bridge_ui.py` 254/0；`tools/test_cookie_sites.py` 13/13；`tools/test_crawl_policy_links.py` 14/14；`tools/test_eagle_link.py` 19/19；`tools/test_eagle_tree_sync.py` 15/15；`tools/test_crawler_login.py` 833/0（日志 `tools/test_crawler_login.last.log`）。
- **独立 QA**：task-60（其他平台 Cookie 接入）报告 `data/logs/qa_task60_cookie_sites.md`，QA 汇总 **956/0**；不包含本节增量/本地缓存/Eagle 幂等改动。更早 Chrome 桥 QA 558/0 与 Round 31 586/0 同样早于本节改动，仅保留为历史基线。
- **仍需人工/后续验收**：ArtStation/B站/微博/米画师/小红书真实已登录 E2E；X 多图/视频；Pixiv 多页与长时间运行；Eagle 卡顿场景的压力测试；GitHub 远端推送（本机 GitHub Desktop token 过期，本地提交已完成）。

### 14.5 已知限制

- 自动更新依赖软件运行、Chrome 保持登录且扩展启用；X/Pixiv 采集需要 Chrome 在线，Chrome 关闭时会明确提示通道未连接。
- X 页面采集仅取网格静态图，最多受滚动轮数/时间预算限制；多图只取首图；没有日期的 X 作品用 snowflake 估算日期，极少数置顶/非标准 URL 可能被跳过或归入较晚批次；首次接入新画师或旧作品缺日期时首轮可能按全量处理。
- Pixiv 仍受账号风控约束：曾收到过度访问警告，继续低频使用；遇 429/验证码会停止本轮而非硬刷。
- 增量以「已保存作品的最大日期」为界；若用户手工删除旧作品文件或更换抓取目标账号，建议先全量重建一次（`incremental:false`）。
- 仍需用户保持 Chrome 已登录；扩展文件更新后需在 `chrome://extensions` 点一次重新加载。

### 14.6 2026-12-20 14:10–14:45 修复记录（Pixiv 大结果回传、Eagle 幂等与多页映射）

- **Pixiv「无法抓取」根因（已修）**：用户 13:53 反馈 Novelance（Pixiv 10710834）长时间停在「Chrome 登录态采集」。实际扩展约 40 秒已采回 107 件，但 `POST /api/chrome-bridge/result` 被后端通用 64 KB 请求体上限拒绝（HTTP 413），扩展只回传一次便静默失败，后端只好等满 300 秒超时。修复：`/api/chrome-bridge/result` 单独允许 16 MB（`CHROME_BRIDGE_RESULT_MAX_BODY_BYTES`）；`extension/bridge.js` 结果回传失败按 0.8s/1.6s 重试；扩展随后重新加载。用户端已恢复，Pixiv 登录态正常、不是账号被封。
- **Eagle `item/get` 单复数问题**：实测 `/api/v2/item/get` 传 `{"ids": [...]}` 对较长的 `full_...` 条目返回空数组，导致程序误判条目不存在并误删健康 `.info` 后重建，引发重复提示/超时。修复：`app/eagle_media.py:_get_eagle_item_checked` 改用 `{"id": "<id>"}`，并仅在确认条目已回收或不存在时删除本地媒体。
- **Pixiv 多页映射折叠**：`upload_crawler_works` 先按作品页 URL 预匹配，Pixiv 多页共用 `/artworks/<id>` URL，导致 86 件只映射到 51 个 Eagle 条目。修复：先检查每页自己的确定性 id 是否健康；不健康时按文件 SHA-256 指纹匹配，最后才允许非 `_pN` 作品按 URL 复用（`_url_reuse_allowed`）；本轮新增条目同步写入指纹索引。已把 Novelance 的 86 件重置为本地缓存并用修复代码重跑：**86 件 → 85 个唯一 Eagle 条目**（`pixiv_57608263_p9` 与 `p0` 内容完全相同，按指纹复用 `p0`），全部媒体文件可读；Eagle 文件夹 130 件全部媒体可读（含历史旧条目）。
- **复验**：`test_chrome_bridge.py` 8/8、`test_browser_collect_fixture.py` 18/18（276 断言）、`test_eagle_media.py` 7/7、`test_scheduler_auto_crawl.py` 29/0；真实链路：Novelance 86 件本地缓存后自动补入库成功（`Eagle 补入库成功：86 件作品`）；DMFSXQ 13 件、BORI DONGJA 19 件、可乐米mi 154 件增量均保留正常；Chrome 桥保持连接。
- **仍需注意**：Eagle 画廊可能保留历史遗留的重复旧条目（如早期 KPUV 旧条目），本版不自动删除用户既有 Eagle 素材；X 多图/视频、其他平台真实登录 E2E 仍未覆盖。

### 14.7 2026-12-20 15:00–16:10 修复记录（Pixiv 全量分页、Eagle 误报与本地缓存复验）

- **Pixiv 只抓第一页（已修）**：用户反馈作品页底部有 `1 2 >` 分页但只采到 48 件。根因：`content/browser_collect.js` 依赖滚动 DOM 取作品 ID，而 Pixiv 作品页是客户端分页，滚动不会加载第 2 页。修复：先在已登录页面上下文请求 `GET /ajax/user/<uid>/profile/all?lang=zh` 取全部插画/漫画 ID（实测 Novelance 为 67 个，未登录仅 54），排序后逐条拉 `/ajax/illust/<id>` 与 `/pages`；接口不可用时才回退 DOM 滚动。采集上限提高到 500；`known_ids` 与 `since` 会下传做预过滤，后端再做权威合并。增量合并时若新结果没覆盖旧作品，**未出现的旧作品一律保留**（不再因为 `profile/all` 分页/过滤而丢失）。
- **真实复验（Novelance，Pixiv 10710834）**：`POST /api/crawler/run` 增量后 **107 件 / 67 个基础作品**；补回 19 件旧作（最早 2015-01-01，含 9 件 2015 年作品），日期范围 2015-01-01 至 2023-12-21；107 件中 106 个唯一 Eagle 条目（`pixiv_57608263` 的 p0/p9 内容完全相同，按 SHA-256 复用），107/107 媒体可读；再次增量更新 0 下载、约 7 秒返回“未发现新作品，当前共 107 件”。`crawler_works` 107，Eagle 画廊 `eagle_works` 151（含文件夹内既有的 65 件 ArtStation 原生作品与 1 件原生 KPUV 旧条目；均为该画师本人内容或历史旧条目，不是串图）。
- **Eagle 21 条“不可见”误报（已修）**：`/api/v2/item/get` 传 `{"ids":[...]}` 对部分较长 `full_...` ID 返回空；实际上条目 live、`.info`/图片健康。`tools/eagle_sync.py:get_items_by_ids` 增加逐条 `{"id": iid}` 兜底后，106/106 命中；`eagle_sync` 实跑 **292 件已存在、新增/恢复/更新/回收 0、失败 0**（state 写入 `failed=0,status=ok`）。Eagle 自带搜索/列表索引仍只显示 151 条（磁盘 metadata 172 条），这是 Eagle 自己的索引差异，未删除任何既有条目。
- **本地缓存与增量实测**：BORI DONGJA 19 件在 Eagle 多次超时后先本地缓存、随后自动补入库 19/19；DMFSXQ 13/13；可乐米mi 154 件增量 0 下载；Novelance 86 件本地缓存自动入库（后由全量分页扩到 107 件）；定时同步后自动增量抓取已接入 `Scheduler`（默认开启，`auto_crawl` 设置可关）。
- **当前运行态（16:05 重启）**：后端 PID **46624**；Chrome 桥 connected（8 平台 Cookie 已同步）；扩展 1.2.0 已加载最新 `browser_collect.js`；`/api/health` ok、artists 711（动态）、`/api/stats` 3761 件作品（动态）；Eagle state `status=ok/failed=0/items_imported=292`。
- **测试**：`tools/test_browser_collect_fixture.py` **21/21（297 断言）**；`tools/test_chrome_bridge.py` 8/8；`tools/test_eagle_media.py` 7/7；`tools/test_scheduler_auto_crawl.py` 29/0；`tools/test_crawler_login.py` **833/0**；`eagle_sync --dry-run` 与真实同步均 0 失败。以上为隔离/mock 自动测试 + 本节列出的真实链路实测，不代表其他平台真实登录 E2E。
- **仍需注意**：Pixiv 继续低频使用（曾收过度访问提醒）；扩展更新后需在 `chrome://extensions` 重新加载；Eagle API 列表索引与磁盘 metadata 数量可能不一致，程序不主动删除用户既有 Eagle 素材；ArtStation/B站/微博/米画师/小红书真实登录 E2E 仍未验收。

### 14.8 2026-12-20 17:00–17:55 修复记录（Eagle 破图、本地兜底与重新下载）

- **问题**：用户在 Eagle 中清理重复项/删除空文件夹后，部分已入库条目被移入回收站或 `.info` 丢失，作品详情画廊出现「找不到文件」。爬虫作品虽本地缓存仍在，但详情 `eagle_works` 直接引用 Eagle 条目 id，导致破图。
- **本地缓存兜底**：`app/server.py` 的 Eagle 媒体路由（`/api/eagle/media/<item_id>`）在 Eagle 解析不到文件时，按 `item_id` 在 `data/images/crawler/<artist_id>/` 的本地缓存中查找（先按 `works` 记录映射，再按条目文件名/哈希兜底）；找到即返回本地图片，仍无则返回 404 JSON，不导致页面崩溃。
- **重新下载缺失图**：
  - 新增 `app/media_redownload.py` 与 `POST /api/artists/<artist_id>/redownload-missing`：遍历该画师 Eagle 画廊条目，健康项跳过；失效项先走本地缓存；无缓存时按来源重新下载（Pixiv：作品页 `pixiv_ajax_pages` + 原图带 Referer；X：优先取本地缓存/Chrome 桥，不匿名硬刷；其它平台缺缓存时明确报不支持），校验图片后写回 `data/images/crawler/<artist_id>/` 并重读。接口幂等：再次调用只会报告 `cached`，不会重复下载。
  - 详情中栏标题右侧新增「重新下载缺失图」按钮（`dtMidRepairBtn`，仅 Eagle 画廊模式显示）；点击后提示「已检查 N 张（正常 M 张）：X 张使用本地缓存恢复，重新下载 Y 张」；失败项会给出示例原因，并自动刷新画廊。
- **实测（17:45–17:52，真实 8788 + 真实 Eagle 库）**：
  - Novelance（`pixiv_10710834`）：检查 128 张，首轮 120 正常 + **重新下载 8 张**；再次调用 8 张全部走本地缓存（`cached=8`），`/api/eagle/media` **128/128 HTTP 200**；本地缓存 `data/images/crawler/pixiv_10710834` 由 21 → 31 个文件。
  - BORI DONGJA（`twitter_boridongja`）：检查 19 张，11 正常 + 8 张本地缓存恢复，`/api/eagle/media` **19/19 HTTP 200**。
  - Qt 回归 `tools/test_qt_detail_ui_fixes.py` **556/0**；真实 API 的 offscreen 探针确认 Novelance 详情 `eagle/128 件` 下按钮可见且可用，截图 `app/screenshots/qt/round32/lead_detail_redownload_btn.png`。
- **同轮修复**：`tools/eagle_sync.py:get_items_by_ids` 对批量查询漏掉的长 `full_...` id 逐条改用 `{"id": ...}` 兜底（106/106 命中）；`upload_crawler_works` 在多页 Pixiv 场景优先复用同页确定性 id、再按 SHA-256 指纹、最后才允许非 `_pN` 作品按 URL 复用（避免 86 件折叠成 51 个条目）；用户清理过的重复 Eagle 条目不会自动重建，以免再次弹重复提示；Eagle 搜索索引 151 条 vs 磁盘 metadata 172 条属 Eagle 自身索引差异（媒体经本地/兜底可读），不自动删除用户既有素材。
- **当前运行态（17:52）**：后端 PID **12728**（含 redownload/本地兜底/指纹修复）；Qt 窗口 PID **41092**（已重启加载按钮，标题「画师收集器」）；Chrome 桥已连接、扩展 1.2.0 最新版；artists 711、stats 约 3,761 件（动态数据）。
- **限制**：本地兜底只覆盖本软件缓存过的图片；若用户清空本地缓存且 Eagle 条目已删除，X 作品需重抓（依赖 Chrome 桥），Pixiv 可重新下载；用户主动删除的 Eagle 条目保持删除状态。

### 14.9 2026-12-20 17:56–18:13 修复记录（Eagle 画廊相册堆叠 + 窄窗溢出）

- **问题**：详情页默认展示 Eagle 画廊（`eagle_works`），但 `annotate_album_fields` 只作用于爬虫作品 `crawler_works`；`_work_from_eagle_item` 不带 `album_id/album_count/is_album`，因此 Eagle 画廊里同一作品的第 2 页/多图项目全部平铺，没有相册折叠和「相册 · N」徽标。
- **实现**（`app/server.py`）：新增 `annotate_eagle_gallery(eagle_works, crawler_works, data_dir)`，在 `get_view` 返回前调用：
  1. 以 `eagle_item_id`（其次 `source+work_id/key`）把爬虫作品的相册字段映射到对应 Eagle 条目；
  2. 爬虫作品对应的 Eagle 条目被用户清理/回收、但 `data/images/crawler/<artist_id>/` 仍有本地缓存页时，把这些页补回画册；若只缺部分页（如 p9 被清理），仍保留该页在相册中的位置说明，但徽标数量按**实际存在卡片**校正；
  3. Eagle 原生多图条目（如 ArtStation 项目、包含多页的旧条目）按规范化作品 URL 归组为相册；`_pN` 页面按 N 排序；
  4. 最后按组内可见卡片数重写 `album_count`（仅 1 张时清掉相册标记），避免「相册 · 10」却只能看到 9 张。
- **真实数据实测（Novelance，`pixiv_10710834`）**：`eagle_works` 151 项 = 106 个 Pixiv 条目 + 38 个 ArtStation 原生条目 + 7 个其它原生条目；合并本地缓存 23 页后共 128 项。`WorkGrid` 可见卡 **82** 张、相册徽标 **21** 个（多图作品折叠），其中 `57608263` 徽标由错误的 10 校正为 **9**（Eagle 仅存 p0–p8，p9 与 p0 复用同一条目，故合并为 9 张可见卡）。所有媒体：Eagle 151/151、本地缓存 31/31 均 HTTP 200；Eagle 画廊的本地缓存页由既有兜底路由 `/api/eagle/media/<item_id>` 返回。
- **窄窗修复**：`qt_app/widgets/artist_dialog.py:_header_band_mode` 的纵向堆叠阈值由 `<620` 调整为 `<720`。两列模式需 A(219)+B/C 约 480+边距 ≈ 740px；640/699 宽的详情左栏此前被 `ScrollBarAlwaysOff` 裁掉右侧（`test_qt_eagle_gallery.py` 报 37px 横向溢出，真实 Novelance 探针 101px）。调整后 640×800 详情 `hbar max=0`，真实探针 640 宽 `content=604/viewport=604`。
- **测试**：`tools/test_eagle_album_gallery.py` 4/4；`tools/test_album_fields.py` 18/18；`tools/test_qt_eagle_gallery.py` 189/0（含 640×800、699×812 截图与大师评级交互）；`tools/test_qt_detail_ui_fixes.py` 556/0。
- **运行态（18:10）**：后端 PID **1732**（加载相册标注与窄窗修复）；桌面由 `画师收集器.exe` 重启为 pythonw PID **45672**，复用 1732。Chrome 扩展 1.2.0 与桥保持连接。
- **边界**：Eagle 原生多图项目没有可靠的“作品 id”字段，按规范化 URL/标题归组；用户手工放在同一目录下的无关素材不会被合并，也不会被删除。Eagle 搜索索引 151 vs 磁盘 metadata 172 的差异仍属 Eagle 自身索引问题，本程序不自动清理用户素材。

### 14.10 2026-12-20 18:33–19:05 优化记录（采集桥空闲退避、暂停开关）

- **问题**：Chrome 扩展 `bridge.js` 原先固定每 8 秒心跳、每 1.2 秒轮询任务，空闲时也在持续请求本机服务；用户询问能否让软件/插件闲置时不占资源，并加一个开关。
- **扩展端改动**（`extension/bridge.js`、`popup.js`/`popup.html`/`popup.css`/`popup_bridge.js`）：
  - 空闲心跳 8s → **25s**；Cookie 同步 8s → **3 分钟**一次（有任务/手动检测/切开关时强制刷新）。
  - 任务轮询从固定 1.2s 改为 **1.5 → 3 → 6 → 8 秒**指数退避（最多 8s）；领取到任务或手动检测后立即恢复到约 700ms；任务执行期间继续心跳，不让服务端误判离线。
  - 新增弹窗顶部「**Chrome 登录态采集桥**」开关（`chrome.storage.local: bridgeEnabled`，默认开）。关闭后停止心跳、轮询、Cookie 同步并清除 30s `alarms` 保活，状态显示「已暂停」，不产生任何 bridge 请求；重新打开立即心跳并恢复。手动关注采集（获取本页/全部）不受影响。
  - 服务端无需改动：仍按 40 秒心跳有效期判断连接；空闲心跳 25s 在有效期内。关闭后约 40 秒设置卡自然显示未连接。
- **验证**：
  - `tools/test_bridge_idle.py`（真实 Chromium 加载真实扩展 + 隔离本地 stub，不碰真实 8788）：**13 PASS / 0 FAIL**——开关默认开、已连接、提示含「空闲每 8 秒」；空闲 13s 轮询 1 次、心跳 0 次；关闭后 6s 内 0 个 bridge 请求；重开后恢复连接且轮询恢复；无 JS 异常。
  - 语法：`chrome --headless --dump-dom` 所用 Chromium 的 JS parser 校验 `bridge.js`/`popup_bridge.js` 通过；扩展 1.2.0 重载后桥保持 connected。
- **使用**：扩展弹窗顶部开关可随时暂停采集桥；空闲时每 8 秒最多一次轻量轮询、每 25 秒一次心跳，不再有固定 2 秒轮询。

### 14.13 2026-12-20 21:20–21:37 Eagle 半角冒号文件名修复（两件「找不到文件」）

- **现象**：Eagle 的 Novelance 文件夹里 128 件中有 2 件（`Hyperdimension: Girls Frontline` 的 p0/p1）显示「找不到文件」；收集器里缩略图正常。检查发现磁盘上实际只有 `.jpg` 与 `_thumbnail.png`，`.info` 目录内缺少 `metadata.json` 对应的可访问名称且 Eagle 缩略图 API 按名字拼出的路径含 `Hyperdimension%3A...`（半角冒号 `:` 在 Windows 文件名中非法，Eagle 重命名/重建时无法生成该名称文件）。
- **修复**：
  - `tools/eagle_sync.py` 新增 `safe_eagle_item_name()`：在 `build_item` 落名时把 Windows 非法文件名字符 `\ / : * ? " < > |` 替换为全角对应字符（`: → ：` 等），并去除首尾空格/末尾点；`_shorten_title` 保留原长度截断（避免后缀被撑长）。`item_id` / URL / 去重键不受影响。
  - 历史 2 件（`full_9304c1b2_pixiv_59171360_p0/p1`）已手动把 `.info` 内的 `metadata.json` `name` 及 `.jpg` / `_thumbnail.png` 文件名改为 `Hyperdimension： Girls Frontline — Novelance`；Eagle 缩略图 API 路径现在存在，128 件 `.info` 全部齐全。
- **验证**：`tools/eagle_media.py` 7/7；`tools/test_eagle_link.py` 19/19（其中 4 项 no-write 断言更新为允许只读 singular `id` 补查）；`tools/test_eagle_tree_sync.py` 15/15；`tools/test_eagle_album_gallery.py` 4/4；真实 Eagle 128 件 metadata 含半角冒号 0 件、p0/p1 缩略图路径 `exists=True`。
- **说明**：Eagle 界面如仍显示旧图，按 `Ctrl+R` 刷新或重开 Eagle 再点一次；历史 2 件已修复，新抓取（重启后端后）自动使用全角安全名。文件名里其它 Windows 非法字符同样会被替换，但不会改动作品标题/来源 URL。

### 14.12 2026-12-20 21:19 托盘驻留、右键退出与卡顿看门狗

- **用户要求**（20:36）：点击前台图片会卡死；增加系统托盘图标，关闭主窗口后可从托盘重新打开，托盘右键可退出。
- **卡死排查结论**：Windows 与 offscreen 下分别用 `QTest.mouseClick` 点击详情 Eagle 画廊的「Arknights — Novelance」（索引 21）与「雨と露 — Novelance」（索引 22），`show_artist` 4–5 秒、点击 0.1 秒返回、查看器正常打开并截图，主线程无阻塞（截图 `app/screenshots/qt/round32/lead_shell_viewer_probe.png`、`lead_viewer_probe.png`）；ImageStore/ImageViewer 的解码与网络均在后台线程，未找到 UI 线程同步阻塞点。**本轮未能复现真实卡死**，因此未做无依据的改写；改为加入**主线程卡顿看门狗**：`qt_app/main.py:_install_hang_watchdog(data_path)`，QTimer 1s 心跳 + 后台线程每 2s 检查，主线程 >8s 未心跳且距上次转储 >30s 时把全线程栈写入 `data/logs/qt_hang.log`（faulthandler，`all_threads=True`）；`ARTIST_DISABLE_WATCHDOG=1` 关闭。若再次卡死，该文件即记录卡死瞬间的 Python/Qt 栈，可直接定位。
- **托盘实现**（`qt_app/shell.py` + `qt_app/main.py`）：
  - 自动启用：`QSystemTrayIcon.isSystemTrayAvailable()` 且非 offscreen/minimal，`ARTIST_DISABLE_TRAY=1` 时禁用退回旧行为。图标使用 `app/assets/artist.ico`，提示「画师收集器 · 点击恢复窗口」。
  - 关闭主窗口（`closeEvent`）且非显式退出 → `ignore()` + 隐藏到托盘（首次气泡「已最小化到托盘，点击图标可重新打开」；该设置仅提示一次）；`QApplication.setQuitOnLastWindowClosed(False)`。窗口关闭后后台、爬虫、补入库、采集桥继续运行。
  - 托盘激活（单击/双击）或菜单「显示主窗口」→ 恢复最小化/普通状态、`raise_()`、`activateWindow()`；「隐藏到托盘」；「退出画师收集器」→ 显式退出标志 → 关闭所有 overlay/查看器 → 隐藏托盘 → 调用 `ApiClient.shutdown_app()`（`POST /api/app/shutdown`，带 `X-Artist-Collector: shutdown`）停后端 → `QApplication.quit()`。退出只触发一次。
  - 后端：`ArtistArchiveServer` 新增 `request_shutdown()`（`server.shutdown()`），`/api/app/shutdown` 必须带确认头否则 403；本机其它 POST 不会误退出。
- **验证**：
  - `tools/test_qt_tray.py`（`QT_QPA_PLATFORM=windows`，真实 `MainWindow` + SpyApi，不触碰真实后端）：**13 PASS / 0 FAIL**——托盘可用/可见、菜单三项、关闭隐藏且不请求退出、重复关闭/隐藏、恢复可见、退出调用 `shutdown_app` 一次、tray 隐藏、窗口关闭。
  - 探针 `data/logs/_lead_tray_probe.py`（SpyApi）与隔离服务端 18788 验证：无确认头 403，带头 200 且 1.5 秒内服务停止；真实 8788 未被测试关闭。
  - `tools/test_qt_detail_ui_fixes.py` 556/0、`tools/test_qt_artist_dialog_progress.py` 263/0。
- **当前运行态**：`画师收集器.exe` 于 21:16:33 启动，Qt PID **49136**（Responding）、后端 PID **32628**（21:16:35，artists 711）；`data/logs/desktop.log` 正常。PID 随重开/重启变化，以 `/api/health` 与进程为准。旧 4512/35628 已停止；21:14:08 曾因并发重启/测试出现一次 `shutdown` 请求（来源主要是旧后台重启任务与探针交错），已重启新实例恢复，不影响当前数据。

### 14.11 2026-12-20 19:16–19:40 本地优先 + Eagle 后台集中入库（修复「卡住后图片进回收站」）

- **用户反馈**（19:16）：Pixiv 抓到 120/120 后同步 Eagle 长时间卡住；遇到重复文件时，已放进去的图被直接送进 Eagle 回收站。要求先把图存本地，再集中传到 Eagle。
- **根因**：`eagle_media.upload_crawler_works` 旧实现逐张等待 `.info` 落盘，任一张失败/超时/重复就会 `except` 整批回收本轮已新增的条目（`isDeleted=true` → 回收站），既慢又会导致图消失；且抓取必须等 Eagle 上传完才结束。
- **新流程**：
  1. **抓取永远先完成本地落盘**：`crawl_artist(..., eagle_deferred=True)` 直接把本次作品写入 `data/images/crawler/<artist>/` 与 `data/crawler/works/<artist>.json`（`storage=local`、无 `eagle_item_id`），立即返回进度完成；结果带 `eagle_pending/eagle_deferred`。
  2. **Eagle 后台逐件入库**：服务端在抓取完成后启动 `eagle_retry` 工作线程，调用 `upload_crawler_works(..., best_effort=True)`；成功的作品改为 Eagle 媒体 URL 并写回 works，失败的保留本地路径，不阻塞其余作品。
  3. **不再回滚已成功条目**：删除了整批 `_recycle_broken_item` 回滚；严格模式下失败只抛异常，已成功入 Eagle 的条目保留。失败条目通过重试逐件补入库；相册中尚未入 Eagle 的本地作品仍可见。
  4. **详情页本地兜底**：`annotate_eagle_gallery` 会把 `eagle_item_id` 为空的本地待入库作品合并进 Eagle 画廊；对 Eagle 文件夹索引漏掉但磁盘 `.info` 可读的作品（如「120 件只列出 117 件」）也自动补回。
- **配置/行为**：真实抓取默认 `eagle_deferred=True`；后台重试由调度器自动推进（同一画师失败后约 20–60 秒重试，直到成功或用户取消）。抓取完成后如果 Eagle 正在补入库，不再同时触发 `eagle_sync`，避免与后台入库争抢。
- **回归**：`tools/test_local_first.py`（5 个用例）覆盖：deferred 不调用 Eagle、单件失败不回收且继续、严格模式不回收、画廊合并本地待入库/Eagle 索引缺失项、部分成功保留 pending。全部通过；`test_eagle_media.py` 7/7、`test_chrome_bridge.py` 8/8、`test_crawl_policy_links.py` 14/14 通过。
- **已知边界**：Eagle 文件夹索引漏项（磁盘 metadata 有、`item/list` 不返回）仍属 Eagle 自身索引行为，本程序在详情页按磁盘媒体兜底显示，不改写用户 Eagle 库；用户手动在 Eagle 中删除/清空重复项后，已不存在的条目仍以本地缓存兜底显示。

### 14.12 2026-12-20 20:00–20:15 修复「Pixiv 触发重试后卡在正在抓取中」+ 空闲轮询降频

- **用户反馈**：Pixiv 一旦触发 Eagle 补入库重试，软件就卡显示「正在抓取中」。
- **根因**：
  1. 后端 `CrawlerManager._claim_locked` 在 `_eagle_retry_busy` 时返回 409「正在重试 Eagle 补入库」；详情对话框两处启动失败分支把所有 409 都当成「本画师已在抓取」，把 `_crawler_running` 设为 `True` 并轮询，但服务端其实没有这位画师的抓取任务，于是永久显示「正在抓取中」。
  2. 旧后端在补入库线程里写回 `works`/state 时未与新一轮抓取互斥，理论上可能用旧结果覆盖新抓取。
  3. Qt 主界面 `_progress_timer` 固定 1 秒调 `/api/crawler/status`，空闲也不停（与采集桥空闲优化是两处独立来源）。
- **修复**：
  - `app/server.py`：`_claim_locked` 不再因 `_eagle_retry_busy` 拒绝新抓取（补入库让路）；`_retry_one_eagle` 在锁内先检查 `running` 再写回，旧补入库不会覆盖新抓取；`_eagle_retry_worker` 发现正在抓取时提前退出。
  - `qt_app/widgets/artist_dialog.py`：启动抓取的 409 分支改为 `_crawler_running=False` + 只展示真实错误，不再伪装运行中。
  - `qt_app/shell.py`：新增 `_adjust_crawler_poll_interval`——有抓取/补入库/进度任务时 1 秒，空闲时 5 秒；在状态回调、任务变化与完成条过期时动态调整。
  - 顺手修复 `_apply_eagle_follow` 设置跟随标志后未重绘进度文本，导致抓取完成瞬间「Eagle 同步中」文字不显示的旧问题（函数末尾统一 `_render_crawler_notice()`）。
- **验证**：`test_local_first.py` 5/5、`test_qt_detail_ui_fixes.py` 556/0、`test_qt_artist_dialog_progress.py` 263/0；重启后端（PID 33016）后真实增量抓取 Pixiv_10710834 5 秒完成（0 新作、107 件保留）；重启 Qt（PID 33496→4512，复用后端 33016）后抓取运行期间 1 秒轮询、空闲时 5 秒（20:14:39/45/49/54；20:20 用户抓取期间按设计保持 1 秒）。
- **操作提示**：扩展的空闲优化需要用户在 `chrome://extensions` 重载一次扩展后生效（重载前仍是旧版 8 秒心跳）；Qt 侧已重启完毕。

### 14.14 2026-12-20 21:44–21:59 Eagle 其它标点导致的「找不到文件」（`>`、`|`）与全库扫描

- **用户反馈**：Eagle 画廊检查提示「152 张图片均正常」，但 Eagle 中 `可乐米mi` 仍有 2 件「找不到文件」；询问其它画廊是否也是标点问题。
- **定位**：`full_bba081b1_pixiv_111774289`（`初月 suki >w<~~ — 可乐米mi`）与 `full_bba081b1_pixiv_116168408`（`【约稿展示】捉住| ᐕ)⁾⁾ — 可乐米mi`）的 `metadata.name` 含半角 `>` / `|`，Eagle 写盘时去掉了这些字符（磁盘为 `初月 suki w~~ …` / `【约稿展示】捉住 …`），界面按 metadata.name 拼路径找不到文件；旧检查只看缩略图是否可读，未核对文件名与 metadata.name，所以漏报。
- **修复**（`app/eagle_media.py:repair_item_name`、`app/media_redownload.py`、`qt_app/widgets/artist_dialog.py`）：
  - 通用 `safe_eagle_item_name`：半角 `<>:"/\|?*` → 对应全角 `＜＞：＂／＼｜？＊`，新入库直接使用安全名。
  - 检查缺失图时先核对每条 `metadata.name` 与磁盘主图/缩略图；不一致则重命名媒体与缩略图、回写 metadata，再调用 Eagle `POST /api/v2/item/update {"id","name"}` 同步进程内缓存（否则 Eagle 仍按旧名拼路径，直到重启；同步失败不阻塞磁盘修复，结果记 `eagle_synced/eagle_error`）。
  - 已手动/通过接口修复上述 2 件；Eagle `/api/item/thumbnail` 返回路径现在均存在；`POST /api/artists/pixiv_22334948/redownload-missing`：**checked 152 / healthy 152 / failed 0**。
  - **全库扫描**：`画师收集器` 根（`MXTHW8G7OPUXW`）下 12 个文件夹、445 件 metadata，按名称与磁盘文件比对 **mismatch 0**；其它画廊未发现同类问题。
  - 新增 `tools/test_eagle_name_repair.py`：**4/4**（修复 `|` 并同步 Eagle、二次运行幂等、缺失条目、API 同步失败仍保留磁盘修复）。
- **提示**：Eagle 界面若仍显示旧缩略图，按 `Ctrl+R` 或切换文件夹刷新；之前已修好的「半角冒号」两件无需重复处理。**当前运行态**：Qt PID 37176、后端 PID 47320（21:52 重启后已加载新检查逻辑）；实际 PID 随重开变化。
