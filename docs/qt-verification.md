# Qt 原生桌面版验收报告（2026-12-19）

> **Round 31 收尾 / Round 32 增补（2026-12-19 23:12 更新；当前有效，详见 §15）**：Round 31 中期之后落盘并验收：封面默认**自然宽高比瀑布流**（`MOSAIC_MAX_ROWS=3`；宽高缺失/旧数据回退六格）、**收藏夹分隔条拉伸**（252 默认 / 220–420 / ≤35% 页宽 / 双击复位 / `artists/railWidth`）、**目录颜色**（`folder.color` GET/PATCH，目录右键指定/清除；画师卡颜色入口已移除）、**详情中栏优先直读 Eagle 画廊**（`eagle_works`、相册折叠、来源切换、回退；只读媒体路由 HEAD/Range）、**大师评级 `is_master` 标记与筛选**、**960 抓取自动展开底部+上浮进度条**、**爬虫默认直传 Eagle**（不落新本地镜像；失败保留旧作品/旧图）、**全站 2.0s 限速+串行**、**X 关注资料关联链接只读 `linked_accounts`**、**代表作预览压缩**（3281 文件：3225 压缩 / 56 跳过 = not_smaller 33 + format_or_small 23；8.93GB→1.82GB，-79.68%）。**独立 QA 终版报告已落盘**：`data/logs/qa_round31.md`（2026-12-19 23:03:36，22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`；报告时间 23:02、证据冻结约 22:59；沿用 round31 编号，含 Round 32 收尾项；截图 `app/screenshots/qt/round31-qa/` 28 文件；独立矩阵 **586 PASS / 0 FAIL**；`docs/qt-requirements-audit.md` 17:35:46 版未同步，仍仅历史）。**Round 31 收尾结论/逐项证据以 QA 终版报告与 §15 为准**，旧 95/95 仅历史。**最终运行态（23:10 确认）**：最终后端 **PID 21800**（pythonw，23:07:43 起，加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 1452 已停）、最终 Qt **PID 6612**（pythonw，23:08:56 由 `画师收集器.exe` 启动，Lead 截图 `app/screenshots/qt/final_desktop_live.png`，docs-qa 23:10 只读核对 health/进程；不是 QA 独立 UI 点击验收）；真实数据由用户实时写入 709→可能更多。**真实边界**：唯一真实 Eagle 写入为 Lead 22:11 前手动为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（旧 154 件本地爬虫图保留）；唯一真实只读 Eagle 直读为 Lead 冒烟（砂锅鱼头 16 张缩略图/原图 HEAD 200）；21:52 用户转来 Pixiv 过度访问提醒后停止真实 Pixiv 抓取，未再由 QA/Lead 发起真实 Pixiv 抓取；真实目录颜色 PATCH/收藏夹删除/真实抓取/同步/登录未由 docs-qa 执行；真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。
> **交付时运行态（Lead 23:22 复核；PID 随时间点变化）**：最终后端仍为 **PID 21800**（23:07:43 启动；23:22 `/api/health` ok、artists 709，用户数据仍可增长）。Qt 窗口 **PID 6612**（23:08:56 启动）已被用户于 **23:16:41** 正常关闭（`desktop.log` `qt window closed rc=0`）；**23:16:43 已重新打开当前 Qt 窗口为 `pythonw` PID 30304**（`MainWindowTitle`「画师收集器」、Responding True、23:22 复核；`desktop.log` 23:16:43–44 记录 `reuse backend pid=21800` / `opening Qt window`）。用户可随时关闭/重开窗口（每次重开 Qt PID 会变，后端 PID 21800 复用）；旧 PID 6612 不再视为当前窗口。
>
> **Round 31 中期草稿（历史；docs-qa 20:30 建立 §14，已被上方 Round 31 收尾版取代）**：本轮仍只针对 **Qt 原生桌面 + 本地后端/工具**。用户新增要求与在盘改动：① 主窗画师详情改为**右侧可拖动分栏**（可收起、顶部画师信息横向排布、代表作在有爬虫作品后隐藏、底部「爬虫与图片管理」可折叠）；② 查看器 **72%×78% 居中面板**、左上+右上双关闭、点击黑区关闭、左右两侧中部悬浮箭头；③ 首页卡片封面优先 `cover_works` 最多 6 张、封面大小 70–150% 滑条、多选拖动、右键重新抓取、收藏夹右键删除（内置根保护、画师迁移保留档案）、「包含子文件夹收藏」记忆、目录图标对齐；**20:19 用户修正颜色归属：不是画师卡带色，而是左侧收藏夹目录带色（`folder.color`；cate-backend 后端 20:26 已落盘，app-ui 当时落盘中）**；④ 关注列表新增「待采集 · 未入档」快捷视图与「更新预览与信息」批量入档；⑤ 960 折叠与自动展开/上浮进度条当时仍待落盘。旧正文与 §14 保留为历史阶段记录。
>
> 历史：本报告最早为 09:05 基线；后续按时间点追记：09:20/09:34（§10）、10:07–10:09（§11）、10:22–10:38 真 Windows QPA 视频复核（§10.4.1）、10:45–10:55 媒体修复覆盖（§10.3.1/§10.7.1）、11:03–11:38 分类/DSH/优化、11:38–12:05 重启 PID 3036 与交付、12:10–14:55（§12，round-27 QA 95/95，PID 46964/Qt 46052）、15:14–17:38（§13，Round 28：QA round-28 95/95、R10 隔离 21/21、progress 263/263，后端 PID 41160/Qt 39028；QA 终版 17:35:46 已落盘）、19:00–20:30（§14，Round 31 中期草稿）、22:30 后（§15，Round 31 收尾 / Round 32 增补）。第 1–9 节保留 09:05 时间点，§10–§14 为历史阶段；当前结论见顶部 Round 31 收尾 banner 与 §15。
> 范围：当前交付的 Qt 5 原生桌面版（`qt_app/` + 本地后端 `app/server.py` + Chrome 关注采集插件 + 媒体修复/静态媒体）。  
> 旧网页版证据见 [`legacy-web/`](legacy-web/)；本文只描述当前 Qt 版，旧 27 位/155 预览/85 爬虫/2 个 Eagle 夹与 `verify_following`/`final_verify` 数字均为历史，不混用。  
> 只读基线：真实后端 `http://127.0.0.1:8788`（2026-12-19 09:04–09:06 只读快照，健康接口 PID **11312**）；动态数据随用户操作变化，本报告数字均带时间戳，不应当作固定断言。

> **17:10 最新一轮（2026-12-19 15:14 后用户反馈；docs-qa 17:10 初稿、17:38 按 QA 17:35:46 最终报告 §14 对齐；§13 为本轮证据索引与边界）**：独立 QA round-28 于 **17:06:17** 用真实只读 8788（后端 **PID 41160**）+ 新版 Qt（**PID 39028**，16:59:11 由 exe 启动）重跑 N01–N10 + N00：**95/95 PASS、0 FAIL、0 errors、0 monitor_flash，29 张 1440×900 截图**（`data/logs/_nfqa_qt_round28_v2.stdout.log` / `_nfqa_qt_round28_v2.json`；首跑 91/4 是脚本对实时旧分类值/计数格式的假阴性，QA 修脚本重跑后通过；QA 独立的 R10 隔离真实 HTTP 写路径 **21/21 PASS**（17:22:56，8817 克隆+8818 mock Eagle；真实 10 文件 sha 未变、PID 41160 未变）与 task-39 进度/轮询 **263/263 PASS**（offscreen+Fake）；iso-e2e 另报 R10 12/12 为队友专项证据，不混为同一套）。**window-auditor task-33**：`test_qt_popup_audit.py` **182/0**，全路径探针非 Popup 顶层 Show=0（根因与修复见 §13.3）；**visual-qa task-38**：960/1440/2560 分别 **143/143、143/143、142/142**（截图 43/43/42），无 P0/P1，P2/P3 已知项见 §13.4；**iso-e2e task-34**：隔离真实 HTTP **40/40**、G 真 Qt **59/59**（12/12 非数字自动填）、I **45/45**、J **10/10**、R10 **12/12**、E **7/7**，真实库 73 文件 changed=0，1 个 P2 已修并关闭（§13.5）。**QA 最终报告** [`qt-requirements-audit.md`](qt-requirements-audit.md) **17:35:46 已落盘**（84,092 B，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 + §14 最终口径，§13 为第 12 轮历史）：34 项矩阵 **通过 25 / 部分 4（R15、R19、R28、R29）/ 未通过 0 / 进行中 0 / 未验证 4（R02、R22、R25、R31）/ 不适用 1（R04）**；G/I/J/E 与 task-40/41 等为队友/owner 专项证据，QA 未独立复跑、不混写为 QA 95 项内部通过。**边界：真实写（真实 Eagle/同步/结构同步/外网抓取/真实登录/真实关注重试/真实 DSH 重跑）未由 QA 或本报告执行；R10 写仅隔离 8817/8818；真实 8788 仅只读。**

> **上一轮：12:10 新一轮终版（2026-12-19 14:55 同步，见 §12.7；历史记录，已被 17:06 round-28 与 §13 取代；PID 46964/Qt 46052 不再代表当前）**：独立 QA `new-features-qa` 于 **14:45:10** 用真实只读 8788（**PID 46964**）+ 新版 Qt（**PID 46052**，14:21:07）完成 **N01–N10 + N00：95/95 PASS、0 FAIL/errors/flash**，29 张 1440×900 截图；隔离写回 17/17 PASS（仅 PATCH，真实 data 6 文件 hash 未变）；owner/Lead core 复跑 27/27，docs-qa 13:00–13:30 的模块证据保留。终版报告：[`qt-requirements-audit.md`](qt-requirements-audit.md) 顶部与 §13（14:51 落盘）。**真实写（Pixiv/外网抓取、Eagle 绑定/解绑/同步、分类保存）只走 Fake/隔离，真实 Eagle 只读 860 夹 / linked 3 未写**；R10 等边界与 N04 的 return 行为见 QA §13.6。14:18:58 重启 / 14:21 运行态：462 位、2128 件（只读时点 14:20–14:21，数据动态）；详细见 §12.2.1、§12.7。

## 1. 结论（摘要）

- Qt 原生外壳与业务页已取代旧 WebView 页面；`画师收集器.exe`（54,272 字节，SHA-256 `bb2023c6…e228`，`--debug` 兼容）启动 `app/desktop.py` 并拉起/保持后端，`--check` 冒烟通过（详见 [`launcher/README.md`](../launcher/README.md)）。
- 主界面 5 个页面在真实只读库上做 1440×900 全页审计（`tools/qt_ui_audit.py`，**09:05:53 生成**）：**5 页、158 个按钮、0 个审计错误**，3 个只读交互成功（详见 §3）。09:05 首轮仍有 14 项 `warn-low` 对比度告警（3.21–3.67，非阻断，列于 §3.3/§6，为历史快照）；后续经 09:17 的 2 项降至 **Lead 09:22 最终复跑 167 按钮 / 0 low / 0 errors**（详见 §10.1）。
- 关注列表/设置插件卡：following-frontend 的 offscreen **FakeApi** 证据 **85/85 通过**（无网络、无真实 data 写，§4）；它是 UI 契约/交互证据，不能替代真实 Chrome 登录采集或真实写入冒烟。
- Qt 详情/查看器：`tools/test_qt_artist_dialog.py` 由 docs-qa **09:05:53 独立重跑：`ALL QT ARTIST DIALOG MOCK CHECKS PASSED: 281`，exit 0**（offscreen + 内存 FakeApi，无网络/真实写；§5）。Lead 在 08:57 的 Qt 界面验收为 59/59、外壳 5/5，属于较早版本；该时点记录以本节证据文件为准，后续阶段见 §10–§13 与 QA 最终报告 §14。
- 媒体修复与媒体静态 Range：docs-qa 独立重跑 `tools/test_media_repair.py` → **9/9 OK**（08:54）；`tools/test_media_routes.py` → **310/310 PASS**（09:05，隔离端口 8806；覆盖 `POST /api/eagle/repair-images` 与 `/media/**` Range/206/416）。详见 [`media-repair.md`](media-repair.md)。
- **交付前变更（09:17–09:27，详见 §10）**：首轮 09:05 报告后，Qt 设置页已补「浏览器登录/取消登录」入口（fake API 验证，真实账号登录未自动化）；Eagle 页已补「检测并修复图片」（dry-run 先检测，确认后才修复）；viewer-dev 已收尾 `.webm/.mp4` 查看器（默认原生路径已接好，本机 Qt5 DirectShow 解码受限，**原生实播未验证**；**ffmpeg→GIF 备用解码实测 19/19**，静态回归 **59/59**，详见 §10.4）；真实 `check_data` 已由 Lead 修复为 **ALL OK**，审计最终 **0 low**。真实平台账号登录、Chrome 关注页真实采集、真实 Eagle 写入/真实外网修复仍不在自动化覆盖内。

- **交付后追记（10:00 前后，详见 §11）**：09:40 一次预览刷新失败曾清空已建档「蕾克Rike」的 avatar + 6 张作品图；`app/importers.py` 已补“快照→成功提交/失败回滚”机制（Pixiv/Twitter/XHS 三路 fetch），Lead 已从 Pixiv 恢复 7 图。docs-qa **10:07–10:09** 只读/离线独立复核：媒体安全测试 **67/67 OK**（新增 4 + 原 63）、真实 `check_data` **ALL OK（10:07:48，462 位/2056 件）**、7/7 `/media/...` **HTTP 200** 且与本地 SHA-256 一致、真实只读健康接口 PID **15252**（10:09:16）。此前 09:05–09:34 的数字与结论保留为历史时间点，不据此写成“全量完美同步”。
- **视频复核追记（10:22–10:38，详见 §10.4.1；视频最新口径）**：viewer-dev 在**真 Windows QPA**（`QT_QPA_PLATFORM=windows`、真实可见窗口，非 offscreen）复测。原生 Qt 5.15.2 `QMediaPlayer/QVideoWidget` 对测试 H.264 MP4（无声/带 AAC）与 VP9 WebM **全部仍失败**（`LoadingMedia→InvalidMedia(8)→NoMedia`、`error=1`、`errorString=''`、`duration=0`、无 position、`QVideoProbe` 0 帧、真实屏幕三帧像素差 0.0；stderr DirectShow `0x80040266`）；**原生实播未通过，不得写成通过**。实际可用为 **ffmpeg→临时 GIF→QMovie 回退**：真桌面可见窗口 viewer probe **22/22 PASS、errors=0**（10:30:51；动画 frame 5→12、真实桌面两帧像素平均差 **2.517**；含坏片错误页、无 ffmpeg 中文提示、重试、切回静态、清理残留 0）；静态回归 **59/59**（10:31:58）；旧 offscreen 视频 **19/19**（10:32:13，隔离保留）。**09:24–09:27 的 offscreen 19/19 与“本机原生未跑通/未验证”是历史口径，仍然真实；不得据此宣称已原生实播或遗漏新的真桌面复核。** docs-qa **10:38–10:40** 只读核对了证据 JSON/日志/截图（未代跑真实桌面探针、未写真实 data/8788）。

> **上一轮最终交付快照（历史；Lead 11:42–11:49 定稿；docs-qa 11:43 只读核对、11:54–11:56 落盘；已被 14:18:58 重启 PID 46964 取代）**：**11:38:46 Lead 最终重启完成，当前真实 8788 为 PID 3036**（用户 11:32:59 自行关闭旧 Qt 后由 Lead detached 重启；`data/logs/server_final_1138.out.log`、`desktop.log`），health `ok=true`（当时 462 位 / 2056 件），scheduler alive；最终重启后 Lead 11:39:41 只读 `POST /api/eagle/repair-images {"dry_run":true}` → **HTTP 200、32.58s**、checked/healthy 2228/2228、broken/would_repair/repaired/failed 均 0；`data/logs/server_final_dryrun.json`。**11:42:06** `画师收集器.exe` 启动新 Qt 窗口（当时 `pythonw` PID 14348，desktop.log `reuse backend pid=3036`，加载在盘最终代码）；**该窗口已于 11:46:05 由用户正常关闭（rc=0）**，不再写成运行中；Lead 审阅后重新启动的最终 Qt PID/窗口以交付说明为准。**在盘最终代码**含 11:10 并发优化、11:19–11:21 `_closed` 生命周期修复、11:44:06 G2 修复与 `test_qt_dsh_page_poll.py`；11:24:23 快照、PID 21800/35060 及其后的“不重启”仅为重启前历史。**交付时在线数据快照（11:43 只读，PID 3036）**：462 位/2056 件；categories classified 365 / unclassified 97 / missing_subtags 0；DSH run `20261219-105540-4048e3` done 171/171（written 74、kept 97、failed 0、skipped 0、conflicts []）；following 679/new 218/archived 461/failed 99（updated 09:54:10）；Eagle total 860 / linked 3。最终测试（最终代码）：test_qt_taxonomy 270/270（`tools/_task17_final_taxonomy.log` 11:47 更新）、test_qt_artist_dialog 287/287（`tools/_task17_final_artist_dialog.log`）、test_qt_category_filter 151/0（`app/screenshots/qt/subcats/test_qt_category_filter.log`）、test_qt_dsh_page_poll PASS（`app/screenshots/qt/subcats/dsh_fresh_page.log`）；真实只读截图 `app/screenshots/qt/taxonomy/artists_page_real_1440.png` 11:47:33 重拍无底部绿色误报 toast，MUTATIONS []、ERRORS 0。数据随用户操作实时变化。详见 README §8、docs/media-repair.md §1.1。

