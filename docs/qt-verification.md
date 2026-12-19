# Qt 原生桌面版验收报告（2026-12-19）

> 报告更新时间：2026-12-19 09:05（Asia/Shanghai）；交付前补充复核：**2026-12-19 09:20**；09:34 交付校准（见 §10）；**交付后数据安全补丁复核：2026-12-19 10:07–10:09（见 §11）**；**真 Windows QPA 视频复核：2026-12-19 10:22–10:38（见 §10.4.1，视频最新口径）**；**Eagle 破图修复覆盖扩展与复核：2026-12-19 10:45–10:55（见 §10.3.1，修复最新口径）**。第 1–8 节保留 09:05 时间点、§10 保留 09:14–09:34 时间点；09:34 之后：数据安全补丁以 §11 为准，视频查看器以 §10.4.1 为准，媒体修复覆盖/耗时与路由回归以 §10.3.1 为准。  
> 范围：当前交付的 Qt 5 原生桌面版（`qt_app/` + 本地后端 `app/server.py` + Chrome 关注采集插件 + 媒体修复/静态媒体）。  
> 旧网页版证据见 [`legacy-web/`](legacy-web/)；本文只描述当前 Qt 版，旧 27 位/155 预览/85 爬虫/2 个 Eagle 夹与 `verify_following`/`final_verify` 数字均为历史，不混用。  
> 只读基线：真实后端 `http://127.0.0.1:8788`（2026-12-19 09:04–09:06 只读快照，健康接口 PID **11312**）；动态数据随用户操作变化，本报告数字均带时间戳，不应当作固定断言。

## 1. 结论（摘要）

- Qt 原生外壳与业务页已取代旧 WebView 页面；`画师收集器.exe`（54,272 字节，SHA-256 `bb2023c6…e228`，`--debug` 兼容）启动 `app/desktop.py` 并拉起/保持后端，`--check` 冒烟通过（详见 [`launcher/README.md`](../launcher/README.md)）。
- 主界面 5 个页面在真实只读库上做 1440×900 全页审计（`tools/qt_ui_audit.py`，**09:05:53 生成**）：**5 页、158 个按钮、0 个审计错误**，3 个只读交互成功（详见 §3）。09:05 首轮仍有 14 项 `warn-low` 对比度告警（3.21–3.67，非阻断，列于 §3.3/§6，为历史快照）；后续经 09:17 的 2 项降至 **Lead 09:22 最终复跑 167 按钮 / 0 low / 0 errors**（详见 §10.1）。
- 关注列表/设置插件卡：following-frontend 的 offscreen **FakeApi** 证据 **85/85 通过**（无网络、无真实 data 写，§4）；它是 UI 契约/交互证据，不能替代真实 Chrome 登录采集或真实写入冒烟。
- Qt 详情/查看器：`tools/test_qt_artist_dialog.py` 由 docs-qa **09:05:53 独立重跑：`ALL QT ARTIST DIALOG MOCK CHECKS PASSED: 281`，exit 0**（offscreen + 内存 FakeApi，无网络/真实写；§5）。Lead 在 08:57 的 Qt 界面验收为 59/59、外壳 5/5，属于较早版本；当前以本轮更新后的脚本结果和证据文件为准。
- 媒体修复与媒体静态 Range：docs-qa 独立重跑 `tools/test_media_repair.py` → **9/9 OK**（08:54）；`tools/test_media_routes.py` → **310/310 PASS**（09:05，隔离端口 8806；覆盖 `POST /api/eagle/repair-images` 与 `/media/**` Range/206/416）。详见 [`media-repair.md`](media-repair.md)。
- **交付前变更（09:17–09:27，详见 §10）**：首轮 09:05 报告后，Qt 设置页已补「浏览器登录/取消登录」入口（fake API 验证，真实账号登录未自动化）；Eagle 页已补「检测并修复图片」（dry-run 先检测，确认后才修复）；viewer-dev 已收尾 `.webm/.mp4` 查看器（默认原生路径已接好，本机 Qt5 DirectShow 解码受限，**原生实播未验证**；**ffmpeg→GIF 备用解码实测 19/19**，静态回归 **59/59**，详见 §10.4）；真实 `check_data` 已由 Lead 修复为 **ALL OK**，审计最终 **0 low**。真实平台账号登录、Chrome 关注页真实采集、真实 Eagle 写入/真实外网修复仍不在自动化覆盖内。

- **交付后追记（10:00 前后，详见 §11）**：09:40 一次预览刷新失败曾清空已建档「蕾克Rike」的 avatar + 6 张作品图；`app/importers.py` 已补“快照→成功提交/失败回滚”机制（Pixiv/Twitter/XHS 三路 fetch），Lead 已从 Pixiv 恢复 7 图。docs-qa **10:07–10:09** 只读/离线独立复核：媒体安全测试 **67/67 OK**（新增 4 + 原 63）、真实 `check_data` **ALL OK（10:07:48，462 位/2056 件）**、7/7 `/media/...` **HTTP 200** 且与本地 SHA-256 一致、真实只读健康接口 PID **15252**（10:09:16）。此前 09:05–09:34 的数字与结论保留为历史时间点，不据此写成“全量完美同步”。
- **视频复核追记（10:22–10:38，详见 §10.4.1；视频最新口径）**：viewer-dev 在**真 Windows QPA**（`QT_QPA_PLATFORM=windows`、真实可见窗口，非 offscreen）复测。原生 Qt 5.15.2 `QMediaPlayer/QVideoWidget` 对测试 H.264 MP4（无声/带 AAC）与 VP9 WebM **全部仍失败**（`LoadingMedia→InvalidMedia(8)→NoMedia`、`error=1`、`errorString=''`、`duration=0`、无 position、`QVideoProbe` 0 帧、真实屏幕三帧像素差 0.0；stderr DirectShow `0x80040266`）；**原生实播未通过，不得写成通过**。实际可用为 **ffmpeg→临时 GIF→QMovie 回退**：真桌面可见窗口 viewer probe **22/22 PASS、errors=0**（10:30:51；动画 frame 5→12、真实桌面两帧像素平均差 **2.517**；含坏片错误页、无 ffmpeg 中文提示、重试、切回静态、清理残留 0）；静态回归 **59/59**（10:31:58）；旧 offscreen 视频 **19/19**（10:32:13，隔离保留）。**09:24–09:27 的 offscreen 19/19 与“本机原生未跑通/未验证”是历史口径，仍然真实；不得据此宣称已原生实播或遗漏新的真桌面复核。** docs-qa **10:38–10:40** 只读核对了证据 JSON/日志/截图（未代跑真实桌面探针、未写真实 data/8788）。

## 2. 真实只读快照（2026-12-19 09:04–09:06，user 仍在操作）

以下由 `GET /api/health|stats|categories|following|following?status=all&limit=1000|crawler|eagle/folders|crawler-auth|classify/status` 只读获得；没有写真实 `data/`、没有向真实 8788 发写请求或修复/采集请求。

| 项目 | 09:04–09:06 只读值 | 说明 |
| --- | --- | --- |
| 后端健康 | `ok=true, pid=11312, version=1.0.0` | PID 11312 是 Lead 09:00 重启后的真实服务；docs-qa 未停/未重启 |
| 画师档案 | `total_artists=461`，`total_works=1869`，`last_updated=2026-12-19 07:30:18` | `/api/stats.stats`；旧 27/155 不再适用 |
| 分类 | unclassified **251** / classified **210** / with_subtags **210** / no_subtags **251** / missing_subtags **0** | `/api/categories`；v2 补标完成后分类稳定 |
| 关注列表 | total **679**（new **219**、archived **460**、failed **130**），`updated_at=07:30:41`；全部 Pixiv | `/api/following`；`entries.length=679` 与 limit 1000 相符 |
| 爬虫 | artists **1** / works **154**（Pixiv 154）；running=false；上次 started 06:50:05 / finished 06:50:56 | `/api/crawler.counts`；不是旧 85 快照 |
| Eagle 文件夹（只读） | **859** 个，`linked_count=2`，root_folder_id `MXTHW8G7OPUXW` | `/api/eagle/folders`；未执行真实同步/修复 |
| Cookie 配置状态（不显示明文） | Pixiv configured=true（06:44:42）；Twitter configured=true（06:46:06）；微博 false | `/api/crawler-auth`；真实 `data/crawler_auth.json` 06:46 既有文件，非本批测试写入 |
| DSH 分类状态 | 最近 run `20261219-072051-a06298`：state=done，15/15 processed，written=15，failed=0，skip=0，07:20:51→07:24:06 | 补回 07:16 因并发覆盖丢失的 15 位（详见 §7 与 [`following-verification.md`](following-verification.md)） |

