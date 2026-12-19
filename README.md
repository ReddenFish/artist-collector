# 画师收集器 · 本地画师档案库（Qt 原生桌面版）

> 更新：2026-12-19 14:55（Asia/Shanghai；**12:10 新一轮 QA 终版已通过：14:45:10 独立复核 N01–N10 + N00 共 95/95 PASS、0 FAIL、0 errors、0 monitor flash（29 张 1440×900 截图），隔离后端写路径 17/17 PASS，owner core 脚本复跑 27/27 PASS；真实运行态：后端 PID 46964（14:18:58 重启）、新版 Qt PID 46052（14:21:07），用户仍在使用、数据随操作动态变化。真实写接口/真实 Eagle 写/真实网络抓取/真实账号登录未由 QA 执行，R10 等真实边界保留；终版报告见 [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 顶部终态与 §13，详见下文「12:10 新一轮」、§12。** 上一轮 12:05「最终交付状态 / 交付前最后追记」保留为 11:38–12:05 历史；历史更新：docs-qa 11:52–12:05 最终重启/架构文档/最终审计口径定稿，11:38 最终重启 PID 3036、11:24 PID 21800/35060、11:10 媒体扫描优化与 11:19 DSH 生命周期修复等均见各自历史段落。最新见下文与 §12。）  
> 适用：Windows 10/11 · Python 3.10+ · PyQt5  
> 本版日常界面是 **Qt 5 原生桌面窗口**（`qt_app/`），不再通过 WebView2 或 Chrome 承载应用页面。

> **视频复核补充（2026-12-19 10:22–10:38）**：真 Windows QPA（`QT_QPA_PLATFORM=windows`、真实可见窗口，非 offscreen）实测，本机 Qt 5.15.2 原生 `QMediaPlayer/QVideoWidget` 对测试 H.264 MP4（无声/带 AAC）与 VP9 WebM 仍全部解码失败（`InvalidMedia`、`0x80040266`，无帧、无进度、真实屏幕像素差 0.0）；**原生实播未通过**。实际可用的是 **ffmpeg→临时 GIF→QMovie 回退**：真桌面可见窗口 viewer probe **22/22 PASS、errors=0**（含坏片错误页、无 ffmpeg 中文提示、重试、切回静态、关闭清理临时目录 0 残留）；静态回归 **59/59**，旧 offscreen 视频 **19/19** 保留。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.4.1 与 [`tools/_probe/qt_viewer/README.md`](tools/_probe/qt_viewer/README.md)。

> **Eagle 破图修复覆盖补齐与复核（2026-12-19 10:45 报告；docs-qa 10:50–10:55 独立复核）**：`POST /api/eagle/repair-images` 的 `repair_images` 现不只扫描 `data/crawler/works/*.json`，还扫描 `data/curated/artists.json`、`data/imported/artists.json` 中 `representative_works[].image/thumb` 指向的本地预览（按唯一本地路径去重；avatar 不纳入）；真实只读离线 dry-run（10:42，直接调用 `repair_images(dry_run=True)`、非 HTTP 写入）为 `checked=2228, healthy=2228, broken=0, would_repair=0, failed=0`（crawler 172 + profiles 2056）。真实数据仍在变化，不写死该数量；**Eagle 库副本/缩略图不在修复器扫描或回写范围**（只读探测根 152 + 外链「砂锅鱼头」16 条目媒体均健康；根 152 vs 期望 154 的结构差异属 `eagle_sync` 对账、不是图片损坏，真实清理前需人工确认 3 个 extra）。测试：eagle-dev 报 `test_media_repair` **16/16**（新增 7 项 Profile 用例）+ `test_media_fixes` **54/54**；docs-qa **10:50 独立实跑两者共 70/70 OK**（20.072s，`tools/_docsqa_task23_media_tests.log`）。**但 docs-qa 10:51 独立跑 `tools/test_media_routes.py` 为 PASSED=82 / FAILED=1 / TOTAL=83：空 body 默认全量修复 POST 超过测试 30s 超时而失败**（`TimeoutError: timed out`，`test_media_routes.py:622`；日志 `tools/_docsqa_task23_media_routes.log`，隔离 8806/临时目录已清理）；该问题已报 eagle-dev + cate-backend + Lead，当时等待修复/复测；**11:09–11:10 已修复 fixture 并独立复测 310/310，见本段末；旧 82/1 仅 10:51 历史**；docs-qa 未对真实 8788 发 `POST /api/eagle/repair-images`，未写真实 `data/`/Eagle。详见 [`docs/media-repair.md`](docs/media-repair.md) §1.1 与 [`tools/_eagle_repair_coverage_report.md`](tools/_eagle_repair_coverage_report.md)。**Lead 11:08 补充只读实测**：真实 8788（重启后 PID 21800）`POST /api/eagle/repair-images {"dry_run":true}` HTTP 200 成功，耗时 **113.9s**，`checked=2228, healthy=2228, broken=0, would_repair=0, repaired=0, failed=0, items=[]`；真实修复（`dry_run=false`）未执行。该耗时印证全量扫描性能问题；eagle-dev 定位 `test_media_routes.py` fixture 未复制 media 树、30s 超时下会尝试外网下载 912 张且旧断言不成立；**cate-backend 11:09 修复隔离 fixture（只清空隔离副本 `representative_works`，未放宽 timeout、未改生产），docs-qa 11:10 独立复跑 `tools/test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0（约 30s；日志 `tools/_docsqa_task23_media_routes_retest.log`；8806 已关闭、8788 未动）**；**11:17–11:19 性能优化与独立复测**：eagle-dev 对检测阶段加入有界线程池（默认 ≤16 线程、小 fixture 串行、`MEDIA_REPAIR_SCAN_THREADS` 可覆盖，仍保留完整 Pillow 解码；不做 JPEG verify 快路径以免漏检 7/120 损坏），报直接真实只读扫描 **109.56s → 22.25s（≈4.9×）、checked/healthy=2228/2228、broken=0**；Qt `eagle_page.py` dry-run 客户端超时 120s→330s、真实修复 900s，fake UI **118 checks / 0 failed**。**docs-qa 11:18 独立直接调用 `repair_images(dry_run=True)` → 24.21s（`ok=true`、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]，crawler 172 + profiles 2056）；11:19 独立复测 `test_media_repair + test_media_fixes` → 70 tests OK（20.277s），`test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0**（日志 `tools/_docsqa_task23_real_dryrun_after_perf.log`、`tools/_docsqa_task23_media_tests_after_perf.log`、`tools/_docsqa_task23_media_routes_after_perf.log`）。**（历史阶段，已被 11:38 最终重启取代；最新交付状态见下文与 §8）Lead 11:21 核对、11:27 初步定稿**：当时决定保留在线 PID 21800（10:50 启动、未加载 22s 优化）、不动用户桌面 PID 35060；在盘代码已含并发优化。随后用户 11:32:59 自行退出 Qt，Lead 11:38:46 完成最终重启（PID 3036），并于 11:39:41 只读 dry-run 实测 32.58s；113.9s 为优化前历史，22–24s 为新代码直接只读基准，32.58s 为最终重启后 HTTP 首扫。详见 [`docs/media-repair.md`](docs/media-repair.md) §1.1。

> **Qt 分类/DSH/代表作最新源码核对（2026-12-19 11:03–11:07，docs-qa；不是一次新的 UI 审计）**：源码已集成——① 详情左栏下半部含「分类与标签」编辑（主分类下拉 + 内容题材/画风 chips；显式「保存分类」PATCH `main_tag`/`sub_tags`，不改 `style_tags`；失败回滚、放弃更改）；② 代表作已由 cate-frontend 于 11:05:14 移到**左栏底部**（`artist_dialog.py` `left_reps_host`，缩略图网格，点击看大图）；右栏为爬虫目标/抓取状态/Eagle 文件夹；③ 画师档案页右上方「DSH 自动分类（N）」打开 Qt `ClassifyDialog`，可选模式「自动分类未分类画师」或「只补齐二级分类」，由用户点「开始自动分类」后调用后端 `POST /api/classify/run`，可轮询/停止/刷新/重试，关闭窗口不取消后台；④ 列表已集成主分类 tabs 与二级细分的多选筛选（`category_filter.py` 11:01:10、`artists_page.py` 10:58:45）。**动态范围**：new-features-qa 的只读 UI 审计截至 10:57（10:53 快照 5 页/179 按钮/0 low/12 disabled/0 errors/3 opened，DSH 未分类 171）；11:01/11:05 新增/搬迁后的 UI 交互、分类保存、DSH 启动/停止/恢复尚未由 docs-qa 重新动态验收，须以 Lead/owner 最终复跑为准。**DSH 真实 run 已完成（11:12 Lead 通报；docs-qa 只读核对）**：`run_id=20261219-105540-4048e3`，state=done，171/171 已尝试，written=74，unclassified_kept=97，failed=0，conflicts=0，skipped=0，elapsed=884.4s，finished_at 11:10:24；真实 `/api/categories` 为 total 462、classified 365、unclassified 97、missing_subtags 0。**97 位是 DSH 有意保留未分类**（简介/标签/代表图等信息不足，如“无简介、标签及代表图，信息不足”“仅有社交链接”），不是遗漏，更不是“未分类清零”；docs-qa 未触发/停止/写真实库。**DSH 刷新 bug 修复与复验（Lead 11:19:43 + app-ui 11:21:17；nfqa 11:23 复验）**：`qt_app/pages/artists_page.py:1118` `_dsh_refresh_for_run` 因 `_closed` 属性在运行早期缺失触发 AttributeError，Lead 11:19:43 修为 `getattr(self, "_closed", False)`；app-ui 11:21:17 在 `__init__`（`:59`）设 `self._closed = False`、新增 `closeEvent`（`:975-981`，置 True 并停 `_dsh_timer`；`hideEvent` 不置 True 以保导航返回可用），`py_compile` 通过。**nfqa 11:23 真 Windows QPA 只读复验：0 Traceback / 0 AttributeError，done 二次静默刷新 `_load_data(silent=True)` 触发一次**；app-ui fake 专项（`app/screenshots/qt/subcats/dsh_done_refresh.log`）：running→done 后 `GET /api/artists` 1→2、按钮归「DSH 自动分类（0）」、完成 toast 一次，再连续两次 `_poll_dsh_status` 仍为 2、`callback_errors=[]`。**最终套件（Lead 11:30 定稿）**：cate-frontend `test_qt_taxonomy.py` **270/270 PASS，exit 0**（links 28 + detail 111 + classify 94 + page 37；11:27:35，日志 `tools/_task17_taxonomy_run11.log`；期间修了 classify 重开旧快照/取消后 fake status 同步/重试清旧轮询错误，并加连续两次终态轮询无 `_closed`/无回调异常断言）；`test_qt_artist_dialog.py` **287/287 PASS**（代表作在左栏底部、960 窄栏无横向溢出、右栏无重复）；app-ui `test_qt_category_filter.py` **151 pass / 0 fail，rc=0**（11:26/11:30 重跑；日志 `app/screenshots/qt/subcats/test_qt_category_filter.log`；18 张截图在 `app/screenshots/qt/subcats/`）；`qt_ui_audit.py --no-modals` **5 页 / 128 按钮 / low=0 / disabled=3 / errors=0**（app-ui 11:27，`app/screenshots/qt/audit/qt_ui_audit_run.log`、`qt_ui_audit.json`；真实 `audit_artists.png` 分类条「全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97」）。详见 `docs/qt-verification.md` §10.7.1。

> **源码仓库说明**：GitHub 私有仓库仅含源码（Lead 11:21 核对 tracked 130/132；docs-qa 11:49 核对 `git ls-files`=132；新增 `tools/test_qt_category_filter.py`、`tools/test_qt_dsh_page_poll.py`、`docs/architecture.md` 与新改动由 Git 随最终提交包含，以 `git ls-files` 实时结果为准）；`data/`、`app/screenshots/`、`tools/_probe/`、`tools/_` 私有证据与日志不随仓库，本地验收证据保留在对应路径。

> **上一轮最终交付状态（历史；Lead 11:42–11:49 定稿；docs-qa 11:43–11:54 只读核对/落盘；已被 14:18:58 重启 PID 46964 取代）**：**11:38:46 Lead 最终重启已完成，当前真实 8788 为 PID 3036**（用户 11:32:59 自行关闭旧 Qt 后、由 Lead detached 重启；`data/logs/server_final_1138.out.log`、`desktop.log`）；health `ok=true`（当时 462 位 / 2056 件），scheduler alive。**11:42:06** `画师收集器.exe` 启动新 Qt 窗口（当时 `pythonw` **PID 14348**，desktop.log `reuse backend pid=3036`），加载在盘最终代码；**该窗口已由用户于 11:46:05 正常关闭（`qt window closed rc=0`）**，不写成当前运行中；Lead 最终审阅后重新启动的 Qt 窗口/PID 以交付说明为准。**在盘最终代码**含 `app/media_repair.py` 11:10 并发优化（owner 22.25s、docs-qa 11:18 独立直接只读 24.21s，均 2228/2228/0）与 `qt_app/pages/artists_page.py` 生命周期/G2 修复（Lead 11:19 + app-ui 11:21 `_closed`；11:44:06 G2 首次打开 done 不再误 toast/静默刷新；11:50–11:53 核验 `test_qt_dsh_page_poll.py` PASS）。**最终重启后实测（Lead 11:39:41，只读 dry_run）**：真实 8788 `POST /api/eagle/repair-images {"dry_run":true}` **HTTP 200、耗时 32.58s**（首扫含磁盘缓存；`data/logs/server_final_dryrun.json`）：checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]；并发优化已生效。113.9s 为优化前历史，22–24s 为直接只读基准，32.58s 为最终重启后 HTTP 实测。**最终测试（owner 11:39–11:48 在最终代码复跑）**：`test_qt_taxonomy.py` **270/270 PASS，exit 0**（links 28 + detail 111 + classify 94 + page 37；`tools/_task17_final_taxonomy.log` 11:47 更新；links 28 + detail 111 + classify 94 + page 37）、`test_qt_artist_dialog.py` **287/287 PASS**（`tools/_task17_final_artist_dialog.log` 11:39:57/11:40:03）、`test_qt_category_filter.py` **151 pass / 0 fail**（1.42s；`app/screenshots/qt/subcats/test_qt_category_filter.log`）、`tools/test_qt_dsh_page_poll.py` **PASS**（`app/screenshots/qt/subcats/dsh_fresh_page.log`）；`qt_ui_audit.py --no-modals` 最近记录为 5 页 / 128 按钮 / low=0 / disabled=3 / errors=0（app-ui 11:27；nfqa 最终审计计数以其报告为准）。真实只读重拍 `app/screenshots/qt/taxonomy/artists_page_real_1440.png`（11:47:33，1440×1000）已无底部绿色误报 toast，`MUTATIONS []`、`ERRORS 0`。**11:24:23 快照、PID 21800/35060 为重启前历史**。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.7.1 与 [`docs/architecture.md`](docs/architecture.md)（架构/模块地图，202 行）。

