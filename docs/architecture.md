# 画师收集器 · 架构与维护地图

> 更新：2026-12-19 23:12（Asia/Shanghai；docs-qa 在 20:05 Round 31 结构版基础上补 **Round 31 收尾 / Round 32 增补**：Eagle 画廊直读、大师评级、封面瀑布流与回退、收藏夹分隔条拉伸、目录颜色最终落盘、960 抓取自动展开、爬虫直传 Eagle / 全站 2.0s 限速、X 关联链接只读聚合；验收以 `data/logs/qa_round31.md` 与 [qt-verification.md](qt-verification.md) §15 为准，旧版数字保留为历史。维护者向：记录在盘源码的结构，不写死运行中的 PID/画师计数）。
> 实时数量与进程状态以 `GET /api/health`、`/api/stats` 及交付说明为准；验收数字见 [qt-verification.md](qt-verification.md)、[media-repair.md](media-repair.md)，用户操作见根 [README.md](../README.md)。
>
> **Round 31 收尾 / Round 32 增补（2026-12-19 23:12 更新；当前结构口径）**：在 Round 31 中期结构之上，新增/落盘：**封面默认瀑布流**（`MOSAIC_MAX_ROWS=3`，按自然宽高比 justified rows；宽高缺失/旧数据回退六格）、**收藏夹分隔条拖动**（默认 252px、220–420px、≤页宽 35%，双击复位，持久化 `artists/railWidth`）、**收藏夹目录颜色**（`folder.color` GET/PATCH，目录右键指定/清除并着色；画师卡颜色入口已移除，`artists.color` 仅兼容）、**详情中栏 Eagle 画廊直读**（`eagle_works`、只读媒体路由、相册 `(source, album_id)` 折叠、来源切换、回退）、**大师评级 `is_master`**（详情独立标记 + 首页筛选）、**960 抓取自动展开底部并保留上浮进度条**、**爬虫默认直传 Eagle**（不落新本地镜像；失败保留旧作品/旧图）、**全站爬虫/导入器公网请求共享 2.0s 最小间隔+串行**、**X 资料关联链接只读聚合 `linked_accounts`**（不自动合并/不自动抓他站）、**代表作预览压缩**（跳过 56：not_smaller 33 + format_or_small 23）。对应 §5.2、§9.2、§9.4 与 §15；QA 终版报告 `data/logs/qa_round31.md`（沿用 round31 编号，含 Round 32 收尾项），真实运行态只读快照见 §15.2。
>
> **Round 31 阶段结构说明（历史草稿；2026-12-19 20:05，被上方收尾版取代）**：主窗画师详情改为**右侧可拖动/可收起分栏**；查看器改为**居中面板 + 左上/右上双关闭 + 左右两侧悬浮箭头 + 黑区关闭**；详情改为**顶部横向画师信息 + 中部全宽作品/代表作 + 底部可折叠「爬虫与图片管理」**，代表作不再位于左栏；首页封面优先 `cover_works`、新增封面大小滑条、卡片多选拖动与右键重新抓取菜单；收藏夹新增右键删除（内置根保护、子夹内容迁移保留画师）、图标对齐、包含子文件夹记忆；关注页新增「待采集 · 未入档」快捷视图与「更新预览与信息」批量入档。20:19 用户修正颜色归属：颜色加在收藏夹目录树，不是画师卡；中间态的画师卡颜色已移除。
>
> **上一轮交付快照（2026-12-19 14:55 同步；历史，已被 17:10 round-28 取代；非架构常量，数据随用户操作变化）**：**14:18:58** 后端重启为 **PID 46964**，**14:21:07** 新版 Qt 为 **PID 46052**（旧 42396 已关闭；用户仍在使用）；docs-qa 14:20:45–14:21:29 只读：health ok / **462 位** / stats **2128 件**（pixiv 461 + xhs 1）、categories classified **365** / unclassified **97** / missing_subtags **0**、following **679 / new 218 / archived 461 / failed 87**（updated 12:14:30）、crawler **2 位 / 172 件**、folders **5**、Eagle **860 / linked 3**。**12:10 新一轮 QA 终版已于 14:45:10 落盘：95/95 PASS（0 FAIL/errors/flash、29 张 1440×900），隔离写 17/17、owner core 27/27；真实写/Eagle 写未执行**（详见 [qt-verification.md §12.7](qt-verification.md) 与 [qt-requirements-audit.md](qt-requirements-audit.md) §13）。此处不把 PID/计数写成契约；进程与模块实际连接方式见 §2/§5；owner/独立模块证据与已知边界见 [README.md](../README.md) §8/§11。
>
> **Round 28（历史，2026-12-19 15:14 后用户反馈：抓取进度 / 闪烁极小窗 / 文件夹树 / Eagle 提速；docs-qa 17:21 落盘、17:42 按 QA §14 对齐；已被 Round 31 取代）**：独立 QA round-28 于 **17:06:17** 用真实只读 8788（后端 PID 41160）+ 新版 Qt（PID 39028）重跑 N01–N10 + N00 → **95/95 PASS、0 FAIL、0 errors、0 monitor_flash、29 张 1440×900 截图**（`data/logs/_nfqa_qt_round28_v2.json`、`_nfqa_qt_round28_v2.stdout.log`；首跑 91/4 为脚本对实时旧分类值/计数格式的假阴性，非产品失败）。QA 报告 [`qt-requirements-audit.md`](qt-requirements-audit.md) **17:35:46 版**（84,092 B，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 + §14 为最终口径，§13 为第 12 轮历史）：QA 独立 **round-28 95/95**、**R10 隔离真实 HTTP 写路径 21/21 PASS**（17:22:56 唯一最终；8817 克隆 + 8818 mock Eagle；真实 10 文件 sha 未变、PID 41160 未变、mock Eagle 零写、副本已清、8817/8818 已关）、**task-39 进度/轮询/重试/取消套件 263/263 PASS**（offscreen+Fake；`_nfqa_qt_task39_progress.log`）；34 项矩阵 25 通过 / 4 部分（R15、R19、R28、R29）/ 0 未通过 / 0 进行中 / 4 未验证（R02、R22、R25、R31）/ 1 不适用（R04）。首轮 R10 中间 17/4 及 17/17 仅 driver 断言/字段口径迭代，非产品失败。**队友专项单列（QA 未独立复跑、不写入 QA 独立通过数）**：window-auditor `test_qt_popup_audit.py` 182/0；visual-qa 冻结后 960/1440/2560 为 143/143、143/143、142/142（203 截图、P2/P3 与失效绑定见 qt-verification §13.4）；iso-e2e 隔离真实 HTTP 40/40（G 真 Qt 59/59、I 45/45、J 10/10、R10 iso-e2e 12/12、E 7/7；真实库 73 文件 changed=0）。**真实写（真实 Eagle/同步/结构同步/真实外网抓取/真实登录/真实关注重试/真实 DSH 重跑）未由 QA/docs-qa 执行；真实 8788 只读；QA R10 只在隔离 8817/8818；QA 独立轮仅 1440×900。** docs-qa 17:20:58–17:21:27 只读：health pid 41160、**462 位 / 2128 件**（pixiv 461 + xhs 1）、categories classified 365 / unclassified 97 / missing_subtags 0、following **679 / new 218 / archived 461 / failed 87**（updated 12:14:30）、Eagle **860 / linked 3**、`/api/folders` 只读返回 8 项（跨层重名可见，名称见 `qt-verification.md` §13.1）、classify done `20261219-105540-4048e3` 171/171 written 74 kept 97 failed/skipped 0；17:36 复核仍 PID 41160、462 位、scheduler alive。以上为时间点快照，用户继续操作会变化。

## 1. 定位与边界

画师收集器是**单机、本机回环、文件存储**的画师档案与媒体整理工具：Qt 原生窗口负责交互，`app/server.py` 提供 JSON API，`tools/` 负责同步/Eagle/验收，Chrome 扩展只负责从已登录的关注页采集条目。

- 不依赖云端数据库或外部托管；`data/` 是唯一业务数据根（可备份/迁移）。
- 只有本机一个后端应写入一个 `data/`；本机回环地址不是公网服务。
- Eagle 是外部应用：本地只保存绑定/状态，只有同步任务才经 Eagle 本机 API 写入；媒体修复不碰 Eagle 库内副本。
- 旧「冷色网页版」及历史截图/计数已归档在 [`docs/legacy-web/`](legacy-web/)，不是当前主界面；`app/static/` 仅作为历史页面资源保留。

## 2. 一图总览

```mermaid
flowchart LR
    User[用户] -->|双击 / start.ps1| EXE[画师收集器.exe]
    EXE -->|启动或复用| DESK[app/desktop.py]
    EXE -->|首次| SRV[app/server.py · 127.0.0.1:8788]
    DESK -->|健康检查后打开| QT[Qt 主窗口 qt_app/]
    QT -->|HTTP JSON / media| SRV
    SRV --> CTX[AppContext / Repo / 各类 Manager]
    CTX --> DATA[(data/ 文件与本地媒体)]
    CTX -->|子进程| TOOLS[tools/sync_all.py · eagle_sync.py]
    TOOLS --> DATA
    TOOLS -->|本机 API| EAGLE[Eagle 桌面库]
    EXT[Chrome 扩展 · MV3] -->|POST /api/following/collect| SRV
    EXT -->|采集已登录关注页| WEB[Pixiv / X / … 页面]
    USER2[用户在 Qt 设置页登录] -->|本机浏览器登录| SRV
```

运行时进程关系（ASCII）：

```text
画师收集器.exe（WinExe 启动器）
  ├─ 无后端：拉起 pythonw app/desktop.py → 由 desktop 确保 app/server.py 运行 → Qt 主窗口
  └─ 后端已健康：复用 → 只开/复用 Qt 窗口
app/server.py（ThreadingHTTPServer，独立后台进程）
  ├─ Qt 窗口：关闭窗口不终止后端（定时刷新/Eagle 同步仍可运行）
  ├─ 子进程：tools/sync_all.py、tools/eagle_sync.py 等（shell=False、参数列表）
  └─ Chrome 扩展 / 测试脚本：本机 HTTP
```

## 3. 目录与职责