> **12:01 复核追记（12:04–12:05 只读同步，lead 12:03 转来 new-features-qa/eagle-dev 证据）**：eagle-dev 12:01 对在线 PID 3036 只读 `POST /api/eagle/repair-images {"dry_run":true}` → HTTP 200、**21.34s**、checked=2228/healthy=2228/broken=0/would_repair=0/repaired=0/failed=0（crawler 172 + profiles 2056）；32.58s 为 Lead 11:39:41 重启后首扫，耗时视缓存/负载而异；真实修复仍未执行。`docs/qt-requirements-audit.md` 12:02 追记（45,681 B）矩阵不变：通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1；R23 通过（证据核验）、R22 P2 未验证、G8 P3 13 个旧 `eagle_folder_id` 待 eagle-dev 决策。docs-qa 未发该真实 POST、未改 audit 报告。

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
3. **真实 Eagle 写入/修复**：未验证真实 Eagle 导入/修复；只读 859 夹和 linked 2 是快照。Qt Eagle 页的「检测并修复图片」入口已于 09:09 前后落地（`eagle_page.py`，`eagleRepairBtn`）：先 `dry_run: true` 只读检测，发现破损且用户确认后才 `dry_run: false` 修复；eagle-dev/Lead 的只读真实探针显示 154 张全部健康、无需修复（09:16，`app/screenshots/qt/eagle_repair_probe.json`），docs-qa 只读核对了该证据，没有自行触发真实修复。**11:08 更新**：Lead 对真实 8788（PID 21800）`POST /api/eagle/repair-images {"dry_run":true}` 成功，HTTP 200、耗时 113.9s、checked 2228 / healthy 2228 / broken 0 / would_repair 0 / repaired 0 / failed 0 / items []；真实修复未执行。**11:09–11:10 更新**：cate-backend 修复路由测试 fixture 后 docs-qa 独立复测 **310/310**。**11:17–11:19 更新**：eagle-dev 完成检测阶段有界线程池优化（≤16 线程、小 fixture 串行、`MEDIA_REPAIR_SCAN_THREADS` 可覆盖、保留完整 Pillow 解码），真实直接只读 dry-run **109.56s→22.25s（≈4.9×）**、checked/healthy=2228/2228、broken=0；**docs-qa 11:18 独立直接调用 `repair_images(dry_run=True)` → 24.21s、`ok=true`、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]（crawler 172 + profiles 2056）；11:19 独立复测 70 tests OK（20.277s）与路由 310/310 PASS**；Qt `eagle_page.py` dry-run 客户端超时 120s→330s、真实修复 900s（eagle-dev，fake UI 118 checks/0）。在盘最终代码已含 22s 优化；**当时（11:19–11:27）的 PID 21800 与“不重启”仅为历史阶段；11:38:46 Lead 最终重启后真实 8788 为 PID 3036，11:39:41 只读 dry-run HTTP 200 / 32.58s / 2228 healthy / 0 broken**；用户于 11:46:05 正常关闭 Qt 窗口（PID 14348，历史）。113.9s/旧扫描为优化前历史，22–24s 为直接只读基准，32.58s 为最终重启后 HTTP 实测。详见 §10.7.1。
4. **UI 对比度**：09:05 审计为 14 项 `warn-low`；09:17:51 docs-qa 复跑、09:21 Lead 复跑均为 2 项（`eagleFilter_in_root` 4.2、`settingsReset` 3.21）；**Lead 09:22 修复后最终复跑为 0 low / 0 errors**（5 页、167 按钮、13 disabled、3 只读交互 opened；§10.1）。09:05/09:17/09:21 数字仅历史。**new-features-qa 10:57 报告 / 10:53 只读快照（历史阶段；最终 11:56 报告见 §10.7.1 末尾）：5 页、179 按钮、0 low、12 disabled、0 errors、3 opened；通过 20 / 部分 5 / 未通过 1 / 进行中 3 / 未验证 4 / 不适用 1（G6 已关闭；G1/G2 等与 11:01–11:05 源码变更的关系见 §10.7.1，该报告不改写）。**
5. **Qt 功能边界与 11:01–11:05 最新源码核对**：无移动端 390 布局（旧网页历史）；无旧 hero/独立画廊；**当前源码已集成列表主/二级分类筛选、详情主/二级分类编辑、DSH 自动分类对话框，并把代表作移到左栏底部**（见 §10.7.1）；这些晚于 10:53 审计快照的变化已由 owner/new-features-qa 在 11:46–11:56 复核（G1/G2/G5 均过；见本节末尾），但 docs-qa 未重新做该轮动态 UI 验收；不能再用“Qt 不提供分类编辑/DSH、详情只读”的旧口径；Excel 批量导入等旧网页专属能力未复核到 Qt 入口。**Qt 设置页已提供 Cookie 浏览器登录**，但真实账号登录/验证需用户实操；详情中栏完整作品非本轮审计全量滚动加载，`modals.artist_detail.works=0` 不能当作品缺失。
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
- **测试结果**：eagle-dev 报告 `test_media_repair` **16/16 OK**（新增 7 项 Profiles 用例）、`test_media_fixes` **54/54 OK**；docs-qa **10:50 独立实跑两者共 70/70 OK**（`Ran 70 tests in 20.072s`，16+54；`tools/_docsqa_task23_media_tests.log`）。**当前路由回归未全绿**：docs-qa **10:51 独立运行 `tools/test_media_routes.py` → PASSED=82 / FAILED=1 / TOTAL=83（exit 1）**；唯一失败在 `test_media_routes.py:622`，空 body 的 `POST /api/eagle/repair-images` 默认全量真实修复超过测试请求 30s，报 `TimeoutError: timed out`。隔离端口 8806/临时目录已清理；已报 eagle-dev、cate-backend 与 Lead。建议待 eagle-dev 决定优化 2228 项扫描/确定性范围或调整测试超时口径后复跑，不应静默放宽断言；**在修复复测前不得写“路由回归全绿”**（以上为 10:51 历史；修复后复测见下）。
- **11:06–11:19 根因、复测与优化更新**：eagle-dev 11:06 定位——真实全量单线程实测 109.6s（2056 张预览共 4.67GB，Pillow verify+load 两次），确需并发/计时优化；`tools/test_media_routes.py:431-434` 只复制 curated/imported JSON、未复制 images 树，task-23 后 2056 个 preview 指向不存在临时路径（照搬旧 fixture 时 checked=2056/broken=2056/would_repair=912），`:622` 的 `dry_run=false` 会尝试真实外网下载 912 张导致 30s 超时；不是 server 死锁。cate-backend 11:09 修复其 owner 的隔离 fixture：`strip_profile_previews(path)`（L375）在复制隔离 curated/imported 后清空各 `artists[*].representative_works`（L456，仅隔离副本，未放宽 timeout，未改生产/media_repair/真实 data），报 **310/310**。**docs-qa 11:10 独立复跑 `python -X utf8 tools/test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0（约 30s，8806 已关闭，8788 未动；日志 `tools/_docsqa_task23_media_routes_retest.log`）**。**11:17–11:19 优化与独立复评**：eagle-dev 对检测阶段加入有界线程池（默认 ≤16 线程，小 fixture 串行，`MEDIA_REPAIR_SCAN_THREADS` 覆盖，保留完整 Pillow 解码；不做 JPEG verify 快路径，避免漏检 7/120 损坏），报真实直接只读 **109.56s→22.25s（≈4.9×）**、checked/healthy=2228/2228、broken=0；`eagle_page.py` dry-run 客户端超时 120s→330s、真实修复 900s，fake UI 118 checks/0。**docs-qa 11:18 独立直接调用 `repair_images(dry_run=True)` → 24.21s、ok=true、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、items=[]（crawler 172 + profiles 2056），真实只读未写 data；11:19 独立复测 `unittest tools.test_media_repair tools.test_media_fixes` → 70 tests OK（20.277s），`tools/test_media_routes.py` → 310/310 PASS（exit 0）**（日志 `tools/_docsqa_task23_real_dryrun_after_perf.log`、`tools/_docsqa_task23_media_tests_after_perf.log`、`tools/_docsqa_task23_media_routes_after_perf.log`）。**（历史阶段，已被 11:38 最终重启取代；见顶部）Lead 11:21 核对、11:27 初步定稿（不重启）**：真实 8788 PID 21800 是 10:50 启动、尚未加载 22s 优化；**Lead 11:27 决定保留该在线进程、不重启 8788、不动用户桌面**（用户桌面 pythonw PID 35060 由 `app/desktop.py --port 8788` 于 11:18:42 启动）；在盘最终代码已含 22–24s 并发优化，用户完全退出后重新双击 exe（或先 stop.ps1 再启动）即可加载；docs-qa 未重启/未写真实 data，未写“已重启验证新 PID/新 dry-run 通过 8788”。旧 82/1 保留为 10:51 历史。Lead 11:08 真实只读实测：8788（PID 21800）`POST {"dry_run":true}` HTTP 200，**113.9s**，`checked=2228, healthy=2228, broken=0, would_repair=0, repaired=0, failed=0, items=[]`；真实修复未执行（详见 §10.7.1）。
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

### 10.7.1 交付前最后源码核对：分类筛选/编辑、DSH、代表作与 Eagle 路由复测（11:03–11:16；含 11:12 真实 DSH 最终结果与 G5 关闭口径）

> 本节是 docs-qa 11:03–11:10 的**源码/只读接口核对与局部测试复测**，不是新的 UI 动态审计。`docs/qt-requirements-audit.md`（new-features-qa 独占，docs-qa 不改）已于 11:56 更新为最终版（最终矩阵/审计见本节末尾）；原 10:57 报告 / 10:53 动态快照早于以下 11:01–11:05 的代码变更。docs-qa 对真实 8788 只做 GET；未写真实 `data/`/Eagle、未重启服务，也未触发/停止真实 DSH 或 repair。

- **列表主/二级分类筛选（源码 11:01:10；页面集成 10:58:45）**：`qt_app/widgets/category_filter.py` 新增 38,697B；`qt_app/pages/artists_page.py:24,173-175,473,548-549,554,622` 已实例化 `CategoryFilter`、连接 `categoryChanged`，使用 `set_artists(base)`、`filter_artists(base)`、`has_active_filters()`、`clear_filters()`。控件 docstring：主分类单选「全部 / 画师（canonical 插画师）/ 穿搭 / Coser / 游戏·资讯 / 未分类」；二级分类仅在主分类=画师时显示，按「内容题材 / 画风」分组，同组多选为 OR、跨组为 AND；未选细分时画师（含无二级标签）仍显示，选了细分才排除；切换主分类清空已选细分；计数基于侧栏收藏夹/搜索/平台过滤之后、分类过滤之前的集合；与收藏夹/搜索互不干扰。**动态 UI 交互、计数和边界尚未由 docs-qa 复跑。**
- **详情分类编辑（10:53 审计实见控件；源码 11:03–11:07 核对）**：`qt_app/widgets/artist_dialog.py` 左栏下半部「分类与标签」提供主分类下拉、内容题材/画风 chips、自定义、已保存二级分类显示；「保存分类」显式 PATCH `main_tag`/`sub_tags`，不改 `style_tags`；支持「放弃更改」「重试读取分类选项」，失败回滚；控件前缀 `dtTax*`（约 `artist_dialog.py:1698-1805,2161+`）。**保存/回滚/类别约束/960 布局动态尚未由 docs-qa 验收**；new-features-qa 10:53 只读审计记录了控件存在，并未执行写操作。
- **DSH 自动分类已接入 Qt（10:53 审计实见入口；源码 11:03–11:07 核对）**：`qt_app/widgets/classify_dialog.py`（42,725B，10:34:32）提供原生 `ClassifyDialog`；`artists_page.py:951,1095,1205` 为入口「DSH 自动分类 / DSH 自动分类（N）」、计数与打开逻辑。打开时只读 `/api/categories` 与 `/api/classify/status`，**不自动启动**；「开始自动分类」才 `POST /api/classify/run`，模式为 `unclassified`（主分类「未分类」）或 `missing_subtags`（仅主分类「画师」且尚无二级分类；`missing=0` 时不可选，运行中禁切换）；启动后轮询进度/当前画师并显示 batch/message；有「停止任务」「刷新状态」/重试；关闭窗口只停本地计时器、不取消后台，重新打开从 status 恢复。**真实 run 最终结果（Lead 11:12 通报；docs-qa 只读核对）**：`run_id=20261219-105540-4048e3`，state=**done**，171/171 已尝试，written=**74**，unclassified_kept=**97**，failed=0，conflicts=0，skipped=0，elapsed=884.4s，finished_at 11:10:24；随后真实 `/api/categories`：total 462、classified 365、unclassified 97、missing_subtags 0（with_subtags 365、no_subtags 97）。**97 位是 DSH 有意保留未分类**（简介/标签/代表图等信息不足，如“无简介、标签及代表图，信息不足”“仅有社交链接”），不是遗漏，不能写成“未分类清零”。11:03 只读中间态（running、processed 96/171、written 24）仅是历史，不应当前结果。docs-qa 未触发/写入/停止该真实 run；对话框按钮/进度/停止/恢复/错误/960 布局未由 docs-qa 动态验收。**DSH 刷新 bug 修复与复验**：`qt_app/pages/artists_page.py:1118` `_dsh_refresh_for_run` 因 `_closed` 属性在运行早期缺失触发 AttributeError；Lead 11:19:43 修为 `getattr(self, "_closed", False)`；app-ui 11:21:17 在 `__init__`（`:59`）设 `self._closed = False`、新增 `closeEvent`（`:975-981`，置 True 并停 `_dsh_timer`；`hideEvent` 不置 True 保证导航返回可用），py_compile 通过。**nfqa 11:23 真 Windows QPA 只读复验：0 Traceback / 0 AttributeError，done 二次静默刷新 `_load_data(silent=True)` 触发一次**；app-ui fake 专项（`app/screenshots/qt/subcats/dsh_done_refresh.log`）通过：running→done 后 `GET /api/artists` 1→2、按钮归「DSH 自动分类（0）」、完成 toast 一次，再连续两次 `_poll_dsh_status` 仍为 2、`callback_errors=[]`。docs-qa 未自跑该真桌面动态测试，仅核对 Lead/owner 证据。
- **代表作位置已改为左栏底部（源码 11:05:14）**：`artist_dialog.py` 当前 `left_reps_host`（objectName `dtLeftReps`）在 `_render_left` 中挂到 `left_body` 末尾，`_render_left_reps()` 生成缩略图网格，点击查看大图；原 `right_reps_host` 引用已移除，右栏当前以 `_build_right_content` 的爬虫目标/抓取状态/Eagle 关联 + stretch 结束。这回应了 10:53 审计的 G1（当时在右栏底部）；**最终视觉/位置/960 布局动态复跑由 Lead/owner 完成，docs-qa 仅源码核对**。
- **历史真实只读状态（11:03–11:04，动态；已被 11:38 最终重启取代，见顶部）**：8788 PID 21800（10:50 重启）；`/api/health` ok=true/version 1.0.0/service=画师档案库；`/api/stats.stats` 462 位 / 2056 件（pixiv 461 + xiaohongshu 1；last_updated 09:54:10）；`/api/categories` total 462 / unclassified 147 / classified 315 / with_subtags 315 / no_subtags 147 / missing_subtags 0；`/api/classify/status` running（见上）；`/api/following` 679 / new 218 / archived 461 / failed 99（updated 09:54:10）；`/api/crawler` 2 位 / 172 件（pixiv 172，running=false，started 10:38:14 / finished 10:38:17）；`/api/eagle/folders` total 860、linked_count 3、root `MXTHW8G7OPUXW`。全部 GET 只读；随后由用户/Lead 继续操作而变化，不写死。
- **Eagle 真实只读 HTTP 与路由复测**：Lead 11:08 通报真实 8788（PID 21800）`POST /api/eagle/repair-images {"dry_run":true}` HTTP 200、耗时 **113.9s**、`checked=2228 healthy=2228 broken=0 would_repair=0 repaired=0 failed=0 items=[]`；真实修复未执行（该 POST 由 Lead 发，docs-qa 仅记录）。eagle-dev 11:06 定位路由失败根因：task-23 后 `tools/test_media_routes.py` fixture 只复制 curated/imported JSON、未复制 images 树，2056 个预览指向不存在路径（若照搬旧 fixture：dry_run=true checked=2056/broken=2056/would_repair=912），`:622` 的 dry_run=false 会触发真实外网重下 912 张而超过 30s；旧 checked=4 断言失效；同时真实全量单线程 109.6s 需扫描优化。cate-backend 11:09 修复隔离 fixture（`strip_profile_previews` L375、清空隔离副本 `representative_works` L456，未放宽 timeout/未改生产），报 310/310。**docs-qa 11:10 独立复跑 `python -X utf8 tools/test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0（约 30s；日志 `tools/_docsqa_task23_media_routes_retest.log`；8806 已关闭、8788 未动）**。**11:17–11:19 优化后**：eagle-dev 报真实直接只读 109.56→22.25s、2228 healthy/0 broken、70 tests OK、路由 310/310、Qt fake 118 checks/0；**docs-qa 11:18 独立直接真实只读 dry-run 24.21s、2228 healthy、0 broken；11:19 独立复测 70 tests OK、路由 310/310 PASS**；在盘最终代码已含并发优化；真实 8788 在线仍为 PID 21800（11:18 前加载的旧扫描，未加载 11:10 优化；Lead 11:27 定稿不重启、保留用户桌面）；用户完全退出后重开 exe 即可加载；113.9s 为优化前历史，22–24s 为新代码直接只读实测，未写“已重启验证新 PID/新 dry-run 通过 8788”。旧 113.9s/82/1 保留为历史。
- **10:57 new-features-qa 审计口径（历史阶段；已被 11:57 最终报告取代，见下条）**：5 页 / 179 按钮 / 0 low / 12 disabled / 0 errors / 3 opened；通过 20 / 部分 5 / 未通过 1 / 进行中 3 / 未验证 4 / 不适用 1。10:53 快照时 G1 代表作位置未通过、G2/task-24 分类 tabs 等进行中、G6 已关闭；**11:01/11:05 之后的源码变化未包含在该报告**。以 `docs/qt-requirements-audit.md` 最新追记与 Lead 最终复跑为准；docs-qa 未改该报告。
- **new-features-qa 最终审计（报告 11:57 落盘；docs-qa 12:01–12:02 只读同步，未改该报告）**：`docs/qt-requirements-audit.md` 最终矩阵 **通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1**；最终全页审计 11:53:54 **5 页 / 185 按钮 / 0 low / 12 disabled / 0 errors / 3 opened**（`app/screenshots/qt/requirements-audit/final-ui/audit_artists.png` 实见分类条+DSH97）；G2 独立复测 **38/38**（11:46:28）、G1/G5 11:46:58 rc0（1440+960 代表作左栏无重复）；target client 37/37、backend 39/39；**G7 已关闭**（README/docs 已同步最终口径）；P2 未验证仅真实登录/真实写/真实采集/原生视频/2560与性能；G8 P3 旧 ID 由 eagle-dev 决策。报告证据目录 `app/screenshots/qt/requirements-audit/`（含 `final-ui/`）；原 10:57 报告/10:53 快照（5 页/179/通过20/部分5/未通过1/进行中3）仅为历史阶段。最终矩阵/审计以该报告为准，docs-qa 只做只读同步、不冒领对方测试数字。
- **11:27–11:30 初步交付口径（历史阶段；11:38 已最终重启、11:44 已修 G2，最新见本节末尾）**：① 性能：在盘最终代码已含 eagle-dev 11:10 并发优化（owner 22.25s、docs-qa 11:18 独立直接只读 24.21s，checked/healthy=2228/2228、broken=0；70 tests OK、路由 310/310、Qt fake UI 118 checks/0；113.9s/82/1 仅优化前历史）。**真实 8788 在线仍为 PID 21800（11:18 前加载的旧扫描），Lead 11:27 决定不重启、保留用户正在使用的桌面（pythonw PID 35060）**；在盘代码含优化，但未写“已重启验证新 PID/新 dry-run 通过 8788”；用户完全退出后重开 exe 即可加载。**交付时在线快照（11:24:23，只读）**：health ok/version 1.0.0/pid 21800；**462 位 / 2056 件**；categories total462 / classified365 / unclassified97 / with_subtags365 / no_subtags97 / missing_subtags0；DSH run `20261219-105540-4048e3` **done**（total171/processed171/written74/unclassified_kept97/failed0/skipped0/conflicts[]，10:55:40→11:10:24）；following **679 / new218 / archived461 / failed99**（updated 09:54:10）；Eagle total860 / linked3 / root `MXTHW8G7OPUXW`；数据随用户实时操作变化。② **最终测试（owner 执行，Lead 11:30 汇总）**：`test_qt_taxonomy.py` **270/270 PASS，exit 0**（links28 + detail111 + classify94 + page37；11:27:35，`tools/_task17_taxonomy_run11.log`；期间修了 classify 重开旧快照/取消后 fake status 同步/重试清旧轮询错误，并加连续两次终态轮询无 `_closed`/无回调异常断言）；`test_qt_artist_dialog.py` **287/287 PASS**（代表作左栏底部/960 窄栏/右栏无重复）；`test_qt_category_filter.py` **151 pass / 0 fail，rc=0**（11:26/11:30；日志 `app/screenshots/qt/subcats/test_qt_category_filter.log`；18 张截图 `app/screenshots/qt/subcats/`）；`qt_ui_audit.py --no-modals` **5 页 / 128 按钮 / low=0 / disabled=3 / errors=0**（app-ui 11:27，`app/screenshots/qt/audit/qt_ui_audit_run.log`、`qt_ui_audit.json`；真实 `audit_artists.png` 分类条「全部462 画师365 穿搭0 Coser0 游戏/资讯0 未分类97」）。**`_closed` 修复**：Lead 11:19:43 `getattr(self, "_closed", False)` + app-ui 11:21:17 `__init__` `_closed=False`/`closeEvent`；nfqa 11:23 真 Windows QPA 复验 0 Traceback/0 AttributeError、done 二次静默刷新 `_load_data(silent=True)` 触发一次；app-ui fake 专项 `dsh_done_refresh.log` 通过（before=1 after1=2 after2=2 toast_once=1 callback_errors=[]）。③ Git 私有仓库仅源码（Lead 11:21 核对 tracked 文件 130/132，之后新增 `tools/test_qt_category_filter.py` 与新改动由 Git 包含）；`data/`、`app/screenshots/`、`tools/_probe/`、`tools/_` 私有证据与日志不入库；④ 快照/定稿已写入 README §8 与本节；docs-qa 独立验证仅覆盖自身报告所列测试与只读核对，owner 测试数字如实归因。
- **关闭/返回口径（G5，Lead 11:12 澄清）**：用户 m13482/m14238 所指的是**详情抽屉右上 X 改为左上 `←退出/←返回画师列表`，且不随滚动消失**。Qt `qt_app/widgets/artist_dialog.py` 的 `dtTopBar` 固定在左上显示「← 返回画师列表」（点击返回画师列表、Esc/关闭详情）；主窗口使用系统标题栏右上角关闭按钮，**不要求主窗口 frameless**。旧网页抽屉“右上 X”不适用于 Qt。
- **源码仓库范围（Lead 11:12）**：GitHub 私有仓库仅含源码；`data/`、`app/screenshots/`、`tools/_probe/`、`tools/_` 私有证据与日志不随仓库，本地验收证据保留在对应路径。
- **文档同步范围**：`README.md` 顶部更新/最新源码核对/DSH 最终结果/仓库说明、§4.1 三栏+分类筛选+DSH+G5、§4.6 限制、§6 API、§9 审计与缺口已同步；`docs/qt-verification.md` 顶部、§8、§10.3.1、本节、§11.5；`docs/media-repair.md` 已同步路由复测 310/310、优化后真实直接只读 24.21s（docs-qa 独立）、70 tests OK、310/310 与 Qt 超时更新；最终 11:31 定稿同步：README 顶部最终交付状态/§4.1/§8 在线快照/§10 测试与截图/§11 限制、本文顶部/§1/§8/§10.3.1/§10.7.1、docs/media-repair.md 顶部与 §1.1 均改为“不重启 8788、在线 PID 21800、在盘代码含优化、22–24s 新代码实测、113.9s 历史”；owner 最终套件数字已写入。未改功能代码、new-features-qa 报告、真实 data/Eagle。
- **最终重启、G2 与最终测试（Lead 11:42–11:49；docs-qa 11:43 只读核对、11:52–11:56 落盘）**：11:38:46 Lead 完成最终重启，真实 8788 当时为 **PID 3036**（14:18:58 已重启为 PID 46964）；health ok（当时 462 位/2056 件）；Lead 11:39:41 只读 `POST /api/eagle/repair-images {"dry_run":true}` → **HTTP 200、32.58s**，checked/healthy 2228/2228、broken/would_repair/repaired/failed 0、items=[]（`data/logs/server_final_dryrun.json`），并发优化已在最终重启后生效。11:42:06 `画师收集器.exe` 启动新 Qt 窗口（当时 pythonw PID 14348，desktop.log reuse backend pid=3036）；用户已于 11:46:05 正常关闭该窗口（rc=0）；最终窗口 PID 以 Lead 交付说明为准。**G2 修复**：`qt_app/pages/artists_page.py` 11:44:06 `_apply_dsh_snapshot`（:1167–1169）修正首次打开已完成 run 的误 toast/静默刷新；`tools/test_qt_dsh_page_poll.py` PASS（`app/screenshots/qt/subcats/dsh_fresh_page.log`）；Lead 11:47:33 只读重拍 `app/screenshots/qt/taxonomy/artists_page_real_1440.png` 已无底部绿色误报 toast，MUTATIONS []、ERRORS 0。最终测试在最终代码复跑：`test_qt_taxonomy.py` **270/270**（links28+detail111+classify94+page37；`tools/_task17_final_taxonomy.log` 11:47 更新，exit 0）、`test_qt_artist_dialog.py` **287/287**（`tools/_task17_final_artist_dialog.log` 11:39:57/11:40:03）、`test_qt_category_filter.py` **151 pass/0 fail**（1.42s；`app/screenshots/qt/subcats/test_qt_category_filter.log`）。**文档定稿（11:54–11:56）**：README 顶部更新为 11:54、最终交付状态整段重写（PID3036/32.58s/G2/最终测试）、§8 新增交付时在线快照并把 11:24/PID21800 标为重启前历史、加架构文档索引与 `docs/architecture.md` 解释、停止脚本路径校正为根 `stop.ps1`；新增 `docs/architecture.md`（202 行/12,424 字符，链接自检无坏链）；docs/media-repair.md §1.1 顶部/定稿/边界/路由现状同步为最终重启后口径；README 已记录 `docs/architecture.md` 与 `tools/test_qt_category_filter.py`、`tools/test_qt_dsh_page_poll.py`，Git 跟踪以 `git ls-files`=132+新增文件为准。**旧 11:24 快照、PID 21800/35060 与“未重启验证”仅是重启前历史；后续状态以 Lead 交付说明和实时 API 为准。**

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
- **文档更新范围**：README 顶部/新增「交付后数据安全补丁（2026-12-19 10:00 前后）」小节、§10 命令/最新复核项、§11 边界；本文顶部/§1/§8/§9/§10.7/§11。没有改 `docs/qt-requirements-audit.md`（new-features-qa 所有），没有修改功能代码或真实 data/Eagle。后续通知中，真实视频已并入 §10.4.1，Eagle 修复覆盖已并入 §10.3.1；Qt 分类筛选/编辑、DSH、代表作已按 11:01–11:05 最新源码在 §10.7.1 校准（README 旧“Qt 不提供分类/DSH”限制已更新；new-features-qa 10:57 报告/10:53 快照早于这些变更，动态边界见 §10.7.1）；Eagle 路由 fixture 复测 310/310 与真实只读 dry-run 113.9s 见 §10.7.1。