> **交付前最后追记（12:01–12:05；docs-qa 12:05 只读同步，未代发真实请求）**：eagle-dev 12:01 对已在线的真实 8788（PID 3036）做只读端到端 `POST /api/eagle/repair-images {"dry_run":true}` → **HTTP 200、21.34s、checked 2228 / healthy 2228 / broken 0 / would_repair 0 / repaired 0 / failed 0**（crawler 172 + profiles 2056）；32.58s 是 Lead 11:39:41 最终重启后首次 HTTP 实测，耗时随磁盘缓存/负载不同，两者均为只读 dry-run、**真实修复仍未执行**。`docs/qt-requirements-audit.md` 已追记至 12:02（45,681 B；报告 11:56/11:58 落盘）；最终矩阵仍 **通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**；R23 通过（证据核验，未真实修复）、R22 仍 P2 未验证、G8 P3 13 个旧 `eagle_folder_id` 仍待 eagle-dev 决策。以上为 owner/auditor 证据同步，docs-qa 未执行该真实 POST。

> **12:10 新一轮（用户 10 项体验补齐 + 单窗口内嵌；2026-12-19 12:28 起实现，文档同步至 14:55；**QA 终版 14:45:10：95/95 PASS、0 FAIL、0 errors、0 monitor flash（29 张 1440×900 截图）；隔离后端写 17/17、owner core 复跑 27/27；Lead 14:20–14:23 定稿的真实运行态：8788 PID 46964（14:18:58 重启）、新版 Qt PID 46052（14:21:07）；用户仍在使用；R10 等真实写边界保留，终版口径见 `docs/qt-requirements-audit.md` 顶部终态 + §13**）**：本轮仍只改 **Qt 原生桌面界面**与相关后端/爬虫；旧网页参考实现仅作对照，仍归档在 [`docs/legacy-web/`](docs/legacy-web/)，不恢复旧 Web 运行路径。**QA 终版结论：第 12 轮独立复核通过、开放 P0/P1=0；真实写接口、真实 Eagle 写/同步、真实网络抓取与真实账号登录未由 QA 执行（仅 Fake/RecApi、隔离副本或只读），故不写成“全项真实操作已验收”。** viewer-dev（task-27）、app-ui（task-28）、crawl-media（task-29）、cate-backend（task-30）已收尾并给最终口径/测试（cate-backend 14:08 追加 PATCH manual 标记与 ArtStation 修复、10 tests OK；crawl-media ArtStation 两解析器已修）；cate-frontend（task-26）已于 14:19 收尾并回传最终证据：新轮 `tools/test_qt_artist_dialog_new_round.py` **205 PASS / 0 FAIL**（owner 首跑 14:05:41，`tools/_task26_new_round.log`；**`app/screenshots/qt/new-round/test-result.json` 已被 Lead 14:23:58 最终复跑覆盖，现为 205/0 最终结果**；16 张截图为 offscreen + FakeAPI，未触真实服务），旧 artist_dialog **287/287**、旧 taxonomy **270/270**（`tools/_task26_old_*.log`）；真实 8788 只读 `tools/verify_task26_real.py` **47 PASS / 0 FAIL / 0 mutations / 28 GET reads**（`tools/_task26_real.log`、`app/screenshots/qt/task26-real/result.json`，14:16；6 张 `task26_real_*.png`，对 `pixiv_126793148` 只读且前后字段不变）。Lead 已于 **14:18:58 重启 8788 为 PID 46964**，新版 Qt **PID 46052（14:21:07）**、旧 42396 已关闭（14:21 live desktop 截图 `app/screenshots/qt/final/desktop_live_1422.png`；数据见 §8）。 **Lead 14:23–14:24 最终套件复跑（docs-qa 14:26–14:27 只读日志尾部）**：新轮 `test_qt_artist_dialog_new_round.py` **205**（`_lead_final_new_round_qt.log`）、后端 `test_new_round_backend.py` **13 tests OK（19.254s，`_lead_final_new_round_backend.log`）**、`test_qt_category_filter.py` **238 pass / 0 fail**、`test_qt_taxonomy.py` **270**、`test_qt_artist_dialog.py` **287**（后 3 项日志 `_lead_final_test_qt_*.log`；详见 §12）。这些是 Lead/docs-qa 阶段与 owner 证据；**最终独立复核由 new-features-qa 于 14:45:10 完成：N01–N10 + N00 共 95/95 PASS、0 FAIL、0 errors、0 monitor flash、29 张 1440×900 截图（N01 6、N02 9、N06 10、N04 16、N05 14、N07 6、N08 14、N03 9、N09 5、N10 5、N00 1）；隔离 8817 后端写路径 17/17 PASS 且真实 data 6 文件 sha256 在 14:36:41–14:46:43 未变；真实 Eagle 仅只读 860 项/linked 3**。`app/screenshots/qt/new-round/verify.json` 的 owner core 27/27 为 14:46:22 复跑（N01 13/N03 8/N06 6，非全量）；最终口径以 new-features-qa 的 [`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 顶部终态 + §13 为准，历史 §0–§12 的旧 34 项矩阵仅作追溯；[`docs/qt-verification.md`](docs/qt-verification.md) §12 已同步。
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
> **文档同步状态（docs-qa task-32，14:55 终版同步）**：[`docs/architecture.md`](docs/architecture.md) 已加 §5.1 单窗口 overlay、更新 §9.2 Pixiv 多图并修正查看器按钮位置，末尾补 14:55 终版运行态/验收注记；[`docs/manual-test.md`](docs/manual-test.md) 新列 10 项 + 单窗口的手工验收表（§4 已按 QA §13 逐项回填、§8 证据索引）与 §7 历史阶段证据；[`docs/qt-verification.md`](docs/qt-verification.md) §12 已同步 QA 终版（14:45:10 95/95、隔离 17/17、owner core 27/27，PID 46964/Qt 46052）；[`docs/manual-test.md`](docs/manual-test.md) §4 对照 QA §13 逐项回填、§8 记终版证据与未单列边界；[`docs/qt-requirements-audit.md`](docs/qt-requirements-audit.md) 顶部终态 + §13 为 QA 主写终版（docs-qa 未改）。QA 95 项未单列的文件夹/自动填/多图/真实写等仍保留 owner/前序证据与边界，不混成“全项真实操作已验收”。旧 README 页首“12:05 上一轮交付状态/交付前追记”仅描述上一轮历史；真实服务/数据随用户操作变化，不把只读数字写死为断言。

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
| **画师档案**（首页） | 4 列卡片浏览档案；点作品格打开大图查看器；左栏按浏览/喜爱/精选/归档等收藏夹筛选并支持重命名、新建；搜索、平台筛选、排序；右键卡片或拖动改变收藏夹；点击选区可清空。卡片封面只使用代表作第一张图，没有代表作时用占位，头像单独显示在姓名区，不再把头像当封面。 |
| **关注列表** | Chrome 插件从已登录的平台关注页采集（单页/全部）；Qt 内查看、搜索、筛选；单行或按当前筛选批量「加入档案」「更新预览图」「重试抓取」「移除记录」；小红书只保留头像，自动排除预览更新。 |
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

- **左侧栏**：收藏夹（内置浏览、喜爱、精选、归档及自定义夹，计数徽标）；底部「新建收藏夹」；右键收藏夹可重命名（浏览夹不可改）。列表按收藏夹筛选。
- **顶部工具条**：搜索（名称/别名/平台账号/标签等，支持即时过滤）、平台筛选（全部/Pixiv/X、Twitter/Bilibili/微博/小红书等按实际数据出现）、排序、总数/当前筛选数。
- **主/二级分类筛选（11:01 源码已集成）**：主分类标签页为「全部 / 画师（插画师）/ 穿搭 / Coser / 游戏/资讯 / 未分类」单选；仅当主分类=画师时显示二级分类，按「内容题材 / 画风」分组多选：同组多选为 OR、跨组为 AND；未选细分时画师（含无二级标签）仍显示，选了细分才排除。切换主分类会清空已选细分。计数基于侧栏收藏夹/搜索/平台过滤之后、分类过滤之前的集合，与结果口径一致；与左栏收藏夹筛选互不干扰。最终动态验收（Lead 11:30 汇总）：`test_qt_category_filter.py` **151 pass / 0 fail，rc=0**（app-ui）；`qt_ui_audit.py --no-modals` 5 页 / 128 按钮 / low=0 / disabled=3 / errors=0（app-ui 11:27），真实 `audit_artists.png` 已含分类条（`全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97`）；**new-features-qa 最终全页审计（11:53:54；报告 11:56）为 5 页 / 185 按钮 / 0 low / 12 disabled / 0 errors / 3 opened**（`app/screenshots/qt/requirements-audit/final-ui/audit_artists.png`；见 §10 最终审计条）。
- **卡片**：封面区显示代表作图片（保持比例留白，不裁切；无代表作显示占位）；姓名区独立显示**圆形头像**、姓名、平台徽标与作品数；已进入爬虫目标有标记。
- **交互**：左键选中卡片，右键打开「加入收藏夹 / 从当前夹移除 / …」菜单；拖动卡片到某收藏夹完成归类；点击选区空白处或「清空选择」取消多选。可多选后批量操作（见工具条提示）。
- **大图/详情**：点击作品格或卡片封面在主窗口内打开 Qt 原生查看器（`ImageViewerDialog`，经 shell overlay 内嵌，不再新开顶层小窗；12:10 轮改造，最终整窗验收见 §12/QA 矩阵）；支持缩放/适配、底部鸟瞰行右侧可见的「‹ 上一张」「下一张 ›」按钮与左右方向键（首尾禁用不回绕）；静态图查看保留，`.webm/.mp4` 视频条目走 **ffmpeg→GIF 备用解码**（真 Windows QPA 10:30 实测仍失败于原生 QMediaPlayer 解码：InvalidMedia `0x80040266`、无帧/无进度；备用路径真桌面 22/22；见 §4.2、§10.4.1）。详情弹窗（ArtistDetailDialog）以三栏布局展示：
  - 左栏：头像、姓名/平台、账号 ID、社交/自定义链接（右键或点击复制/打开）、简介、收藏与置顶、所属收藏夹下拉；下半部「分类与标签」可编辑主分类（下拉）与二级分类（内容题材/画风 chips），「保存分类」调用 PATCH 写入 `main_tag`/`sub_tags`（不改 `style_tags`），支持「放弃更改」/失败回滚；**代表作在左栏底部**（11:05:14 源码已迁移，`left_reps_host` 缩略图网格，点击查看大图；最终 UI 复跑以 Lead/new-features-qa 为准）；
  - 中栏：完整作品格与分页；点开大图查看；
  - 右栏：爬虫目标输入（输入目标账号/搜索词后「保存并开始抓取」）、抓取状态、重抓信息、移出爬虫、删除画师（带确认）；另有 Eagle 文件夹关联下拉/刷新/保存关联/解除关联；
  - **DSH 自动分类已接入 Qt**：在「画师档案」页右上角点 `DSH 自动分类 (N)` 打开原生对话框；默认「自动分类未分类画师」，可改选「只补齐二级分类」（仅当有缺失时可选）；打开时只读取状态，**不会自动启动**；点「开始自动分类」后才 `POST /api/classify/run`，并轮询进度、可停止任务/刷新状态/重试；关闭窗口不取消后台任务，再打开会恢复状态。登录 Cookie 在「设置」页（含「浏览器登录」入口）。
  - **关闭/返回口径（G5）**：详情左上角 `dtTopBar` 固定显示「← 返回画师列表」（不随内容滚动消失，点击返回；`Esc` 关闭详情）；主窗口使用系统标题栏右上角关闭按钮，不要求 frameless。旧网页的“详情抽屉右上 X”不适用于 Qt。

### 4.2 作品查看器

- 左/右方向键或底部「‹ 上一张」「下一张 ›」切换同组作品（按钮位于鸟瞰 caption 行最右、不遮图/关闭钮，高 34px/最小宽 92px；首尾禁用不回绕，禁用后焦点回当前图/视频）；`Esc` 关闭内嵌查看器回下层详情，滚动/按钮缩放或恢复适配。`ImageViewerDialog(embedded=True)` 在正常入口是 overlay host 内子控件（`fill=True`）；独立顶层 `exec_()` 仅保留给旧测试/兼容调用。旧的顶层 `ViewerWindow` 不再作为 12:10 后的正常入口，本文其余“顶层查看器”措辞为 10:30 真桌面视频探针的历史环境描述，不代表主窗口入口仍开新窗。
- 本地原图加载；支持常见静态图（JPG/PNG/WebP/GIF 等）的缩放、平移与复制。缺失/损坏媒体显示可理解的占位，而不是让整页报错。后端 `/media/**` 对 `.webm` 提供 `video/webm` 与 Range/206。**视频条目（`.webm/.mp4`）**：默认走 Qt 原生 `QMediaPlayer/QVideoWidget`；**真 Windows QPA 实测（10:22–10:32）原生播放器对本地 H.264 MP4（无声/带 AAC）与 VP9 WebM 全部失败**（`LoadingMedia→InvalidMedia(8)→NoMedia`、`error=1`、`errorString=''`、`duration=0`、无 position 进度、`QVideoProbe` 0 帧、真实屏幕三帧像素差 0.0；stderr `DirectShowPlayerService::doRender: Unresolved error code 0x80040266 (IDispatch error #102)`），**原生实播未通过**。查看器实际自动走 **ffmpeg→临时 GIF→QMovie** 备用解码；**真 Windows QPA 真桌面可见窗口 viewer probe 22/22 PASS、errors=0**（10:30:51，`tools/_probe/qt_viewer/video_probe_results.json`、`video_probe.log`）：1440×900 可见窗口、QMovie 23 帧由 frame 5→12、状态栏「备用解码 · 正在播放」、真实桌面截屏视频区域两帧像素平均差 **2.517**、暂停/恢复、坏片错误页（`Error opening input files: Invalid data found when processing input`）、无 ffmpeg 中文提示（`备用解码失败：未找到备用解码器（ffmpeg）。请安装 ffmpeg 并加入 PATH，或点击“打开原帖”观看。` 并保留重试/打开原帖）、重试、切回静态、关闭清理临时 GIF 目录残留 0；`QMediaPlayer.errorString()` 在本机为空，UI 用中文兜底「系统播放器无法解码此视频」。静态回归 `probe_viewer.py` **59/59 PASS、errors=0**（10:31:58）；旧 09:24 offscreen 视频 **19/19**（10:32:13，隔离 `offscreen/` 保留）。新截图 [`viewer_video_windows.png`](app/screenshots/qt/viewer_video_windows.png)、[`viewer_video_windows_error.png`](app/screenshots/qt/viewer_video_windows_error.png)、[`viewer_video_windows_no_ffmpeg.png`](app/screenshots/qt/viewer_video_windows_no_ffmpeg.png)（均 1440×900，真桌面抓屏）；旧 [`viewer_video.png`](app/screenshots/qt/viewer_video.png)、[`viewer_1440.png`](app/screenshots/qt/viewer_1440.png)、[`viewer_zoomed.png`](app/screenshots/qt/viewer_zoomed.png) 保留未改。证据为 viewer-dev 探针；docs-qa 10:38–10:40 只读核对了 native/video/static/offscreen JSON、日志、截图尺寸/哈希/内容，未代跑真实桌面探针；真实库视频数据/真实抓取未由此验证，详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.4/§10.4.1。

### 4.3 关注列表

![关注列表（1440×900）](app/screenshots/qt/audit/audit_following.png)

- 顶部四个统计卡：总关注、新采集、已入档、抓取失败；下方是平台标签页（全部/Pixiv/X、Twitter/Bilibili/…，数量为 0 的平台可能不显示）、状态下拉（全部状态/未入档/已入档/新采集/已归档/抓取失败）、搜索框。
- 每页 40 位；行内头像、姓名、平台、账号与简介/更新时间；右侧按钮按状态显示（详见第 5 节）。
- 批量按钮：**重试失败**（当前筛选内抓取失败者）、**更新预览**（当前筛选内可预览且未入档/已入档者；排除小红书）、**加入档案**（当前筛选内未入档者）；右侧「刷新」重新读取列表。

### 4.4 爬虫抓取

![爬虫抓取（1440×900）](app/screenshots/qt/audit/audit_crawler.png)

- 顶部平台筛选条给出八个来源及抓取数量；下方列出已建档的爬虫目标（头像、姓名、平台账号、作品数、上次抓取时间/状态、目标标签）。
- 点击卡片/「打开档案」进入画师详情；「查看作品」打开该画师作品灯箱；顶部「开始抓取」重跑抓取，完成后会触发 Eagle 同步（若启用/已有同步状态，可在 Eagle 页面查看）；抓取进度/错误在页面状态条显示。
- 抓取规则、各平台限制见第 6 节与 [`docs/following.md`](docs/following.md)、归档说明。

### 4.5 Eagle 归档

![Eagle 归档（1440×900）](app/screenshots/qt/audit/audit_eagle.png)

- 顶部统计：Eagle 文件夹总数、已关联画师数、根目录内数量（如已绑定根文件夹）；下方只读说明、绑定根 ID、筛选芯片（全部 / 已关联 / 未关联 / 根内）、搜索与文件夹列表，显示每个 Eagle 文件夹名、是否已关联到某位画师、作品数等。
- **可读而不强制写**：浏览/关联画师不会自动把作品写入真实 Eagle；真正写 Eagle 发生在「同步」操作。Eagle 页页头另有「检测并修复图片」：先调用 `POST /api/eagle/repair-images {"dry_run": true}` 只读检测；仅当发现破损且你在确认框中明确同意后，才发送 `{"dry_run": false}` 重新下载修复。检测/修复失败保留失败项并可重试，不会把未修复说成成功；修复也不等于同步到 Eagle。同步记录在 `data/eagle_state.json`。**10:45 起检测/修复扫描范围还包括已建档画师的本地代表作预览（curated/imported，去重；avatar 不纳入）；Eagle 库内副本/缩略图不在范围内。**

### 4.6 设置

![设置（1440×900）](app/screenshots/qt/audit/audit_settings.png)

- **自动同步与自动抓取**：启用自动同步、启用自动抓取（来源复选框）、间隔（小时）等；保存后生效。后端由 `--no-scheduler` 启动时不会自动跑。
- **安全模式**：勾选后过滤可能含 R18 的媒体；红利/敏感平台（如 Pixiv R18）能否抓到还取决于你的平台账号/设置与来源。
- **登录 Cookie（进阶）**：Pixiv、Twitter/X、微博三行各有「浏览器登录」按钮（进行中显示「取消登录」），调用 `POST /api/crawler-auth/login` 并由后端打开真实浏览器登录窗口；页面按约 1 秒间隔查询 `GET /api/crawler-auth/login`，成功自动保存并刷新「已配置」状态，取消/失败/超时会给出中文提示，不显示 Cookie 明文。仍可手动粘贴 Cookie 后保存；全部只存本机 `<data>/crawler_auth.json`。**真实账号登录需你自己在浏览器窗口完成**；自动化仅覆盖 fake API 的启动/轮询/成功/取消/忙时禁用与真实 8788 只读登录状态 `idle`，未宣称已完成真实账号登录。
- **Chrome 关注采集插件**：显示扩展目录/插件路径，提供复制路径与「打开关注列表」；真实采集需要你在 Chrome 中登录平台并打开关注页。
- **关于/数据**：显示项目路径、数据位置、版本等；README/API 见本文件。

---

## 5. Chrome 关注采集插件与关注列表

关注列表解决的场景：某个平台里你关注了一长串画师，但只想把其中一部分收进本地档案，或想先生成预览再决定。浏览器插件负责「**在你已经登录的 Chrome 页面里采集当前页/全部关注**」，采集结果发给本机服务，Qt 内的关注列表负责「预览、加入档案、更新、移除」。

### 5.1 安装插件（一次性）

1. 解压/保留项目的 `extension/` 目录；如使用打包产物，可在 `dist/画师收集器-关注采集插件.zip` 找到扩展（由 `python -X utf8 tools/pack_extension.py` 生成，SHA 见发布记录）。
2. 在 Chrome/Edge 打开 `chrome://extensions`，开启右上角「开发者模式」。
3. 点「加载已解压的扩展程序」，选择 `extension/` 目录（不要选择 zip 内部；请先解压）。
4. 建议把扩展固定到工具栏。弹窗底部「本地服务地址」默认 `http://127.0.0.1:8788`，点「保存并检测」确认连接；「打开关注列表」会在浏览器新标签页打开本地旧网页关注页（`/#/following`），不会唤起 Qt 窗口；日常请直接使用 Qt 关注列表。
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
| 查看新采集的人 | 进入「关注列表」，点右上「刷新」。新采集的通常处于「未入档」。 |
| 筛选 | 用平台标签、状态下拉（全部状态/未入档/已入档/新采集/已归档/抓取失败）和搜索框；右侧显示筛选命中数与未入档数。 |
| **加入档案** | 行内「加入档案」加入单个（只保存头像与基本资料）；「加入档案」批量按钮按当前筛选把未入档者分批加入（每批顺序执行，可取消）；成功后该行显示「打开档案」，状态变已入档，计数更新。 |
| **更新预览** | 行内「更新预览图」或批量「更新预览」仅生成/刷新预览图（不会自动把整个关注列表都入档；**未入档者会先自动建档**，这是为保证预览能落到档案/媒体目录）。每批最多 4 位顺序执行，可取消；失败会保留旧预览并标记抓取失败，之后行内按钮变为「重试抓取」。批量「重试失败」只重试当前筛选内抓取失败者。 |
| 查看已入档画师 | 行内「打开档案」（或爬虫页卡片）打开详情；会切换到画师档案/详情，仍可返回关注列表。 |
| 移除关注记录 | 行内「移除记录」。**只删关注列表里的这一条，不会删除已创建的画师档案、作品或预览图**；如需删画师请在画师详情里另行删除。 |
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
- 媒体修复：当作品索引/预览文件损坏或缺失时，可在 Qt Eagle 页点「检测并修复图片」（先只读检测，确认后才修复），或直接使用后端媒体修复接口 `POST /api/eagle/repair-images`（`app/media_repair.py`，契约见 [`docs/media-repair.md`](docs/media-repair.md)）。`{"dry_run": true}` 只读报告、不落盘不发下载；真实修复只重建可修复的媒体文件并保留失败项供重试，不会把损坏伪装成修复成功。真实执行恒返回 HTTP 200，是否成功看响应 `ok`/`repaired`/`failed`。修复与 Eagle 同步是分开的，修复后按需手动同步。**覆盖范围（10:45 起）：crawler 完整作品 + curated/imported 档案的本地代表作预览；不修 Eagle 库副本/缩略图。全量扫描已做并发优化：旧基线真实只读 113.9s → eagle-dev 报 22.25s（109.56→22.25s，≈4.9×），docs-qa 11:18 独立直接调用 dry-run **24.21s**、checked/healthy=2228/2228、broken=0；docs-qa 11:19 复测 70 tests OK、路由 310/310；Qt dry-run 客户端超时 330s / 真实修复 900s（eagle-dev，fake UI 118 checks）。在盘代码已含优化；**11:38:46 Lead 最终重启后真实 8788 当前 PID 3036，Lead 11:39:41 只读 dry-run HTTP 200 / 32.58s / 2228 healthy / 0 broken；11:18 前 PID 21800 与“不重启”为重启前历史**；113.9s 为优化前历史、22–24s 为直接只读基准、32.58s 为最终重启后 HTTP 实测；详见 §交付后补丁追记与 `docs/media-repair.md` §1.1。真实 `data/` 不应在验收中写入；验收使用隔离副本。**
- `.webm` 媒体：爬虫/媒体修复的存储与静态服务支持（`.webm` 白名单、`video/webm`、单段 Range→206、不可满足→416）。Qt 查看器支持 `.webm/.mp4` 条目：**真 Windows QPA 实测（10:30）原生 QMediaPlayer 仍解码失败（InvalidMedia / 0x80040266，无帧、无进度、屏幕像素差 0）**；实际可用为 **ffmpeg→GIF→QMovie 备用解码，真桌面真 QPA 22/22 PASS**（暂停/恢复/坏片错误/无 ffmpeg 中文提示/重试/切回静态/退出清理），静态回归 59/59，旧 offscreen 19/19 保留；详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.4.1 与 [`tools/_probe/qt_viewer/README.md`](tools/_probe/qt_viewer/README.md)。

---

## 8. 数据与目录

运行时数据默认位于项目 `data/`（服务器可用 `--data-dir`、`--media-dir` 指向隔离目录）。常用：

| 路径 | 内容 |
| --- | --- |
| `data/curated.json` | 已建档画师（档案、分类、收藏夹/置顶、代表作索引等）；**手工编辑前备份并停服务**。 |
| `data/following_inbox.json` | 关注列表收件箱（见第 5 节）。 |
| `data/crawler_state.json` | 爬虫目标与抓取状态。 |
| `data/settings.json` | 设置；`enabled` 控制自动同步、`sync_eagle` 控制自动写 Eagle、`safe_mode` 安全模式、`sources` 抓取来源、间隔等。隔离验收中务必设为 `enabled=false, sync_eagle=false`。 |
| `data/crawler_auth.json` | 三个平台的 Cookie（仅本机，敏感，勿分享/勿提交）；服务只回报是否已配置。 |
| `data/eagle_state.json` | Eagle 根/关联/同步状态。 |
| `data/media/` | 原图、头像、预览图等媒体（按作品/哈希/画师分层；不要随意移动）；可能另有 `media` 根下缓存，以 `--media-dir` 与后端常量/文档为准。 |
| `data/logs/` | 桌面启动、抓取、DSH 分类运行等日志；可能含 URL/平台账号但不应含明文 Cookie。 |
| `app/screenshots/qt/` | Qt 最终界面与查看器截图（主证据）。 |
| `app/screenshots/following-docs/`、`app/screenshots/new-requirements-qa/` 等 | 旧网页/following 验收历史截图，仅作历史参考。 |
| `dist/画师收集器-关注采集插件.zip` | 扩展打包产物。 |
| `tools/pack_extension.py` | 重新打包扩展并做白名单/体积校验。 |
| `tools/build_launcher.py` | 重建/校验 exe。 |

备份建议：停后端后复制整个 `data/`（至少 `curated.json`、`following_inbox.json`、`eagle_state.json`、`settings.json`、`crawler_state.json` 与 `crawler_auth.json` 若需要）；恢复时整目录还原并检查 Eagle 关联路径。项目不代你上传/同步到云端。

**动态数据提醒**：真实库正在被你持续使用，本文不写死画师/作品数量。需要时读取 `/api/stats`、`/api/following`、`/api/eagle/folders`。例如：

- 2026-12-19 07:16:44 只读快照：461 位 / 1,579 件；关注 679（新 220 / 已入档 459 / 失败 179）；爬虫 1 位 154 件；Eagle 859 个文件夹、2 个已关联；DSH 全量写回 195、持久 `classified_by=dsh` 185 位；媒体同步 `error` 状态（failed 5）。当日较早的旧网页版曾只有 27 位/155 预览/85 爬虫件/Eagle 2 夹，均已过时。
- 2026-12-19 08:42:50 只读快照（用户仍在操作）：**461 位 / 1,869 件**；categories 未分类 251 / 已分类 210（with_subtags 210, missing_subtags 0）；following 679（新 219 / 已入档 460 / 失败 130，updated 07:30:41）；爬虫 1 位 154 件；Eagle 859 夹、已关联 2；Crawler Auth Pixiv/Twitter 已配置、Weibo 未配置；分类状态 done（mode missing_subtags，15/15）。数值只作时间点快照，交付时以实时接口为准。
- 2026-12-19 09:15:04 交付前只读复核（健康 PID 11312，`ok=true`，用户仍可能继续操作）：**461 位 / 1,869 件**（last_updated 07:30:18）；categories 未分类 251 / 已分类 210 / with_subtags 210 / missing_subtags 0；following **679**（`new_count=219`、`archived_count=460`、`failed_count=130`，updated 07:30:41；全部 Pixiv）；爬虫 1 位 154 件、running=false（started 06:50:05 / finished 06:50:56）；Eagle 859 夹、linked_count=2、root `MXTHW8G7OPUXW`；Crawler Auth：Pixiv/Twitter 已配置（06:44:42 / 06:46:06）、Weibo 未配置；最近分类 run `20261219-072051-a06298` done、15/15。只读 GET，未写真实库/Eagle。
- 2026-12-19 10:42 媒体覆盖只读 dry-run（eagle-dev 任务报告，docs-qa 只读核对日志；直接调用 `repair_images(dry_run=True)`，非 HTTP、未写文件）：**checked=2228 / healthy=2228 / broken=0 / would_repair=0 / failed=0**（crawler 172 + profiles 2056）。真实数据在任务期间仍在变化（10:38 新增 `pixiv_126793148` 的 18 件爬虫作品，故 crawler 由 154→172）；该时间点数字不应当作固定断言。证据 `tools/_eagle_repair_real_offline_dryrun.log`、`tools/_eagle_repair_coverage_report.md`。
- 历史中间态：2026-12-19 11:03–11:04 只读快照（真实 8788 PID 21800，10:50 启动；全部 GET）：**462 位 / 2056 件**（pixiv 461 + xiaohongshu 1）；categories total 462 / unclassified 147 / classified 315 / with_subtags 315 / no_subtags 147 / missing_subtags 0；classify status 当时 running（run `20261219-105540-4048e3`，中间态 processed 96/171、written 24）；following 679 / new 218 / archived 461 / failed 99（updated 09:54:10）；crawler 2 位 / 172 件（running=false；started 10:38:14 / finished 10:38:17）；Eagle total 860、linked_count 3、root `MXTHW8G7OPUXW`。DSH 最终结果见顶部与 `docs/qt-verification.md` §10.7.1；11:18 后真实只读扫描 2228 healthy / 0 broken（docs-qa 直接调用，24.21s）。
- **重启前在线快照（历史；2026-12-19 11:24:23 只读；PID 21800，当时用户桌面 PID 35060 仍打开；Lead 11:27 的“不重启”决定已被 11:38:46 最终重启取代）**：真实 8788 运行中仍为 **PID 21800**（health `ok=true`，version 1.0.0），是 11:18 前加载的进程（未加载 11:10 并发优化；不写“已重启”）。**462 位 / 2056 件**（动态）；categories total 462 / classified 365 / unclassified 97 / with_subtags 365 / no_subtags 97 / missing_subtags 0；DSH run `20261219-105540-4048e3` **done**，mode unclassified，total 171 / processed 171 / written 74 / unclassified_kept 97 / failed 0 / skipped 0 / conflicts []，10:55:40→11:10:24；following **679 / new 218 / archived 461 / failed 99**（updated 09:54:10）；Eagle total 860 / linked_count 3 / root `MXTHW8G7OPUXW`。数据随用户操作实时变化，以上仅该时点；未执行真实修复写入、未触碰真实 data/Eagle。
- **上一轮交付时在线快照（历史；2026-12-19 11:38:46 重启后，docs-qa 11:43 只读核对 PID 3036，Lead 11:45 定稿；已被 14:18:58 重启取代）**：health `ok=true`、`pid=3036`（当时 462 位 / 2056 件，scheduler alive）；categories total 462 / classified **365** / unclassified **97** / with_subtags 365 / missing_subtags **0**；DSH run `20261219-105540-4048e3` **done**：171/171 已尝试，written **74**，unclassified_kept **97**，failed **0**，skipped **0**，conflicts []（10:55:40→11:10:24；97 位是信息不足有意保留，不是失败）；following **679 / new 218 / archived 461 / failed 99**（updated 09:54:10）；Eagle **total 860 / linked_count 3 / root `MXTHW8G7OPUXW`**；最终重启后只读 dry-run **32.58s / 2228 checked、2228 healthy、0 broken**（Lead 11:39:41；`data/logs/server_final_dryrun.json`）。Qt 11:42:06→11:46:05 打开后已由用户正常关闭；最终窗口以 Lead 交付说明为准。数据随用户操作实时变化，以上仅该时点；docs-qa 全程未写真实 data/Eagle、未重启真实服务（最终重启与 dry-run POST 由 Lead 执行）。
- **交付时在线快照（12:10 轮最终重启后；docs-qa 2026-12-19 14:20:45–14:21:29 只读，Lead 14:20–14:23 定稿；用户仍在使用，数据实时变化）**：真实 8788 后端 **PID 46964（14:18:58 重启）**；新版 Qt **PID 46052（14:21:07，`desktop.log reuse backend pid=46964`；旧 42396 已关闭）**，Lead 14:21 捕获 live desktop `app/screenshots/qt/final/desktop_live_1422.png`（4 列/侧栏 5 根/关注 218/爬虫 2；用户正在使用，动态值）。docs-qa 只读 API（PID 46964）：health `ok=true`、**462 位**（`generated_at 12:12:45`）；stats **2128 件**（pixiv 461 + 小红书 1；较 11:24 的 2056 件增加，变化属用户操作）；categories classified **365** / unclassified **97** / with_subtags 365 / missing_subtags **0**；DSH run `20261219-105540-4048e3` **done**：171/171 已尝试、written 74、unclassified_kept 97、failed 0、skipped 0；following **679 / new 218 / archived 461 / failed 87**（updated 12:14:30；new_count 为动态值）；crawler **2 位 / 172 件**（154+18，running=false）；folders **5**（画师、穿搭、Coser、游戏/资讯、萝莉）；Eagle **total 860 / linked_count 3 / root `MXTHW8G7OPUXW`**；`/api/crawler-auth` Pixiv/Twitter 已配置、Weibo 未配置。**PID 46964 / Qt PID 46052、14:21 捕获；数据随用户操作实时变化，以上仅该时点；docs-qa 全程 GET，未写真实 data/Eagle。**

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

# Qt 分类/DSH/筛选扩展验收（offscreen mock）；最终结果为 Lead 11:30 定稿，见顶部与 docs/qt-verification.md §10.7.1
$env:QT_QPA_PLATFORM='offscreen'; python -X utf8 tools\test_qt_taxonomy.py   # 270/270 PASS，exit 0（links 28/detail 111/classify 94/page 37）
python -X utf8 tools\test_qt_category_filter.py   # pass=151 fail=0，rc=0；日志 app/screenshots/qt/subcats/test_qt_category_filter.log
python -X utf8 tools\test_qt_dsh_page_poll.py   # PASS（G2 首开 done 无误 toast/无静默刷新；running→done 仅一次刷新；关闭生命周期）；日志 app/screenshots/qt/subcats/dsh_fresh_page.log
# 最终代码复跑日志（11:39–11:48）：tools/_task17_final_taxonomy.log（270/270）、tools/_task17_final_artist_dialog.log（287/287）

# 只读全页审计（不弹模态）；app-ui 11:27 最新：5 页/128 按钮/low=0/disabled=3/errors=0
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

- **当前 Qt 验收与截图**：实际工具是 `tools/qt_ui_audit.py`（只读全页审计）与 `tools/test_qt_artist_dialog.py`（offscreen 弹窗功能）；另有 following-frontend 的内存 mock 证据在 `app/screenshots/qt/frontend/following_mock_evidence/`。最终页面审计图是 `audit_artists.png`、`audit_following.png`、`audit_crawler.png`、`audit_eagle.png`、`audit_settings.png`（1440×900），查看器是 `viewer_1440.png`、`viewer_zoomed.png`、`viewer_video.png` 及 10:30 真 Windows QPA 截图 `viewer_video_windows*.png`。**历史只读 UI 审计（new-features-qa 10:57 报告 / 10:53 快照，已被 11:56 最终报告取代；见下条最终审计）：5 页、179 按钮、0 low、12 disabled、0 errors、3 opened；当时 462 位 / DSH 未分类 171；汇总为通过 20 / 部分 5 / 未通过 1 / 进行中 3 / 未验证 4 / 不适用 1（G6 已关闭；G1 代表作位置当时列为未通过，**11:05:14 源码已将代表作迁至左栏底部**；G2/task-24 列表分类筛选在 10:53 仍为进行中，**11:01:10 源码已集成**；11:01/11:05 之后的变化未包含在 10:57 报告与 10:53 快照中；**最终动态验收（Lead 11:30 定稿，owner 执行）**：`test_qt_taxonomy.py` 270/270 PASS、`test_qt_artist_dialog.py` 287/287 PASS、`test_qt_category_filter.py` 151 pass/0 fail、`qt_ui_audit.py --no-modals` 5 页/128 按钮/0 low/3 disabled/0 errors，真实 `audit_artists.png` 含分类条「全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97」；docs-qa 未重新动态验收，仅记录/复核）。详见 `docs/qt-requirements-audit.md` 与本文件顶部 11:07 核对。** 修复前历史：Lead 09:22:14 复跑 5 页 167 按钮 / 0 low / 13 disabled / 3 opened（`app/screenshots/qt/audit-lead/`、JSON `data/logs/qt_ui_audit_lead.json`、日志 `data/logs/qt_ui_audit_lead.out`；`generated_at=09:22:11`）；docs-qa 09:17:51 为 2 low（`eagleFilter_in_root` 4.2、`settingsReset` 3.21），Lead 09:21 复跑仍为 2 low；Lead 09:22 改 `theme.py` tab 默认色 `#aeb6c4`、`settingsReset` 改 `#b6becb` 后归零。关注/设置 FakeApi mock 85/85 为 09:05 版本（09:10 后设置页新增浏览器登录未重跑该 mock，由 Lead/UI 证据与只读审计补充）；另有 Qt 详情 offscreen 281（Lead 09:25 复跑 281/281 exit0）、Lead 59/59+外壳 5/5 等不同口径，来源、时间戳与未覆盖项见 [`docs/qt-verification.md`](docs/qt-verification.md) §3/§10。**视频/静态查看器探针（viewer-dev，docs-qa 10:38–10:40 只读核对 JSON/日志/截图）：真 Windows QPA 回退 `video_probe_results.json` 22/22 PASS、errors=0（10:30:51）；静态回归 `probe_results.json` 59/59 PASS、errors=0（10:31:58）；旧 offscreen 视频 `offscreen/video_probe_results.json` 19/19（10:32:13）；原生 QMediaPlayer 在真 Windows QPA `native_raw_results.json` 仍全部失败（10:22:28）。证据在 `tools/_probe/qt_viewer/`，截图 `app/screenshots/qt/viewer_video_windows*.png`；旧 09:24 `probe_video.py` 19/19 与 `data/logs/_probe/qt_viewer/` 属历史 offscreen 证据，保留。**
- **最终收尾复跑与 G2（Lead 11:44–11:49；cate-frontend/app-ui 11:39–11:48；docs-qa 只读核对日志/截图/源码）**：在最终代码上 `tools/test_qt_artist_dialog.py` **287/287**（`tools/_task17_final_artist_dialog.log`，11:39:57/11:40:03）、`tools/test_qt_taxonomy.py` **270/270**（links 28 + detail 111 + classify 94 + page 37；`tools/_task17_final_taxonomy.log` 11:47 更新，exit 0）、`test_qt_category_filter.py` **151 pass / 0 fail**（1.42s，11:34/11:40 复跑）、`tools/test_qt_dsh_page_poll.py` **PASS**（`app/screenshots/qt/subcats/dsh_fresh_page.log`：fresh terminal frames artists_reads=1 toasts_added=0 notified=[]；running→done artists_reads 1→2→2 toasts=1；close 后 `_closed=True` 迟到刷新跳过）。**G2 修复**：`qt_app/pages/artists_page.py` 11:44:06（`_apply_dsh_snapshot` `:1167-1169` 去掉 `run_started == prev_started` 误判，只对本次 run 由 running→done 或新观察到的 running 刷新/toast）；Lead 11:47:33 只读重拍 `app/screenshots/qt/taxonomy/artists_page_real_1440.png` 已无底部绿色误报 toast，`MUTATIONS []`、`ERRORS 0`。真实关注/截图/旧 toast 属旧代码历史，不作为当前 UI 行为。
- **new-features-qa 最终审计（报告 11:56；docs-qa 12:01 只读同步）**：`docs/qt-requirements-audit.md` 最终矩阵 **通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**；最终全页审计 11:53:54 **5 页 / 185 按钮 / 0 low / 12 disabled / 0 errors / 3 opened**（`app/screenshots/qt/requirements-audit/final-ui/audit_artists.png` 实见分类条+DSH97）；G2 独立复测 **38/38**（11:46:28）、G1/G5 11:46:58 rc0（1440+960 代表作左栏无重复）；target client 37/37、backend 39/39；**G7 已关闭**（README/docs 已同步最终口径，无残留旧口径）。P2 未验证仅：真实登录、真实写、真实采集、原生视频、2560 与性能；G8 P3 旧 ID 由 eagle-dev 决策。报告证据目录 `app/screenshots/qt/requirements-audit/`（含 `final-ui/`）；原 10:57 报告/10:53 快照（5 页/179/通过20/部分5/未通过1/进行中3）仅为历史阶段。docs-qa 未改该报告。
- **关注/扩展当前结果（docs-qa 09:14 独立复跑）**：`tools\test_following.py` → **PASSED 934 checks, FAILED 0，exit 0**（隔离副本/端口；日志 `tools/_docsqa_test_following.log`；三处旧基线阈值已由 following-backend 改为动态断言后全绿）；`tools\test_extension_adapters.py` → **25 通过 / 0 失败 / 0 跳过**（含本地 stub Chromium 扩展 smoke，不是真实平台登录采集）。注意这两个脚本是独立 CLI，**不要用 `python -m unittest` 调用**（会误报 Ran 0 tests）。详见 [`docs/following-verification.md`](docs/following-verification.md)。
- **旧网页版历史**（仅归档参考，不代表当前）：`verify_new_requirements 204/204`、`verify_following 1218/1218`、`test_following 933/0`、`test_extension_adapters 22/0/0`、`test_crawler_login 833/0`、`test_media_fixes 54 OK`、`test_eagle_link 19 OK`、`test_subcategories 547/0`、`test_dsh_classify 16 OK`、旧 `final_verify 166/166`（基于 27 位/155 预览/85 爬虫/2 夹旧库与旧 UI）。完整命令/结果与旧截图路径见 [`docs/legacy-web/README.md`](docs/legacy-web/README.md) 与 `docs/legacy-web/*-verification.md`。
- 旧 `tools/final_verify.py` 写死了旧库数值/旧网页 DOM，并会对真实 8788 做恢复式写操作；**当前不要对真实库运行**。是否保留/改成 Qt 版本以实际脚本与 `docs/qt-verification.md` 为准。
- 真实外部采集（登录、验证码、限流、Eagle 桌面交互）不在可重复自动化覆盖范围内；需要人工冒烟，已知限制与未覆盖项须随验收报告更新。
- **真实 `tools/check_data.py` 09:25 时点为 ALL OK（历史快照；最新 10:07:48 复核见下文补丁项）**：docs-qa 09:25 只读实跑 `python -X utf8 tools/check_data.py` → **exit 0**，末行 `ALL OK: curated 图片/字段完整，raw 结构完整`（日志 `tools/_docsqa_check_data_final.log`）。Lead 09:18 修同名不同 id 的伴生 warning 并同步 raw count 元数据（xhs 1、pixiv 11、extra 7），真实库同时点 461 位/1869 works。仍有 129 位 following 待刷新/头像 pending 等 warning（用户未完成条目的正常提示，不是 problem）。**历史**：09:17 曾 exit 1、`PROBLEMS (3)`（重名「柊」两个不同 Pixiv id 32344906/32013381 + xhs/pixiv raw count 陈旧），已由 Lead 修复；不要把历史 3 problems 当现状，也不要把 ALL OK 解读为所有 following 都已抓取/Eagle 已同步。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §10.6。
- **交付后数据安全补丁（10:00 前后，晚于 09:34 的 09:xx 结果；最新口径）**：Lead 已修复 09:40 预览刷新失败清空 `蕾克Rike` 媒体目录的问题并恢复 7 图（§上文补丁小节）；docs-qa 10:07:48 独立复跑媒体安全测试 **67/67 OK**，10:07:48 真实 `check_data` **ALL OK（462 位 / 2056 件）**，10:08–10:09 只读确认 7/7 媒体 HTTP 200（4,426,270 B）且哈希与本地一致，真实健康接口 PID **15252**（10:09:16）。详见 [`docs/qt-verification.md`](docs/qt-verification.md) §11。
- **Eagle 破图修复覆盖扩展（10:45–10:55，晚于 10:07；最新媒体修复口径）**：`repair_images` 覆盖 crawler 完整作品 + curated/imported 的本地代表作预览（去重，avatar 排除）；真实只读离线 dry-run 10:42 为 **2228 checked / 2228 healthy / 0 broken**（crawler 172 + profiles 2056；真实数据仍动态变化）。owner 报 16/16 + 54/54；docs-qa **10:50 独立 unittest 70/70 OK**；10:51 独立 `test_media_routes.py` 曾为 82 PASS / 1 FAIL（TimeoutError，默认全量修复超 30s，仅历史）；eagle-dev 定位 fixture 未复制 media 树且旧断言失效，cate-backend 11:09 修复隔离 fixture 后 docs-qa **11:10 独立复测 310/310 OK**；Lead 11:08 真实只读 `POST {"dry_run":true}` HTTP 200、113.9s、2228 checked/healthy/0 broken（优化前基线，真实修复未执行）；**11:17–11:19 并发优化后**：eagle-dev 报 109.56→22.25s、70/70 OK、310/310、Qt fake UI 118 checks/0，**docs-qa 11:18 独立直接真实只读 dry-run 24.21s、2228 healthy、0 broken；11:19 独立复测 70 tests OK（20.277s）与路由 310/310 PASS**；在盘最终代码已含优化；**11:38:46 Lead 最终重启后，真实 8788 在线为 PID 3036**，加载在盘最终代码；Lead 11:39:41 对真实 8788 只读 `POST {"dry_run":true}` → **HTTP 200、32.58s**（首扫含磁盘缓存）、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]（`data/logs/server_final_dryrun.json`、`server_final_1138.out.log`）；113.9s 为优化前历史、22–24s 为新代码直接只读基准、32.58s 为最终重启后 HTTP 实测。docs-qa 未向真实 8788 发 repair POST、未写真实 data/Eagle（最终重启与 dry-run POST 由 Lead 执行）。Eagle 库副本/缩略图不在修复范围（只读探测 152+16 条目均健康；根 152 与期望 154 的结构差异属同步对账，不是坏图）；docs-qa 未向真实 8788 发 repair POST、未写真实 data/Eagle。详见 [`docs/media-repair.md`](docs/media-repair.md) §1.1 与 [`docs/qt-verification.md`](docs/qt-verification.md) §10.3.1。

---

## 11. 已知限制与注意事项

- **Qt 版缺口与边界**：无移动端响应式（原 390×844 仅旧网页有）；无旧首页 hero/独立画廊；**Qt 现已提供详情主/二级分类编辑、列表分类筛选与 DSH 自动分类入口**（11:03–11:07 源码核对；Lead 11:30 定稿动态验收：taxonomy 270/270、category filter 151/0、audit 5 页/128 按钮/0 low/3 disabled/0 errors；**new-features-qa 11:56 最终审计：5 页/185 按钮/0 low/12 disabled/0 errors/3 opened、G1/G2/G5 均过**；见顶部与 §4.1、§10）；Excel 批量导入等旧网页专属能力未复核到 Qt 入口，仍以旧网页/API 为准。Qt 设置页已支持浏览器登录（见 §4.6），但真实平台登录/验证码/会话有效期仍需用户自行完成，且不能通过自动化冒烟替代。旧网页入口和后端仍在，历史页面不随 Qt 重做。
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
- **12:10 新一轮终版边界（14:55 同步 QA 终版）**：真实运行态为后端 **PID 46964（14:18:58 重启）**、新版 Qt **PID 46052（14:21:07）**，用户仍在使用（14:20–14:21 只读快照见 §8；数据动态变化）。**new-features-qa 独立终版（14:45:10）：N01–N10 + N00 95/95 PASS、0 FAIL、0 errors、0 monitor flash、29 张 1440×900 截图；隔离 8817 写路径 17/17 PASS、真实 data 6 文件 sha256 未变；owner core 脚本复跑 27/27；报告 `docs/qt-requirements-audit.md` 顶部终态 + §13。** 真实写接口、真实 Eagle 写/同步、真实网络抓取、真实账号登录未由 QA 执行：N04/N05/N07/N08 写由 Fake/RecApi 拦截，仅隔离副本执行 PATCH（manual 保护生效），真实绑定 `MXQEVO0194MDQ` 与 linked 3 只读未变。已知边界：真实 Eagle 列表缺少旧绑定 `MXQEVO0194MDQ` 时 UI 走 fallback 行（未写真实 Eagle）；Pixiv 多图、逐平台真实抓取与子夹创建/自动填等未由终版 95 项逐项覆盖，保留此前 owner/docs-qa 测试（45/0、205/0、18 OK 等）与前序证据，不写成 QA 全矩阵通过；ArtStation `/artists/<handle>` 后端归一化与真机访问已由 QA N04/N07 及隔离 17/17 复验。
- **桌面/端口**：一个数据目录只应有一个写入服务；`--no-scheduler` 仅用于隔离验收；验收结束请停止临时服务并清理临时目录，勿留下端口占用。

---

## 12. 文档索引

- [`docs/architecture.md`](docs/architecture.md)：源码架构与维护地图（进程/目录职责、API/数据布局、锁与并发、关键数据流、测试分层、新增功能落点、非目标）。
- [`docs/qt-verification.md`](docs/qt-verification.md)：Qt 原生版最终验收（命令、通过/失败数、截图、未覆盖项、历史对照；含 12:10 轮终版 §12：QA 14:45:10 95/95、隔离 17/17、owner core 27/27，PID 46964/Qt 46052 运行态与真实写边界）。
- [`docs/following.md`](docs/following.md)：Chrome 插件关注采集 + Qt 关注列表用户手册/排障/平台限制。
- [`docs/following-verification.md`](docs/following-verification.md)：关注功能独立验收（含旧网页版历史归档指引；当前 Qt 验收见上）。
- [`docs/new-requirements-verification.md`](docs/new-requirements-verification.md)：旧网页新需求验收报告（历史归档副本在 `docs/legacy-web/`）。
- [`docs/media-repair.md`](docs/media-repair.md)：媒体损坏修复与 `.webm` 动图说明、API、验证。
- [`docs/legacy-web/`](docs/legacy-web/)：旧网页版完整 README、following 手册、following/new-requirements 验收报告（历史）。
- [`extension/README.md`](extension/README.md)：Chrome 扩展安装/权限/平台适配/开发。
- [`launcher/README.md`](launcher/README.md)：exe 构建、哈希、自启动、`--check`/`--debug`、故障排查。
- `docs/following-extension-spec.md`：关注采集契约（开发规格；用户无需读）。
- 代码入口：`app/desktop.py`（桌面启动）、`app/server.py`（本地 API）、`qt_app/`（Qt 界面）、`app/following.py`、`app/media_repair.py`、`extension/`、`tools/`。