| 路径 | 职责 |
| --- | --- |
| `画师收集器.exe`、`start.ps1`、`stop.ps1` | 发布启动器、兼容转发、停止后端；自启动安装脚本亦在根目录 |
| `app/desktop.py` | 桌面入口：健康检查/复用或拉起后端、再启动 Qt；写 `data/logs/desktop.log` |
| `app/server.py` | 标准库 HTTP 服务、路由分派、`Repo`/`AppContext`、各 Manager、调度器 |
| `app/curated_lock.py` | `artists.json` 的跨进程共享写锁（`artists.json.lock`） |
| `app/following.py` | 关注收件箱、手动更新预览、预览导入、头像下载与域名安全约束 |
| `app/crawler.py` + `app/crawler_sites_*.py` | 八平台爬虫模型、Cookie 注入、按站抓取、媒体落盘 |
| `app/crawler_auth.py`、`app/crawler_login.py` | 浏览器登录状态机与本地 Cookie 保存（属敏感数据） |
| `app/importers.py` | Pixiv/X/Twitter/微博等主页导入、媒体快照/提交/回滚 |
| `app/dsh_classify.py` | DSH 自动分类 runner：子进程、校验、备份、原子合并写回 |
| `app/media_repair.py` | 扫描本地图片/WebM，按原地址重下并原子替换 |
| `app/eagle_links.py` 等 | Eagle 文件夹只读、本地绑定；`tools/eagle_sync.py` 执行同步（无 `app/eagle_sync.py`） |
| `app/folders.py`、`app/categories.py` | 本地收藏夹树、主分类/二级分类规范与计数 |
| `qt_app/` | 唯一主 UI：`main.py`、`shell.py`、`api.py`、`images.py`、`theme.py`、`pages/`、`widgets/` |
| `launcher/` | 启动器构建/使用/排障说明（`README.md`） |
| `extension/` | Chrome MV3 关注采集插件（`manifest.json`、`background.js`、`content/`、`popup.*`、`shared/sites.js`） |
| `tools/` | 同步、策展、Eagle 同步、启动器/扩展打包、数据检查与全部验收脚本 |
| `data/` | 运行数据（**不入 Git**）：索引 JSON、媒体、日志、备份 |
| `docs/` | 当前文档；`docs/legacy-web/` 为已归档历史材料 |
| `app/screenshots/`、`tools/_probe/`、`tools/_` | 私有验收截图/探针/日志（**不入 Git**） |

## 4. 启动、停止与健康

1. 用户双击 exe（或 `start.ps1` 转发）；启动器按配置查找 Python，以 `pythonw` 运行 `app/desktop.py` 后自身立即退出，日志位于 `data/logs/launcher-exe.log`。
2. `desktop.py` 检查本机健康接口：已有本应用的健康后端则复用，否则拉起 `app/server.py`；随后加载 `qt_app.main` 并打开窗口。
3. `server.py` 默认只监听 `127.0.0.1:8788`；`--port` 可改端口，`--data-dir/--media-dir/--tools-dir` 用于隔离；`--no-scheduler` 关闭定时任务（仅建议验收使用）。
4. 常见日志：`data/logs/launcher-exe.log`、`desktop.log`、`server.out.log`、`server.err.log`；后端运行期输出与任务日志在 `data/logs/`。
5. 停止：先关 Qt 窗口，再运行根 `stop.ps1`；脚本按 `data/server.pid` 与 `python … app/server.py` 命令行匹配停止后端（不会关闭 Chrome/Eagle；无 pid 文件时有命令行兜底）。正常情况下直接重新双击 exe 即可。
6. `--check` 只报告状态，不重启进程；`--debug` 为兼容透传参数，Qt 没有网页 devtools。细节、哈希与实测见 [launcher/README.md](../launcher/README.md)。

## 5. Qt 界面层（`qt_app/`）

- `shell.py`：`MainWindow` 持有顶栏、`QStackedWidget`、异步任务池、**右侧画师详情分栏**与**单窗口内嵌覆盖层 host**；`PAGE_SPECS` 固定 5 页（画师档案 / 关注列表 / 爬虫列表 / Eagle 档案 / 设置），页面类按需 `importlib` 加载；`Ctrl+1..5` 切页、`F5/Ctrl+R` 刷新；覆盖层生命周期见 §5.1，右侧详情/查看器 Round 31 几何见 §5.2。
- `api.py`：`ApiClient` 封装 `requests.Session` 调本机后端，统一抛 `ApiError`；调用方在后台线程执行，信号回主线程更新控件。
- `pages/`：`artists_page.py` 负责档案列表、收藏夹/分类/搜索、DSH 状态与分类筛选；`following_page.py` 消费关注收件箱与批量操作；`crawler_page.py` 管理抓取目标/项目；`eagle_page.py` 为 Eagle 关联与媒体修复入口；`settings_page.py` 保存设置、浏览器登录与 Cookie 状态。
- `widgets/`：`artist_dialog.py`（Round 31 收尾：顶部横向画师信息、中栏优先 `eagle_works` 直读画廊/相册折叠/来源切换、底部可折叠「爬虫与图片管理」并在抓取时自动展开；分类编辑、逐平台抓取、Eagle 搜索/绑定、大师评级/收藏/置顶等保留）、`image_viewer.py`（静态/视频查看；内嵌居中面板；左上/右上双关闭；左右两侧悬浮 46×46 上一张/下一张按钮；底部鸟瞰条；原生解码失败回退 ffmpeg→GIF→QMovie，见验收报告）、`classify_dialog.py`、`category_filter.py`（主/二级分类、搜索、文件夹、大师评级与“已爬取”AND 筛选）、`following_row.py`、`folder_rail.py`（文件夹树、子夹新建/重命名/拖动、右键删除与内置根保护、图标槽对齐、右键「指定颜色」与目录行着色）、`artist_grid.py`（`cover_works` 优先、默认自然比例瀑布流/尺寸缺失回退六格、多选拖动、右键菜单、70–150% 缩放；无画师颜色入口）、`common.py`。
- UI 只通过后端 API 读写；不要绕过 API 直接改 `data/`。**关闭窗口不会取消后端任务**；DSH 对话框关闭只停本地轮询，可重开恢复，`_closed` 用来防止已关闭页面的迟到刷新。

### 5.1 单窗口内嵌覆盖层（Round 30 架构；Round 31 起画师详情改右侧分栏，不再走 overlay）

目标是不再为二级界面弹新的顶层窗口：二级界面都是 `MainWindow` 内部受管子控件，切换时无闪窗、不丢主窗口，窗口关闭时集中释放。**Round 31 变更**：画师详情不再是 overlay 栈成员，而在主区水平 `QSplitter` 右侧的 `detailHost` 中展示（可拖动/收起，见 §5.2）；overlay 栈继续承载查看器（居中面板）、DSH 分类、旧兼容详情等；下方表格中画师详情旧 `fill=True` 行为仅作 Round 30 历史/兼容说明。

```text
MainWindow
├─ topBar（顶栏/导航）
├─ contentRoot
│  ├─ left rail / page stack（五页）
│  └─ overlayHost（QWidget，空栈时 hidden；位于页面上方、Toast 下方）
├─ Toast（始终在覆盖层上方）
└─ overlay stack（逻辑栈，非布局）：[artistDetail] → [imageViewer] → [...]
```

- **host 与几何**：`MainWindow._overlay_host` 是 `contentRoot` 的子控件，`objectName="overlayHost"`，初始隐藏；`resizeEvent` 调 `_sync_overlay_geometry()`。`overlay_host()` / `overlay_active` 为页面/测试提供只读入口。`_layout_overlays()` 对 `fill=True` 的对话框铺满 host；`fill=False`（DSH 面板）保持构造尺寸并居中，收窄到 `host - 48px`。
- **压栈 API**：统一用 `open_embedded(dialog, fill=True, on_closed=None, refresh_on_close=False)`（兼容别名 `push_overlay`）。`_prepare_embedded()` 必须先 `setParent(host)` 再改为 `Qt.Widget`、`setModal(False)`、`Qt.NonModal`，避免先作为顶层窗闪现；旧式直接 `exec_()` 不再是新路径。重复打开同一实例仅 `show/raise`，不重复压栈。
- **出栈与回退**：`_on_overlay_closed()` 从 `_overlay_stack` 弹出并 `hide()/deleteLater()`；若栈内仍有下层（例如从详情打开的查看器），重新 `show/raise` 下层并恢复焦点与布局；栈清空后才隐藏 host，且仅当 `refresh_on_close=True` 时刷新当前页与标签计数（`_refresh_after_overlay()`）。`MainWindow.closeEvent` 调 `_shutdown_overlays()`，`_overlay_closing_all` 防止关闭/刷新竞态。`finished`/`closed` 信号均接同一出栈逻辑。
- **档位与调用者**：

| 二级界面 | 入口 | 入栈参数 | 说明 |
| --- | --- | --- | --- |
| 画师详情 `ArtistDetailDialog` | 画师档案页双击/查看 | **Round 31：右侧 `detailHost` 分栏（不再是 overlay）**；旧 `fill=True` 仅历史/兼容 | `show_artist` 调 `shell.show_artist(artist, page)`，右侧分栏显示并记忆拖动比例（0.25–0.80）；`collapse_artist_panel()` 收起后返回；切页先收起。查看器在详情之上以居中 overlay 打开；旧 `overlay` 详情路径不再作为新入口。 |
| 图片查看器 `ImageViewerDialog(embedded=True)` | 详情/列表的图片 | `fill=True` | `open_viewer` 在 host 上打开并压栈；关闭查看器回到下层详情；没有详情时回到页面并隐藏 host。`ImageViewerDialog` 仍支持旧的独立/测试构造，内嵌模式拒绝 `exec_()`。 |
| DSH 自动分类 `ClassifyDialog` | 详情/档案页 DSH 按钮 | `fill=False`（居中） | 通过 `shell.open_embedded` 非模态嵌入，后台轮询在关闭时仅停本地轮询；后端任务继续，重开可恢复；`artists_page._closed` 与 `_on_dsh_embedded_closed` 防止迟到回调写已关页面。无 shell 嵌入能力时保留 `exec_()` 兼容分支。 |
| 文件夹树创建/重命名/拖动（task-40，冻结版 16:20:23） | `FolderRail` 根级「浏览」右端 `+`、各层文件夹行 `+`（第 1/2/3 层规则见下） | 页内 `QLineEdit`（不占覆盖栈） | 顶层根夹/子夹创建；双击原地重命名（Enter 确认、Esc 取消、失焦提交、空名/重名拒绝，不再用 `QInputDialog`）；拖拽重挂/重排（≤3 层、禁止自身/后代、同级/根级重排）；缩进约 14–18px/级；保留 `MAX_FOLDER_DEPTH=3`（第 4 层后端 400）。新建成功后父级自动展开并显示新夹；**无自动选中/滚动**。真实 create/rename/drag/delete 仅 Fake/隔离，未在真实库点写。证据：`test_qt_folder_tree_new_round.py` 45/0、`test_qt_folder_tree.py` 120/0、`test_qt_category_filter.py` 238/0（含「包含子文件夹收藏」）。 |