> 更早的快照（460 位/1579 件、关注 new 220/archived 459/failed 179 等）见归档历史；真实库由用户继续操作，数值只作时间点记录。交付最终以实时 API 为准。

## 3. Qt 原生界面只读全页审计

命令（只读真实 8788，写本机报告和截图；不点写按钮）：

```powershell
python -X utf8 tools\qt_ui_audit.py
```

证据：`app/screenshots/qt/audit/qt_ui_audit.json`（mtime 2026-12-19 09:06:37；`generated_at=2026-12-19 09:05:53`，`base_url=http://127.0.0.1:8788`）与 `app/screenshots/qt/audit/audit_*.png`（09:05–09:06 刷新）。本轮 docs-qa 独立运行日志：`tools/_docsqa_qt_ui_audit.log`。

### 3.1 汇总（JSON `summary`）

| 指标 | 值 |
| --- | --- |
| pages_audited | **5**（画师档案、关注列表、爬虫列表、Eagle 档案、设置） |
| buttons_measured | **158** |
| low_contrast_buttons | **14**（`warn-low`，不计为审计 errors） |
| disabled_buttons | **13**（`disabled-exempt`） |
| errors | **0** |
| interactions | `artist_detail_rep_viewer=opened`、`crawler_works_view=opened`、`crawler_work_viewer=opened` |

### 3.2 截图与核验内容（1440×900）

| 页面/模态 | 截图（`app/screenshots/qt/audit/`） | 核验 |
| --- | --- | --- |
| 画师档案（首页） | `audit_artists.png` | 4 列档案卡片、头像在姓名区、封面只用代表作/占位；淡色文字、导航激活、Refresh 可测 |
| 关注列表 | `audit_following.png`、`audit_following_bottom.png` | 679 条真实只读列表的页头四统计、平台/状态筛选、搜索、批量按钮与 40 条/页；按钮名称/启用态；滚动底部 |
| 爬虫 | `audit_crawler.png`、`audit_crawler_works.png` | 1 个目标；点击「查看作品」打开 154 条作品灯箱/作品页；`crawler_works_view`、`crawler_work_viewer` 已打开 |
| Eagle | `audit_eagle.png` | 859 个真实文件夹只读渲染、统计/筛选/搜索；未写 Eagle |
| 设置 | `audit_settings.png`、`audit_settings_bottom.png` | 自动同步/抓取、安全模式、Cookie 配置状态、Chrome 插件卡（8 个平台 chip、小红书仅头像限制、复制路径/打开关注列表）、关于/状态 |
| 画师详情弹窗（宽屏） | `audit_artist_detail_1440.png`（另 `audit_artist_detail.png` 为紧凑档） | `detail_loaded=true`，三栏、6 张代表作、8 个平台目标、链接/简介/收藏/重抓/删除等按钮；详情内打开作品查看器已核验（`artist_detail_rep_viewer=opened`） |
| 图片查看器 | `audit_image_viewer_rep.png`、`audit_image_viewer_crawler.png` | 分别打开代表作（6 张，6 缩略图加载）与爬虫作品（154 张，22 缩略图懒加载）；复制链接/图片、打开原帖、缩放/适配按钮可测；未见图片解码错误 |

审计 `errors=0` 表示审计过程未报错（不是产品无缺陷）；`modals` 中真实详情工作区 `works=0`、`works_loaded` 相关值需结合真实详情 API/截图解读，不能把详情 `works=0` 当成没有作品（截图可见 6 张代表作；中栏完整作品用其它详情/弹窗状态或仅滚动加载，见限制）。

### 3.3 低对比度告警（14 项，真实未解）

`qt_ui_audit.json` 09:05:53 采样：`followingRemoveBtn`「移除记录」×10，对比度 **3.43**（#6b707b on #1a1c21）；`settingsReset`「还原」**3.21**；`settingsAuthClear_pixiv`、`settingsAuthClear_twitter`「清除」各 **3.34**；`dtBioToggle`「展开全文（299 字）」**3.67**（#4977bf on #1d1f24）。disabled 的按钮（13 个）按审计规则不计入低对比告警。这些告警（owner：following-frontend/settings/artist_dialog）截至 09:06 仍在；严格 WCAG AA 4.5:1 未全部达到，属已知 UI 瑕疵，不影响功能但不应写成 0 low。

> 08:56 的先前一轮（`163` 按钮 / `28` low）中曾见导航/聊天/若干设置 ghost；随后 app-ui 等 owner 做了对比度修补，到 09:05 剩余上述 14 项。09:01:39 的中间 JSON 已被 09:06 这一轮覆盖，不引用中间值作最终。

## 4. 关注列表 / 设置插件卡 — 前端 mock 证据（following-frontend 提供，docs-qa 核对产物）

- 位置：`app/screenshots/qt/frontend/following_mock_evidence/`（`README.md`、`qt_mock_test.py`、`qt_mock_report.json`、`mock_out.txt`）；截图 `app/screenshots/qt/frontend/following_mock_*.png`、`settings_mock_*.png` 与 `mock_01_wide_1440.png` 等（09:05 刷新）。
- 结果：`qt_mock_report.json` 的 `checks` **85 条，85 通过**；FakeApi 内存 mock、offscreen、无网络、无真实 data 写。证据 README 08:54 版本记录 85/85。
- 覆盖（A–N）：首载/空态 onboarding、首载失败错误态（不误显空态）、筛选（平台/状态）、搜索、单条/批量加入档案（仅头像、preview_count=0、成功后静默刷新）、小红书仅头像且不自动预览、批量更新预览（每批 ≤4、进度/可取消/结果汇总）、单条失败保留旧数据+重试、未建档直接更新自动 import、移除记录不删档案、刷新失败保留旧数据、设置插件卡（扩展路径/打开关注/平台 chip/小红书限制）、1440 宽与 1020×700 紧凑无横向溢出、XSS/普通文本安全、忙碌/禁用态防重复。
- 边界：mock 是 UI 契约证据，不证明真实后端/扩展网络路径；真实 8788 仅只读渲染（679 条），**未对真实库执行 import/refresh/remove 写入**；真实浏览器/真实网络由 Lead 人工冒烟；`QMessageBox` 自动测试通过替换 `_ask_confirm` 断言文案，桌面真实点击由人工验收；空态按钮低对比略弱（见 §3.3）。
- Chrome 扩展：`extension/manifest.json` 为 MV3、version 1.0.0、4 个 permissions（activeTab/scripting/storage/tabs）、11 个 host_permissions（本机 127.0.0.1/localhost + Pixiv、X/Twitter、小红书、Bilibili、微博、ArtStation、米画师；不请求 Gelbooru 关注页）；`python -X utf8 tools/pack_extension.py --check` 09:06 校验通过：两个 zip（`dist/画师收集器-关注采集插件.zip`、`dist/artist-collector-extension-1.0.0.zip`）内容一致、13 个顶层文件、95,764 字节、SHA-256 `46b7e7a1…cb4c7f`。详见 [`extension/README.md`](../extension/README.md) 与 [`following-verification.md`](following-verification.md)。

## 5. Qt 详情弹窗独立运行（docs-qa）

```powershell
$env:QT_QPA_FONTDIR='C:\Windows\Fonts'   # 缺省字体时 Qt 会刷字体告警；设置后可跑
python -X utf8 tools\test_qt_artist_dialog.py
```

- 本轮独立结果（09:05:53 启动，09:06:0x 结束）：**exit 0**，输出 `ALL QT ARTIST DIALOG MOCK CHECKS PASSED: 281`；完整日志 `tools/_docsqa_test_qt_artist_dialog.log`。脚本在启动时 mtime 09:03:00（owner 刚更新过），本次结果对应该版本附近；脚本/代码若在报告后继续被改，需重跑，不保证此后的状态。
- 证据：脚本自动写 `app/screenshots/qt/mock_01_wide_1440.png`、`mock_02_compact_960.png`、`mock_03_wide_after_crawl.png`、`mock_04_xss_plaintext.png`（09:05:54–57 被本轮刷新）；无真实 8788/网络/真实 data 写。
- 285 项覆盖（脚本输出序列 01–261 + XSS 01–20）：三栏详情/作品/代表作、紧凑档 2 列卡片不越界、只读不写 Eagle、收藏/置顶/重抓/删除、移除爬虫/恢复、失败保留/重试/防重复、XSS 普通文本不渲染富文本、复制链接/图片等。
- 过程记录：08:56 docs-qa 独立运行时曾在旧版本遇到 `compact reps still 2 columns within right column`（紧凑右栏网格被撑宽约 18px）与左栏 sub_tag 断言失败；app-ui/owner 更新后，本次 09:05 全通过。左栏 `sub_tags` 由真实详情 API 数据/owner 修复承载，不再作为未解问题。**未覆盖**：真实桌面窗口点击视觉（已用真实 8788 的 Qt 只读截图/Lead 人工验收补充）；鼠标拖动/剪贴板/系统打开链接依赖人工。
- 先前 Lead 08:57 的 Qt 界面验收 59/59、外壳 5/5 与本轮更新脚本的 281 项合计不是同一计数口径，均保留作为过程证据，不混写为一个总数。