## 12. 12:10 新一轮（用户 10 项体验补齐 + 单窗口内嵌）— QA 终版通过（2026-12-19 14:45；§12.1–§12.6 为 14:25 阶段记录）（上一轮，14:55 终版；历史，最新见 §13）

> **上一轮终版结论（14:55 同步；历史，当前见顶部与 §13）**：QA 14:45:10 `data/logs/_nfqa_qt_round26.json` **95/95 PASS**（0 fail/errors/flash、29 张 1440×900），隔离 17/17（`_nfqa_qt_round26_backend_iso.json`）、owner core 27/27（`_nfqa_qt_verify_owner_real.log`）、真实 data guard 前后 SHA 未变；详见 §12.7 与 [`qt-requirements-audit.md`](qt-requirements-audit.md) §13。**以下为 14:25 阶段文字（历史）**：当时报告尚在编写、未终验；其中“待 QA/尚未落盘/不写全项已验收”的时点用语已被本终版结论取代，不再作为当前状态。
>
> 状态（14:25 阶段文字，历史）：**docs-qa 收尾阶段记录**。Lead 14:20–14:23 定稿：**8788 已于 14:18:58 重启为 PID 46964**，新版 Qt **PID 46052（14:21:07）**，用户仍在使用；new-features-qa（task-31）正在用重启后的真实服务重跑最终独立 N01–N10 全量矩阵（截至 14:25 报告尚未落盘，预计 15:00 前）。owner 证据：cate-frontend（task-26）14:19 收尾——新轮 **205 PASS / 0 FAIL**、旧 artist_dialog **287/287**、旧 taxonomy **270/270**、真实只读 smoke **47/0（0 mutations、28 GET）**；viewer-dev、app-ui、crawl-media 已给最终口径；cate-backend 14:08 追加 PATCH manual 标记/ArtStation 修复（Lead 口径 10 tests OK；日志线索 18 OK/8 OK），**待 QA 复测确认**；crawl-media 已修 ArtStation 两解析器；Lead 14:23 还在复跑最终套件（`data/logs/_lead_final_*.log`）。最终结论以 new-features-qa 的 [`docs/qt-requirements-audit.md`](qt-requirements-audit.md) 终版矩阵、完整 `tools/verify_new_round_qt.py` 报告与 QA 最终真机/写路径结果为准；本节只记录截至 14:25 可核对 owner/Lead/docs-qa 证据，不把 owner 测试或“部分项 27/27”写成全项验收通过。
>
> 上一轮（09:00–12:05、task-12/22）的只读/重启/数据合规/DSH/Eagle 记录见 §1–§11；README 顶部“12:10 新一轮”表是本节摘要。docs-qa 本轮只读访问 health/stats/categories/folders/eagle/folders/following/crawler/status/crawler-auth/classify/status，不写真实 data/Eagle，不触发真实分类、抓取、修复或文件夹写操作。**14:18:58 真实后端已重启为 PID 46964、新版 Qt 为 PID 46052（14:21:07）；docs-qa 14:20:45–14:21:29 只读快照列于 §12.2.1。上述“待终版”为 14:25 阶段记录；14:45:10 QA 终版 95/95 已落盘，当时结论见 §12.7；当前结论见顶部与 §13。**

### 12.1 范围与状态（14:25 阶段记录；**终版 95/95 结论见 §12.7**）

> 注：下表“当前实现/当前状态”及行内“待 QA/待终版”等均为 **14:25 阶段历史**；终版 95/95、未单列项与真实写边界以 §12.7 与 [qt-requirements-audit.md](qt-requirements-audit.md) §13 为准。