- **查看器 Round 31 布局（viewer-dev 20:11 复核；取代 13:11 底部按钮定稿）**：`ImageViewerDialog` 的 `viewerPrev`（`‹ 上一张`）/`viewerNext`（`下一张 ›`）改为舞台左右两侧中部的悬浮圆形箭头，由 `_nav_btn()` 创建（`qt_app/widgets/image_viewer.py`），`_reposition_nav_buttons` 负责定位（46×46；宿主宽 ≥720 时 inset 18，否则 10）；不是底部 caption 行，旧 34px/最小宽 92px 的底部按钮不再创建，底部仅保留鸟瞰缩略图/缩放等。关闭为左上 `viewerCloseLeft` 和右上 `viewerClose` 两个 ×（36×36）+ 点击外圈半透明黑遮罩 + Esc。`shell._layout_overlays` 把内嵌查看器居中排成约 **72%×78%**（最小 900×580）的面板，外圈 `rgba(6,8,12,196)`。箭头/键盘 `←/→` 共用 `go_prev()/go_next()` 索引边界：首项禁用上一张、末项禁用下一张、单项/空列表两者禁用、**不循环**；禁用时 tooltip “已经是第一张/最后一张”，焦点拉回当前 stage/video，点击后焦点留在查看器内。缩放、鸟瞰缩略图条、复制、打开原帖、视频回退保留。内嵌模式仍非顶层、`Qt.NonModal`、无 `windowHandle`，由 shell 提供布局在 overlay host 内居中；`hide()` 仅隐藏、不销毁、不发 `closed`，再 `show()` 可继续；仅 ×/Esc/黑区/`close_viewer`/`reject`/`done`/`closeEvent` 经幂等 `_shutdown` → `closed` 一次 + `finished` + hide，关闭查看器回到下层详情；顶层 `exec_()` 仅旧兼容/测试调用，embedded 下调 `exec_()` 抛 `RuntimeError`。**证据（viewer-dev 专项，非 QA 独立数）**：20:11 复核真 MainWindow **50/50**、embed **100/100**、静态 **59/59**、视频 offscreen **19/19** + 真 Windows QPA **22/22**、errors=0；截图 `app/screenshots/qt/viewer_shell_{960,1440,1920,2560}.png` 与公共别名 `viewer_panel_1440.png`/`viewer_embedded_1440.png`/`viewer_embedded_960.png`/`viewer_panel_1920.png`；报告 `tools/_probe/qt_viewer/round31/REPORT.md`；`tools/test_qt_image_viewer_webm.py` 不存在，视频回归实际为 offscreen/真 QPA 探针；960 测试临时放开 MainWindow 最小宽（产品 min 1020×660，viewer min 900×580）。旧 12:10 轮 61/61 等为历史。
- **已爬取筛选**：`category_filter.py` 的 `is_crawled_artist(artist)` 只认 `crawler_count > 0`（已抓取作品数，缺失/非法按 0，不把旧字段缺失误判为已爬取）；`crawled_btn` 显示 `已爬取 N`，与主分类/二级分类/搜索/文件夹 AND 叠加，筛选摘要中出现“已爬取”。该筛选只影响显示，不改数据。
- **实现约束**：内嵌 dialog 不得自己 `setWindowFlags(Qt.Dialog)`/`exec_()`；不要直接 `deleteLater()` 一个未出栈的覆盖层；页面刷新通过 shell/信号回主线程；测试用 `overlay_host()`、`overlay_active` 与 `QApplication.topLevelWidgets()` 断言“无新增顶层窗口”。兼容旧的独立 `exec_()` 分支仅用于无 shell 单元测试/历史调用，不能作为真实入口。
- **验收边界**：源码落点与逻辑如上；真 Windows QPA 无闪窗、键盘/焦点、查看器回退、DSH 关闭恢复、子夹创建、已爬取组合筛选与多图抓取的实测结果统一记在 [qt-verification.md](qt-verification.md) 与 [qt-requirements-audit.md](qt-requirements-audit.md)（最终版 17:35:46，84,092 B；§14 最新、§13 为第 12 轮历史）。上一轮 QA 终版（14:45:10，历史）已通过 95/95；本轮 17:10 QA 独立 round-28 **95/95**、**R10 隔离真实 HTTP 21/21**（17:22:56）、**task-39 进度 263/263**；window 182/0、visual 三档 143/143/142、iso-e2e 40/40（G 59/59、I 45/45、J 10/10、R10 iso-e2e 12/12、E 7/7）为队友/owner 专项证据，不冒充 QA 独立数。34 项矩阵：通过 25 / 部分 4（R15、R19、R28、R29）/ 未通过 0 / 进行中 0 / 未验证 4（R02、R22、R25、R31）/ 不适用 1（R04）。详见顶部、[qt-verification.md](qt-verification.md) §13 与 [qt-requirements-audit.md](qt-requirements-audit.md) §14；子夹/文件夹树、自动填、多图抓取由专项补测，不写成 QA 95 项内部通过；真实写/Eagle 写/外网/登录边界保留。

- **Round 28（历史）交互与窗口补丁（详见 [qt-verification.md](qt-verification.md) §13）**：`artist_dialog.py`（冻结 sha256 `c48d10eab14c50591c3651d356b593fc8feb2bb5cc761320b8ee988b2885e504`，16:50:51）在点击抓取后新增可见阶段/进度文本与约 2.5s 轻量状态轮询，避免整页重建闪烁；失败可重试/取消，已有目标不被覆盖、不误标 dirty/触发 PATCH；`pixiv_<digits>` 自动填仅空值。闪烁极小原生窗口根因是尚未显示的父窗下的子 `QLabel`/子 Widget 被短暂提升为顶层、`clear_layout` 未 `hide`；`qt_app/widgets/common.py:224-231` 与 `artist_dialog` quiet-clear/父窗保护修复，window-auditor 182/0，QA round-28 `monitor_flash=0`。`category_filter.py` 新增「包含子文件夹收藏」，与搜索/主分类/已爬取 AND 叠加。

### 5.2 Round 31 交互结构（详情右栏、查看器居中、封面/收藏夹、关注待采集）

本轮以在盘 `qt_app/` 源码为准；更细的逐条源码/文档对照见 [round31-notes.md](round31-notes.md)。

**A. 主窗右侧画师详情**

- `qt_app/shell.py`：主内容区为水平 `QSplitter`（`mainSplitter`），左为页面 stack，右为 `detailHost`（objectName `detailHost`，最小宽 620，初始隐藏，stretch 1/0，`handleWidth 6`）。`show_artist/open_artist` 将 `ArtistDetailDialog` 放入右栏，不再压 overlay 栈；`_on_splitter_moved` 记忆 `_detail_ratio = clamp(right/total, 0.25, 0.80)`，`_apply_detail_split` 限制范围；`collapse_artist_panel()` 收起右栏并清理当前详情；切换页面先收起。
- `qt_app/widgets/artist_dialog.py`：`_header_mode=True` 时 `_arrange_body("header_top")`——顶部 `left_frame` 横向整行（内三列：头像/身份/账号与标签、收藏夹分类、简介/链接）；中部 `mid_frame` 全宽放作品；底部 `right_frame` 横向整行放「爬虫与图片管理」并**可折叠**（`dtCrawlerCollapseBtn`、`dtRightTitle`/`dtRightSub`）。高度 <1000 且用户未手动切换时默认折叠底部；点击后记住偏好。`_render_middle()` 有完整作品时显示 `WorkGrid`；没有作品却有代表作时在**中栏**显示代表作（`_make_middle_reps()`，`dtMidReps` 仅为旧测试兼容保留），左栏不再有代表作区。分类编辑/DSH/Eagle/逐平台抓取/自动填等旧能力保留在头部/底部对应区域。

**B. 查看器（`image_viewer.py` + `shell._layout_overlays`）**

- 居中有边距的面板：`kind == "viewer"` 时宽约宿主 72%、高约宿主 78%，最小 900×580、四周约 48px；外遮罩 `rgba(6,8,12,196)`，点击黑区关闭；面板不铺满 host。
- 左上 `viewerCloseLeft`（36×36）与右上 `viewerClose` 均可关闭；`viewerPrev`/`viewerNext` 由 `_nav_btn()` 创建为 `_media_stack` 子控件，**46×46 悬浮在左右两侧中部**，`_reposition_nav_buttons()` 随 `resizeEvent` 重算并避开底部缩放栏（宿主宽 ≥720 时 inset 18，否则 10）；底部不再创建「上一张/下一张」按钮。`←/→` 仍逐张切换，首尾禁用不回绕；`Esc`/关闭回到下层；底部鸟瞰条/缩放/复制/原帖/视频回退等保留。

**C. 卡片、封面与右键**

- `artist_grid.py`：封面优先 `cover_works`（后端最新最多 6 张不同作品首图）；**默认按自然宽高比排成瀑布流（justified rows，`MOSAIC_MAX_ROWS=3`）**，不再把“最多 6 格”当默认版式；封面宽高缺失/旧数据或不足时回退原 3×2 六格；空时回退 `representative_works`/占位。完成爬虫后按新数据刷新封面。`set_zoom_scale`/`set_cover_zoom` 支持 70–150%，即时重排并保留滚动位置。
- 右键菜单（**Round 31 20:19 用户修正后当前契约；收尾已按 app-ui 代码移除画师颜色入口**）：打开画师档案、重新抓取、收藏/置顶、移动到收藏夹、打开原平台主页、删除档案。20:00 左右中间态曾加入「指定颜色」子菜单（`_color_icon(hex)` 用 `drawEllipse(QRectF(1.5,1.5,size-3,size-3))` 修崩溃）与卡片左缘色条，但 20:19 用户明确“不是这里带颜色，我要的是目录带颜色”；该卡片颜色菜单/色条已移除并记废弃历史；颜色功能在 `folder_rail.py` 的目录右键与行着色（见下）。
- 多选：Ctrl/Shift 点选、Ctrl+A；可拖动多张卡片到文件夹树移动归类，或同级拖动重排；右键未选中项先单选，已选保持多选。`set_zoom_scale` 支持 70–150%、默认 100%，`set_zoom_scale`/`set_cover_zoom` 即时重排；`artists_page.py` 的 `artistCoverZoomBar` 含滑条 `artistCoverZoom`、百分比 `artistCoverZoomValue`、`artistCoverZoomReset`，`QSettings` 持久化，拖动保持滚动位置。
- 「重新抓取」：`artists_page._crawl_targets_for(artist)` 优先 `crawler_targets`，否则由 Pixiv/Twitter(X)/Bilibili 字段推断；`_recrawl_artist` 发 `POST /api/crawler {artist_id, targets, sync_eagle: true}`（timeout 30s），成功后刷新卡片并 toast「已开始重新抓取，完成后会自动更新封面与 Eagle。」；无目标提示先填目标。**会触发真实抓取/写 Eagle，真实环境须用户主动确认，QA 只在隔离/mock 测。**