## 6. 媒体修复与 `.webm` / 静态 Range 独立验收

| 命令（项目根目录，`python -X utf8`） | docs-qa 独立结果 | 证据 |
| --- | --- | --- |
| `tools\test_media_repair.py` | **Ran 9 tests — OK**（08:54，约 11.8s） | `tools/_docsqa_test_media_repair.log` |
| `tools\test_media_routes.py` | **310 PASSED / 0 FAILED / 310 TOTAL**（09:05，隔离端口 8806） | `tools/_docsqa_test_media_routes.log`（`=== RESULT === PASSED=310 FAILED=0 TOTAL=310`），报告 `app/screenshots/qt` 无写入；该套件由 cate-backend 提供、docs-qa 独立重跑 |

- `test_media_repair.py`：真实临时目录/本机 127.0.0.1 HTTP fixture + mock；覆盖 dry-run 不写、真实修复、HTML 伪图/损坏索引/失败保留、旧 `.mp4→.webm` 迁移与 `image/thumb` 同步、缺失 webm 重新生成。未访问外网、未写真实 data。
- `test_media_routes.py`：隔离数据 + 隔离端口；覆盖 `POST /api/eagle/repair-images`（body/query 优先级、严格 dry_run、artist_id 校验、405/415/400/503/500、串行锁、无自动 Eagle 同步、响应不泄漏异常/token）与 `/media/**` 的 `video/webm`、单段 Range→206/Content-Range、不可满足→416、If-Range/If-None-Match、HEAD；末尾断言真实 data（curated/imported/关键 JSON/images 元数据）前后一致且 settings.port 仍 8788，隔离 server 已停止。日志显示 `PASSED=310 FAILED=0 TOTAL=310`，真实 data 哈希不变，隔离 server 已停止。
- `tools/test_media_repair.py` 由 crawl-media 维护；crawl-media 另报 `tools.test_animated_webm` 29 tests OK、`tools.test_media_fixes tools.test_media_repair` 63 tests OK（owner 自测，docs-qa 未重复其全部；本报告只对 docs-qa 实际日志中的 9/9 与 310/310 负责）。
- 真实 8788 只读检查：健康 PID 11312；`GET /api/eagle/repair-images` 返回 405 method_not_allowed（只读验证路由存在）；Lead 09:00 报真实 dry-run 154 checked / 0 broken、Range 206/416 在隔离/真实只读检查通过；**docs-qa 未对真实 data 发真实修复或任何写请求**。
- **`.webm` 现状（09:05 历史 → 09:24 首次实测 → 10:22–10:32 真 Windows QPA 复核）**：后端 crawler/媒体修复可生成/保存 `.webm`；`/media/**` 支持 `video/webm` 和 Range/206/416；旧网页 `<video>` 只属历史归档；09:05 时 Qt `qt_app/` 尚无视频实现。**09:18:38 起 `qt_app/widgets/image_viewer.py` 已接入 `PyQt5.QtMultimedia` 的 `QMediaPlayer`/`QVideoWidget`、`_VideoPanel`、`.webm/.mp4` 路径与 ffmpeg→GIF 回退；09:24 offscreen 实测：原生播放器对测试 VP9 WebM 与 H.264 MP4 均返回 InvalidMedia（`0x80040266`），原生实播未跑通/未验证；`ffmpeg→GIF→QMovie` 备用动画实播 19/19 PASS、静态回归 59/59 PASS、errors=0。10:22–10:32 真 Windows QPA 复核：原生播放器真实桌面仍全部失败（无帧/无进度/像素差 0），回退真桌面 22/22 PASS；详见 §10.4.1（最新视频口径）。** 09:24 证据/截图与 §10.4 保留历史；README 已同步，旧“Qt 只显示静态图/未实现”陈述仅属 09:05 历史。

## 7. 真实库历史与并发校准（不写成“全量完美完成”）

- 早前真实 DSH 全量 run `20261219-064517-a6ea58` 在用户批量导入/抓取并发期间，以旧快照覆盖了 10 位已分类结果；07:16 只读快照持久 `classified_by=dsh` 为 185/218。丢失 10 位 id 见旧报告历史；这是已记录的并发覆盖缺陷，不能只写全量成功。
- 07:20:51→07:24:06 的真实补标 run `20261219-072051-a06298`：state=done，total 15，processed 15，written 15，failed 0，skipped 0（09:04 API 只读核对）；09:06 只读 `/api/categories`：classified/with_subtags 210、unclassified/no_subtags 251、missing_subtags 0，`/api/stats` 461 位。补标已补齐；真实库在 07:16 之后的变更由用户/其它 agent 操作产生，非 docs-qa 写入。
- 07:30 后关注状态为 new 219 / archived 460 / failed 130，updated 07:30:41；说明用户持续操作，具体失败项原因（网络/Cookie/平台）不自动重试不删记录。历史 07:16 值（679/new 220/archived 459/failed 179）已过时，仅归档。
- 真实 Eagle folders 859（linked 2）为 09:04 只读值；Eagle 实际同步/导入状态不是本报告验证范围；真实 data 未由 docs-qa 写入。

## 8. 未覆盖与已知限制（交付必须一并阅读）

1. **Qt 播放 `.webm/.mp4`**：支持视频条目，默认接好 Qt 原生 `QMediaPlayer/QVideoWidget`；**真 Windows QPA（`QT_QPA_PLATFORM=windows`、真实可见窗口，10:22–10:32）实测原生播放器对本地 H.264 MP4（无声/带 AAC）与 VP9 WebM 全部失败（`LoadingMedia→InvalidMedia(8)→NoMedia`、`error=1`、`errorString=''`、`duration=0`、无 position、`QVideoProbe` 0 帧、真实屏幕三帧像素差 0.0；stderr DirectShow `0x80040266`），原生实播未通过**。09:24–09:27 offscreen 的“原生未跑通/未验证、备用 19/19”是历史口径，仍保留。**实际可用路径为 ffmpeg→临时 GIF→QMovie 备用解码**：真桌面可见窗口 viewer probe **22/22 PASS、errors=0**（10:30:51；动画 frame 5→12、真实桌面两帧像素平均差 2.517；含坏片错误页、无 ffmpeg 中文提示、重试、切回静态、关闭清理临时目录残留 0）；静态回归 59/59 PASS（10:31:58）；旧 offscreen 19/19 保留（10:32:13）。**不得写成“Qt 原生视频实播已通过”**；真实库视频数据/真实抓取未由此验证，且备用路径依赖本机 ffmpeg（缺 ffmpeg 时现为可操作中文提示，见 §10.4.1）。
2. **真实平台登录与关注采集**：Chrome 关注采集仍需用户在 Chrome 中手动登录并打开关注页；自动测试只覆盖扩展适配器/后端/UI mock，不代替真实 Pixiv/X/微博等验证码、风控、页面改版；Gelbooru 无关注列表；小红书条目不自动更新预览，仅头像。真实 Cookie 配置状态（Pixiv 06:44:42、Twitter 06:46:06）来自用户此前实操；Qt 新增的「浏览器登录」入口只经 fake API 验证，未用真实账号自动化登录。真实登录成功状态不代表采集全平台通过。
3. **真实 Eagle 写入/修复**：未验证真实 Eagle 导入/修复；只读 859 夹和 linked 2 是快照。Qt Eagle 页的「检测并修复图片」入口已于 09:09 前后落地（`eagle_page.py`，`eagleRepairBtn`）：先 `dry_run: true` 只读检测，发现破损且用户确认后才 `dry_run: false` 修复；eagle-dev/Lead 的只读真实探针显示 154 张全部健康、无需修复（09:16，`app/screenshots/qt/eagle_repair_probe.json`），docs-qa 只读核对了该证据，没有自行触发真实修复。
4. **UI 对比度**：09:05 审计为 14 项 `warn-low`；09:17:51 docs-qa 复跑、09:21 Lead 复跑均为 2 项（`eagleFilter_in_root` 4.2、`settingsReset` 3.21）；**Lead 09:22 修复后最终复跑为 0 low / 0 errors**（5 页、167 按钮、13 disabled、3 只读交互 opened；§10.1）。09:05/09:17/09:21 数字仅历史。
5. **Qt 功能缺口**：无移动端 390 布局（旧网页历史）；无旧 hero/独立画廊；Qt 不提供二级分类编辑/DSH 运行/手动主分类（旧网页/API 仍在，历史证据归档）；**Qt 设置页已提供 Cookie 浏览器登录**，但真实账号登录/验证需用户实操；详情中栏完整作品非本轮审计全量滚动加载，`modals.artist_detail.works=0` 不能当作品缺失。
6. **界面审计是只读 + 有限交互**：打开详情/作品/查看器；不点击写操作；不验证重启后持久化、真实并发写入、长时间运行内存/性能；`errors=0` 不是全产品无 bug。
7. **自动测试数量口径**：following mock 85 checks、Qt dialog 281 checks、Lead 59/59+外壳 5/5、旧网页 1218/933 等不可直接相加；本报告按套件/时间列示。旧 `verify_following.py`/`verify_new_requirements.py`/`final_verify.py` 为旧网页断言，未对当前 Qt 真实库运行。
8. **真实外网媒体修复**：只验证本地 HTTP fixture/mock；真实平台限流、Cookie 过期、代理、ffmpeg 缺失由实际环境决定；`ok=false` 时 HTTP 仍为 200。
9. **交付后数据安全补丁的边界（10:00 前后，§11）**：失败回滚保护的是“上一次可用媒体”，不代表本次刷新成功，也不保证拿到新预览；快照仅覆盖当时目标媒体目录的顶层旧文件，不防人工删库、磁盘故障或多写者并发。Pixiv 真实恢复由 Lead 完成、docs-qa 仅只读核验；Twitter/XHS 失败路径与真实外网刷新仍靠离线回归和人工冒烟，详见 §11。