| 编号/用户要求 | 14:25 阶段实现/口径（仅已核对落盘源码或最终 owner 口径；历史） | docs-qa 独立证据 / 14:25 阶段状态（历史；以 §12.7 终版为准） |
| --- | --- | --- |
| A 单窗口 overlay 栈 | `qt_app/shell.py`（12:53:43）`open_embedded`/`overlayHost` 逻辑栈；详情/查看器 `fill=True`，分类 `fill=False` 居中；`_closed` 防迟到回调。app-ui 13:21 最终：真实 MainWindow 只读打开 DSH 分类，720×620 `parent=overlayHost`、`isWindow=False`/`isModal=False`、栈长度 1、无新增顶层；Esc 清 `_dsh_dialog`/栈 0/host 隐藏/仍回档案页，再次打开和再 Esc 正常；独立 `exec_()` 兼容保留。 | Lead 的真主窗全栈最终 QA 结果仍待矩阵；app-ui 分类内嵌实测见下；docs-qa 未独立做真机全栈/所有弹层。 |
| B 查看器可见上一张/下一张 | `qt_app/widgets/image_viewer.py`（12:51:19）`ImageViewerDialog(shell, items, index=0, embedded=False, parent=None)`；`viewerPrev`/`viewerNext` 在底部「鸟瞰图」caption 行最右，`‹ 上一张`/`下一张 ›`，34px 高、最小宽 92px、不遮图/关闭钮；首项 prev 禁用、末项 next 禁用、单项/空两者禁用、不回绕；禁用后焦点回媒体区；embedded `hide()` 不销毁（只 ×/Esc/`close_viewer` 等幂等 `_shutdown` 才发 `closed` 一次）；`exec_()` 在 embedded 抛 RuntimeError 兼容旧调用。 | docs-qa 13:10:57 独立 `QT_QPA_PLATFORM=offscreen python -X utf8 tools/test_qt_image_viewer_embed.py` → **61/61 PASS, errors=0, rc=0**（`tools/_docsqa_task27_viewer_embed.log`；结果 `tools/_probe/qt_viewer/embed/results.json`）。owner 旧静态 59/59、旧视频 22/22（真 Windows QPA）、真 MainWindow 集成 offscreen/windows 各 12/12；截图 `app/screenshots/qt/viewer_embedded_1440.png`（299,965B，sha256 `a797c3c423…`，13:15:36 重拍）、`viewer_embedded_960.png`（396,613B，sha256 `ccf990546e…`，13:15:38；FakeShell overlay host，960 非整窗）。完整 `tools/_probe/qt_viewer/round27/report.md`。**真整窗观感/完整矩阵仍待 QA**。 |
| C 详情逐平台抓取 | `artist_dialog._start_platform_crawl(platform)` 调 `POST /api/crawler {artist_id,targets,platform,sync_eagle:true}`，仅把该平台目标交后端，保留其它平台已保存/编辑目标；点位只在该平台有目标时可用。 | **cate-frontend 14:05 新轮证据**：`tools/test_qt_artist_dialog_new_round.py` **205 PASS / 0 FAIL**（owner 首跑 14:05:41，`tools/_task26_new_round.log`；`test-result.json` 现为 Lead 14:23:58 最终复跑覆盖；16 张截图，offscreen + FakeAPI）覆盖只发所选平台/保留其它平台 target/忙态/错误 toast；ArtStation `/artists`→空、`/artists/<handle>`→handle 回归在 `run_targets` 中。旧 artist_dialog **287/287**、旧 taxonomy **270/270**（14:06）；真实只读 smoke **47/0、0 mutations、28 reads**（14:16）。逐平台真实写路径未执行，**待 QA 最终矩阵**。 |
| D 详情 Eagle 关联夹搜索 | 旧超长 `QComboBox` 换带搜索框的匹配选择器（名称/路径/已关联画师），保留刷新/保存/解除/dirty 语义。 | **cate-frontend 14:05 新轮证据**：同轮 205/0 覆盖 FakeAPI 861 夹、搜索/无匹配/键盘选择/保存/解除/dirty/失败回滚；真实只读 smoke 47/0 实际加载 Eagle 夹（root skipped、≥800 selectable）、搜索「场景」、选择不改当前值，**0 mutations**。截图 `app/screenshots/qt/new-round/new_round_eagle_*.png`、`app/screenshots/qt/task26-real/task26_real_eagle_*.png`。未真实写 Eagle，**待 QA 最终**。 |
| E 详情分类单一自由标签集合 | 去掉内容题材/画风分组，保留主分类下拉与单一可自定义 `sub_tags` 集合（≤10 个、每个 ≤16 字）；`style_tags` 独立；保存只 PATCH `sub_tags`（手动保存主分类时 `main_tag` 按接口语义）。 | 前端 **cate-frontend 14:05 新轮证据**：同轮 205/0 覆盖单一「细分标签」集合、自定义标签、只 PATCH `sub_tags`、`style_tags` 不变、错误 toast、非插画师 960/1440；旧 taxonomy 270/270；真实只读 smoke 由真实 categories 驱动、**0 PATCH**。后端 **cate-backend 13:28 收尾 + 14:08 追加**：手动保护口径见 F；14:08 PATCH manual 标记与 ArtStation 修复（Lead 口径 10 tests OK、folders 389/0），新增只读日志 `data/logs/test_dsh_classify_manual_lock.log` 18 OK（35.687s）、`test_curated_lock_manual_lock.log` 8 OK（2.715s，13:56），docs-qa 未独立复跑。QA 14:14 指出的「手动主分类保存 PATCH 后 `classified_by` 清空/被算未分类或 DSH 重算」疑点，Lead 14:08 称已修，**待 QA 最终复测确认，不提前写关闭**。 |
| F 手动分类优先于 DSH 保护 | cate-backend 13:28 最终：`test_new_round_backend.py`（591 行，13:25:02 落盘）8 项全绿——`DshManualProtectionTests` 4 项（unclassified/missing_subtags/ids 手动优先、union merge `manual_locked`/`concurrent_change`）+ `ApiContractTests` 4 项；`test_dsh_classify.py` 18 项全绿。保护口径：`classified_by=manual/user`、无来源非空 tags、无来源非“未分类” main、dsh 改 main/加自定义/缺 classification、未知来源 → `manual_skipped`；`classification` dict 本身不算人工（legacy 可重跑）；`missing_subtags` 只补人工空 tags。已知盲区：在 dsh 记录上把原内置标签整组替换为另一套内置标签无法与人工区分（产品层待确认；前端手动编辑后可清除/改写 dsh 来源）。cate-backend 声明 `server.py`/`categories.py` 未改。 | docs-qa 13:29 独立 `python -X utf8 tools/test_new_round_backend.py -v` → **Ran 8 tests in 17.833s, OK, rc=0**（`tools/_docsqa_task30_backend.log`）；13:30 独立 `tools/test_dsh_classify.py -v` → **Ran 18 tests in 35.685s, OK, rc=0**（`tools/_docsqa_task30_dsh_classify.log`）。均隔离 temp + 8813–8825，真实 data 未写。整个 10 项真机矩阵仍待 QA 最终签字。 |
| G Pixiv 导入画师 ID 自动填 | 详情加载时仅当目标为空，由 `pixiv_<digits>`/`pixiv_id` 推数字 ID；不覆盖已有/用户清空。 | **cate-frontend 14:05 新轮证据**：同轮 205/0 覆盖自动填、已有非空不覆盖、已有值不标 dirty、用户清空后可再填、非 Pixiv 不填；真实只读 smoke 目标显示 `126793148`、**0 mutations**；旧 artist_dialog 287/287。**待 QA 最终。** |
| H 已爬取筛选 | `category_filter.py:110` `is_crawled_artist(a)` 当且仅当 `int(a.get("crawler_count") or 0) > 0`；仅有 `crawler_active`/`crawler_targets`/`crawler_work_count`/`crawler_state` 不算。app-ui 最终 UI：筛选条右端 `已爬取 N` 初始禁用（基础集无命中时），点击启用；`is-active`、`aria-pressed=true`、可访问名「已爬取筛选，已启用，2 位画师」；摘要追加「已爬取 · 1 项」，计数「共 462 位 · 当前显示 2 位」；再点/清空恢复；与主分类、二级分类、文件夹侧栏、搜索、平台交集 AND；空结果有筛选空态可清除；`set_artists` 重算按钮数字。 | `tools/test_qt_category_filter.py`（13:06:45）：owner 13:21 最终 **238/0**；docs-qa 13:16:32 独立复跑 **pass=238 / fail=0，elapsed 1.72s，rc=0**（`tools/_docsqa_task28_category_filter.log`）。真实 8788 只读（约 13:19）：462 位中仅 Po2y（`pixiv_126793148`, 18 件）与 可乐米mi（`pixiv_22334948`, 154 件）命中=2；截图 `app/screenshots/qt/task28/task28_real_artists_1440.png`、`task28_real_crawled_on_1440.png`。旧“有目标/有作品/成功记录”口径作废。最终矩阵仍待 QA。 |
| I 侧栏 Eagle 式子文件夹创建 | `folder_rail.py`（12:51:02）+ `artists_page.py`（12:54:20）；`MAX_FOLDER_DEPTH=3`（后端 root depth=1，UI 显示深度=后端 depth−1）。根级（第 1 层）「＋」在侧栏「浏览」标题右端；可建下级的第 1、2 层行右侧有 22×22「＋」（常态/悬停可见，不藏 hover）；第 3 层最深无 ＋、后端也 400。新建成功后父级自动展开并显示新夹（列表/grid 更新）；**未实现自动选中或滚动到新夹**（任务未要求），右键新建/重命名/删除/拖拽/移出保留。 | `tools/test_qt_folder_tree_new_round.py`（12:59:46）：owner 13:21 最终 **45/0**（rail 25 + artists page 20）；docs-qa 13:00 独立复跑 **45 pass / 0 fail，rc=0**（`tools/_docsqa_task28_folder_tree.log`）。截图 `app/screenshots/qt/task28/folder_rail_child_add_buttons.png`、`folder_rail_after_create.png`、`artists_page_folder_add_1440.png`（13:20:36 重拍）。真实只读 462 位/2 已爬取命中来自 app-ui；真实 create/rename/delete 未点。 |
| J Pixiv 多图帖抓全 | `app/crawler.py`（12:59:17）：`_pixiv_detail` 读 `pageCount`（上限 200）逐页候选；多页 `key=pixiv_<id>_p<0基>`、`work_id=<id>_p<页码>`、`media_index` 1 基；单页仍旧键；逐页并发下载，单页失败只记错误并 `partial=True`，cleanup 保留全部 works 引用；`safe_mode=True` 整帖排除 R18，`limit` 按插帖数（多图帖不拆成多个名额）；ugoira zip 不展开。 | crawl-media 13:01 定稿；docs-qa 13:00 独立 `tools/test_pixiv_multiimage.py` → **18 OK**（`tools/_docsqa_task29_pixiv_multiimage.log`）；全量渲染 mock 45/45 属 owner 证据；**未真实登录 Pixiv 冒烟**，真实多图抓取未验证。详见 `docs/architecture.md` §9.2。 |
| K 后端合同回归 | cate-backend 13:28 最终：ApiError JSON `{ok:false,error:"<code>",message:"<中文>"}`；PUT 返回 501 HTML（server 仅实现 GET/POST/PATCH/DELETE）。逐平台抓取：`POST /api/crawler` 带 `platform` 时按该平台 source count 判 entry；count=0 且无 errors → `status:"empty"`（如“未找到 Pixiv 作品”）；全队列无作品也 `empty` 而非 error；`only_platform` 的 count 仍是作品总数；手动 `/api/crawler/run` 支持 `{artist_id,platform,sync_eagle:false}`。`eagle-folder` 的 `[]` 请求体实际返回 400 `invalid_json`（不是 invalid_body）；`folder_id:""` 本地解绑不触网；`folder_id` 非 str/null → `invalid_folder_id`；删除正在抓取的画师 409 `crawler_busy`。 | docs-qa 13:29–13:30 独立：`test_new_round_backend.py -v` **8/8 OK（17.833s）**、`test_dsh_classify.py -v` **18/18 OK（35.685s）**，日志 `tools/_docsqa_task30_backend.log`、`tools/_docsqa_task30_dsh_classify.log`；cate-backend 自己复跑同为 8 tests 17.952s OK / 18 tests 35.426s OK。真实 data 前后哈希一致由 owner 测试断言；没有真实 DSH/外网/真实 Eagle 写。**其他 10 项真机合同仍待 QA 最终矩阵**。 |
| L 回归与旧 Web 对照 | 旧 web `app/static/app.js` 仅历史参考，不加载；旧 Web 行为参考见 `docs/legacy-web/README.md` 与 `docs/manual-test.md` L；本轮落点见本文 §12.1。 | 旧 `verify_new_requirements.py` 204/204、`verify_following.py` 1218/1218 等绑定老 Qt/web 旧界面与旧数据，**不能**用于本轮真实验收；本轮以新 QA 报告为准。 |


> **14:18:58 重启后的最终运行态与边界**：Lead 14:20–14:23 定稿：后端 **PID 46964**，新版 Qt **PID 46052（14:21:07）**，旧 42396 已关闭；用户仍在使用（live desktop `app/screenshots/qt/final/desktop_live_1422.png`，4 列/侧栏 5 根/关注 218/爬虫 2 为 14:21 时点动态值）。QA 正在用 PID 46964 重跑最终 N01–N10 全量矩阵（包含 ArtStation `/artists/zoe`、manual 保护、逐平台、多图；预计 15:00 前落盘）。因此 A/C/D/E/G 及 F 的 PATCH manual 复测、「真实写路径」审计仍以 QA 终版为准；owner 205/0、旧 287/270、smoke 47/0、cate-backend 10 tests/389 夹具等是阶段证据，不替代终版矩阵。已知限制：真实 Eagle 860 夹中旧绑定 `MXQEVO0194MDQ` 不在列表 → UI fallback；真实保存/回滚写路径审计按部分/未验证记录；Pixiv 多图/逐平台抓取无 docs-qa 真实登录冒烟。

### 12.2 docs-qa 本轮独立实际运行（只隔离/只读；不是最终 QA 全量）

环境：Windows + Git Bash，`QT_QPA_PLATFORM=offscreen`，`python -X utf8`。命令 cwd 为仓库根；日志均写 `tools/_docsqa_*.log`。所有均为该时点版本，后续源码可能再变。

| 时间 | 命令 | 结果 | 证据 |
| --- | --- | --- | --- |
| 13:00 | `tools/test_qt_folder_tree_new_round.py` | 45 pass / 0 fail，rc=0 | `tools/_docsqa_task28_folder_tree.log` |
| 13:00 | `tools/test_pixiv_multiimage.py` | 18 OK | `tools/_docsqa_task29_pixiv_multiimage.log` |
| 13:10:57 | `tools/test_qt_image_viewer_embed.py` | `SUMMARY passed=61/61 errors=0`，rc=0 | `tools/_docsqa_task27_viewer_embed.log`；`tools/_probe/qt_viewer/embed/results.json` |
| 13:11 | `tools/test_qt_classify_embed.py` | 41 pass / 0 fail，rc=0（日志 1 处 `RuntimeError: overlay host not initialized` 是测试 #39 明确断言的预期失败分支，随后 PASS 39–41） | `tools/_docsqa_task28_classify_embed.log` |
| 13:16:32 | `tools/test_qt_category_filter.py` | 238 pass / 0 fail，1.72s，rc=0 | `tools/_docsqa_task28_category_filter.log` |
| 13:29 | `tools/test_new_round_backend.py -v` | 8 tests OK（17.833s），rc=0；含 DSH 保护 4 + API 合同 4，隔离 temp/8813–8825，真实 data 哈希断言一致 | `tools/_docsqa_task30_backend.log` |
| 13:30 | `tools/test_dsh_classify.py -v` | 18 tests OK（35.685s），rc=0；隔离 temp，不调用真实 DSH | `tools/_docsqa_task30_dsh_classify.log` |

未由 docs-qa 独立运行：cate-frontend 新轮 `test_qt_artist_dialog_new_round.py`（owner 14:05:41 **205/0** 见 `tools/_task26_new_round.log`；**当前 `test-result.json` 为 Lead 14:23:58 最终复跑 205/0**；16 张截图）、旧 artist_dialog 287/287、旧 taxonomy 270/270、真实只读 smoke 47/0、Lead/cate-backend 14:08 新增的 10 tests manual 标记/ArtStation 修复与 manual_lock 日志，以及完整 `tools/verify_new_round_qt.py` 全矩阵；这些是 owner/Lead 阶段证据，需由 QA 最终结果核对，不能用本文阶段记录代替。此前 QA 13:06 的 `app/screenshots/qt/new-round/verify.json` 是 `total 27 / pass 27 / fail 0 / errors 0 / screens 15` 的**部分项历史快照**（N01 13/13、N03 8/8、N06 6/6），不能写成“10 项全过”；最终 QA 报告路径与结果以 QA 14:14 后的落盘消息为准（截至 14:25 尚未落盘，new-features-qa 正在用 PID 46964 跑 `tools/_nfqa_qt_round26.stdout.log`；此前过程中的失败断点不当作终版结论）。

#### 12.2.1 14:18:58 重启后 docs-qa 只读快照（14:20:45–14:21:29；全部 GET，未写真实 data/Eagle）

| 项目 | 只读结果（时点快照，用户仍在使用；不作为固定断言） |
| --- | --- |
| runtime | `/api/health`：`ok=true`、`version=1.0.0`、**`pid=46964`**、`data.artists=462`、`generated_at=2026-12-19 12:12:45`、scheduler alive；Lead：14:18:58 重启后端，14:21:07 新版 Qt **PID 46052**（`desktop.log reuse backend pid=46964`，旧 42396 已关闭）。 |
| 规模 | `/api/stats.stats`：`artists=462`、`total_artists=462`、platforms `{pixiv:461, xiaohongshu:1}`、`total_works=2128`、`last_updated=12:12:45`、unread 0。 |
| 分类/DSH | `/api/categories`：`total_artists=462`、`classified=365`、`unclassified=97`、`main_unclassified=97`、`with_subtags=365`、`no_subtags=97`、`missing_subtags=0`；`/api/classify/status`：state `done`、run `20261219-105540-4048e3`、total 171 / processed 171 / written 74 / failed 0 / skipped 0、started 10:55:40 / finished 11:10:24（`kept` 字段 API 为 null；97 为 kept 结果口径，详见上文）。 |
| 关注/爬虫 | `/api/following`：updated `12:14:30`，total 679 / new 218 / archived 461 / failed 87；`/api/crawler/status`：running=false，2 位（`pixiv_22334948` 154 件、`pixiv_126793148` 18 件）共 172 件；`/api/crawler-auth`：Pixiv/Twitter 已配置、Weibo 未配置（13:xx 登录状态）。 |
| 文件夹/Eagle | `/api/folders`：5 个（画师、穿搭、Coser、游戏/资讯、萝莉）；`/api/eagle/folders`：total 860 / linked_count 3 / root `MXTHW8G7OPUXW`、root_exists true、root_name 画师收集器。 |
| 运行态视觉证据 | Lead 14:21 `app/screenshots/qt/final/desktop_live_1422.png`（用户仍在使用；4 列 / 侧栏 5 根 / 顶部关注 218 / 爬虫 2 / DSH 97；这些是 14:21 的实时显示，不作为固定计数）。docs-qa 只读 API，未发写请求。 |

### 12.3 owner 最终/阶段性证据与截图（14:25 阶段汇编，历史；终版见 §12.7）

- **viewer-dev（m04905）**：`ImageViewerDialog` 源/测试/截图见 §12.1 B；owner 独立运行：embed 61/61 errors=0（13:00）、旧静态 59/59 errors=0、旧视频 22/22 errors=0（真 Windows QPA 13:04:11，`tools/_probe/qt_viewer/round27/video.log`，stderr 为预期 DirectShow 提示）、真 MainWindow 集成 offscreen/windows 各 12/12 errors=0（13:07，`tools/_probe/qt_viewer/round27/shell_integration_*.log` 与 `shell_integration_results_*.json`；8788 只读）。截图 13:15 重拍后实际大小与 hash 以 §12.1 为准；旧 13:11 消息中的 317,513B/413,530B 被 13:15 版本取代，不引用旧值。
- **app-ui（m04978，13:21 收尾）**：最终文件 `category_filter.py` 12:40:17、`folder_rail.py` 12:51:02、`artists_page.py` 12:54:20、`test_qt_category_filter.py` 13:06:45、`test_qt_classify_embed.py` 12:51:55、`test_qt_folder_tree_new_round.py` 12:59:46；`py_compile` 三源码均 OK。最终测试：category_filter 238/0、folder_tree 45/0、classify_embed 41/0；联动回归 artist_dialog 287、taxonomy 270、dsh_page_poll PASS、image_viewer_embed 61/61、eagle_repair_fake 118/0（owner 口径，未全部由 docs-qa 复跑）。真实只读：新后端 PID 3036，查询 health/artists/categories/classify/status；未运行分类、未写 data/Eagle；旧 manual 的“有目标/有作品/成功记录”口径与“0/1/2级”层级描述由 §12.1 替换。截图路径见 §12.1 H/I 与 `app/screenshots/qt/task28/task28_real_dsh_embedded_1440.png`、`task28_real_after_dsh_closed_1440.png`；另 `app/screenshots/qt/task28/task28_real_artists_1440.png`、`task28_real_crawled_on_1440.png`。
- **crawl-media（m04846，13:01 最终口径）**：`test_pixiv_multiimage.py` 18 OK（docs-qa 13:00 独立复跑 18 OK）；全量渲染 mock 45/45（owner 证据）；旧单图复用/清理/limit/safe_mode 规则见 §12.1 J 与 `docs/architecture.md` §9.2；未真实登录抓取。
- **cate-backend（m05037，13:28 收尾；14:08 追加见下）**：`tools/test_new_round_backend.py` 8 项 OK、`tools/test_dsh_classify.py` 18 项 OK；13:28 口径 `server.py`/`categories.py` 未改，docs-qa 独立复跑 8/8、18/18（见 §12.2）；接口/保护口径与已知盲区见 §12.1 F/K。`test_new_round_backend.py` 自述全部隔离 temp + 8813–8825、不写真实 data/不调用真实 DSH/不访问真实爬虫/Eagle API；docs-qa 日志 `tools/_docsqa_task30_backend.log`、`tools/_docsqa_task30_dsh_classify.log`。
- **cate-frontend（task-26，14:19 收尾最终证据）**：新轮 `QT_QPA_PLATFORM=offscreen PYTHONUNBUFFERED=1 python -X utf8 tools/test_qt_artist_dialog_new_round.py` → **205 PASS / 0 FAIL，EXIT=0**（14:05:46；`tools/_task26_new_round.log`；`app/screenshots/qt/new-round/test-result.json` **已被 Lead 14:23:58 最终复跑覆盖，现 `finished_at=2026-12-19T14:23:58` / passed 205 / failed 0**；16 张 `new_round_*.png`）；旧 `tools/test_qt_artist_dialog.py` **287 PASS**、旧 `tools/test_qt_taxonomy.py` **270 PASS**，EXIT=0，14:06（`tools/_task26_old_artist_dialog.log`、`tools/_task26_old_taxonomy.log`）；真实 8788 只读（Windows QPA 真实字体）`python -X utf8 tools/verify_task26_real.py` → **47 PASS / 0 FAIL / 0 mutations / 28 GET reads，EXIT=0**（14:16:02；`tools/_task26_real.log`、`app/screenshots/qt/task26-real/result.json`、6 张 `task26_real_{detail_1440,reps_1440,reps_960,detail_960,eagle_search_1440,eagle_popup_1440}.png`；对象 `pixiv_126793148`=Po2y，smoke 前后 GET 对比字段不变）。ArtStation `/artists/<handle>` 回归在 205 项内：`/artists/zoe`→`zoe`、`/artists`→空，另有 `/zoe`、`/users/zoe` 与 Pixiv/Twitter host 白名单用例。无 `--no-...` 开关；14:02 `qasciikey.cpp ASSERT` 只是测试向 Qt 键盘喂中文（改用 `setText("场景")` 后消失），非产品崩溃。
  - 真实只读 smoke 的非阻塞边界：真实 Eagle 列表缺当前绑定 ID `MXQEVO0194MDQ` 时 picker 走 fallback 行；真实 smoke 临时放宽窗口最小宽到 960 做紧凑验证；均未写真实数据。