**D. 收藏夹树与「包含子文件夹收藏」**

- `folder_rail.py`：`BUILTIN_ROOT_IDS` 当前为 **4 个**（`f_root_artist` 画师、`f_root_outfit` 穿搭、`f_root_coser` Coser、`f_root_news` 游戏/资讯；与 `app/folders.py` `DEFAULT_ROOT_FOLDERS` 一致）。内置根右键「删除文件夹…」禁用并提示「内置根文件夹不可删除。」；自定义根/子夹可删：子夹菜单「删除子文件夹…」，tooltip「删除这个文件夹及其所有子文件夹；其中的画师会保留并迁移到父文件夹」。`deleteRequested` → `artists_page._delete_folder()`：危险确认框默认取消 → `DELETE /api/folders/<id>` → 分页重拉画师/树/计数/选中，若当前筛选位于被删子树则回到父级/全部，失败提示；`_folder_delete_inflight` 防重入；后端迁移画师，**不删档案/Eagle**。
- **收藏夹目录颜色（Round 31 收尾已落盘；20:19 用户修正）**：用户明确“要的是目录带颜色”，颜色从画师卡移到**目录树**。后端 `app/folders.py`/`server.py` 为 folder 增加 `color` 字段：GET 返回、PATCH `/api/folders/<id>` 更新（合法色/空值清除/非法值 400/持久化与备份；以落地代码与 QA 专项为准）；前端 `folder_rail.py` 右键菜单「指定颜色」弹出调色板，选定后目录行着色（展开/折叠/选中态可辨），保存到后端并在重启后保留、可清除；**不再为画师卡提供右键「指定颜色」或左缘色条**，`artist_grid.py` 的相关菜单/绘制与 `artists_page.py` 相关路径已移除；后端 `artists.color` 仅保留兼容、不显示。docs-qa 真实只读 22:41 时 39/39 节点带 color、8 个非空；真实写 PATCH 未由 docs-qa 执行。
- 图标对齐：`_icon_rect`、`_draw_filter_icon` 与 chevron 独立槽；`_row_icon_x` 让图标列与文字起点对齐（`tools/test_qt_folder_align.py`）。行内双击重命名、拖拽移动/重排保留；`plan_update_folder` 校验最大深度 3、同级不重名、不能移入自身/后代。
- `artists_page.py`：`artistIncludeSubfolders`（「包含子文件夹收藏」）默认勾选；`QSettings("ArtistCollector","QtApp")` 按筛选 key 记 `artists/includeSubfolders`；传给 API `include_subfolders`；关闭时只筛当前夹；与搜索/分类/平台/已爬取 AND 叠加，scope 文案显示当前口径。

**E. 关注页「待采集 · 未入档」**

- `following_page.py`：`QUICK_OPTIONS` 为全部 / 待采集 · 未入档（`new_count`）/ 已入档（`archived_count`）/ 抓取失败（`failed_count`）；`followingQuick_new` 在平台/搜索条件之上只显示 `in_archive=false`，横幅 `followingPendingBanner` 显示待采集数/提示/清除筛选/空态。
- `_on_refresh_pending()`：仅对当前筛选下未入档且 `preview_supported` 的条目按每批 4 位调用 refresh；后端先自动 import 建档，完成重拉后已入档条目自动移出待采集。若当前筛选待采集只有小红书（或仅头像）等不支持项，提示「当前筛选的待采集只有小红书（或仅头像）条目：仅保留头像，不支持自动更新预览；可单行「加入档案」移出待采集。」；单行「更新预览与信息」/取消/部分失败/HTTP 中断恢复保留。旧交互与旧 85 项 fake 兼容。

> Round 31 收尾验收状态：独立 QA 终版报告见 `data/logs/qa_round31.md`（沿用 round31 编号，含 Round 32 收尾项；§15 与 [qt-verification.md](qt-verification.md) §15 为 docs-qa 汇总；旧报告 17:35:46 版仅历史）；真实 8788 只读，真实 Eagle 写/外网抓取/登录未由 docs-qa 执行；21:52 用户转来 Pixiv 过度访问提醒后停止真实 Pixiv 抓取，未再由 QA/Lead 发起真实 Pixiv 抓取。QA 独立终版 **586 PASS / 0 FAIL**（22:59 前最后复跑；A/B 76、D 192、E 50、G 112、H 49、R32 后端 20 + Eagle 只读 12 + 大师 UI 16 + 拼图 59）；三处中途 P2（D 遮挡、H clamp、拼图偏移）已修复，无未解决 P0/P1、1 条 P3 观察；QA 报告取证时最终桌面 Qt 尚未启动，随后最终 Qt PID 6612 于 23:08:56 启动并由 Lead 23:09 截图确认、docs-qa 23:10 只读核对（非 QA 独立点击验收）；真实登录/Eagle 写/抓取/task-55/Eagle 画廊 UI/22:59 后改动/真实限速链路未独立验证；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败。

## 6. 后端分层与 API

- `server.py`：`ThreadingHTTPServer` + `ArtistArchiveHandler`；`_handle` 预读请求体后 `_dispatch_api` 分支处理。统一 `ApiError` JSON 错误、OPTIONS 204、`/static/*` 与 `/media/*` 静态服务。
- `Config → AppContext → Repo / SettingsStore / EagleManager / CrawlerManager / SyncManager / Scheduler` 组成运行上下文；`Repo` 管理 `curated` 与 `imported` 镜像读写、备份与字段白名单。
- 路由按功能分组，而不是每个模块自起 HTTP 服务：following 分支委托 `app/following.py`；爬虫、分类、Eagle、媒体修复分别调用相应模块；同步/Eagle 同步经 Manager 以子进程运行 `tools/`。
- 常用端点：`/api/health`、`/api/stats`、`/api/artists`（列表/单条/新增/导入/PATCH）、`/api/categories`、`/api/folders`、`/api/following*`、`/api/crawler*`、`/api/crawler-auth*`、`/api/classify*`、`/api/eagle/*`、`/api/settings`、`/api/sync*`。完整方法/请求体与字段约束见根 README 的 API 摘要和对应模块文档；开发前先在 `server.py` 查实际分支与权限/错误语义。
- `/media/**` 只映射媒体根；Range/206 支持视频拖动；不要用未校验路径拼接。修复后媒体与旧备份的语义见 [media-repair.md](media-repair.md)。

## 7. 数据布局（`data/`）

| 文件/目录 | 内容与写入方 |
| --- | --- |
| `curated/artists.json` | 主档案库（`artists`、统计/元数据）；后端写路由、导入/策展工具、DSH 写回；自动 `.bak` |
| `imported/artists.json` | 导入来源/关注导入镜像；与 curated 同步更新，不替代主库 |
| `following_inbox.json` | 扩展采集的待处理条目；加入档案/更新预览/移除等操作更新；自动 `.bak` |
| `settings.json` | 调度、来源、`safe_mode`、`sync_eagle` 等开关 |
| `crawler_state.json`、`crawler/works/*.json` | 爬虫任务状态与按画师/作品的结果索引；媒体位于媒体根 |
| `crawler_auth.json` | 浏览器登录 Cookie（**机密**；仅成功后保存，绝不打日志或提交仓库） |
| `eagle_state.json` | Eagle 根、文件夹映射/导入状态（本地镜像；Eagle 内真实数据由同步写） |
| `folders.json`、`classify_state.json`、`sync_state.json` | 收藏夹树、分类任务状态、最近同步状态 |
| `images/`、`imported/`、`raw/` | 本地媒体与原始元数据；`images/imported/<artist_id>/avatar.*` 为头像 |
| `logs/` | 任务/服务日志与 DSH 每批记录（可能含本机路径/提示词，脱敏后仍属私有证据） |

- `artists` 中常用字段：`id/name/platform/profile_url/avatar/bio`、`representative_works[]`、`social_links`、`main_tag/sub_tags/style_tags`、`category/categories`、`tags/notes_note`、`following_order/unread_count`、`eagle_folder_id`、`classified_by/classified_at`、`preview_updated_at`。字段白名单以 `Repo` PATCH 为准。
- `following_inbox.json` 的 `entries` 以稳定键去重，每条记录采集/导入/更新/失败状态；由 `following.py` 统一维护，前端不要自造字段。
- `data/` 整体不入 Git；备份前建议停后端后复制整个 `data/`（包括需要的 `crawler_auth.json`），恢复后检查 Eagle 关联路径与媒体目录。

## 8. 写锁与并发（重点）

- **单写者约定**：一个数据目录同时只运行一个写入后端。Qt、Chrome 扩展、命令行工具通过该后端（或共享文件锁）协作，不要手工拼写 JSON。
- **curated 共享锁**：`app/curated_lock.py` 在 `artists.json` 同目录固定使用 `artists.json.lock`（保留不删），Windows 用 `msvcrt.locking`、POSIX 用 `fcntl.flock`；轮询 0.05s，可设超时/取消，同进程同线程可重入。
- **锁序**：统一为 **curated 共享锁 → `Repo._lock`**；`tools/` 只取共享锁。不要反向获取，避免死锁。
- **读改写操作**：后端写路由在共享锁内执行“读最新→校验→只改目标字段→备份→原子替换→写后校验”；DSH runner 合并不是整文件覆盖，而是在锁内重读最新库、按目标 id 合并、写后校验。`tools/sync_all.py` 爬取阶段不持锁，最终写回用 baseline/latest/updated 三路字段级合并，保留并发用户的改动与删除。`tools/curate.py` 读→写全过程持锁。
- **不在锁内做慢 I/O**：爬取下载、浏览器登录、Eagle API、DSH 子进程/网络等不应持有 curated 锁；先准备结果，再短时间锁内合并写回。媒体修复的下载在锁外，索引替换用临时文件 + `os.replace`。
- **原子写**：JSON 先写同目录临时文件并替换；关键索引保留 `.bak` 或 `.bak-dsh-*`。失败应返回错误并保留旧文件，不假装成功。
- **并发边界**：用户同时执行批量导入、刷新预览、DSH 分类、Eagle 同步时，仍建议错峰并在完成后检查计数；程序已尽量合并，但外部平台/Eagle 写入不是事务性的。验收中通过隔离副本验证锁/合并逻辑，不对真实库做并发破坏性测试。

## 9. 关键数据流

### 9.1 关注采集 → 预览 → 档案