## 9. 证据索引与命令汇总

```powershell
python -X utf8 tools\qt_ui_audit.py                           # 只读真实 8788；写 app/screenshots/qt/audit/
$env:QT_QPA_FONTDIR='C:\Windows\Fonts'; python -X utf8 tools\test_qt_artist_dialog.py  # offscreen mock
python -X utf8 tools\test_media_repair.py                     # 隔离 fixture；9 OK
python -X utf8 tools\test_media_routes.py                     # 隔离 8806；310 PASS
python -X utf8 -m unittest tools.test_fetch_preserves_existing_media tools.test_media_fixes tools.test_media_repair  # 离线临时目录；67 OK（10:07:48）
python -X utf8 tools\pack_extension.py --check                  # 扩展 zip 校验
# 注意：上述之外的本报告未执行真实写入；真实 data/Eagle 未由 docs-qa 写
```

| 证据 | 路径 |
| --- | --- |
| 全页审计报告（09:05:53） | `app/screenshots/qt/audit/qt_ui_audit.json` |
| 审计截图（5 页 + 弹窗） | `app/screenshots/qt/audit/audit_artists.png`、`audit_following.png`、`audit_following_bottom.png`、`audit_crawler.png`、`audit_crawler_works.png`、`audit_eagle.png`、`audit_settings.png`、`audit_settings_bottom.png`、`audit_artist_detail_1440.png`、`audit_artist_detail.png`、`audit_image_viewer_rep.png`、`audit_image_viewer_crawler.png` |
| docs-qa 审计日志 | `tools/_docsqa_qt_ui_audit.log` |
| docs-qa Qt 详情日志 | `tools/_docsqa_test_qt_artist_dialog.log` |
| 关注/设置 mock 证据 | `app/screenshots/qt/frontend/following_mock_evidence/`（85/85） |
| 媒体修复日志 | `tools/_docsqa_test_media_repair.log`（9 OK） |
| 媒体路由日志 | `tools/_docsqa_test_media_routes.log`（310/310） |
| 交付后媒体安全测试日志 | `tools/_docsqa_data_safety_tests_1007.log`（67 tests OK，10:07:48） |
| 交付后真实只读证据 | `tools/_docsqa_rike_media_probe_1008.json`、`tools/_docsqa_check_data_final_1007.log` |
| 测量与失败对照 | [`media-repair.md`](media-repair.md)、[`following-verification.md`](following-verification.md)、[`following.md`](following.md) |
| 旧网页版归档 | [`legacy-web/README.md`](legacy-web/README.md)、`legacy-web/following-verification.md`、`legacy-web/new-requirements-verification.md` |
| 扩展/启动器文档 | [`../extension/README.md`](../extension/README.md)、[`../launcher/README.md`](../launcher/README.md) |

## 10. 交付前补充复核（2026-12-19 09:14–09:27，晚于首轮 09:05 报告）

首轮报告写就后，多个 owner 继续补齐了用户需求；本节是 docs-qa 独立复跑或只读核对后的**最新口径**。第 1–8 节保留 09:05 时点的证据与数字，不再作为这些后续项的最终状态。

### 10.1 Qt 全页审计复跑（09:17:51 → Lead 09:22:14 最终 0 low）

- **最新最终实测（Lead 09:22:14 复跑，取代 09:17 的 2 项结果）**：命令 `python -X utf8 tools/qt_ui_audit.py --base-url http://127.0.0.1:8788 --out-dir app/screenshots/qt/audit-lead --json data/logs/qt_ui_audit_lead.json` → **5 个页面、167 个按钮、0 项 `warn-low`、13 个 disabled 按钮、0 个审计错误**；只读交互 `artist_detail_rep_viewer=opened`、`crawler_works_view=opened`、`crawler_work_viewer=opened`。日志 `data/logs/qt_ui_audit_lead.out`；JSON `generated_at=2026-12-19 09:22:11`、`summary.low_contrast_buttons=0`、`low_contrast=[]`、`disabled_buttons=13`、`errors=0`；截图在 `app/screenshots/qt/audit-lead/`（`audit_artists.png`、`audit_following.png`、`audit_crawler.png`、`audit_eagle.png`、`audit_settings.png` 等，09:22）。docs-qa 09:24 只读核对了该 JSON/out 与截图时间。
- **修复内容（Lead 09:22）**：`qt_app/theme.py` tab 默认色改为 `#aeb6c4`（原 `#7a818d`/相关低对比）；`qt_app/pages/settings_page.py` 的 `settingsReset` 色改为 `#b6becb`（原 `#6b717c`）。核对 Lead JSON：`eagleFilter_in_root` 现为 fg `#979fac` on bg `#1d1f24`、**contrast 6.18**、verdict ok；`settingsReset` 现为 fg `#9299a4` on bg `#202329`、**contrast 5.48**、verdict ok，均已不再是 low。
- **修复前历史（不改写）**：docs-qa 09:17:51 独立复跑 `python -X utf8 tools/qt_ui_audit.py`（只读真实 8788 PID 11312，exit 0；日志 `tools/_docsqa_qt_ui_audit.log`、当时 JSON `app/screenshots/qt/audit/qt_ui_audit.json` 已刷新；`generated_at=09:17:51`）为 **5 页 / 167 按钮 / 2 项 `warn-low` / 13 disabled / 0 errors / 3 opened**：`eagleFilter_in_root` 4.2（#7a818d on #1d1f24）、`settingsReset` 3.21（#6b717c on #202329）；`followingRemoveBtn`×10、`settingsAuthClear_*`×2、`dtBioToggle` 等已消解。Lead 09:21 复跑仍为 2 项；09:05 首轮的 14 项已全部不再出现。因此 09:17/09:21 的“2 low”是修复前历史，当前口径为 **0 low**。
- 范围：审计早于 viewer 09:18:38 视频路径改动，也不点击任何写操作；`errors=0` 只代表本次只读审计未报错，不是全产品无 bug。

### 10.2 Qt 设置页「浏览器登录」入口（Lead/app-ui 09:17 通知，已落地）

- 代码核对：`qt_app/pages/settings_page.py` 的登录 Cookie 卡三平台每行新增 `settingsAuthLogin_<key>`（界面「浏览器登录」，进行中变「取消登录」）；`qt_app/api.py` 新增登录状态/启动/取消方法包装 `/api/crawler-auth/login` 与 `/login/cancel`。流程：启动 → 约 1 秒轮询 → 成功自动保存并刷新状态/失败/取消/超时中文提示，不显示 Cookie 明文；忙时按钮禁用；仍支持手动粘贴保存。
- 验证证据与边界：Lead/app-ui 已用 fake API 验证启动、轮询、成功、取消、忙时禁用；真实 8788 `GET /api/crawler-auth/login` 只读为 `idle`。**未用真实账号自动完成登录**，真实登录窗口、验证码与账号会话有效性需用户操作；docs-qa 只做代码/文案与只读状态核对，没有发起登录。
- 文档已同步：README §1「主要变化」、§4.6、API 表、已知限制及 `following.md` §5.1/Q9 不再写“Qt 不提供登录入口”。