- **cate-backend 14:08 追加（Lead 口径，待 QA 复测）**：PATCH manual 标记 + ArtStation 后端修复，**10 tests OK**、folders **389/0**；13:56 只读日志 `data/logs/test_dsh_classify_manual_lock.log` **18 OK（35.687s）**、`data/logs/test_curated_lock_manual_lock.log` **8 OK（2.715s）**。docs-qa 未独立复跑，不代替 QA 结论。
- **Lead 14:20–14:23 最终运行态与最终套件（docs-qa 14:26–14:27 只读核对日志尾部）**：**14:18:58 后端重启 PID 46964；14:21:07 新版 Qt PID 46052**（旧 42396 已关闭）；14:21 live desktop `app/screenshots/qt/final/desktop_live_1422.png`。Lead 最终套件日志（`data/logs/`）：`_lead_final_new_round_qt.log` 14:23:58 → `ALL NEW-ROUND ARTIST DIALOG CHECKS PASSED: 205`；`_lead_final_new_round_backend.log` 14:23:30 → `Ran 13 tests in 19.254s ... OK`（含 PATCH manual protection 与 ArtStation prefix）；`_lead_final_test_qt_category_filter.log` 14:24:24 → `RESULT pass=238 fail=0 / elapsed=1.75s rc=0`；`_lead_final_test_qt_taxonomy.log` 14:24:22 → `ALL QT TAXONOMY / DSH CHECKS PASSED: 270`；`_lead_final_test_qt_artist_dialog.log` 14:24:17 → `ALL QT ARTIST DIALOG MOCK CHECKS PASSED: 287`。以上为 Lead 日志证据，docs-qa 未独立复跑，**仍不等同 new-features-qa 独立 N01–N10 终版矩阵**。new-features-qa 14:27:23 的 `data/logs/_nfqa_qt_round26.stdout.log` 正在运行（过程中出现个别失败断言，脚本/结果尚未定稿；不写成终版通过或失败，等待 QA 报告）。
- **new-features-qa 14:14 阶段同步（非最终矩阵）**：独立 N01–N10 脚本正在落盘/跑真机（只读 8788 + Fake 写回，不改真实 data）；已确认自由标签单输入框、DSH 完成轮询 `_closed` 真机无异常、G2 类目筛选、G5 返回按钮、Eagle 只读 860 项与隔离绑定/解绑通过；当时 8788 PID 3036 仍为旧后端，Qt 侧 ArtStation `/artists/zoe` 真机已验证。报告预计 15:00 前落盘，最终矩阵以该报告为准。
- **new-features-qa 13:06 部分快照**：`app/screenshots/qt/new-round/verify_real.log`、`verify.json`、`matrix.md`。27/27 仅 N01/N03/N06 已落盘项（13:06:33）；截图 15 张含 `n01_detail_embedded_wide_1440.png`、`n01_viewer_embedded_wide_1440.png`、`n01_after_all_closed_main_1440.png`、`n03_first_slide_1440.png`、`n03_second_slide_1440.png`、`n03_last_slide_1440.png`、`n06_artists_all_wide_1440.png`、`n06_crawled_only_wide_1440.png`、`n06_crawled_empty_state_1440.png`、`n06_after_clear_all_1440.png` 等；`_probe_*.png/.err` 为探针原图/错误日志，不是最终 UI 截图。**最终 QA 矩阵/报告仍未落盘（13:26 时）**。

### 12.4 旧网页参考 vs 新一轮（摘要）

旧 `app/static/app.js` 仅作行为参考（不再随 Qt 主界面加载）：旧 web 已有“作品查看器”及 `openLightbox`（约 `app/static/app.js:4020-4300`）、旧详情平台行/抓取入口（约 :3378-3434）、旧 Eagle 下拉与搜索（约 :4594-4694）、旧标签/分类编辑（约 :3057-3078）；但旧 web 是独立 DOM/浮层，没有 Qt `overlayHost` 逻辑栈、没有单窗口真 `QWidget` 生命周期约束，也没有本轮 `crawler_count>0` 已爬取口径、3 层文件夹＋/自动展开、逐平台抓取 `platform` 参数和多图帖逐页键。本轮逐项保留旧行为，同时用 `ImageViewerDialog(embedded=True)`、单一 `sub_tags` 自由集合、DSH 手工保护、Eagle 搜索选择器、Pixiv ID 自动填等实现，旧 Web 行为参考见 `docs/legacy-web/README.md` 与 `docs/manual-test.md` L（14:55 终版精简后架构文档不再含 §14.1）；旧 `verify_*` 不能跑当前 Qt 真实库。

### 12.5 未覆盖 / 已知限制（14:25 阶段记录，历史；终版边界见 §12.7 与 QA §13.6）

> 以下为 14:25 阶段文字（历史）；其中“待 QA 复测/终版待落盘/manual-test 待验收”等时点状态已被 §12.7 终版取代，真实写/Eagle 写/Pixiv 多图等未单列边界仍保留。

1. **最终真机/写路径以 QA 报告为准**：docs-qa 只独立跑了 §12.2 的 13:00–13:30 模块测试；owner 新轮 205/0、旧 287/270、只读 smoke 47/0、cate-backend 10 tests/389 与 Lead 14:23–14:24 的最终套件日志均为 owner/Lead 阶段证据，不等于 QA 终版验收。new-features-qa 正用 PID 46964 跑 `tools/_nfqa_qt_round26.stdout.log` 独立 N01–N10（14:27 进行中，中途断点不当作终版）；截至 14:25 `docs/qt-requirements-audit.md` 终版仍未落盘，不能写“全项已验收”。
2. **测试时点/数据动态**：§12.2 对应 12:40–13:30 在盘版本；owner 证据 14:05–14:16、Lead 最终套件日志 14:23–14:24、docs-qa 只读采样 14:20:45–14:21:29（PID 46964，462 位/2128 件；following 679/new 218/archived 461/failed 87；Eagle 860/linked 3）。真实数据与用户桌面仍会被用户操作；最终结论以 QA 终版日志/矩阵为准，不把本节表当永久基线。
3. **真实外网/平台会话**：Pixiv 多图、逐平台抓取、Eagle 真实写入均未由 docs-qa 做真实登录/写操作；默认安全规则仍是不在共享真实 8788 点写路径。小红书关注仍仅提示跳过；Gelbooru 无关注列表（旧手册已说明）。
4. **层级/便捷性边界**：文件夹仅 3 层；新夹创建后不自动选中/滚动；第 3 层不显示 ＋；真实只读 462 位/2 位已爬取仅为 13:19 左右时点，不能写死为稳定断言。
5. **视频/旧文件**：旧视频 Qt 原生边界与失败提示沿用 §10.4.1；本轮新查看器上下张不替代旧视频兼容限制；旧 task-20 截图 sha 未变但其中主窗/层叠布局不应当作本轮终态。
6. **文档同步**：`docs/qt-requirements-audit.md` 由 new-features-qa 主写，docs-qa 未修改；截至 14:25 仍是 12:02 版（45,681 B），终版待 QA 落盘。本节于 14:25 做收尾阶段同步：写入 14:18:58 PID 46964 / 14:21:07 Qt PID 46052、§12.2.1 只读快照、cate-frontend 最终证据（新轮 205/0、旧 287/270、只读 smoke 47/0、0 mutations）与 cate-backend manual/ArtStation 修复线索、Lead final 套件日志；QA 终版矩阵落盘后再对照回填 §12.1/§12.5 与结论。`docs/manual-test.md` 记录表当时仍为待验收，供人工/QA 签核（历史；14:55 已回填 §4/§8，见 §12.7）。
7. **最终重启/PID（14:18:58 已发生）**：旧 PID 3036（11:38 重启）已被 **PID 46964（14:18:58 重启）**取代；新版 Qt **PID 46052（14:21:07）**，旧 42396 已关闭且用户仍在使用。docs-qa 14:20:45–14:21:29 只读 health 返回 PID 46964、462 位、stats 2128 件；因此“14:16 仍 PID 3036/未重启”只保留为历史。**QA 独立 N01–N10 终版矩阵/报告截至 14:25 仍未落盘；不把本阶段记录写成全项通过，最终以 QA 终版为准。**

### 12.6 本轮 docs-qa 改动文件（截至 14:25）

- `README.md`：顶部 12:10 新一轮摘要块（用户 10 项对照表、证据/边界）、§4 新查看器/分类/代表作/旧 web 说明、索引与仓库说明；13:31 后于 14:11 阶段同步 C/D/E/G 的 owner 新轮 205/0、旧 287/270 证据与 QA 待最终边界；§8/§10 等上一轮最终记录保留。
- `docs/architecture.md`：新增 §5.1 单窗口 overlay 栈、§9.2 Pixiv 多图逐页、§14.1 旧 Web 对照/本轮落点、§14.2 文档与验收边界；修正查看器按钮位置为底部 caption 行最右。（14:25 阶段记录；14:55 终版精简后现为 §13 边界 + §14 文档索引，不再含 §14.1/§14.2，旧 Web 参考见 `docs/legacy-web/README.md`。）
- `docs/manual-test.md`：12:35 新建十项+单窗口手工验收清单；13:24 按 app-ui 最终口径校准 A 的内嵌分类、H 已爬取、I 文件夹层级/自动展开/未自动选中；14:18 拟补自动/owner 证据记录、手工表仍待验收。
- `docs/qt-verification.md`：本节 §12（13:31 草稿 v2 → 14:18–14:21 阶段同步：补 cate-frontend 14:19 最终证据 205/0、旧 287/270、smoke 47/0、cate-backend 14:08/13:56 证据线索与 QA 14:14 阶段状态；→ 14:25 收尾阶段同步：顶部新增 12:10 收尾块，§12.2.1 重启后只读快照、§12.3 Lead final 运行态/套件日志、§12.5/12.6 更新为 PID 46964、Qt 46052、QA 待终版；最终 QA 矩阵/报告落盘后再做最终回填）。
- **文档内未改范围**：`docs/qt-requirements-audit.md`（new-features-qa 主写）、`docs/legacy-web/` 历史归档（仓库无 `docs/archive/`）、真实 `data/`/Eagle、产品源码与其他 owner 测试均未由 docs-qa 修改。

### 12.7 上一轮 QA 终版回填（2026-12-19 14:55 同步；历史，最新见顶部与 §13）

- **独立 QA 终版**：`new-features-qa`（task-31）用重启后的真实 8788 **PID 46964** 与新版 Qt **PID 46052**（14:21:07）在 **14:45:10** 完成 `QT_QPA_PLATFORM=windows python -X utf8 data/logs/nfqa_audit_round26.py`：**95/95 PASS、0 FAIL、0 errors、0 monitor_flash**，29 张 1440×900 截图；N01 6、N02 9、N03 9、N04 16、N05 14、N06 10、N07 6、N08 14、N09 5、N10 5、N00 1。真实 8788 只读，写操作全部走 Fake/隔离。终版报告：[`qt-requirements-audit.md`](qt-requirements-audit.md) 顶部“最新终态（14:45，第12轮）”与 §13（14:51:27 落盘，65,436 B）；§0–§12 是历史，不再作为当前矩阵。
- **写路径与回归**：隔离后端 17/17（`data/logs/_nfqa_qt_round26_backend_iso.json`，14:43:48；仅 PATCH，验证 dsh→manual 保护、style/classification/Eagle 字段保留；真实 data 6 文件 sha 前后一致）；owner/Lead core 真实只读复跑 **27/27**（`_nfqa_qt_verify_owner_real.log`，14:46:22，N01 13/N03 8/N06 6、15 张截图；`app/screenshots/qt/requirements-audit/round27/`、`verify.json`），不是全量矩阵。docs-qa 独立模块证据保持：新轮后端 8 OK（17.833s，`tools/_docsqa_task30_backend.log`）、DSH 18 OK（35.685s，`_docsqa_task30_dsh_classify.log`）、新轮查看器上下张 61/61（`_docsqa_task27_viewer_embed.log`）、已爬取 238/0（`_docsqa_task28_category_filter.log`）、文件夹 45/0（`_docsqa_task28_folder_tree.log`）、旧 artist_dialog 287/270 与 folder 45/0（owner/Lead 日志）；Pixiv 多图 18 OK（`_docsqa_task29_pixiv_multiimage.log`）为 docs-qa 隔离证据。
- **矩阵对应**：A→N01（6/6）+N00；B→N03（9/9）+N09（5/5）+N10（5/5）；C→N04（16/16，含 ArtStation `/artists/zoe` 归一化、`/artists` 拒绝、逐平台抓取仅 Fake、全量保存 Fake）+N07（6/6，目标保存/失败回滚）；D→N05（14/14，真实只读 860 夹、旧绑定 `MXQEVO0194MDQ` 走 UI fallback、bind/unbind 仅 Fake）；E/F→N08（14/14，单一自由文本 `QLineEdit`、仅 PATCH `main_tag+sub_tags`、Fake 保存/失败回滚、DSH 嵌入弹窗）+隔离 17/17；H→N06（10/10，已爬取筛选 2 位、空态/清除）。**QA 95 项未单列** G 自动填、I 文件夹子夹、J Pixiv 多图：仅记 owner/独立模块证据，不写成 QA 矩阵通过（见 `docs/qt-requirements-audit.md` §13.5/§13.6 与 `manual-test.md` §8）。
- **真实写/Eagle 写边界（保留）**：真实 8788 全程只读 GET；真实保存/回滚、Eagle 绑定/解绑/同步未在真实库执行（仅 Fake/隔离 PATCH），真实 Eagle 只读 860 夹、linked 3 未变；Pixiv/Twitter 真实外网抓取、真实多图帖、DSH 重跑本轮均未执行（DSH 已完成 run 仅只读 171/171）。真实 960/2560、视频、exe、旧 Web、Chrome 扩展不属本轮 QA。N04 的 return 语义与 N04-09/N04-16 脚本假阴性见 §13.5/§13.6；owner 的 205/0、旧 287/270、只读 smoke 47/0 仍保留为阶段证据。
- **证据路径**：终版矩阵 `data/logs/_nfqa_qt_round26.json`；stdout `_nfqa_qt_round26.stdout.log`；隔离 `_nfqa_qt_round26_backend_iso.json`；真实前/后 guard `_nfqa_qt_real_guard_before.json` / `_nfqa_qt_real_guard_after.json`；owner real `_nfqa_qt_verify_owner_real.log`；截图 `app/screenshots/qt/requirements-audit/round27/`（29 张 QA 原始截图）与 `app/screenshots/qt/new-round/`（owner/new-round）；报告 `docs/qt-requirements-audit.md` §13。
- **同步范围**：README 顶部及 §8/验收摘要已改为 14:55 QA 终版口径；本文顶部、§12 标题/状态/§12.1 注记与本节已回填；`docs/manual-test.md` §4/§8 与 `docs/architecture.md` 验收注记同步。`docs/qt-requirements-audit.md` 由 new-features-qa 主写，docs-qa 未改。§12.1–§12.6 与 §12.2.1/§12.3 的“待 QA/尚未落盘”为 14:25 阶段记录，当前以本 §12.7 为准。

---

## 13. 2026-12-19 17:10 最新一轮（抓取进度 / 闪烁极小窗 / 文件夹树 / Eagle 提速；QA round-28）

> 本节为当前最新结论与证据索引；§12.7 的 PID 46964/Qt 46052 与 round-27 95/95 是 14:55 上一轮历史，不再代表当前运行态。`docs/qt-requirements-audit.md` 由 new-features-qa 主写，**最终版已于 17:35:46 落盘（84,092 B，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 + §14 最终口径，§13 为第 12 轮历史）**，docs-qa 未修改该报告；17:38 已按 §14 对齐本文与 README/架构/手工清单。

### 13.1 结论与运行态（时点快照，动态）

- **真实运行态（Lead 17:08 口径）**：真实 8788 后端 **PID 41160**；新版 Qt **PID 39028（16:59:11，由 `画师收集器.exe` 启动）**。docs-qa **17:05** 只读 GET：`/api/health` `ok=true`/version 1.0.0；`/api/categories` classified **365** / unclassified **97** / missing_subtags **0**；`/api/following` **679 / new 218 / archived 461 / failed 87**（updated 12:14:30）；`/api/crawler` running=false；`/api/eagle/folders` **860 / linked 3**（root `MXTHW8G7OPUXW`）；`/api/folders` count **8**（该时点）；`/api/classify/status` done，run `20261219-105540-4048e3`：171/171、written 74、unclassified_kept 97、failed/skipped 0（10:55:40→11:10:24）。用户仍在使用，数字会变，不能当固定断言。
- **独立 QA round-28（17:06:17）**：`data/logs/_nfqa_audit_round28_v2.py` 对真实只读 8788 + 新版 Qt（PID 39028）与隔离 8817 写路径执行，v2 日志 **N01–N10 + N00 = 95/95 PASS、0 FAIL、0 errors、0 monitor_flash、29 screenshots**；JSON `_nfqa_qt_round28_v2.json`（43,604 B），日志 `_nfqa_qt_round28_v2.stdout.log`（21,819 B）。首跑 `_nfqa_qt_round28.stdout.log` 17:01:44 为 **91/4**（N08 12/14：N08-02/N08-11 对实时旧分类/真实 8788 的假阴性；N10 3/5：viewer 计数格式 `001 / 597` vs 预期 `01 / 597`），QA 修脚本后 v2 **95/95**；**首跑 91/4 不得写成当前失败**，也不是产品回归。证据截图 `app/screenshots/qt/requirements-audit/round28/`（以 QA 报告/最终 29 张为准）。
- **冻结源码版本**：`qt_app/widgets/artist_dialog.py` 最终 sha256 `c48d10eab14c50591c3651d356b593fc8feb2bb5cc761320b8ee988b2885e504`，194,738 B，mtime **16:50:51**（cate-frontend 修复 G 自动填 P2 后的冻结版）；`detail_parts.py` sha256 `d0b00f70…c1a4`（13:48:18）；`folder_rail.py` sha256 `5d84ffa3…c6`（16:20:23）。证据 `data/logs/_iso_e2e_report.md` §1、`_iso_e2e_summary.json`。
- **未写边界**：本轮 docs-qa 未修改产品代码/QA 报告/真实 data/Eagle，未重启真实服务或桌面；只读 GET + 文档落盘。QA round-28 的真实 8788 全程只读，写路径仅 Fake/隔离副本 8817（iso-e2e 另用 8826/8827/8828，已清理）。