1. 用户在 Chrome 手动登录并打开关注页；扩展 `content/collector.js` 读取页面/翻页，`background.js` 聚合后调用 `POST /api/following/collect`（`owner` 字段隔离不同浏览器/账号来源）。
2. 后端去重写入 `following_inbox.json`；非法/缺字段条目跳过并在响应计数。
3. Qt「关注列表」读取 `GET /api/following`，筛选/刷新后对单条或批量调用 `POST /api/following/import`（加入档案/头像）或 `POST /api/following/refresh`（手动更新预览）。
4. 预览/头像由 `following.py` 调导入器/爬虫来源函数，下载受大小/魔数/类型/私网地址校验；成功后更新镜像/收件箱，失败保留旧值并记录错误。小红书仅做头像/条目，不抓主页全量；Gelbooru 无关注列表。
5. `remove` 只从收件箱移除，不删除已建档案；扩展开关与未连接场景见 [following.md](following.md) 与 [extension/README.md](../extension/README.md)。

### 9.2 爬虫与作品

- Qt 爬虫页/API 配置平台目标（Pixiv ID/用户名、URL 等）；`CrawlerManager` 以子进程/调用方式执行 `app/crawler.py`，各来源隔离，单站失败不中断其他站。
- 作品媒体下载、校验、临时文件写入与 `os.replace`；视频目标格式为 `.webm`；`safe_mode` 复用敏感词口径。Cookie 由 `crawler_auth.py` 在本机保存/读取，爬虫运行前校验来源;`crawler_state.json` 记录任务状态。
- 每次抓取/观看结果以实际文件与索引为准；不要绕过下载器直接拼外链。
- **逐平台手动抓取**（12:10 轮）：`POST /api/crawler` 接受 `artist_id`、`targets` 与可选 `platform`；非空 `platform` 必须是 `CRAWLER_PLATFORMS` 之一（否则 400 `invalid_platform`），且该平台的活跃目标必须已填写（否则 400 `empty_targets`）；有任务运行时 409 `crawler_busy`。`POST /api/crawler/run` 同样接受可选 `platform` 与 `artist_id`（缺省为所有含该平台目标且有目标的画师）；`CrawlerManager.start(..., only_platform=platform)` 传给抓取器，worker 只运行该平台的活跃目标；未填平台的旧路径仍抓全部目标。成功后返回 202 和 `job`。平台标签与错误文案见 `CRAWLER_LABELS`；真实单平台抓取由用户/QA 冒烟，隔离测试见 [qt-verification.md](qt-verification.md)。
- **Pixiv 多图抓全**：`_pixiv_detail()` 读取 `pageCount`（上限 `_PIXIV_MAX_PAGES=200`），按页拆出 `_page_candidates`；`_pixiv_page_variant_urls()` 按 `original→regular→small→thumb→mini` 选择每页地址并改写页标记，缺 original 时退回选中地址。多页帖每页是独立候选：`key="pixiv_<illust_id>_p<0基页码>"`、`work_id="<illust_id>_p<页码>"`、`media_index=page_index+1`，`original_url` 保留逐页原图地址；单页保持旧键 `pixiv_<id>` 不变。`_crawl_pixiv_source()` 把 `_page_candidates` 展开后逐页并发下载，某一页失败只记入错误，不丢弃同帖其他页；对外公开作品字段由 `_public_work()` 剥离私有字段。注意：下载文件名/去重键随 `_p<index>` 变化，旧单页索引兼容；多页截图/计数与真实回归以验收报告为准。

### 9.3 DSH 自动分类

- 后端 `dsh_classify.py` 调本机 DSH CLI headless（只读权限 + 专用补丁）逐批分析；runner 负责输入校验、结果校验、备份、锁内合并与状态文件；API 为 `/api/classify/run|status|cancel`。
- 模式：`unclassified`（未分类画师）与 `missing_subtags`（只补齐画师二级分类，不改主分类）；信息不足的条目会被有意保留未分类，不是失败。
- Qt `classify_dialog.py` 仅在用户点击后启动，轮询状态、可取消/重试；关闭对话框不取消后台任务。任务历史在 `data/logs/dsh_classify_runs/`，结果状态在 `classify_state.json`。
- DSH 凭据由 DSH 子进程从其自身存储解析，本模块不读取/记录 API key。

### 9.4 Eagle 与同步

- `app/eagle_links.py` 只读 Eagle `/api/folder/list`（超时/失败降级为本地 state 视图）；绑定/解绑只更新本地 `eagle_folder_id` 与 `eagle_state.json` 映射，**不删除或移动 Eagle 文件夹**。
- Eagle 页“同步”交由 `EagleManager` 运行 `tools/eagle_sync.py`，由同步器实际写 Eagle；导入条目/状态写入 `eagle_state.json`，失败项保留并可重试。
- `tools/sync_all.py` 负责定时/手动刷新档案与媒体，写 `sync_state.json`；定时器只在 settings 满足条件时触发，`--no-scheduler` 可禁用。

- **Eagle 同步提速（task-41，`tools/eagle_sync.py`）**：并发差量、复用树与缓存、跳过未变化项；mock loopback 80 items 基准 workers=1 首轮 12.85s → workers=4 **3.785s（3.39×）**，次轮 0.384→0.352s（`data/logs/_t41_eagle_bench_80.json`；非真实 Eagle 实测）。
- **收藏集文件夹结构同步工具（task-41，`tools/eagle_tree_sync.py`）**：读取本地 8 夹 → 计划在 Eagle 根「收藏集」创建 9 夹（1 根 + 8 本地夹）；dry-run `_t41_tree_dryrun_final.json` 16:41:29 显示 `dry_run=true/applied=false/planned create 9`，rename/move/adopt/conflict/orphans 均 0；**尚未接 Qt 入口/API，真实写入与回滚未执行，真实 Eagle 未写**。`test_eagle_link + test_eagle_tree_sync` 34 tests OK（`_t41_final_unittest.log`）。design/边界见 [qt-verification.md §13.2/§13.7](qt-verification.md)。

### 9.5 媒体修复

- `app/media_repair.py` 的 `repair_images(...)` 扫描 `crawler/works/*.json` 及 curated/imported 中本地代表作预览（去重、排除 avatar；Eagle 库内副本不在范围）。缺失/损坏文件按 `original_url` 重下校验，临时文件成功后原子替换；失败项保留并报告。
- HTTP 入口 `POST /api/eagle/repair-images` 由 Eagle 页调用：先 `dry_run: true` 只读检查，用户确认后才真实修复；耗时、并行扫描与超时约定、实测数字见 [media-repair.md](media-repair.md)。

## 10. Chrome 扩展（`extension/`）

- Manifest V3：`background.js` 负责消息、站点适配与后端请求；`content/collector.js` 只操作当前用户已打开的页面 DOM；`popup.*` 显示状态/采集本页/全部并配置本地服务地址；`shared/sites.js` 集中站点规则。
- 权限仅覆盖所需站点与 `storage` 等最小集；扩展不读取/导出用户密码，也不收集浏览器 Cookie。平台改版可能导致适配器失效，需按站点更新；真实登录采集由用户在 Chrome 中完成，无法用自动化替代。
- 打包/校验：`tools/pack_extension.py --check`；适配与仓库内 smoke 说明见 [extension/README.md](../extension/README.md)。当前仅验证本地 stub/适配器，不宣称真实平台采集已覆盖。

## 11. 测试分层与证据

| 层次 | 示例 | 说明 |
| --- | --- | --- |
| 纯逻辑/offscreen unittest | `tools/test_qt_taxonomy.py`、`test_qt_artist_dialog.py`、`test_qt_category_filter.py`、`test_qt_dsh_page_poll.py`、`test_qt_grid_zoom.py`、`test_qt_folder_delete.py`、`test_qt_folder_align.py`、`test_qt_image_viewer_shell.py`、`test_qt_following_new_round.py`、`test_qt_wheel_guard.py`、`test_subcategories.py`、`test_dsh_classify.py` | 不起真实界面/不连真实 8788；Qt 页面用 Fake API/mock。Round 31 各专项结果与命令见 [qt-verification.md](qt-verification.md) Round 31 章。 |
| 隔离后端/路由 integration | `tools/test_media_routes.py`、`test_curated_lock.py`、`test_following.py` 部分、`verify_following.py` | 临时 data/media 副本 + 独立端口（常见 8806/8797 等）；结束后自行清理。 |
| 数据自检 | `tools/check_data.py` | 只读校验索引/图片/raw 一致性；退出码与问题列表为准。 |
| 只读真实接口 | `GET /api/*`、`qt_ui_audit.py --no-modals` 等 | 不写真实库；动态数字只当时间点快照。 |
| 真 Windows QPA 探针/只读截图 | `tools/test_qt_*` 的 windows 平台模式、`tools/_probe/` | 验证可见窗口交互；截图在 `app/screenshots/qt/`。 |
| 发布/扩展检查 | `画师收集器.exe --check`、`tools/pack_extension.py --check` | 只检查，不重启或发布。 |

- 验收脚本多为独立 CLI（例如 `python -X utf8 tools\test_following.py`），不要用 `python -m unittest` 误调用导致 0 tests；连带 `unittest` 的模块则按各自说明。
- 证据归属：owner 自测和 docs-qa 独立复跑在报告中分开记述；截图、日志、JSON 结果保留在 `app/screenshots/`、`tools/_*`、`data/logs/`（私有，不入 Git）。真实 8788 的写操作/真实 Eagle 修复/真实登录采集不在通用自动化的覆盖内。
- 旧 `tools/verify_following.py`、`tools/final_verify.py` 针对已归档的网页版/旧库，不应直接对当前真实库运行。当前命令与结果见 [qt-verification.md](qt-verification.md) 与根 README。

## 12. 新增功能落点清单

1. **数据契约**：确定字段归属与兼容旧 JSON；写操作只改白名单字段，保留 `.bak`/原子写。
2. **后端模块 + 路由**：在 `app/` 新模块或既有模块实现，接入 `server.py` 的实际分派点；错误用统一 `ApiError`；遵守锁序。
3. **Qt 入口**：在对应 `qt_app/pages/` 接入按钮/对话框，经 `ApiClient` 调 API，避免阻塞主线程；关闭/取消/重试有明确状态。
4. **并发**：慢操作放锁外，合并写回时重读最新；不要整文件覆盖用户其他操作的结果。
5. **测试**：补 Fake API/mock 行为测试 + 隔离集成/回归；私有 fixture 不入库；必要时补真 QPA 探针。
6. **文档**：更新根 README 的相关操作/API/限制、对应 `docs/` 报告与本文档结构；不要写死会变化的计数/PID。
7. **验证**：在隔离副本上先跑新增与相关回归，再考虑只读真实环境；最后清理临时进程/目录，核对 Git 仅含源码。

## 13. 非目标与已知边界