### 10.3 Eagle 页「检测并修复图片」入口（09:09:46 落地）

- `qt_app/pages/eagle_page.py`（09:09:46，54,235 字节）页头新增 `eagleRepairBtn`「检测并修复图片」：先调用 `POST /api/eagle/repair-images {"dry_run": true}` 只读检测；仅当发现破损且用户在确认框中明确同意后才发 `dry_run:false`；健康则直接显示“全部健康，无需修复”，不弹确认；提供 checking/healthy/confirm/repairing/repaired/failed 状态与失败重试；目录浏览/搜索/刷新仍只读 GET。
- **真实只读 dry-run 证据**（eagle-dev/Lead 09:16，`app/screenshots/qt/eagle_repair_probe.json`，docs-qa 只读核对）：859 folders；点击后 0.56s 进入「正在检测…」，11.03s 完成 `phase=healthy`，`repair_result: ok=true, dry_run=true, checked=154, healthy=154, broken=0, would_repair=0, repaired=0, failed=0, items=[]`；无确认弹窗、未修改文件。截图 `eagle_repair_before_1440.png`、`eagle_repair_checking_1440.png`、`eagle_repair_result_1440.png`（09:16:28–39）。
- 未覆盖：真实破损项的确认框与真实修复下载未由 docs-qa/本次只读探针触发；真实 Eagle 同步同样未验证。文档 README §1/§4.5/§7 与 `media-repair.md` 已更新入口说明，修复与同步仍分开。

### 10.3.1 Eagle 破图修复覆盖扩展与复核（10:45 task-23；docs-qa 10:50–10:55 复核）

> 晚于 §10.3 的 09:09–09:16 口径。09:16 的只读 dry-run `checked=154` 与 09:05 路由 `310/310` 仅历史，不代表当前覆盖范围与回归结果。证据：eagle-dev [`tools/_eagle_repair_coverage_report.md`](../tools/_eagle_repair_coverage_report.md)、`tools/_eagle_repair_real_offline_dryrun.log` 及修复/路由回归日志；docs-qa 独立日志 `tools/_docsqa_task23_media_tests.log`、`tools/_docsqa_task23_media_routes.log`。docs-qa 未改 `app/**`/`qt_app/**`/真实 `data/`/Eagle，未向真实 8788 发 repair POST。

- **覆盖扩展**：`repair_images` 除 crawler 完整作品外，还扫描 `data/curated/artists.json`、`data/imported/artists.json` 的 `representative_works[].image/thumb` 本地预览，按唯一本地路径去重；avatar 有意排除（98 个缺省且无预览 URL）。共享文件只修一次；`.mp4→.webm` 等改名回写所有引用的档案并各自留 `.bak`；失败项保留并清理临时文件；无 `original_url` 的坏预览只能报告。**Eagle 库内副本/缩略图不在修复范围**，本接口不替代 `eagle_sync`。
- **真实只读离线 dry-run（10:42；直接调用 `repair_images(dry_run=True)`，非 HTTP、未写文件）**：`checked=2228, healthy=2228, broken=0, would_repair=0, failed=0`；`counts_by_source`: crawler 172、profiles 2056（10:38 新增 `pixiv_126793148` 18 件使 crawler 154→172；真实数据仍动态变化）。真实 8788 在该时点仍是 PID 15252 的 09:54 旧代码，端到端真实 HTTP 需 Lead 重启后只读冒烟。**Eagle 库副本只读探测**（10:17–10:21）：根 152 条 + 外链「砂锅鱼头」16 条目的库媒体全部健康；根 live=152 vs 期望 154 的结构差异（缺 5、额外 3 疑似手工）属 `eagle_sync` 对账、不是坏图，真实清理前需确认，不应当作媒体损坏修复。
- **测试结果**：eagle-dev 报告 `test_media_repair` **16/16 OK**（新增 7 项 Profiles 用例）、`test_media_fixes` **54/54 OK**；docs-qa **10:50 独立实跑两者共 70/70 OK**（`Ran 70 tests in 20.072s`，16+54；`tools/_docsqa_task23_media_tests.log`）。**当前路由回归未全绿**：docs-qa **10:51 独立运行 `tools/test_media_routes.py` → PASSED=82 / FAILED=1 / TOTAL=83（exit 1）**；唯一失败在 `test_media_routes.py:622`，空 body 的 `POST /api/eagle/repair-images` 默认全量真实修复超过测试请求 30s，报 `TimeoutError: timed out`。隔离端口 8806/临时目录已清理；已报 eagle-dev、cate-backend 与 Lead。建议待 eagle-dev 决定优化 2228 项扫描/确定性范围或调整测试超时口径后复跑，不应静默放宽断言；**在修复复测前不得写“路由回归全绿”**。
- **边界/未覆盖**：真实库 dry-run 未发现 broken，真实修复下载/失败保留仅 fixture 与离线回归验证；docs-qa 未在真实 8788 发 repair POST 或真实 dry-run，未写真实 data/Eagle；旧 310/310、旧 154 健康、旧 `test_media_repair` 9 项和 67 tests 均为历史；`README.md`、`docs/media-repair.md` §1.1 已同步最新口径。

### 10.4 Qt 查看器 `.webm/.mp4` 视频（09:24–09:27 首次实测，历史口径；真 Windows QPA 复核见 §10.4.1）

- **最终口径（Lead 09:27 通知；viewer-dev 09:24:43 实测；docs-qa 只读核对了 probe JSON/日志/截图）**：查看器支持 `.webm/.mp4` 视频条目；默认走 Qt 原生 `QMediaPlayer/QVideoWidget`，并提供 **ffmpeg→临时 GIF→QMovie** 备用解码。**本机 Qt5 DirectShow 对测试 VP9 WebM 与 H.264 MP4 均返回 InvalidMedia（`0x80040266`），原生实播在本机未跑通/未验证**（`video_probe_results.json` 的 `qmedia_backend.error=系统播放器无法解码此视频`，`offscreen_video_note` 记录该限制）；因此**不要写“Qt 原生视频实播已通过”**。
- **已实测通过的备用解码/交互（`data/logs/_probe/qt_viewer/probe_video.py` → `passed=19/19, total=19, errors=[]`；`video_probe.log` mtime 09:24:43、末行 `SUMMARY passed=19/19 errors=0`；结果 `video_probe_results.json` 的 `time=2026-12-19 09:27:43`、`errors=[]`，09:27 重存证据后时间更新，19 项结果一致）**：视频探测（`.webm/.mp4` yes、静态图 no、query 剥离）；进入视频条目切换 video panel、标题/计数/原帖/复制链接可用（复制图片禁用并 toast）；QMediaPlayer 无解码器时自动达 error/fallback 并 `ffmpeg→GIF` 备用动画实际渲染（`QMovie`）；帧推进（offscreen）、空格/播放按钮暂停与恢复；状态栏「备用解码 · 正在播放」；`viewer_video.png` 保存（1440×900，真实 GIF 备用帧）；复制原帖/打开原帖；损坏 `.webm` 进入友好错误页（非崩溃）并有重试/打开原帖，错误态重试回到错误 UI 不崩溃；从错误视频按右方向键切回静态图并清理旧媒体、静态图恢复加载；播放中 `Esc` 关闭查看器、停止音乐、删除临时 GIF 目录、清空状态；远程/缺失视频 URL 友好错误 + 原帖按钮；无媒体引用的视频条目不崩溃、安全空态。日志 `tools` 无 `test_qt_viewer.py`（Lead 确认先前口误；本项测试即这两个 probe，不是 unittest）。
- **静态图回归（`probe_viewer.py` → `59/59 PASS, errors=0`，`static_rerun.log`，09:24:59）**：原静态查看器路径仍通过；`viewer_1440.png`/`viewer_zoomed.png` 未变。截图新增 `app/screenshots/qt/viewer_video.png`（1440×900 GIF 备用动画帧，112,836 字节，09:27 写入）。
- **未覆盖/限制（09:24–09:27 时点）**：未验证真实库中的视频作品数据与真实抓取；本机原生播放器解码失败，换环境是否可用未验证；ffmpeg 不存在时备用路径的错误/降级未由本证据覆盖；自动探针在 offscreen 环境跑，真实桌面人眼观感/声音未独立验证。媒体后端证据仍为 `test_media_repair.py` 9/9、`test_media_routes.py` 310/310（09:05，隔离）。README/`docs/media-repair.md` 当时已同步；**真桌面复核（含无 ffmpeg 提示）见 §10.4.1，视频最新口径以 §10.4.1 为准**。