### 13.2 本轮用户反馈与落点（task-39/40/41）

| 用户反馈/需求 | 源码落点与行为（冻结版） | 证据与边界 |
| --- | --- | --- |
| 详情加载 Eagle 爬虫图片/抓取时闪极小原生窗口 | 根因：尚未显示父窗的子 `QLabel`/子 Widget 被短暂提升为顶层，且 `clear_layout` 未 `hide`；window-auditor 修 `qt_app/widgets/common.py:224-231`（`quiet_clear_layout`/父窗保护）+ `artist_dialog` 多处 label/quiet-clear。 | `test_qt_popup_audit.py` **182/0**（`data/logs/_window_audit_popup_audit_final.log`）；全路径探针非 Popup 顶层 Show=0（`_window_audit_full_paths_probe2.log`）；QA round-28 **0 monitor_flash**。详见 §13.3。 |
| 抓取进度不可见、轮询刷新导致页面闪烁 | cate-frontend `artist_dialog.py`（最终 16:50:51）：`_start_crawl` 调 `POST /api/crawler` 后以轻量状态/阶段文本轮询（约 2.5s）刷新进度，不再整页重建；显示阶段、进度、失败重试/取消；非数字 Pixiv handle 自动填（`pixiv_id` 非数字时从 `artist.id` 推数字）；已有目标不覆盖、不误标 dirty、不触发 PATCH。 | `test_qt_artist_dialog_progress.py` **263 PASS/0 FAIL**（`_task39_progress_1651.log`；`_window_audit_test_qt_artist_dialog_progress.log`）；`test_qt_artist_dialog_new_round.py` **205/0**（`_task39_new_round.log`）、旧 dialog **287/0**；`verify_task39_real.py` 真只读 **19 PASS/0 FAIL**（20 reads、mutations=0，`_task39_real_1654.log`，`app/screenshots/qt/task39-real/`）。Fake/只读不等于真实账号抓取。 |
| 文件夹树：顶层收藏夹新增、拖动重挂/重排、原地双击重命名、三级缩进、包含子文件夹收藏 | app-ui task-40：`folder_rail.py` 根级/子级 `+`、拖拽重挂（≤3 层、禁止自身/后代、同级/根级重排）、行内 `QLineEdit`（Enter/Esc/失焦/空名/重名拦截，不再 `QInputDialog`）、缩进 ≥14–18px/级；`artists_page.py` + `category_filter.py` 增「包含子文件夹收藏」选项，与搜索/主分类/已爬取组合；无自动选中/滚动。 | `test_qt_folder_tree_new_round.py` **45/0**（`_window_audit_test_qt_folder_tree_new_round.log`）；`test_qt_folder_tree.py` **120/0**（`_window_audit_test_qt_folder_tree.log`）；`test_qt_category_filter.py` **238/0**（`_window_audit_test_qt_category_filter.log`）；截图 `app/screenshots/qt/task28/` 等。真实 create/rename/drag/delete 未点（仅 Fake/隔离）。 |
| Eagle 同步慢；同步收藏集文件夹结构且不大规模改图片 | eagle-dev task-41：`tools/eagle_sync.py` 提速（并发差量、复用树/缓存、跳过未变化项）；`tools/eagle_tree_sync.py` 结构同步规划/dry-run：读本地 8 夹 → 计划在 Eagle 根「收藏集」建 9 夹，不改图片条目；未接 Qt UI/API。 | 基准 `_t41_eagle_bench_80.json`：mock loopback 80 items/2 位，workers=1 首轮 **12.85s** → workers=4 **3.785s（3.39×）**，次轮 0.384→0.352s；`unittest tools.test_eagle_link tools.test_eagle_tree_sync` **34 tests OK**（`_t41_final_unittest.log`）。结构 dry-run `_t41_tree_dryrun_final.json`：create9（local 8 + root1）、rename/move/adopt/noop/conflict/orphans 0、`eagle_writes=9` 为计划，`applied=false`；真实 Eagle 只读、未写。 |

### 13.3 窗口/弹窗审计（window-auditor task-33）

- **根因已定位并修复**：未显示的父窗下的子 Widget/`QLabel` 被短暂提升为顶层原生窗口；`qt_app/widgets/common.py:224-231` 与 `artist_dialog` 的 quiet-clear 显式 hide/父窗保护，防 `clear_layout` 遗留可见顶层。类型为间歇性原生闪烁小窗，非详情/查看器业务窗口。
- **自动/动态证据**：`data/logs/_window_audit_popup_audit_final.log`（17:01:00）→ **pass=182 fail=0**；`_window_audit_static_final.txt`（16:56:59，53 行）记录 QInputDialog 仅旧 fallback、无 QFileDialog、QMessageBox 仅父模态确认；`_window_audit_full_paths_probe2.log`（16:59:40）→ `total_top=2 popups=2 nonpopup=0 unique_nonpopup=0`（主窗+合法 popup）；`_window_audit_watch.jsonl` 尾为 HEARTBEAT，**237 HEARTBEAT / 224 空**。QA round-28 **0 monitor_flash**（29 截图）。
- **限制**：动态 watcher 为一轮有限观察，约 **17:21 到期**，之后需重新启动只读观察；不能写成永久监控或对真实用户所有操作/第三方弹窗的保证。`_window_audit_full_paths_probe2` 与 `_window_audit_popup_audit_final` 是只读/静态审计；未触发真实写入。

### 13.4 视觉/布局专项（visual-qa task-38，终版 17:30）

| 视口 | 检查/通过 | 截图 | 失败 |
| --- | --- | --- | --- |
| 960×700 | 143/143 | 43 | 0 |
| 1440×900 | 143/143 | 43 | 0 |
| 2560×1440 | 142/142 | 42 | 0 |

- 证据：`data/logs/_visualqa_final_960.log`、`_visualqa_final_1440.log`、`_visualqa_final_2560.log`；结果 `data/logs/_visualqa_result_real_960x700.json` / `_1440x900.json` / `_2560x1440.json`；截图 `app/screenshots/qt/visual-audit-2/`（**203 张**；三档 43/43/42）与报告 `data/logs/_visualqa_report.md`（约 68 KB）。**95 项 QA round-28 与 visual 三档检查是两套独立证据**，不相互替代。
- **已知问题（visual-qa 17:30 终版；无 P0/P1，不阻断验收）**：
  - **P2-①** 960×700 Eagle 档案右说明卡第 3 步文字垂直裁切（`qt_app/pages/eagle_page.py:491-540/568-588`；1440/2560 正常）。
  - **P2-②** 仅 FakeAPI 极端长分组/标签名 + 960 触发芯片重叠/窗口 960→973（真实数据未触发；edge-long 960 59/62、1440/2560 62/62，不计入三档通过数）。
  - **P3**：960 标签保存按钮在首屏下方、Eagle 选择器 960 较窄、theme dim/placeholder 对比度 3.40/2.94/3.07/3.25:1、2560 固定 292 说明卡/DSH 720 偏小、已爬取“1 项/命中 2 位”文案。
  - **失效绑定已知边界**：Po2y `pixiv_126793148` 的 `eagle_folder_id=MXQEVO0194MDQ` 不在当前 Eagle 860 夹快照中；详情 960 显示“文件夹列表未找到”，`linked=3` 实为 2 有效 + 1 失效。用户可在详情重选/解除，真实写不代做。
- visual-qa 只读/截图，未写真实 data/Eagle；截图与结果为私有证据，不入 Git；已知问题不当阻断项，不写成全部视觉问题清零。

### 13.5 隔离全栈实测（iso-e2e task-34；补 QA 未单列 G/I/J/R10 + E）

- 环境：真实只读 8788（测试期外部由 46964 重启为 41160，非本验证者操作）+ 隔离后端 8826 + mock Eagle 8827 + mock Pixiv 8828；副本由只读复制真实 `data/` 生成，settings `enabled=false, sync_eagle=false`；终态隔离临时目录已删除、三服务已停止，日志保留。证据：`data/logs/_iso_e2e_report.md`（17:06:22，64,586 B）、`_iso_e2e_summary.json`、`data/logs/_iso_e2e/`。
- **真实 HTTP 隔离 40/40 PASS**：G 自动填 **59/59**（55 real Qt + 4 parser；12/12 非数字 `pixiv_id` 自动填）；I 文件夹 API **10/10**（1/2/3 层成功、第 4 层 400、重名 409、不存在父 400、落盘）；J Pixiv 多图 **10/10**（真实 crawler + 本地确定性 Pixiv mock，5 图 = 100 3 页 + 200 2 页；R18 400 被 safe_mode 过滤；works/字节/清理正确）；R10 隔离真实 `PATCH` **12/12**（sub_tags/main_tag/style_tags/folder_id、dsh→manual、非法 400 零写、API/克隆基线回滚）；E Eagle 绑定/解绑 **7/7**（仅 mock Eagle 8827，真实 41595 只读/无写请求）。
- **缺陷**：发现并修复 1 个 P2 `ISO-G-01`（非数字 handle/`pixiv_id` 被 autofill 拦截）；cate-frontend 在冻结 sha `c48d10ea…e504` 修复，59/59 复验通过，状态 fixed_and_closed；4 个低风险观察项（unbind 去除空 `eagle_folder_id` 键等，归一化后与基线等价、不阻断），无未关闭阻断/高/中缺陷。真实库 73 文件前后 `changed=0/added=0/removed=0`，14 个关键 sha256 全同。
- **诚实边界**：G 真 Qt 为 offscreen 对话框+真实隔离 ApiClient（非用户桌面主窗）；I 的 UI rail 为 fake 45/45，真实 HTTP 10/10 分开验证；J 用本地 mock 非线上 Pixiv；E 用 mock Eagle 非真实 41595；R10 只在隔离副本，真实 8788 未收写请求。**这些是隔离/模拟证据，不等于真实账号抓取或真实 Eagle 写。**

### 13.6 本轮套件/证据索引（owner + docs-qa 只读核对；docs-qa 未全部独立重跑）

- `tools/test_qt_artist_dialog_new_round.py` **205/0**；`tools/test_qt_artist_dialog.py` **287/0**；`tools/test_qt_taxonomy.py` **270/0**；`tools/test_qt_category_filter.py` **238/0**；`tools/test_qt_artist_dialog_progress.py` **263/0**；`tools/test_qt_popup_audit.py` **182/0**；`tools/test_qt_folder_tree_new_round.py` **45/0**；`tools/test_qt_folder_tree.py` **120/0**；`tools/test_qt_classify_embed.py` **41/0**；`tools/test_qt_image_viewer_embed.py` **61/61**；`tools/test_qt_eagle_repair_fake.py` 118 checks/0 failed；`tools.verify_task39_real` 真只读 **19/0**（20 reads、mutations 0）；Eagle `test_eagle_link` + `test_eagle_tree_sync` **34 tests OK**；bench **12.85→3.785s（mock）**。
- 上面的通过数是各 owner 运行/日志或 QA 报告记录（`tools/_task39_*`、`tools/_t41_*`、`data/logs/_window_audit_*`、`_nfqa_qt_round28_v2.*`、`_iso_e2e_report.md`）；docs-qa 17:10 只读核对了文件/日志尾部/摘要并整理，不把 owner 结果改写为 docs-qa 独立复跑。QA round-28 为本轮独立验收主证据（95/95）；另有 QA 独立 **R10 隔离真实 HTTP 21/21**（17:22:56，唯一最终；中间 17/4 与 17/17 仅断言口径）与 **task-39 进度/轮询 263/263**；最终矩阵/未单列项/真实边界以 `docs/qt-requirements-audit.md` §14 为准（§13 为第 12 轮历史）。
- 回归：旧 dialog 287/287、taxonomy 270/270、category_filter 238/0、viewer 61/61、classify embed 41/0、folder tree 45/0+120/0、DSH poll PASS、Eagle repair 118/0；见 `data/logs/_window_audit_regress.log`（17:02:49）与 `_iso_e2e_report.md`。

### 13.7 已知限制与未验证（不得写成全项真实验收）

1. **真实写路径未由 QA/docs-qa 执行**：真实 Eagle 绑定/解绑/同步、Eagle 收藏集结构同步真实写入（仅工具+dry-run，未接 UI/API）、真实外网 Pixiv/Twitter 抓取与多图帖、真实账号登录、真实 DSH 重跑均未执行；真实 8788 全程只读 GET，写只走 Fake/隔离 8817 或 iso 副本 8826。用户数据/Eagle 当前未由本轮测试改动。
2. **QA 95 项未单列 G/I/J**：Pixiv ID 自动填、侧栏子夹/文件夹树、Pixiv 多图抓全由 owner 205/263 与 iso 59/59、45/45、10/10 补测；不能把这些补测说成 QA 95 项内部通过；QA 独立只做 95 项、R10 21 项与 progress 263 项，详见 QA 报告 §14.1/§14.4。
3. **性能/结构同步仅 mock/dry-run**：Eagle 提速基准是 loopback mock（80 items）；3.39× 不等于真实 Eagle 库/全量 860 夹实测。`eagle_tree_sync` dry-run 计划 create9 不是已执行写入；真实结构同步与回滚需 Lead/用户另行决策/确认。
4. **视觉**：三档 960/1440/2560 为 143/143、143/143、142/142（0 error、无 P0/P1）；存在 P2-① 960 Eagle 说明卡第 3 步裁切、P2-② FakeAPI 极端长文本在 960 的芯片重叠/窗口 960→973（真实数据未触发；edge-long 960 59/62、1440/2560 62/62）及 P3 项（见 §13.4）；不能写成全部视觉问题已清零。失效绑定 `MXQEVO0194MDQ`（Po2y）不在 860 夹快照中，linked=3 实为 2 有效+1 失效，用户可重选/解除，真实写不代做。
5. **窗口观察时效**：`_window_audit_watch.jsonl` watcher 约 17:21 到期，237 HEARTBEAT/224 空只是该观察窗内证据；不是长期驻留保证。
6. **QA 报告版本（已定稿）**：`docs/qt-requirements-audit.md` **17:35:46 最终版 84,092 B**（sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 banner + §14 最终口径；§13 已标第 12 轮历史；QA 17:37 确认不再更新）。34 项矩阵 25 通过 / 4 部分 / 0 未通过 / 0 进行中 / 4 未验证 / 1 不适用；QA 独立 round-28 95/95、R10 21/21（17:22:56 唯一最终）、progress 263/263。真实外网抓取、真实 Eagle 写/同步/结构同步、真实账号登录、真实关注重试未执行；QA 未操作真实 Qt 39028，独立轮仅 1440×900；96/2560 与 G/I/J/E 等按队友证据单列。docs-qa 未修改该报告。
7. **旧轮边界保留**：真实登录、Chrome 关注采集、原生视频实播限制、旧 Web 归档、960/2560 等与 §10–§12 相同；旧 PID 46964/46052 与 round-27 数字仅历史。

### 13.8 QA §14 最终口径回填（2026-12-19 17:35:46；docs-qa 17:38–17:42 对齐）

- **独立报告**：[`qt-requirements-audit.md`](qt-requirements-audit.md) 最终版 17:35:46、**84,092 B**、sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 banner + §14 为最新最终口径，§13 为第 12 轮历史，§0–§12 为 task-21 历史。QA 17:37 确认该报告不再更新。
- **QA 独立通过的只有三组**：① round-28 N01–N10 + N00 **95/95 PASS**（0 FAIL、0 errors、0 monitor_flash，29 张 1440×900，`_nfqa_qt_round28_v2.stdout.log` 17:06:17）；② **R10 隔离真实 HTTP 写路径 21/21 PASS**（17:22:56 JSON 为唯一最终记录；8817 克隆副本 + 8818 mock Eagle；真实 10 文件 sha256 前后一致、真实 8788 PID 41160 未变、mock Eagle 零写、副本已清、8817/8818 已关）；③ task-39 进度/轮询/重试/取消/不覆盖套件 **263/263 PASS、RC=0**（offscreen + in-memory Fake；`_nfqa_qt_task39_progress.log`，会更新 `app/screenshots/qt/task39` 同名截图，不计入 QA 29 张）。
- **34 项矩阵不变**：通过 25 / 部分 4（R15、R19、R28、R29）/ 未通过 0 / 进行中 0 / 未验证 4（R02、R22、R25、R31）/ 不适用 1（R04）。中间数字 91/4（round-28 首跑）、17/4 与 17/17（R10 driver 断言/字段口径迭代）均非产品失败，不引为当前失败或开放缺陷。
- **队友专项单列（不写入 QA 独立通过数，也不改 34 项状态）**：window-auditor 182/0；visual-qa 960/1440/2560 = 143/143、143/143、142/142（203 截图，P2/P3 及失效绑定见 §13.4）；iso-e2e 隔离真实 HTTP 40/40（G 真 Qt 59/59、I 45/45、J 10/10、R10 iso-e2e 12/12、E 7/7；真实库 73 文件 changed=0）；task-39 owner progress 263/0、new-round 205/0、旧 dialog 287/0、taxonomy 270/0、category_filter 238/0、folder tree 45/0+120/0 等；task-40/41（Eagle 34 tests、bench 3.39× 为 mock、tree dry-run 仅计划未写）为 owner 证据。
- **真实边界**：真实网络抓取（Pixiv/Twitter/多图帖）、真实 Eagle 绑定/解绑/同步/结构同步、真实账号登录、真实关注重试、真实 DSH 重跑均未由 QA 或 docs-qa 执行；真实 8788 只读（17:36 复核 PID 41160、462 位、scheduler alive）；真实 data 未被本 QA 写入；R10 写只发生在隔离 clone/mock Eagle；QA 未操作真实 Qt PID 39028；独立轮仅 1440×900，960/2560 按 visual-qa 证据。数据/进程为时点快照，动态可变。