- **平台与合规**：关注采集依赖 Chrome 用户登录和站点 DOM；平台改版/验证码/限流/私密账号会导致部分或全部失败。`safe_mode` 不是内容保证；R18 取决于平台设置与登录状态。小红书不抓主页全量，Gelbooru 无关注列表。
- **媒体**：Qt 原生播放器对部分 H.264/VP9 本机解码失败，实际路径是 ffmpeg→临时 GIF→QMovie 回退；缺失/坏图按原地址重下不保证成功。Eagle 库副本和旧缩略图不归媒体修复器管。
- **Eagle**：真实写入依赖 Eagle 已安装运行、根目录/权限/版本正确；只读树或绑定操作不会修改 Eagle；真实库的清理/去重需人工确认。
- **外部服务**：DSH 分类依赖本机 DSH CLI/凭据与模型可用性；真实登录/外网采集/真实 Eagle 写入没有纳入可重复自动化，需用户或 Lead 人工冒烟。
- **界面与历史**：仅 Qt 桌面版，不再维护移动端响应式/旧首页 hero/旧画廊；`docs/legacy-web/` 仅供溯源，不能与当前数据混写。一个 `data/` 只应有一个写入服务；`--no-scheduler` 仅用于隔离验收。
- **上一轮 12:10 轮验收边界（历史；2026-12-19 14:55 同步 QA 终版，已被 17:10 round-28 取代，最新见 17:10 边界）**：`new-features-qa` 于 **14:45:10** 用 PID 46964/Qt 46052 完成 **N01–N10+N00：95/95 PASS**（0 FAIL/errors/flash、29 张 1440×900），隔离写 17/17，owner core 仅只读复跑 27/27；当时终版以 QA 报告 §13 为准；现为历史，最新以 QA 最终报告 §14、本节 17:10 边界及 §13.8 为准。证据：`data/logs/_nfqa_qt_round26.json`、`_nfqa_qt_round26_backend_iso.json`、`_nfqa_qt_real_guard_before/after.json`（真实 data 6 文件 sha 未变）、`_nfqa_qt_verify_owner_real.log`、`app/screenshots/qt/requirements-audit/round27/`；详见 `qt-verification.md` §12.7。**真实写路径边界保留**：真实 8788 全程只读；真实保存/回滚、Eagle 绑定/解绑/同步、真实外网 Pixiv/Twitter 逐平台与多图抓取、真实登录、真实 DSH 重跑均未执行（DSH 仅只读已完成 171/171）；真实 Eagle 只读 860 夹、linked 3、旧绑定 `MXQEVO0194MDQ` 走 UI fallback。QA 95 项未单列 G 自动填、I 文件夹子夹、J Pixiv 多图，仅保留 owner/独立模块证据（新轮 205/0、folder 45/0、Pixiv 多图 18 OK + mock 45/45）；ArtStation `/artists/zoe` 归一化/`/artists` 拒绝由 QA N04 覆盖。