### 10.4.1 真 Windows QPA 视频复核（2026-12-19 10:22–10:32；最新视频口径，晚于 §10.4）

> 本节依据 viewer-dev 的真桌面实测与 [`tools/_probe/qt_viewer/README.md`](../tools/_probe/qt_viewer/README.md)；docs-qa 于 **10:38–10:40** 只读核对证据 JSON、日志、截图尺寸/SHA-256 并目视检查三张真桌面截图，未代跑真实桌面探针、未写真实 `data/`/Eagle、未调用或重启真实 8788。探针测试窗口由 viewer-dev 独立创建并自动退出，未触碰用户桌面窗口/pythonw。以下“本机”指本机 Windows + Qt 5.15.2 + `QT_QPA_PLATFORM=windows`。

- **原生路径：真 Windows QPA 实测仍全部失败，未实播，不得写成通过。** viewer-dev 以真实可见顶级窗口运行 `tools/_probe/qt_viewer/qpa_native_raw.py`（`native_raw_results.json` `time=2026-12-19 10:22:28`、`platform=windows`、`qpa=windows`），4 个本地 fixture 全部 `LoadingMedia → InvalidMedia(8) → NoMedia`：`viewer_probe_h264.mp4`（H.264 640×360 24fps 3s 无声）、`viewer_probe_h264_aac.mp4`（H.264+AAC）、`viewer_probe_vp9.webm`（VP9 640×360 24fps 3s）与原 `sample_animation.webm`（未修改）。每个 fixture 均 `error=1`、`errorString=''`、`duration=0`、`positions=[]`、`durations=[]`、`video_available=[]`、`frames=0`、最终 `final pos=None`、真实屏幕三帧像素差 `0.0/0.0`。stderr `tools/_probe/qt_viewer/native_raw.err` 4 次记录 `DirectShowPlayerService::doRender: Unresolved error code 0x80040266 (IDispatch error #102)`。viewer-dev 另测 `QT_MEDIA_BACKEND=wmfengine|wmf|windowsmediafoundation|dsengine|no_such_backend` 仍走 DirectShow 并同样失败（`native_raw_<backend>.log/.err`；Qt 5.15.2 不按该变量切换，`wmfengine.dll` 存在但未被选中）。因此 09:24–09:27 的“本机原生未跑通/未验证”更新为“**真 Windows QPA 实测仍失败（InvalidMedia 0x80040266，无帧/无进度/屏幕像素差 0）**”，旧口径仍作为历史保留。
- **实际可用：ffmpeg→临时 GIF→QMovie 备用解码，真桌面可见窗口已验证通过。** `tools/_probe/qt_viewer/video_probe_results.json`：`time=2026-12-19 10:30:51`、`platform=windows`、`passed=22`、`total=22`、`errors=[]`、22 条 `checks` 全部 `ok=true`。关键检查：`platformName()==windows` 且查看器窗口 `visible=true`、`size=[1440,900]`；进入第 2/4 个视频条目后状态 `fallback`、`backend=fallback`；QMovie 共 23 帧，真实桌面帧由 `frame0=5 → frame1=12`，状态栏「备用解码 · 正在播放」；真实桌面抓屏窗口 `[1440,900]`、视频区域 `[64,112,1392,605]`；真实桌面截屏视频区域两帧像素平均绝对差 **2.517**（不是静态图）；空格/播放按钮暂停与恢复；复制原帖链接、打开原帖可用，复制静态图片对视频禁用并有提示；坏片进入友好错误页（`Error opening input files: Invalid data found when processing input`）且有重试/打开原帖，重试不崩溃；从错误视频按右方向键切回静态图、旧媒体清理并恢复加载；播放中 `Esc` 关闭、停止音乐、清理临时 GIF 目录（残留 0）；远程/缺失视频 URL 错误页不崩溃；无媒体引用的视频条目安全空态。`qmedia_backend.error=系统播放器无法解码此视频`，`player_error=''`（本机 `errorString()` 为空，UI 用中文兜底），`desktop_video_note` 记录真桌面上原生仍失败、回退 QMovie 动画成功。
- **无 ffmpeg 的加固提示已由真桌面验证。** 无 ffmpeg 时有效视频最终进入错误 UI，完整显示 `备用解码失败：未找到备用解码器（ffmpeg）。请安装 ffmpeg 并加入 PATH，或点击“打开原帖”观看。`（外层标题「无法播放这个视频」），并保留「重试」「打开原帖」按钮，无崩溃；真桌面截图 `app/screenshots/qt/viewer_video_windows_no_ffmpeg.png` 与部件截图 `app/screenshots/qt/viewer_video_windows/no_ffmpeg_state.png` 可复核长中文提示完整换行未截断。`qmedia_backend.error` 使用中文兜底「系统播放器无法解码此视频」，不依赖空的 `errorString()`。
- **回归全部通过，旧证据保留、不被覆盖。** 静态查看器 `probe_viewer.py` → `tools/_probe/qt_viewer/probe_results.json`：`time=2026-12-19 10:31:58`、**59/59 PASS**、`errors=[]`（`static_regression.log` 末行 `SUMMARY passed=59/59 errors=0`）。旧 offscreen 视频路径隔离重跑 → `offscreen/video_probe_results.json`：`time=2026-12-19 10:32:13`、**19/19 PASS**、`errors=[]`（`video_probe_offscreen.log` 末行 `SUMMARY passed=19/19 errors=0`），未覆盖旧 `data/logs/_probe/qt_viewer/` 证据与旧 `viewer_video.png`。docs-qa 10:38–10:40 核对：`viewer_video.png` 112,836B/mtime 09:27，`viewer_1440.png` 780,654B/mtime 08:34，`viewer_zoomed.png` 923,928B/mtime 08:34，均保持原样。
- **真桌面截图（均 1440×900 RGB，docs-qa 已核对尺寸、SHA-256 并目视）：**

| 截图（`app/screenshots/qt/`） | 内容 | 大小 | SHA-256 |
| --- | --- | ---: | --- |
| `viewer_video_windows.png` | 真桌面可见查看器：GIF 备用回退动画帧（彩条/测试图可见），状态栏「备用解码 · 正在播放」，标题「循环动图测试」 | 107,125 B | `0b8f76c333ddf77546d4ac0251b9b716abd321ffb81bb1a97cc802d7b8daf50d` |
| `viewer_video_windows_error.png` | 真桌面坏片错误页：完整错误文字 + 重试/打开原帖 | 37,596 B | `4073481a4627219dd48196ac6298060b23cf823a31d2fb572bdf4f969af5b252` |
| `viewer_video_windows_no_ffmpeg.png` | 真桌面无 ffmpeg：完整中文提示（换行未截断）+ 重试/打开原帖 | 37,939 B | `c7708ce4735e1f5e222c1e594534c8d809ece665834ab8adf2240fdd0477bb8d` |

  另有真桌面视频区域两帧 `app/screenshots/qt/viewer_video_windows/video_frame_a.png`、`video_frame_b.png`（像素差 2.517）及同次抓屏副本 `visible_window.png`、`error_state.png`、`no_ffmpeg_state.png`；原始原生测试期间截图在 `tools/_probe/qt_viewer/native_raw_*_screen_*.png` / `*_window.png`。新夹具 `tools/fixtures/viewer_probe_h264.mp4`（257,506B）、`viewer_probe_h264_aac.mp4`（296,034B）、`viewer_probe_vp9.webm`（415,970B）；原 `sample_animation.webm`（6,137B）未改。证据清单/复现命令见 `tools/_probe/qt_viewer/README.md` 行 31–69。
- **代码改动（viewer-dev 记录，仅 `qt_app/widgets/image_viewer.py`）**：`_on_video_fallback_failed` 缺 ffmpeg 时给出可操作中文指引（安装/加入 PATH/打开原帖），其他失败保持原错误文本；`_VideoPanel` 的 `_message_label` / `_hint_label` 改为可伸缩水平行与 `Expanding`（上限 600/560px），让长错误/提示完整换行；按钮逻辑、状态机与回退流程未改。上述改动后已重跑真 QPA 22/22、静态 59/59、旧 offscreen 19/19，均 `errors=0`。docs-qa 未改 `qt_app/**`，仅更新文档/验收记录；未独立重跑真实桌面探针（耗时且会短暂置顶可见窗口），只读核对 owner 证据。
- **边界/未覆盖**：本轮验证的是 viewer-dev 的本地测试 fixture（H.264 无声/带 AAC、VP9 WebM、坏片、缺 ffmpeg 环境）与真实桌面可见窗口、真实屏幕抓取；**未验证真实库视频数据、真实抓取转存、真实 8788/Qt 桌面用户会话**；未验证声音实际输出（仅暂停/恢复状态）；换环境/其他 Qt 版本是否可原生实播未验证；`QMediaPlayer.errorString()` 本机为空，UI 使用中文兜底，不代表底层给出了具体解码原因；unittest 不存在 `test_qt_viewer.py`，本项证据即这些 probe。真实库视频/抓取与真实外部写入仍须人工冒烟。**不得把“回退真桌面 22/22”扩大为“Qt 原生视频实播通过”或“真实库视频已验收”。**