---

## 14. 2026-12-19 19:00 后 Round 31 中期草稿（详情右侧分栏 / 查看器居中 / 首页交互 / 关注待采集 / 目录颜色追加；历史，最新见 §15）

> **状态（docs-qa 2026-12-19 20:30，Asia/Shanghai）：Round 31 本轮草稿；独立 QA 终版报告尚未落盘，最终数字待回填。** 截至此时 `docs/qt-requirements-audit.md` 仍是 17:35:46 的 Round 28 历史版（84,092 B）；QA 20:16 的 fake **184/184 PASS**、20:14 的真实只读（PID 35244、680 位）只是阶段证据，**不是最终矩阵**。独立回归 **33 套 23 rc=0 / 10 rc!=0**（`data/logs/_regression_round31_report.md`）必须如实保留，不能写成全绿。用户 20:19 追加修正（颜色归收藏夹目录）与 960 折叠的最终口径正在落盘/重启确认中；**真实写（真实 Eagle/同步/外网抓取/账号登录/真实目录颜色写）未由 docs-qa 执行**。§13 及以前均为历史。

### 14.1 当前运行态快照（只读；动态数据）

| 项目 | 值 | 说明 |
| --- | --- | --- |
| 真实后端（20:28:02 docs-qa 只读 health） | `ok=true`、PID **35244**、version 1.0.0、scheduler alive | 旧代码，不含 20:26 落盘的 folder color 后端；Lead 将在 cate 落盘后重启，最终 PID 以重启后只读为准 |
| 画师 / 作品（20:28:02 `/api/stats`） | **680** 位 / **3029** 件；平台 pixiv 679 + xiaohongshu 1；main tags 插画师 392 / 未分类 287 / 游戏·资讯 1 | 数据由真实用户/应用持续变化，非固定断言 |
| 关注（QA 20:25 真实只读证据） | 680 位；`_nfqa_round31_evidence/real_readonly_e.json` 记录 following 等视图 | 更早 19:24 following-frontend 只读：total 679 / new 153 / archived 526 / failed 121；均带时间点，不混用 |
| QA 真实只读（20:16 前） | PID 35244 / 680 位；20:25 base 只读基线 `_nfqa_round31_evidence/real_baseline_2021.json` | 真实 `data/` 在 QA 20:25–20:26 的 hash 对照有变化，来自运行中的真实 app/用户操作；**不是** QA 写入，也不能用“前后所有文件不变”作字面宣称（详见 QA 报告最终口径） |
| 真实桌面 | 20:20 进程 `pythonw PID 48408 app/desktop.py --port 8788` | 旧代码窗口；重启后的最终 Qt PID 后于 23:10 确认为 6612（见 §15） |
| 本次 docs-qa | 仅只读 GET + 文档编辑 | 未停/未重启真实 8788；未写真实 data/Eagle；未修改产品源码与 QA 报告 |

### 14.2 用户反馈与实现落点（源码事实）

| 用户要求（19:00–19:20） | 在盘实现（Round 31 源码） | 证据与边界（owner 专项/待 QA 终验） |
| --- | --- | --- |
| 详情不再左栏/三栏，改主窗右侧可拖动分栏；顶部横向画师信息；代表作不再占左栏，有爬虫作品后中栏切作品；底部「爬虫与图片管理」可折叠 | `qt_app/shell.py`：水平 `mainSplitter` + 右侧 `detail_host`（objectName `detailHost`，初始隐藏、minWidth 620、stretch 1/0、handleWidth 6），拖动比例记忆限 0.25–0.80、可收起；`open_artist/show_artist` 走右栏而非 overlay。`artist_dialog.py` `_header_mode=True`、`_arrange_body("header_top")`：顶部 `left_frame` 横跨整行（内三列身份/文件夹/简介），中部 `mid_frame` 全宽（`_render_middle`：有作品→WorkGrid，无作品→中栏 `dtMidReps` 代表作），底部 `right_frame` 横跨整行；`_apply_responsive_widths` 高 <1000 默认折叠（用户手动切换后记偏好），按钮 `dtCrawlerCollapseBtn`，标题 `dtRightTitle`「爬虫与图片管理」，tooltip/可访问「展开/折叠爬虫与图片管理」。 | 960 默认折叠是设计取舍；Lead 20:19 要求 cate-frontend 在抓取开始/轮询时自动展开并保留全局上浮进度条（落盘中，最终以 QA/Lead 证据回填）。旧 `test_qt_artist_dialog_progress`（45/1）、`test_qt_artist_dialog`（0/1）、`test_qt_artist_dialog_new_round`（72/1）失败是旧三栏/进度断言未同步，计红灯但不归因产品回归；回归报告 `_regression_round31_report.md` §5.4。 |
| 查看器居中、双关闭、黑区关闭、左右两侧悬浮箭头 | `shell._layout_overlays()`：viewer 面板约 72%×78% 居中（min 900×580，外圈 48px；宿主遮罩 `rgba(6,8,12,196)`）。`image_viewer.py`：`viewerCloseLeft` 左上 + `viewerClose` 右上（36×36）；`viewerPrev`/`viewerNext` 为 `_media_stack` 子控件，46×46 悬浮左右两侧中部，`_reposition_nav_buttons` 按宽度避让；`←/→` 键盘导航首尾禁用不回绕；底部只保留缩略图/信息，不再创建旧上/下一张按钮。 | viewer-dev：`tools/test_qt_image_viewer_embed.py` **100/100**（round31 更新）；`tools/test_qt_image_viewer_shell.py` **50/50**；静态 **59/59**、视频 offscreen **19/19** + 真 QPA **22/22**；截图 `app/screenshots/qt/viewer_shell_{960,1440,1920,2560}.png`、`viewer_panel_1440.png` 等；报告 `tools/_probe/qt_viewer/round31/REPORT.md`。原生 QMediaPlayer 视频实播仍失败，实际为 ffmpeg→GIF→QMovie 回退（历史限制保留）。 |
| 首页：爬虫最新最多 6 张封面、大小滑条、多选拖动、右键重新抓取 | `artist_grid.py`：封面取 `cover_works`（最多 6 个不同作品，fallback 代表作）；Ctrl/Shift/Ctrl+A 多选与拖动（移动/重排）；`set_zoom_scale` 70–150%。`artists_page.py`：封面大小条 `artistCoverZoomBar` / QSlider `artistCoverZoom`（70–150 step 5）/ `artistCoverZoomValue` / 重置，QSettings 持久化、即时重排并保留滚动；右键「重新抓取」`_crawl_targets_for` 优先 `crawler_targets`，否则 Pixiv/X/Bilibili 推断，POST `/api/crawler`（`artist_id`、`targets`、`sync_eagle=True`）并 toast/刷新；无目标中文提示。 | regression：`test_qt_grid_zoom.py` **177/0**；`test_artist_cover.py` 13/1 红灯是旧契约（`crawler_works` 新相册字段，见 §14.3）；`test_qt_folder_align.py` **440/0**。多选/重新抓取行为由 cate/app-ui 自测与 QA Round 31 复核；**真实右键重新抓取会触发真实抓取并 `sync_eagle=True` 写 Eagle，手工/QA 仅应在隔离/mock 验证；未做真实点击**。 |
| 收藏夹右键删除、内置根保护、图标对齐、「包含子文件夹收藏」记忆 | `folder_rail.py`：`BUILTIN_ROOT_IDS` 当前 4 个（`f_root_artist`、`f_root_outfit`、`f_root_coser`、`f_root_news`；`DEFAULT_ROOT_FOLDERS` 同）；内置根删除禁用 + 中文 tooltip；自定义根/子夹可删，子夹提示“画师会保留并迁移到父文件夹”。`artists_page._delete_folder`：二次确认（危险默认取消）、DELETE `/api/folders/<id>`、之后分页重拉/选中回退/滚动恢复/防重入/错误 toast。`_TickCheckBox("包含子文件夹收藏")` objectName `artistIncludeSubfolders` 默认 true，QSettings 按筛选 key 记忆；`_icon_rect`/chevron 独立槽对齐。 | regression：`test_qt_folder_tree.py` **126/0**、`test_qt_folder_tree_new_round.py` **45/0**；`test_qt_folder_delete.py` 143/1 红灯来自真实 QSettings 用户偏好 `folder:f_root_artist=false` 未隔离（§14.3）；真实删除未由 docs-qa 执行、真实 35244 旧代码未点击；以 QA/隔离结果为准。Lead 口径称“内置三根”，源码/API 事实为 **4 个默认根**，如 QA 最终叫法不同以 QA 实际验收为准。 |
| 关注页「待采集 · 未入档」快捷视图；专属更新预览；批量入档后移出；小红书/仅头像提示 | `following_page.py`：`QUICK_OPTIONS` 全部/待采集·未入档（`new_count`）/已入档/抓取失败；`followingQuick_new` 只列 `in_archive=false`，在平台/搜索筛选之上叠加；`followingPending*` 提示/空态/清除筛选；`_on_refresh_pending` 仅处理当前筛选未入档且 `preview_supported` 的条目，每批 4 位、后端自动建档、完成后重拉并自动移出待采集；小红书/仅头像不支持时提示“仅保留头像，不支持自动更新预览；可单行「加入档案」移出待采集”。 | following-frontend：`test_qt_following_new_round.py` **127/0**（新 fake）、旧 85 项 **85/85**；真实只读 19:24 **13/13**（仅 GET、无写入、41 个非本地图片被阻断）；截图 `app/screenshots/qt/round31/round31_01..04_*`、`round31_real_01..05_1440.png`，说明 `app/screenshots/qt/round30/README_round30.md`。已知限制：1360 右端提示文案略贴边；真实 8788 未做写。 |
| 滚轮防误触 | `qt_app/widgets` 相关下拉/滑条；`test_qt_wheel_guard.py` **11/0**。 | regression 通过；仅 offscreen/fake 范围，不外推到真实桌面所有滚轮控件。 |
| **20:19 用户修正**：颜色应在左侧目录树（不是画师卡） | **`folder.color` 后端**：cate-backend 20:26 已落盘 `app/folders.py` `normalize_folder_color`/`plan_update_folder(color=...)` + `app/server.py` `PATCH /api/folders/<id>` 支持 `color`（GET 返回/落盘；与 name/parent/order 同路径）；**app-ui 待落盘**：目录树右键「指定颜色」调色板 + 行着色；**画师卡右键颜色菜单/左缘色条移除，`artists.color` 保留后端字段不显示**（app-ui 在 `artist_grid.py` 落盘中；`test_artist_color.py` 9/0 仅证明历史 artist.color 后端，不是目录颜色验收）。 | 真实 35244 是旧代码，不含 folder color，20:25 QA 证据 `folders_with_color` 只读为空即符合预期；**未验收**。待 cate/app-ui 落盘 + Lead 重启，由 QA/Lead 验证 GET/PATCH/持久化/非法色/目录行着色/卡片无颜色入口/真实重启后仍生效；回填见 §14.5。 |

### 14.3 回归与 owner 证据（非 QA 最终矩阵）

- **独立回归（regression-runner，`data/logs/_regression_round31_report.md`，20:16:18）**：19:45:57–19:51:30 串行 **33 套**：**23 rc=0 / 10 rc!=0**，加 `py_compile` 55 文件 rc=0。全过项（节选）：`test_qt_grid_zoom` 177/0、`test_qt_folder_align` 440/0、`test_qt_following_new_round` 127/0、`test_qt_category_filter` 238/0、`test_qt_taxonomy` 270/0、`test_qt_folder_tree` 126/0、`test_qt_folder_tree_new_round` 45/0、`test_qt_image_viewer_embed` 100/100、`test_qt_wheel_guard` 11/0、`test_qt_classify_embed` 41/0、`test_qt_eagle_repair_fake` 118/0、`test_media_repair` 16/0、`test_pixiv_multiimage` 18/0 等。
- **10 红灯分类（全部如实计入，不写全绿；报告 §5）**：① 真实 data 被并发写入触发保护 3 套：`test_following` 933/1、`test_media_routes` 309/1、`test_new_round_backend` 13 测试 OK + 1 tearDown error；② 真实数据夹具假设失效 1 套：`test_folders_favorites` 380/8（2 WARN）；③ 旧 `crawler_works` 新相册字段旧契约 1 套：`test_artist_cover` 13/1；④ 旧三栏/覆盖层 Qt 断言 4 套 + popup 崩溃：`test_qt_artist_dialog` 0/1（旧宽度断言）、`test_qt_artist_dialog_new_round` 72/1（旧紧凑布局宽度）、`test_qt_artist_dialog_progress` 45/1（960 默认折叠使进度文字不可见；Lead 20:19 要求改为抓取中自动展开+上浮条，落盘中）、`test_qt_popup_audit` 162/1 后进程 `0xC0000005`（H 详情不再走 overlay；回归报告标注需另排查 offscreen 退出崩溃）；⑤ 真实 QSettings 未隔离 1 套：`test_qt_folder_delete` 143/1（`folder:f_root_artist=false` 偏好）。报告结论是“未发现可独立归因的 Round 31 新功能回归，但 10 个红灯按当前口径计入，需更新/隔离测试或冻结数据后复跑”。
- **回归带来的环境发现**：真实 `data/` 在 19:45–19:53 测试窗口内确有 200 新图、1 移图、6 个核心 JSON/BAK 变更，证据链指向真实运行中 app/用户操作，不是回归套件写入；Qt 测试可能短暂写入真实用户 QSettings，不完全等价于真实 data 只读。**不将“全量真实库未变”写成通过证明。**
- **QA（阶段，20:16 前）**：Round 31 QA fake `_nfqa_round31_fake.json` 20:16:09 为 **184/184 PASS**（此前 20:0x 的 172/178 为中间修复，非最终）；真实只读 `_nfqa_round31_evidence/real_readonly_e.json` 20:25:40、`real_baseline_2021.json` 20:25:01、`real_hash_after_readonly.json` 20:26:33；QA 20:17 告知最终 ETA 20:35–20:45。**当前仍未有 Round 31 QA 最终报告；以上都不是最终矩阵。**
- **owner 专项（不算 QA 独立通过）**：viewer-dev（见 §14.2、`tools/_probe/qt_viewer/round31/REPORT.md`）；following-frontend 127/0、85/85、只读 13/13；cate-frontend 等 Round 31 脚本（app-ui 目录颜色落盘后再补）；`test_qt_grid_zoom` 177/0、`test_qt_folder_align` 440/0 等回归数字见上。Round 31 的 visual-qa 最终报告截至 20:30 尚未见落盘，不引用 Round 28 的 143/143/142 充当本轮视觉结果。
- **QA 中间复跑另见**：`data/logs/_round31_new.log` / `_round31_old.log`（20:26:35）内部复跑旧/新断言有失败（如旧布局宽度、键盘焦点），是 QA 自测夹具适配中的中间结果，**20:26 不作为产品结论**；最终以 QA 落盘报告为准。

### 14.4 已知限制与未验证（Round 31）

1. **QA 最终报告未落盘**：`docs/qt-requirements-audit.md` 仍为 Round 28 17:35:46 版；Round 31 的独立通过数、矩阵、真实只读最终 PID/截图、未验证项与视觉专项在 QA 落盘前一律保持“待回填”，不得引用旧 95/95。QA 报告由 new-features-qa 主写，docs-qa 未改。
2. **颜色归属修正尚未终验**：后端 `folder.color` 20:26 落盘、app-ui 目录调色/行着色落盘中；真实 8788 PID 35244 仍为旧代码（20:25 只读 `folders_with_color` 空是版本差异，不是失败）。后续已由 Lead 重启 + QA 复验（终版 586/0，见 §15）；`artists.color` 仅兼容不显示；旧 `test_artist_color` 9/0 不能写成目录颜色通过。
3. **960 折叠与抓取进度**：默认折叠是设计取舍；自动展开/上浮进度条若在冻结前未完成，则 960 抓取中进度文字需手动展开可见（旧 `test_qt_artist_dialog_progress` 红灯保留），最终以 QA/Lead 证据回填，不提前写“已修”。
4. **回归未全绿**：23/33 通过、10 红灯（原因见 §14.3）；“无新功能回归”与“计入失败”同时成立，需测试更新/数据冻结后复跑，不能写成全绿。`test_qt_popup_audit` 的 `0xC0000005` 退出崩溃仍待排查。
5. **真实写/网络/桌面未做**：真实 Eagle 写/同步、真实右键重新抓取、真实目录颜色 PATCH/重启、真实关注批量更新（会触网/入档）、真实账号登录/Chrome 采集、真实 DSH 重跑均未由 docs-qa 执行；真实 8788 只读；隔离/mock/fake 证据不能替代。
6. **真实库动态变化**：20:28 health 为 PID 35244/680 位/3029 件，following 与分类计数随时间变化；真实 data 在回归窗口/QA 只读窗口内有用户/app 写入，不能写“全部 hash 不变”。
7. **视觉/窗口**：Round 31 的 visual-qa/window 终版未落盘；旧 Round 28 的 143/143/142、182/0 等不当作本轮结果；following 已知提示文案 1360 右端略贴边（owner 自述）；旧 P2/P3 仍按 §13.4 历史。
8. **历史限制保留**：原生 QMediaPlayer 视频实播失败、ffmpeg→GIF→QMovie 回退，真实登录/采集边界，旧 Web 归档，旧 `verify_following.py`/`final_verify.py` 仅旧 Web 历史，均不重复声称修复。

### 14.5 QA Round 31 最终报告与回填（待落盘）

- **QA 最终报告**：`待落盘/回填`（将记录 mtime、字节、sha256、顶部终态、矩阵通过/部分/未通过/未验证/不适用、真实只读时间/PID、最终截图路径、未验证边界）。
- **QA 独立结果**：`待回填`（fake 阶段 184/184 不是最终）；**真实只读** `待回填`；**隔离写**（若 QA 本轮执行）`待回填`。
- **visual-qa / Lead 重启后最终 PID、Qt PID**：`待回填`。
- **目录颜色（folder.color）与 960 自动展开最终状态**：`待回填`（20:30 时后端已落盘、UI 未落盘）。