- **17:10 轮验收边界（docs-qa 17:21 初稿、17:42 按 QA 最终报告 §14 对齐）**：QA 独立 round-28 **95/95** 是真实只读 8788 + Fake/隔离写路径的结果；另有 QA 独立 **R10 隔离真实 HTTP 21/21 PASS**（17:22:56 唯一最终；8817 克隆 + 8818 mock Eagle；真实 10 文件 sha 未变、PID 41160 未变、mock Eagle 零写、副本已清、8817/8818 已关）与 **task-39 进度/轮询/重试/取消套件 263/263 PASS**（offscreen+Fake，`_nfqa_qt_task39_progress.log`）。**真实写路径、真实 Eagle 绑定/解绑/同步/结构同步、真实外网抓取与多图帖、真实账号登录、真实关注重试、真实 DSH 重跑均未由 QA/docs-qa 执行**；R10 写只发生在隔离副本/mock Eagle。QA 独立的只有 95、R10 21 与 progress 263；iso-e2e 队友证据 40/40（G 59/59、I 45/45、J 10/10、R10 iso-e2e 12/12、E 7/7；真实库 73 文件 changed=0）、window 182/0、visual 960/1440/2560 143/143、143/143、142/142（203 截图、0 error、无 P0/P1）为单列专项，不混写为 QA 95 内部通过，34 项单列矩阵不因队友证据变更（通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1）。P2/P3（960 Eagle 说明卡第 3 步裁切、FakeAPI 极端长文本 960 芯片重叠/960→973、对比度等）与失效绑定（Po2y `MXQEVO0194MDQ` 不在 Eagle 860 夹快照，linked=3 实为 2 有效+1 失效）见 `qt-verification.md` §13.4；Eagle 提速/结构同步仅 mock/dry-run，真实未写。QA 报告最终版 **17:35:46、84,092 B、sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`**（顶部 + §14 最终口径，§13 为第 12 轮历史，docs-qa 未改）；中间 91/4、17/4、17/17 为脚本断言/字段口径迭代，非产品失败。旧 14:55/round-27 的 PID 46964/Qt 46052、95/95 与上述「上一轮」段均为历史。

## 14. 文档索引

- 用户操作：[README.md](../README.md)、[following.md](following.md)、[extension/README.md](../extension/README.md)
- 验收：[qt-verification.md](qt-verification.md)（顶部/§15 为 2026-12-19 Round 31 收尾 / Round 32 增补最新：QA 终版 `data/logs/qa_round31.md`、§14 为 Round 31 中期草稿、§13 及以前为 Round 28 等历史；旧 95/95、R10 21/21、owner 专项均保留历史）、[qt-requirements-audit.md](qt-requirements-audit.md)（new-features-qa 主写；Round 31 收尾正文落盘在 `data/logs/qa_round31.md`；旧 17:35:46 版 84,092 B / 95/95 仅历史）、[media-repair.md](media-repair.md)、[following-verification.md](following-verification.md)
- 手工验收：[manual-test.md](manual-test.md)（§11 为 Round 31 收尾 / Round 32 增补手工核对模板；§10 为 Round 31 中期草稿/历史，§9 及以前为 Round 28 等历史；真实写/Eagle 写仍需用户/人工签核）
- 启动器：[launcher/README.md](../launcher/README.md)
- 历史：[legacy-web/README.md](legacy-web/README.md)

## 15. Round 31 收尾 / Round 32 增补（2026-12-19 22:30 后落盘；QA 终版）

本章记录 2026-12-19 22:30 后落盘的结构与证据索引，详细手册/验收见 [qt-verification.md](qt-verification.md) §15 与 [round31-notes.md](round31-notes.md)。QA 终版报告是 **`data/logs/qa_round31.md`**（沿用 round31 编号，包含 Round 32 收尾项）；旧 `docs/qt-requirements-audit.md` 17:35:46 版仅为 Round 28 历史。独立 QA 终版矩阵 **586 PASS / 0 FAIL**（22:59 前最后复跑）；证据 28 文件在 `app/screenshots/qt/round31-qa/`；三处中途 P2 已修复，无未解决 P0/P1、1 条 P3 观察；QA 报告落盘时未见桌面 Qt，随后 **最终后端 PID 21800 / 最终 Qt PID 6612** 于 23:07/23:08 启动，由 Lead 23:09 截图确认、docs-qa 23:10 只读核对（非 QA 独立点击验收）；真实登录/Eagle 写/抓取/限速链路/task-55/Eagle 画廊 UI 等未独立验证详见 qt-verification §15.4 与 QA 报告 §5.3。

### 15.1 22:30 后功能/结构落点

- **详情 Eagle 画廊直读**：`app/eagle_media.py` 新增只读层（`GET /api/eagle/folders/<id>/works`、`GET /api/eagle/media/<item_id>?kind=...`）；`GET /api/artists/<id>?include_eagle_works=1` 带 `eagle_works`；`qt_app/widgets/artist_dialog.py` 中栏优先显示相册（`(source, album_id)` 折叠/展开、来源切换、失败/空回退爬虫作品/代表作）。真实只读由 Lead 冒烟（砂锅鱼头 16 张缩略图/原图 HEAD 200）；唯一真实 Eagle 写入为 Lead 在真实界面为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（用户主动，旧 154 件本地爬虫图保留）。QA 独立隔离 E 12/0、I 20/0（中间口径，终版以报告为准）。
- **大师评级**：`is_master` 在详情独立于「收藏/置顶」，`PATCH /api/artists/<id>` 可写入并备份持久化；`GET /api/artists` 支持按 `is_master` 过滤；Qt 左侧「大师评级」筛选行；`tools/test_qt_master_filter.py`、QA 后端隔离 20/0（中间结果）。
- **封面瀑布流**：`qt_app/widgets/artist_grid.py` 默认按自然宽高比 justified rows（`MOSAIC_MAX_ROWS=3`），不再固定 3×2；尺寸缺失/旧数据回退六格；保留 `cover_works`、70–150% 缩放与滚动位置；对应用例 `tools/test_qt_card_mosaic.py`、QA 瀑布流 59/0（中间口径）。
- **收藏夹分隔条拉伸**：`qt_app/pages/artists_page.py` `_RailResizeHandle`（`railResizeHandle`，14px，默认 252、220–420、≤35% 页宽）；`QSettings artists/railWidth`，双击复位，缩窗只钳制不改保存值。
- **目录颜色（最终）**：后端 `folder.color` GET/PATCH；Qt `folder_rail.py` 目录右键「指定颜色」/清除与行着色；画师卡颜色菜单/色条已移除，`artists.color` 仅兼容。真实只读 39/39 节点带 color、8 个非空（docs-qa 22:41 快照）。
- **960 抓取自动展开**：详情底部「爬虫与图片管理」在抓取开始/轮询时自动展开，保留上浮进度条；用户手动收起后仍有上浮进度可看。真实验收以 QA/Lead 结果为准。
- **爬虫直传 Eagle**：`app/crawler.py` 经 `eagle_media.upload_crawler_works` 上传，成功清理本地新图；失败保留旧 works/旧图并返回错误；未关联 400 `eagle_folder_missing`；旧本地图与已带 `eagle_item_id` 的 http(s) 条目不重复上传。
- **全站限速/串行**：`app/crawl_policy.py`，默认 2.0s（`ARTIST_COLLECTOR_CRAWL_INTERVAL` 覆盖），爬虫单 worker、米画师/微博下载 worker=1、importers Pixiv 详情串行；loopback 不等待。owner `test_crawl_policy_links.py` 14/14、回归合计 85/85（docs-qa 未独立复跑）。
- **X 关联链接只读聚合**：`app/crawl_links.py` + sidecar `data/crawler/profiles/<artist_id>.json`；`GET /api/artists/<id>` 顶层 `linked_accounts`（列表不返回；无则 `[]`），`crawl_artist` 非空才带；不自动抓取/合并/改 curated，无合并 UI/清理。
- **代表作预览压缩**：3281 个文件中压缩 3225、跳过 56（not_smaller 33 + format_or_small 23）；8.93 GB → 1.82 GB（-79.68%，最长边 1600、JPEG q85）。属离线工具执行，不代表实时自动压缩。

### 15.2 最终运行态与只读基线（时点快照，动态；终版 PID 已确认）

- **最终运行态（交付终版；Lead 23:10 确认、docs-qa 23:10 只读核对；不再重启）**：后端 **PID 21800**（pythonw，23:07:43 启动；加载最新 task-55 + Twitter 熔断/备用通道 + `app/importers.py` 新代码；原 PID 1452 已停）；`/api/health` → `ok=true`、scheduler alive（last_tick 23:10:50）、artists **709**。最终 Qt **PID 6612**（pythonw，23:08:56 由 `画师收集器.exe` 启动，`MainWindowTitle`「画师收集器」、Responding True；`data/logs/desktop.log` 23:08:56–57 记录 `reuse backend pid=21800`、`opening Qt window`；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，23:09:44，3,350,062 B；docs-qa 只读核对进程与 health，未做真实 UI 点击/截图）。真实数据由用户实时写入，709 及后续计数可能继续增加，不作固定常量。
- **22:41–22:50 历史只读快照（QA 终版取证期，已被最终重启取代）**：后端 PID 1452（21:51:27 启动）时 `/api/stats` total 709 / total_works 3,708（pixiv 679、twitter 29、xiaohongshu 1；插画师 679 / 游戏·资讯 1 / 未分类 29）；`/api/following` 3,184（待采集 2,476 / 已入档 708 / 抓取失败 78，updated 22:41:39）；folders 39 节点（39/39 带 color，8 个设色）；Eagle available=true,total=860；当时桌面 Qt 39164（22:40:13 启动）于 22:43:32 关闭，22:50 复核无 Qt 进程；以上仅作历史。
- **QA 终版取证期与只读边界**：QA 终版（23:03:36 落盘，22,652 B，sha256 `176a0e…2bf277`）：23:02/23:04 真实 8788 只读仍 PID 1452 / 709 位、generated_at 22:31:25，报告落盘时无桌面 Qt 进程；之后 23:07:43 后端 21800、23:08:56 最终 Qt 6612 启动。QA 写路径只在隔离 8812（已停止清理）、真实只读，未写真实 data/Eagle；QA 记录真实 `artists.json` hash 因外部用户/其它 owner 写入从 `08b952…`（4,635,484 B）漂移到 `7e02d8…`（4,713,372 B），680→709，不声称全量 hash 不变；QSettings 已恢复基线。

### 15.3 边界与未覆盖

- docs-qa 全程不写真实 `data/`/Eagle、不触发真实抓取/登录/同步/目录颜色 PATCH/删除/重抓；真实 Eagle 唯一写入为 Lead 手动绑定可乐米mi（见上）。21:52 用户转来 Pixiv 过度访问提醒后停止真实 Pixiv 抓取，未再由 QA/Lead 发起真实 Pixiv 抓取。
- 真实 X/Twitter 抓取后 `linked_accounts` 落盘、真实 2.0s 限速生效、真实爬虫直传 Eagle 写入/失败回滚、真实目录颜色 PATCH、真实分隔条/瀑布流/960 自动展开，均仅由 Fake/隔离/mock/owner 证据覆盖；最终重启后的后端 21800 / Qt 6612 已加载最终代码，但真实网络登录、真实平台抓取/限速链路仍未真验；FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败；真实数据由用户实时写入 709→可能更多。
- 代表压缩是离线批量工具结果，不把 56 个跳过项写成失败或已压缩；跳过原因 not_smaller 33 + format_or_small 23。
- 旧 Round 28 的 95/95、R10 21/21、owner 专项、regression 23/33 等均保留在 §13/§14 与 `qt-verification.md` 历史，不得当 Round 31 收尾结论。

---

## 16. Chrome 登录态采集桥（2026-12-20 增补）

本章补充 2026-12-20 落盘的 Chrome 登录态采集链（扩展 1.2.0 + 后端桥 + 设置页状态卡），不影响 §15 或 Round 31 收尾结论，也不计入 Round 31 QA **586/0**。用户步骤、平台行为与验收边界见 [README](../README.md) §13；Chrome 桥由 new-features-qa 独立验收并已出报告 `data/logs/qa_chrome_bridge.md`（2026-12-20 01:07:39，16,275 B）：**558 PASS / 0 FAIL**（A 后端 44 + B 设置页卡片 UI 136 + C 弹窗审计 378；owner UI 254 另列，未重复计入）；真实已登录 Chrome 端到端采集仍未验证，边界见 §16.3。**01:20 后续 task-60** 新增 ArtStation/B站/微博/米画师/小红书 Cookie 接入（仅隔离 mock 13/13；Gelbooru 未接入），属于 558/0 之后的新改动，不并入该 QA 数字，边界见 §16.3。

### 16.1 组件与数据流

1. **扩展采集端**（`extension/bridge.js`，由 `extension/background.js` 通过 `importScripts` 加载）：
   - 每 8 秒经 `chrome.cookies.getAll` 读取 8 个平台域的登录 Cookie（pixiv、twitter/x、bilibili、weibo、xiaohongshu、artstation、mihuashi、gelbooru），`POST /api/chrome-bridge/heartbeat` 上报 `worker_id=chrome-extension`、版本与按平台 Cookie 快照；`chrome.alarms` 约 30 秒保活。Cookie 只在本机扩展与 `127.0.0.1`/`localhost` 后端间传递，不写日志、不发往第三方。
   - 约每 1.2 秒 `GET /api/chrome-bridge/poll?worker_id=chrome-extension` 领取任务。对 X/Twitter、Pixiv 任务，打开后台不可见标签页并注入 `extension/content/browser_collect.js` 在已登录页面内滚动/解析，完成后 `POST /api/chrome-bridge/result` 回传结果并关闭标签页。后台标签加载最多等 28 秒；内容脚本 preview 预算 55 秒、crawl 预算 240 秒；服务端等待超时为 preview 90 秒 / crawl 300 秒。
   - X 的页面脚本采集静态图（忽略视频/动图缩略图）；Pixiv 低频滚动并按作品取图，401/403/429、验证码或登录墙会停止后续请求。内容脚本不读取、不打印、不存储 Cookie。其他平台不会得到后台标签采集任务，只由服务端使用同步的 Cookie。
2. **服务端桥**（`app/chrome_bridge.py`；`app/server.py` 启动时调用 `configure(data_dir=...)`）：
   - 进程内维护在线、队列（FIFO、同一时刻一个 inflight）与等待者；`CONNECTED_TTL=40s`，无有效心跳即 `connected=false`。`configure` 可从 `data/chrome_bridge_state.json` 恢复 worker/version/最近心跳/同步时间等元数据；队列/inflight 不跨重启。
   - `heartbeat` 更新状态并把 8 站点 Cookie 快照写入 `data/chrome_bridge_cookies.json`（代码按 0600、目录 0700 写入），其中 pixiv/twitter/weibo 同时同步到 `data/crawler_auth.json` 供既有鉴权使用。`status()` 只返回 `ok/connected/last_seen/worker_id/version/pending/inflight/cookie_platforms/cookie_sync_at`，绝不返回 Cookie 值。`collect()` 入队并等待扩展 `result`/超时；`poll()` 派发任务；`result()` 结束 inflight 并唤醒等待者。
   - 路由（`app/server.py`）：`GET /api/chrome-bridge/status`、`POST /api/chrome-bridge/heartbeat`、`GET /api/chrome-bridge/poll?worker_id=...`、`POST /api/chrome-bridge/result`；**无认证、`Access-Control-Allow-Origin: *`**，只应绑定本机 `127.0.0.1` 使用，不能暴露到公网/局域网。模块不可用时返回 503 `chrome_bridge_unavailable`；返回统一带 CORS 头。
3. **采集接入**：
   - `app/importers.py`：X/Twitter、Pixiv 的关注预览/重抓在桥在线时调用 `chrome_bridge.collect(..., mode="preview", limit=6)`；Chrome 已连接但采集失败直接 `ImportFailure("fetch_failed", "Chrome 登录态采集失败：…")`，**同一路径不回退匿名旧接口**；只有 `is_available()` 为假才继续旧公开路径并带 `fallback="chrome_bridge_unavailable"` / note“Chrome 登录态采集通道未连接，使用旧采集方式。”。`fetch_profile()` 的 Chrome 分支只接受 `pixiv`/`twitter`（其它平台仍走各自原有路径）；下载时用 `chrome_bridge.get_cookie(platform)` 注入 Cookie；小红书作品仍不支持自动采集、Gelbooru 无登录关注。
   - `app/crawler.py`：`_chrome_bridge_ready()` 由心跳可用性决定；`use_chrome_bridge=None`（默认自动）时，**只有** X/Pixiv 在桥在线时走 Chrome 页面来源（`_crawl_chrome_source`，复用爬虫单 worker 与 `crawl_policy` 2.0 秒默认限速；单次上限 X 120 张、Pixiv 96 张并尊重 `max_works`/`limit`），已连接但失败记错误、**不回退匿名 FxTwitter/Pixiv 直连**；通道未连接才保留旧直连并在 note 追加连接提示。显式 `use_chrome_bridge=True/False` 仅供测试/工具强制选择。X 只采静态图；Pixiv 401/403/429/验证码/登录墙停止。
   - **其他平台 Cookie 接入（task-60，已落盘、待真实登录验收）**：`app/crawler_auth.py` 新增只读 helper：`get_site_cookie()`/`site_cookie_mode()` 优先读取 `chrome_bridge.get_cookie(platform)`（仅 weibo 在无桥 Cookie 时回退旧 `crawler_auth.get_cookie`），`site_url_allowed()` 按精确 host 白名单判断，`site_request_headers()` 只对对应站点 API host 附带 Cookie（绝不附带 CDN 图片域名）。`crawler_sites_art_bili.py` 的 ArtStation 列表（`www.artstation.com`）与 B站 feed/detail（`api.bilibili.com`）已带 Cookie，封面/图片下载仍匿名；B站若仍要求 WBI/buvid 等参数则如实报错、不伪造成功。`crawler_sites_mihuashi_weibo.py`：微博把 Chrome Cookie 仅注入 `m.weibo.cn` host-only 的 Playwright 上下文（失败回退旧匿名访客并明示），API 请求头合并 Chrome 优先的微博 Cookie，图片下载不带 Cookie；米画师在原生 Chrome CDP 里通过 `Network.setCookie` 仅为 `www.mihuashi.com` 注入 host-only Cookie，`--dump-dom` 回退路径仍为匿名并在 note 说明。`crawler_sites_xhs.py` 仅对小红书站点 host 的笔记 HTML 请求附带 Cookie（`xhslink.com` 首跳与图片 CDN 不带），仍不支持小红书主页自动采集。无 Cookie 时上述站点保持原匿名/访客行为，note/错误带“匿名回退（未检测到 Chrome 登录态 Cookie）”；有 Chrome Cookie 但请求失败不会改用匿名重试。**Gelbooru 仍走原 Grabber/公开页路径，尚未接入 Chrome Cookie**。目前仅完成隔离 mock 单测，未做真实已登录站点采集验证，不能写成已验收。
4. **设置页状态卡**（`qt_app/widgets/chrome_bridge_card.py` + `qt_app/pages/settings_page.py`）：位于“登录 Cookie”与“Chrome 关注采集插件”之间；可见时每 2 秒 `GET /api/chrome-bridge/status`，只显示在线徽标、最近心跳、登录态同步时间、已同步站点、版本及待处理/进行中摘要；失败保留上次成功状态并显示错误；提供“立即检查”“复制 chrome://extensions”和未连接指引；不请求/展示 Cookie。后端 404/未启动时显示可读提示。

### 16.2 关键文件与数据

- 扩展：`extension/manifest.json`（1.2.0；`cookies`、`alarms`、Gelbooru host 权限）、`extension/bridge.js`、`extension/background.js`、`extension/content/browser_collect.js`、`extension/popup_bridge.js`。
- 后端：`app/chrome_bridge.py`（桥状态/队列/Cookie 存储/任务等待）、`app/server.py`（4 路由 + CORS）、`app/importers.py`（预览/重抓 Chrome 优先与不回退）、`app/crawler.py`（爬虫来源选择与限速复用）、`app/crawler_auth.py`（其他站点 Cookie 只读 helper 与 host 白名单）、`app/crawler_sites_art_bili.py` / `app/crawler_sites_mihuashi_weibo.py` / `app/crawler_sites_xhs.py`（站点 Cookie 接入）；复用既有 `app/crawl_policy.py` 与媒体下载/上传链路，不改变其契约。隔离单测 `tools/test_cookie_sites.py` 覆盖 helper、ArtStation/B站/微博/米画师/小红书 Cookie 与 CDN 不泄漏。
- 桌面：`qt_app/widgets/chrome_bridge_card.py`、`qt_app/pages/settings_page.py`。
- 本机数据：`data/chrome_bridge_cookies.json`（0600，8 站点 Cookie 快照）、`data/chrome_bridge_state.json`（心跳元数据）、`data/crawler_auth.json`（pixiv/twitter/weibo 同步项）。均为本机敏感数据，不打包、不外传、文档不引用真实 Cookie 值。

### 16.3 验收边界（截至 2026-12-20 01:20 文档增补）

- owner 隔离/mock 自测：`tools/test_chrome_bridge.py` **8/8 PASS**；`tools/test_qt_chrome_bridge_ui.py` **254 checks PASS / 0 failed**（Fake API）。均不替代独立 QA。
- 独立 QA（new-features-qa，报告 2026-12-20 01:07:39）：**558 PASS / 0 FAIL** —— A 后端 44/44（QA 亲自执行桥 8/8、链路策略 14/14、抓取保留旧媒体 4/4、Pixiv 多图 18/18）；B 设置页卡片 UI 136/136（fake transport、1440/2560/1020 布局、状态/错误保留/真实轮询）；C 弹窗审计 378/378（内联新建与右侧详情适配）；owner 254 另列，不并入 558。报告 `data/logs/qa_chrome_bridge.md`（16,275 B，01:07:39，sha256 `59d1306d…`）；补充 `data/logs/qa_round32_chrome_ui.md`（16,737 B，01:07:51，sha256 `950ae11a…`）。
- 真实只读证据与数据边界：QA 00:43 对真实设置页 6 次 GET，卡片 `connected=true`、8 平台、v1.2.0、待处理 0，截图 `app/screenshots/qt/round32-chrome-qa/qa_chrome_bridge_real_settings_1440.png`；QA 观测真实后端 PID 31372、artists=711。QA 只发 GET、无写请求；但 00:32→01:05 真实 `data/` 被外部扩展/后端运行时改变，不能表述为“真实 data hash 未变”。
- QA 已知问题：无 P0/P1；1 条 P2 待产品确认 —— Chrome 桥 `Access-Control-Allow-Origin: *` 无 Origin/token（任意 localhost 页面理论上可调用 status/poll/heartbeat/result，建议限制 Origin 或加 token）；P3 为超长版本号截断无省略号、错误后缀视觉粘连、状态/Cookie 写盘 `OSError` 静默忽略。均不阻塞本轮验收。
- Lead 端到端：Playwright + 扩展 bridge 验证了本地心跳与 X 未登录失败路径（fixture 失败信息正确回传）；仍不是真实登录成功采集。
- **未验证**：真实已登录 Chrome 的 X/Pixiv 成功采集；Pixiv 真实限速/429/登录墙的端到端行为（Pixiv 已提示过度访问，须低频）；其他平台 Chrome Cookie 直连真实效果（task-60 已接入但仅有隔离 mock 单测，尚未真实登录验收）；真实 Chrome 重新加载 1.2.0 的完整流程；QA 报告列出的 D 类真实登录采集端到端、真实队列端到端、真实 Eagle 写入、真实 2.0 秒限速节奏、Windows 0600 ACL 语义。Round 31 QA **586/0 不包含 Chrome 桥**；Chrome 桥独立 QA 为 **558 PASS / 0 FAIL**，两组数字分列，不能合并或互相替换。
- **其他平台 Cookie 接入（task-60，已实现、待真实验收）**：cate-backend 于 2026-12-20 01:20 落盘 `app/crawler_auth.py` 只读 helper 与 ArtStation/B站/微博/米画师/小红书站点 Cookie 接入；owner 隔离 mock 单测 `tools/test_cookie_sites.py` **13/13 PASS**（不联网、不启动真实浏览器、不读写真实 data）。尚无真实已登录 Chrome 的其他平台抓取验证；旧独立 QA **558 PASS** 早于本改动，不包含其他平台 Cookie 接入，不得将其计为已验证。Gelbooru 仍未接入（无对应站点模块 Cookie 消费），如需该平台登录态需另行补接与验收。
- docs-qa 本次仅做文档增补与只读核对；未写真实 `data/`/Eagle、未重启真实服务、未使用真实 Cookie。

---

## 17. 2026-12-20 凌晨增补：Chrome 实测、本地缓存、Eagle 幂等与增量更新

> 记录时间：2026-12-20 04:35。详细用户说明与验收数字见 `README.md` §14；§16.3 的「未验证真实已登录 X/Pixiv」为 01:20 时点边界，之后已由 Lead 实测覆盖。

### 17.1 增量更新（`app/crawler.py` + `app/server.py` + `extension/content/browser_collect.js`）

- `crawl_artist(..., incremental=False)`：读取旧 `data/crawler/works/<artist_id>.json`；有旧作品时以 `_incremental_cutoff`（旧作 `created_at` 最大值，UTC）为截止日；`_filter_incremental_new` 仅保留日期晚于截止日的新作品（等于截止日仅当作品身份是新出现的），旧作品清单、`eagle_item_id` 与已归档媒体原样保留并合并；只对新增作品下载和 Eagle 上传。X 缺日期时由 tweet id snowflake 推导 UTC；`since` 传入 Pixiv Chrome 任务做预过滤，后端统一再过滤。返回 `incremental / new_count / previous_count / total_count`，各来源含 `new_count / previous / total`。
- 调度：`Scheduler.tick_once` 在自动同步到点且 `sync_all` 完成后，设置 `_auto_crawl_pending` 并在同步退出后调用 `_start_auto_crawl`：按设置 `sources` 过滤已配置 `crawler_targets` 的画师，以 `incremental=True, sync_eagle=..., trigger="schedule"` 启动；爬虫忙、同步失败、脚本缺失等分支见 `tools/test_scheduler_auto_crawl.py`（29 项）。“重抓信息”仍是资料刷新，不进入作品增量。

### 17.2 本地缓存与 Eagle 自动补入库（`app/crawler.py`、`app/server.py`、`app/eagle_media.py`、`tools/eagle_sync.py`）

- 下载保留在 `data/images/crawler/<artist_id>/`；Eagle 失败时 works 保存本地相对路径（`storage: "local"`、`eagle_pending: true`、`eagle_error`），不再丢弃；`CrawlerManager` 在 `tick_once` 周期约每 5 分钟对 pending 画师重试 `_retry_one_eagle`，成功后改写 Eagle URL 并清理 pending；手动入口 `POST /api/crawler/retry-eagle`（`force`/`artist_id`）。
- `upload_crawler_works`/`add_local_work_to_eagle` 幂等与自愈：同 ID 健康则复用；DB live 但 metadata 滞后（`isDeleted=true`）用 `item/update` 修复后复用；回收站先恢复；全库按作品 URL（`/api/item/list?url=`）复用 Eagle 原生旧条目并更新 folder；仅确认回收站/不存在时才清 `.info`；`.info` 媒体确认落盘才成功；失败回滚本轮新增；`data/eagle_crawler_protect.json` 保护抓取中条目。`eagle_sync` 读取保护名单，跳过回收。
- 取消：`ChromeBridgeCancelled` / `CrawlCancelled` / `CrawlerManager.cancel` + `POST /api/crawler/cancel`；下载循环与 Eagle 等待检查事件。

### 17.3 本轮边界

- 已真实验证：Chrome 登录态 X 预览 6 图、DMFSXQ 13 件、BORI 19 件；Eagle 超时→本地缓存→自动补入库（BORI 19/19）；X 增量 0 下载、Pixiv 增量 0 下载；取消接口。自动测试：`test_browser_collect_fixture` 18/18（276 断言）、`test_chrome_bridge` 8/8、`test_eagle_media` 7/7、`test_scheduler_auto_crawl` 29/0、`test_qt_detail_ui_fixes` 556/0、`test_qt_chrome_bridge_ui` 254/0、`test_cookie_sites` 13/13、`test_crawl_policy_links` 14/14、`test_eagle_link` 19/19、`test_eagle_tree_sync` 15/15、`test_crawler_login` 833/0。
- 未验收：其他平台真实登录 Cookie E2E；X 多图/视频；Pixiv 长时/多页；Eagle 卡顿压力测试；旧独立 QA 558/0、586/0 与 task-60 956/0 均早于本节改动；Git 远端尚未 push。CORS `*` P2 未改。