### 10.5 测试与真实只读状态复核（09:14–09:15）

- `python -X utf8 tools/test_following.py` → **PASSED 934 / FAILED 0，exit 0**（09:14 复跑；following-backend 09:13 已将三处过时基线阈值改为动态断言）；日志 `tools/_docsqa_test_following.log`；隔离临时目录清理，真实 data 指纹 PASS。详见 [`following-verification.md`](following-verification.md) §3.3。
- `python -X utf8 tools/test_extension_adapters.py` → **25 通过 / 0 失败 / 0 跳过**（09:07 运行；09:08 后无改动扩展）；`tools/pack_extension.py --check` OK（13 文件/95,764B/SHA `46b7e7a1…cb4c7f`）。详见 `following-verification.md` §2。
- **09:15:04 只读复核**（`GET /api/health|stats|categories|following|crawler|eagle/folders|crawler-auth|classify/status`；真实 8788，PID 11312；未写任何真实数据/Eagle）：
  - health `ok=true, version=1.0.0, pid=11312`；stats **461 位 / 1869 件**（last_updated 07:30:18）；
  - categories：`unclassified=251, classified=210, with_subtags=210, no_subtags=251, missing_subtags=0`；
  - following：`total=679, new_count=219, archived_count=460, failed_count=130, updated_at=07:30:41`，`entries.length=679`，`platforms` 中仅 Pixiv 679；与 09:04–09:06 快照一致；
  - crawler：`counts.artists=1, counts.works=154`（pixiv 154），running=false，started 06:50:05 / finished 06:50:56，last_error=null；
  - Eagle：`total=859, linked_count=2, root_folder_id=MXTHW8G7OPUXW`；auth：Pixiv/Twitter configured true（06:44:42 / 06:46:06）、Weibo false；最近分类 run `20261219-072051-a06298` done（15/15）；
  - 以上为动态时间点，用户仍可能操作；`check_data.py` 另见 10.6。

### 10.6 真实 `tools/check_data.py` 现状（Lead 09:18 修复后已 ALL OK）

- **最新（Lead 09:18 修复，docs-qa 09:25 只读复验）**：`python -X utf8 tools/check_data.py` → **exit 0**，末行 `ALL OK: curated 图片/字段完整，raw 结构完整`（日志 `tools/_docsqa_check_data_final.log`；只读，未写真实数据）。首行 `curated: 461 artists, 1869 works`，raw 元数据 `xhs raw: 1 users`、`pixiv raw: 11, extra: 7`；Lead 说明修复了同名不同 id 的伴生 warning 并同步 raw count 元数据（xhs 1、pixiv 11、extra 7），未删除档案。当前 `WARNINGS (706)` 是 following 待刷新/头像 pending/Eagle folder pending 等用户未完成条目的正常提示（其中 `129 following 档案待刷新预览（仅警告，不视为失败）`），不是 problem。
- **历史（已修复，不改写）**：Lead 09:17 通报并由 following-backend 同期的只读运行印证，修复前曾 `exit=1，PROBLEMS(3)`：① artist name 重名「柊」（两个不同 Pixiv id：32344906、32013381，均为用户 URL 导入，**不是重复 id**）；② xhs raw `count` 元数据陈旧（xhs count12/users1）；③ pixiv raw `count` 元数据陈旧（pixiv count12/users11）。这 3 项已随 Lead 修复消失；不要把历史 3 problems 当现状。
- 口径：`ALL OK` 只表示 curated 图片/字段完整、raw 结构完整；仍有待刷新/头像 pending 等 warning，不代表所有 following 已抓取、Eagle 已同步或真实外网验收通过。脚本实际路径为 `tools/check_data.py`（README 命令已校正；旧 `app\check_data.py` 路径不存在）。

### 10.7 最终文档口径与遗留

- 已同步（09:34）：`README.md`（09:34 最终同步，含 Qt 视频限制、0 low/ALL OK、viewer 截图链接校正）、`docs/following.md`、`docs/following-verification.md`、`docs/media-repair.md`（09:31 §5 改为最终口径）、`launcher/README.md`（09:31 补 exe 实际 mtime 08:39:55，保留大小 54,272B/SHA256 `bb2023c6…`/`--debug` 兼容说明）、本文件 §10。最新口径：对比度审计 **0 low**（Lead `audit-lead` JSON 09:22:11 核对：5 页/167 按钮/0 low/0 errors/13 disabled；`low_contrast=[]`）；`check_data` **ALL OK**；Qt 设置页浏览器登录仅 fake API/只读 idle；Eagle 修复只读 dry-run 154 健康；真实只读 461 位/1869 works（09:04–09:06 快照；Lead 09:24 通报 461 位、用户仍在操作，数量为时间点值）；旧 27/155/85、旧网页 `verify_*`/`final_verify` 等仅历史归档。
- 真实只读快照带时间戳，用户可能继续操作；不以某一时点数量当固定断言。09:17 的 2 low、09:17 的 `check_data` PROBLEMS(3)、09:05 的 14 low 均已作为历史记录保留，不是当前结论。
- 当时已完成/口径（09:24–09:29，09:34 时点历史；“最终”仅指该时点）：viewer-dev offscreen probe 19/19 + 静态 59/59；Lead 09:22 审计 0 low；Lead 09:18 修 `check_data` 为 ALL OK（docs-qa 09:25 复验 exit0）；Qt 详情回归 281/281（Lead 09:25 复跑 exit0）；Eagle 修复 UI fake 117/0 + 真实只读 dry-run 154 健康；exe hash `bb2023c6…`、`--check` 09:25 OK（PID 11312/461 位）。**视频随后于 10:22–10:32 做真 Windows QPA 复核：原生仍失败、回退真桌面 22/22，见 §10.4.1。**
- 遗留/未覆盖（09:24–09:34 时点；视频部分已由 §10.4.1 更新）：**原生 Qt 视频实播在本机未跑通/未验证**（10:30 真 Windows QPA 复核仍失败，实际可用为 ffmpeg→GIF 回退，真桌面 22/22）；真实库视频数据/真实抓取未验证。`following-verification.md` mock 85/85 是 09:05 版本，09:10 之后设置页新增浏览器登录的 FakeApi 由 Lead/app-ui 验证（§10.2）；真实平台账号登录、真实 Chrome 关注采集、真实 Eagle 写入/真实修复下载与真实外网抓取仍需人工冒烟。
- **时点说明**：以上 §10.7 的“最终口径”是 **09:34 时点**；09:34 之后发生预览失败清空媒体事故与回滚补丁修复（最新数据安全口径以 **§11（10:00 前后）** 为准），随后 10:22–10:32 完成真 Windows QPA 视频复核（最新视频口径以 **§10.4.1** 为准）。§1–§10 的历史数字与结论不改写。

## 11. 交付后数据安全补丁（2026-12-19 10:00 前后）

> 这是晚于 §10（09:34）的最新追记，也是当前文档的最新状态口径。§1–§10 保留各自时间点；docs-qa 对真实库只做 GET/读文件，没有写真实 `data/` 或 Eagle，没有启动、停止或重启真实 8788（PID 15252 为 Lead 修复后重启）。

### 11.1 事故现象与根因

- **事故发现**：Lead 于 2026-12-19 **09:48–09:57** 复查发现，真实库已建档画师 **蕾克Rike（`pixiv_43955344`）** 的 `avatar.jpg` 和 `work_1.jpg`–`work_6.jpg` 共 7 张图，在 **09:40 的一次关注预览刷新失败**后被清空（媒体目录被连带清理）。这不是旧网页版 27 位/155 预览/85 爬虫、Eagle 2 夹等历史数据问题，也不是用户删除。
- **根因**：原先 `app/importers.py` 的抓取失败清理路径（Lead 定位为 `_cleanup_empty_dir`）在刷新失败时把**已建档的媒体目录**当作新建目录清理。修复前 `_fetch_pixiv`、`_fetch_twitter`、`_fetch_xhs_once` 三处失败分支会走到该清理；失败前没有对旧媒体目录做可恢复快照，导致一次失败刷新同时抹掉上次成功的头像/作品图。当前 `app/importers.py` 已无该清理助手，失败清理改由回滚接管。