### 14.6 docs-qa 本轮改动与边界

- 改动文件：`README.md`（顶部 Round 31 banner、§1/§4 的详情/查看器/封面/颜色修正/待采集/960 说明、§10 新增 Round 31 测试/证据小节、§11 Round 31 已知限制、§12 索引待最终回填）、`docs/architecture.md`（顶部 Round 31、§5 组件与交互、颜色归属/目录颜色、边界）、`docs/manual-test.md`（顶部 Round 31、新增 §10 手工清单，§9 标历史；目录颜色/960 口径按 Lead 消息）、`docs/round31-notes.md`（Round 31 源码对照与回填草稿）、`docs/qt-verification.md`（本节与顶部 banner）。
- 未改：`docs/qt-requirements-audit.md`（QA 主写）、`docs/following.md` / `docs/following-verification.md`（非本轮，仅保持既有）、产品源码 `app/**`、`qt_app/**`、`tools/test_*`、真实 `data/**`/Eagle、`extension/**`；未重启/停止真实 8788 或 Qt。docs-qa 仅只读 GET + 文档落盘。
- 文档口径：源码事实以 20:26–20:30 在盘文件为准；行号/大小/最终 PID/测试数字在 QA/Lead 最终落盘后回填并复核链接；`round31-notes.md` 明确为工作底稿、非验收结论。

## 15. Round 31 收尾 / Round 32 增补（2026-12-19 22:30 后落盘；QA 终版）

> 本章为 docs-qa 对 Round 31 收尾及 22:35 后 Round 32 增补的独立汇总/证据索引；**独立 QA 终版报告是 `data/logs/qa_round31.md`（沿用 round31 编号，包含 Round 32 收尾项）**，截图目录 `app/screenshots/qt/round31-qa/`。QA 报告由 new-features-qa 主写，docs-qa 不修改。§14 的 Round 31 中期草稿（20:30）保留为历史。

### 15.1 QA 终版回填（独立结果，不混入 owner 自测）

**独立 QA 终版报告已落盘：`data/logs/qa_round31.md`（报告时间 23:02，证据冻结约 22:59；文件 23:03:36，22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`）**。结论：**586 PASS / 0 FAIL**。

| 套件 | 结果 | 最后复跑 | 备注 |
|---|---:|---|---|
| A 右键菜单/颜色/收藏/置顶/移动/重抓/删除/原页 + B 多选拖动 | 76/0 | 21:08:44 | A 55 + B 21；fake/真实菜单选择 |
| D 详情信息带/三栏/折叠 960/640/1440/2560 | 192/0 | 22:10:57 | 首轮 188/4 头部遮挡，cate-frontend 修复后通过 |
| E `cover_works` 后端/颜色/只读保护 | 50/0 | 20:45:25 | 隔离 HTTP；680 人分页、6 图上限/fallback |
| G 目录颜色 + 内联新建 + includeSubfolders 记忆 | 112/0 | 21:28:44 | G1 38 + G2 41 + G3 33 |
| H 收藏夹拉伸（task-58A） | 49/0 | **22:59:20** | 45/4 为单次缩窄到 1020 被夹 1090 的 P2；app-ui `artists_page.py:383` 修复后通过 |
| R32 大师评级后端 | 20/0 | 22:33:16 | 隔离 8812；PATCH 校验/单键/备份/重启持久化 |
| R32 Eagle 直读 API | 12/0 | 22:34:27 | 真实 Eagle 只读 860 文件夹；`pixiv_22334948` 149 条；HEAD 200/Range 206；不落盘 |
| R32 左侧大师评级 UI + 详情按钮 | 16/0 | 22:34:43 | fake 10 人 3 大师；筛选/搜索/计数/独立于收藏/失败回滚 |
| R32 封面拼图（6 图） | 59/0 | 22:27:42 | tile 偏移 P2 修复；6 图上/下限/缺尺寸 fallback/1020/1440 无溢出 |
| **合计** | **586/0** | 最终 22:59 | 不含历史 fake 184/0 与 Web 117 条 |

- **问题**：无未解决 P0/P1；三处中途 P2 均已修复并由 QA 复跑（D 遮挡 `188/4→192/0`；H clamp `45/4→49/0`；拼图 tile 未加卡片偏移 `59/0`）；保留 1 条 P3 观察：爬虫站点下拉切换后「访问」href 要等输入/失焦才刷新。历史失败证据仍在 QA 报告 §4/§5 与 `round31-qa/`（`D_v1_overlap_*`、`H_rail_single_resize_clamp_1090.png`、`R32_cover_mosaic_before_fix_crop.png`）。
- **QA 报告 §5.3 未独立验证（取证时点，不得读作已真实验收）**：真实账号登录；真实 Eagle 写入/解绑/同步；真实平台网络抓取/限速链路；task-55 全局限速与 X 关联链接；Eagle 画廊 UI 及其他 22:59 后落盘项；DSH 分类实际重抽；最终重启后的真实桌面 Qt 交互。QA 报告落盘时（23:02）与 23:04 均无桌面 Qt 进程（39164 于 22:43:32 退出），后端 PID 1452 仍只读健康；**随后最终 Qt PID 6612 于 23:08:56 启动，由 Lead 23:09 截图确认、docs-qa 23:10 只读核对 health/进程（非 QA 独立点击/截图验收）**；真实登录/Eagle 写/抓取均在隔离或 mock。**FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败**；真实数据由用户实时写入 709→可能更多。
- **真实 data 边界**：真实 8788 全程仅 GET；23:02/23:04 仍 PID 1452、709 人、generated_at 22:31:25。真实 `artists.json` 在 QA 窗口因外部用户/其它 owner 写入漂移：`08b952…`/4,635,484 B（680 人）→ `7e02d8…`/4,713,372 B（709 人）；不能声明全量 hash 不变。QA 隔离 8812 已停止并删临时数据；QSettings 测试后恢复基线；唯一真实 Eagle 写是 Lead 手动绑定可乐米mi。
- **历史分开**：Web 基线（06:22 版本）见 `docs/new-features-qa.md`（23:04:01，13,867 B；117 条记录全 PASS，旧版，不等于本轮 Qt 构建）；早前回归 23/33（10 红）为旧窗口，不与 586 混算。

### 15.2 docs-qa 只读基线与最终进程

- **最终运行态（交付终版；Lead 23:10 确认、docs-qa 23:10 只读核对；不再重启）**：后端 **PID 21800**（pythonw，23:07:43 启动；加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停）；docs-qa 23:10 GET `/api/health` → `ok=true`、PID 21800、version 1.0.0、scheduler alive（last_tick 23:10:50）、data.artists **709**；PowerShell `Get-Process`：PID 6612 `pythonw` StartTime 23:08:56、MainWindowTitle「画师收集器」、Responding True；PID 21800 `pythonw` StartTime 23:07:43、无窗口、Responding True。最终 Qt 由 `画师收集器.exe` 于 23:08:56 启动；`data/logs/desktop.log` 23:08:56–57 记录 `reuse backend pid=21800`、`opening Qt window`；Lead 截图 `app/screenshots/qt/final_desktop_live.png`（23:09:44，3,350,062 B）。**最终 PID 为交付版本，不再重启（除非发现阻断问题）**。真实数据由用户实时写入 709→可能更多，计数不作固定常量。
- **22:41–22:50 历史只读快照（已被最终重启取代；仅时点参考）**：后端 PID 1452（21:51:27 启动）时 `/api/stats` total 709 / works 3,708（pixiv 679 + twitter 29 + xiaohongshu 1；插画师 679 / 游戏·资讯 1 / 未分类 29）；`/api/following` 3,184（待采集 2,476 / 已入档 708 / 抓取失败 78，updated 22:41:39）；`/api/folders` 39 节点、39/39 带 color、8 个设色；`/api/eagle/folders` available=true、total=860（只读不写）。当时桌面 Qt 39164（22:40:13 启动）于 22:43:32 `qt window closed rc=0` 退出；22:50 复核无 Qt 进程，后端 PID 1452 仍健康（22:50:11 last_tick）。
- **docs-qa 本轮实际范围与边界**：只读 GET + 文档落盘；未写真实 `data/`/Eagle、未触发真实抓取/登录/同步/目录颜色 PATCH/收藏夹删除/重新抓取；未重启/停止真实服务或 Qt。未做独立 UI 自动化或真实 Qt 窗口操作/截图（本轮 QA 在 delegated 任务中尝试 CUA 读取真实窗口时被 `APP_APPROVAL_UNAVAILABLE` 拒绝，未绕过）。最终原生窗口存在性由 Lead 截图确认、docs-qa 仅只读核对进程/health，不等于真实交互逐项验收。**QA 终版取证时点**：23:02/23:04 无桌面 Qt 进程、后端 PID 1452、709 位、generated_at 22:31:25；之后 23:07/23:08 最终重启为 21800/6612。**网络边界**：真实网络登录、真实平台抓取/限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。

### 15.3 22:30 后落盘功能与证据索引

- **详情 Eagle 画廊直读**：新 `app/eagle_media.py`；`GET /api/eagle/folders/<id>/works` 只读列文件夹作品，`GET /api/eagle/media/<item_id>?kind=thumb|...` 直读（HEAD/Range），`GET /api/artists/<id>?include_eagle_works=1` 带 `eagle_works`；`qt_app/widgets/artist_dialog.py` 中栏优先显示相册（`(source, album_id)` 默认折叠、可展开、来源切换、Eagle 不可用/为空回退爬虫作品/代表作）。真实只读 Lead 冒烟砂锅鱼头 16 张缩略图/原图 HEAD 200；唯一真实 Eagle 写入是 Lead 手动绑定可乐米mi（`MXTL0UGKE5XPQ`，`eagle_works=149`，旧 154 本地爬虫图保留）。owner `tools/test_qt_eagle_gallery.py` 178/0（22:02:49）；QA 中间 E 12/0、I 20/0；真实截图见 `app/screenshots/qt/round31/lead_real_eagle_gallery_1440.png`（22:09:38）与 `app/screenshots/qt/eagle-gallery/real_22334948_*_readonly.png`（22:27:31/35，owner 只读）。
- **大师评级**：详情独立标记「收藏/置顶/大师评级」；`PATCH /api/artists/<id>` 接受 `is_master`；首页「大师评级」筛选行；`tools/test_qt_master_filter.py`（22:03:43）与 QA `_nfqa_round32_master.log`（22:09:55，Lead 口径 44/0；截图 `round31-qa/R32_master_*.png`）；QA 后端隔离 I 20/0（22:01:56）。
- **封面瀑布流**：`qt_app/widgets/artist_grid.py` 默认按自然宽高比 justified rows（`MOSAIC_MAX_ROWS=3`）；宽高缺失/旧数据回退六格；`cover_works` 优先；缩放/滚动保留；`tools/test_qt_card_mosaic.py`（22:23:25）、`app/screenshots/qt/round31-appui/mosaic_covers_1440.png` / `_2560.png`；QA `_nfqa_round32_mosaic.log` 22:23:12 59 项（中间，后续 22:27:42 复跑）；截图 `R32_cover_mosaic_1020/1440_*.png`。真实截图 `app/screenshots/qt/round31/lead_main_21xx_1440.png`（22:26:11，791,694 B）。
- **收藏夹分隔条拉伸**：`qt_app/pages/artists_page.py` `_RailResizeHandle`（`railResizeHandle`，14px；默认 252、220–420、≤35% 页宽；`QSettings artists/railWidth`；双击复位；缩窗只钳制不改保存值）；owner `tools/test_qt_rail_resize.py` + `data/logs/_nfqa_owner_rail_resize3.log` 39 checks PASS（21:55:13）。
- **目录颜色**：`app/folders.py`/`server.py` `folder.color` GET/PATCH（合法色/空值清除/非法 400/原子写/备份）；`folder_rail.py` 目录右键「指定颜色」/清除+行着色；画师卡颜色菜单/色条已移除，`artists.color` 仅保留兼容。docs-qa 22:41/22:50 只读 39/39 带 color、8 个非空；写操作只由 QA/Fake/隔离验证（QA C 33/0、G 112/0 等中间口径，终版见报告）。
- **960 抓取自动展开/上浮进度条**：抓取开始/轮询自动展开底部「爬虫与图片管理」并保留上浮进度条，用户手动收起后仍可见；自动展开由 cate-frontend 落盘、以 QA/Lead 复验为准。`data/logs/_task43_progress_regress.log`（22:19:05）、`app/screenshots/qt/round31-appui/progress_960*.png`（22:19:04–05）为 owner 证据；docs-qa 未做真实抓取验证。
- **爬虫直传 Eagle**：`app/crawler.py` 经 `eagle_media.upload_crawler_works` 上传；成功清理新本地图、作品图 URL 改 `/api/eagle/media/<item_id>?kind=...`；未关联 400 `eagle_folder_missing`；失败/异常保留旧 works/旧图、清理新增临时图并报错；旧本地图/已有 `eagle_item_id` http(s) 不重复上传。真实 8788 未由 docs-qa 触发抓取/写入；qa/owner 以隔离验证。
- **全站 2.0s 限速/串行**：新 `app/crawl_policy.py`；默认 2.0s、`ARTIST_COLLECTOR_CRAWL_INTERVAL` 覆盖（非法回退 2.0；≤0 关闭；loopback 不等待）；爬虫单 worker；米画师/微博 `_DOWNLOAD_WORKERS=1`；importers Pixiv 详情串行。owner `tools/test_crawl_policy_links.py` 14/14，回归合计 85/85（owner 口径，docs-qa 未独立复跑）；最终后端 21800 已于 23:07:43 重启并加载最新代码；真实公网抓取/限速链路仍未真验（**21:52 后未再由 QA/Lead 发起真实 Pixiv 抓取**）。
- **X 关联链接只读**：`app/crawl_links.py` + `data/crawler/profiles/<artist_id>.json` sidecar；`GET /api/artists/<id>` 顶层 `linked_accounts`（无/损坏 `[]`，列表不返回；`crawl_artist` 非空才带）；只读不自动抓取/合并/改 curated，无合并 UI/清理。owner 证据 14/14 + 85/85；未做真实 X 抓取验证。
- **代表作预览压缩**：3281 文件中压缩 3225、跳过 56（not_smaller 33 + format_or_small 23）；8,931,507,753 → 1,815,285,292 B（-79.68%）；最长边 1600、JPEG q85；离线工具一次执行结果，未由 docs-qa 重跑，不代表实时自动压缩。

### 15.4 owner / QA 证据使用规则与未覆盖

- **数字归属**：QA 独立矩阵（A/B、C、D、E、F、G、H、I 等）与 owner 自测（Eagle gallery 178/0、rail 39、crawl links 85/85、Qt 旧套件等）分列；`data/logs/_nfqa_*` 中 10/2、45/4 等是中间失败/待修复口径，最终以 `data/logs/qa_round31.md` 为准，不把中间红/绿混写为终版。
- **未验证/待用户或 Lead 实体冒烟**：真实目录颜色 PATCH 与重启保留；真实收藏夹删除/重命名迁移；真实重新抓取（爬虫直传 Eagle 写路径）；真实 2.0s 限速与真实公网抓取链路生效；真实 X 抓取 `linked_accounts` 落盘；真实最新 Qt 最终重启后的实际交互（瀑布流/分隔条/960 自动展开/大师筛选/Eagle 画廊）——仅由 Lead 最终截图与 docs-qa 只读核对进程/health 确认窗口存在，未做实体人工逐项点击；真实登录采集/同步/DSH 重跑。**QA 报告 §5.3 明确未独立验证**：真实账号登录、真实 Eagle 写/解绑/同步、真实平台抓取、task-55 全局限速/X 关联链接、Eagle 画廊 UI 及 22:59 后新增项、DSH 实际重抽；最终桌面 Qt 在 QA 取证时点尚未启动（39164 于 22:43:32 关闭）。**网络边界**：真实网络登录/真实平台抓取限速链路未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。**最终运行态**：后端 PID 21800、Qt PID 6612；真实数据由用户实时写入 709→可能更多。docs-qa 未执行任何真实写。
- **已知取舍/风险**：瀑布流在封面宽高缺失/旧数据时回退六格（不是缺陷隐瞒）；drag clamp one-shot 边界在 QA 中间 H 45/4 中出现（P2，app-ui 已修，QA 22:59:20 复跑 49/0）；真实 Eagle 只读依赖本机 Eagle 运行（`available` 可随 Eagle 启动状态变化，22:41 只读为 true）；旧 `data/logs` 全部为私有证据。
- **旧命令不可对本轮误用**：`tools/verify_following.py`、`tools/final_verify.py`、`tools/test_following.py` 的旧 Web 口径/旧数字（1218/1218、166/166、934/0）均非 Round 31 Qtv 验收结果，README 已标历史；本轮 QA 回归应以其最终报告命令为准。
- **历史保留**：Round 31 中期回归 23/33 与 10 红灯（§14.3）、Round 28 QA 95/95 与 R10 21/21、Round 27 95/95 等均保留；不因本轮新结论删除/覆盖历史。

### 15.5 docs-qa 本轮文档改动与边界

- 改动：`README.md`（顶部 Round 31 收尾/进程快照与历史标注、§4.1/4.4/4.5、§11、§12 索引、新增 Round 31 收尾验收入口）、`docs/architecture.md`（顶部、§5.2、§9.2、§9.4、§7、§14、新增 §15）、`docs/manual-test.md`（顶部、新增 §11 手工模板）、`docs/qt-verification.md`（顶部、§14 标历史、新增本节 §15）、`docs/round31-notes.md`（工作底稿；状态同步）。临时补丁脚本 `docs/_round32_*_patch.py` 执行后删除。
- 未改：`data/logs/qa_round31.md`（QA 主写）、`docs/qt-requirements-audit.md`（QA 主写）、产品源码、tests、真实 `data/**`、Eagle、Chrome 扩展。docs-qa 未重启/停止真实服务或 Qt；22:43:32 的 Qt 关闭是用户/外部操作，不是 docs-qa 操作。