### 11.2 修复机制（10:00 前后落地）

`app/importers.py` 增加“抓取前快照，成功提交，失败回滚”三段式，三类 fetch 已接入：

| 代码位置 | 行为 |
| --- | --- |
| `app/importers.py:527` `_snapshot_media_dir(dest_dir)` | 抓取前若目标媒体目录存在，把其中旧文件复制到临时备份；若原本不存在，返回 `existed: false`（失败时无需恢复旧文件）。 |
| `app/importers.py:548` `_commit_media_dir(snapshot)` | 新数据成功写入后提交，删除临时备份。 |
| `app/importers.py:554` `_rollback_media_dir(dest_dir, snapshot)` | 失败时清理本次半成品/多余文件，原目录存在则从备份恢复旧字节，原目录不存在则移除本次新建目录；最后清理备份。 |
| `app/importers.py:771` `_fetch_twitter`、`:1031` `_fetch_pixiv`、`:1372` `_fetch_xhs_once`、`:1597` `_fetch_xhs` | 三路 fetch 均在开始前 snapshot，成功路径 commit，失败路径 rollback 后重新抛错；`_fetch_xhs` 最多 2 次尝试（失败后重试一次），每次尝试各自快照/回滚。 |

- **结果约定**：刷新失败时保留已建档的旧头像/旧预览（旧的失败清理助手已移除，不再连带清空），并清理失败产生的半成品文件；只有成功才替换旧图。原先不存在的目录失败后不会残留半成品目录。
- **实现边界**：`_snapshot_media_dir` 只复制目标目录的**顶层旧文件**（非递归）；它保护的是预览刷新目标目录，不替代全局备份，也不防人工删除、磁盘故障或多进程同时写。回滚保护“旧数据不丢”，不代表本次刷新一定成功。

### 11.3 新增测试与 docs-qa 独立复核

- 新增 `tools/test_fetch_preserves_existing_media.py`（**4 tests**，离线临时目录 + mock，不依赖真实 data/网络）：
  1. `test_failure_before_download_preserves_existing_preview`：下载尚未开始即失败，旧 `work_1`/`avatar` 原字节保留；
  2. `test_partial_overwrite_and_stray_files_are_rolled_back`：已产生部分覆盖与残留文件后失败，回滚恢复旧字节并清除残留；
  3. `test_new_artist_failure_removes_partial_directory`：新画师目录不存在时失败，半成品目录被移除；
  4. `test_success_writes_new_work_and_keeps_unrelated_existing_files`：成功写入新 `work_1`，头像等无关旧文件仍保留。
- docs-qa **10:07:48** 独立执行（临时目录；不连真实抓取）：

```powershell
python -X utf8 -m unittest tools.test_fetch_preserves_existing_media tools.test_media_fixes tools.test_media_repair
```

  → **Ran 67 tests in 14.347s，OK，exit 0**（4 新增 + `test_media_fixes` 54 + `test_media_repair` 9）；点日志 `tools/_docsqa_data_safety_tests_1007.log`。原 `test_media_fixes`/`test_media_repair` 仍是临时目录/本机 fixture；本轮未触发真实外网抓取。

### 11.4 真实恢复证据与只读复核（2026-12-19 10:07–10:09）

- **已恢复**：Lead 从 Pixiv 恢复 `data/images/imported/pixiv_43955344/` 的 `avatar.jpg` 与 `work_1.jpg`…`work_6.jpg`。docs-qa 10:08–10:09 只读核对：目录内 7 个文件均为 JPEG（起始 `FFD8`），mtime 09:55:55–58；`GET /api/artists/pixiv_43955344` HTTP 200，名称「蕾克Rike」，头像 `images/imported/pixiv_43955344/avatar.jpg`，`representative_works` 6 项指向 `work_1..work_6`（`preview_updated_at=2026-12-19 03:28:46` 为历史刷新时间，不当作本次恢复的抓取时间）。
- **服务与只读 API 时点**：**10:09:16** `GET /api/health` HTTP 200，`ok=true, version=1.0.0, pid=15252, data.artists=462`（`time=2026-12-19 10:09:16`）；真实后端 PID **15252** 是 Lead 修复期间重启后的进程（原 PID 11312）。docs-qa 未重启/停止服务，未写真实 data/Eagle。
- **媒体接口逐一只读**：对头像 + 6 作品引用共 7 次 `GET /media/images/imported/pixiv_43955344/<file>`，**7/7 HTTP 200、`Content-Type: image/jpeg`、响应体与本地 `data/` 文件 SHA-256 一致**，累计 **4,426,270 字节**（证据 `tools/_docsqa_rike_media_probe_1008.json`，`checked_at=2026-12-19 10:09:16`）：

| 文件（相对 `/media/images/imported/pixiv_43955344/`） | HTTP | 响应字节 |
| --- | --- | ---: |
| `avatar.jpg` | 200 | 24,618 |
| `work_1.jpg` | 200 | 481,180 |
| `work_2.jpg` | 200 | 850,936 |
| `work_3.jpg` | 200 | 1,017,806 |
| `work_4.jpg` | 200 | 959,563 |
| `work_5.jpg` | 200 | 415,613 |
| `work_6.jpg` | 200 | 676,554 |
| **合计 7/7 成功** | **200** | **4,426,270** |

- **真实 `check_data` 最新（10:07:48 只读）**：`python -X utf8 tools/check_data.py` → **exit 0**，末行 `ALL OK: curated 图片/字段完整，raw 结构完整`；首行 `curated: 462 artists, 2056 works`，`images: 2658 files referenced=2418 unreferenced=240`，`xhs raw: 1 users, updated 2026-12-17 10:31:51; pixiv raw: 11, extra: 7`，`WARNINGS (646)`、无 `PROBLEMS`；日志 `tools/_docsqa_check_data_final_1007.log`（10:07:48 时点）。`ALL OK` 只说明 curated 图片/字段完整、raw 结构完整；查日志 warning 逐项（含待刷新关注、头像/预览 pending、Eagle 文件夹 pending 等未完成用户数据），不能解读为全部 following 已抓取或 Eagle 已同步。
- **与 §10 历史的对照**：09:25 `check_data` 为 **461 位/1869 works**、`tools/_docsqa_check_data_final.log`；09:17 的 `PROBLEMS(3)` 已由 Lead 于 09:18 修复；最新 10:07:48 为 **462 位/2056 works**、日志后缀 `_1007`。用户仍在操作真实库，这些均为带时间戳的动态值（健康接口 10:09:16 也显示 artists=462），不写成固定断言。

### 11.5 风险、限制与未覆盖

- **恢复成功不等于外部刷新跑通**：本次只证明已恢复的 7 个文件可从真实媒体服务读取、与本地一致，且离线回滚回归通过；真实外网 Pixiv/Twitter(X)/小红书刷新仍需人工/后续冒烟。真实恢复拉取由 Lead 操作，docs-qa 仅只读核验，不抢功也不写真实数据。
- **测试范围**：新增 4 项及 `test_media_fixes` 54 项、`test_media_repair` 9 项均为离线临时目录/本机 fixture；未覆盖真实社交平台 Cookie 过期/风控/限流、网络中断中途具体时序、真实 Eagle 修复下载。`_fetch_xhs` 的两次尝试（一次重试）逻辑这次通过既有/新增回归间接覆盖，未做真实小红书刷新。
- **补丁保护边界**：只保护被抓取目标媒体目录的顶层旧文件，不覆盖人工删库、硬盘/文件系统故障、多个进程同时写同一数据目录或备份目录被主动删除；仍需单写者、不要在服务运行时手工删除 `data/`、批量导入/DSH/Eagle 写入错开执行。
- **文档更新范围**：README 顶部/新增「交付后数据安全补丁（2026-12-19 10:00 前后）」小节、§10 命令/最新复核项、§11 边界；本文顶部/§1/§8/§9/§10.7/§11。没有改 `docs/qt-requirements-audit.md`（new-features-qa 所有），没有修改功能代码或真实 data/Eagle。后续通知中，真实视频已并入 §10.4.1，Eagle 修复覆盖已并入 §10.3.1；Qt 分类编辑/DSH 等仍以 task-17/24 最终实现与 new-features-qa 的审计报告为准（截至 10:57 该审计仍有进行中项，README 的旧“Qt 不提供分类/DSH”限制待收尾统一校准）。
