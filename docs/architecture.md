# 画师收集器 · 架构与维护地图

> 更新：2026-12-19 14:55（维护者向；记录在盘源码的结构，不写死运行中的 PID/画师计数）。
> 实时数量与进程状态以 `GET /api/health`、`/api/stats` 及交付说明为准；验收数字见 [qt-verification.md](qt-verification.md)、[media-repair.md](media-repair.md)，用户操作见根 [README.md](../README.md)。
>
> **交付时点运行态与验收注记（2026-12-19 14:55 同步；非架构常量，数据随用户操作变化）**：**14:18:58** 后端重启为 **PID 46964**，**14:21:07** 新版 Qt 为 **PID 46052**（旧 42396 已关闭；用户仍在使用）；docs-qa 14:20:45–14:21:29 只读：health ok / **462 位** / stats **2128 件**（pixiv 461 + xhs 1）、categories classified **365** / unclassified **97** / missing_subtags **0**、following **679 / new 218 / archived 461 / failed 87**（updated 12:14:30）、crawler **2 位 / 172 件**、folders **5**、Eagle **860 / linked 3**。**12:10 新一轮 QA 终版已于 14:45:10 落盘：95/95 PASS（0 FAIL/errors/flash、29 张 1440×900），隔离写 17/17、owner core 27/27；真实写/Eagle 写未执行**（详见 [qt-verification.md §12.7](qt-verification.md) 与 [qt-requirements-audit.md](qt-requirements-audit.md) §13）。此处不把 PID/计数写成契约；进程与模块实际连接方式见 §2/§5；owner/独立模块证据与已知边界见 [README.md](../README.md) §8/§11。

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
| `app/eagle_links.py`、`app/eagle_sync.py` 等 | Eagle 文件夹只读、本地绑定；`tools/eagle_sync.py` 执行同步 |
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

- `shell.py`：`MainWindow` 持有顶栏、`QStackedWidget`、异步任务池与**单窗口内嵌覆盖层 host**；`PAGE_SPECS` 固定 5 页（画师档案 / 关注列表 / 爬虫列表 / Eagle 档案 / 设置），页面类按需 `importlib` 加载；`Ctrl+1..5` 切页、`F5/Ctrl+R` 刷新；覆盖层生命周期见 §5.1。
- `api.py`：`ApiClient` 封装 `requests.Session` 调本机后端，统一抛 `ApiError`；调用方在后台线程执行，信号回主线程更新控件。
- `pages/`：`artists_page.py` 负责档案列表、收藏夹/分类/搜索、DSH 状态与分类筛选；`following_page.py` 消费关注收件箱与批量操作；`crawler_page.py` 管理抓取目标/项目；`eagle_page.py` 为 Eagle 关联与媒体修复入口；`settings_page.py` 保存设置、浏览器登录与 Cookie 状态。
- `widgets/`：`artist_dialog.py`（三栏详情、左栏代表作与分类编辑、逐平台抓取、Eagle 搜索/绑定、单一自有标签等）、`image_viewer.py`（静态/视频查看；内嵌或独立；底部“鸟瞰图”行右端的上一张/下一张按钮；原生解码失败回退 ffmpeg→GIF→QMovie，见验收报告）、`classify_dialog.py`、`category_filter.py`（主/二级分类、搜索、文件夹与“已爬取”AND 筛选）、`following_row.py`、`folder_rail.py`（文件夹树 + 侧栏子文件夹新建）、`artist_grid.py`、`common.py`。
- UI 只通过后端 API 读写；不要绕过 API 直接改 `data/`。**关闭窗口不会取消后端任务**；DSH 对话框关闭只停本地轮询，可重开恢复，`_closed` 用来防止已关闭页面的迟到刷新。

### 5.1 单窗口内嵌覆盖层（12:10 轮）

目标是不再为详情/查看器/DSH 分类弹新的顶层窗口：所有二级界面都是 `MainWindow` 内部受管子控件，切换时无闪窗、不丢主窗口，窗口关闭时集中释放。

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
| 画师详情 `ArtistDetailDialog` | 画师档案页双击/查看 | `fill=True, refresh_on_close=True` | `show_artist` 先关闭已有的顶层详情再打开新实例；覆盖层关闭后刷新列表/分类/Eagle 等状态。详情内再打开查看器时详情留在栈内。 |
| 图片查看器 `ImageViewerDialog(embedded=True)` | 详情/列表的图片 | `fill=True` | `open_viewer` 在 host 上打开并压栈；关闭查看器回到下层详情；没有详情时回到页面并隐藏 host。`ImageViewerDialog` 仍支持旧的独立/测试构造，内嵌模式拒绝 `exec_()`。 |
| DSH 自动分类 `ClassifyDialog` | 详情/档案页 DSH 按钮 | `fill=False`（居中） | 通过 `shell.open_embedded` 非模态嵌入，后台轮询在关闭时仅停本地轮询；后端任务继续，重开可恢复；`artists_page._closed` 与 `_on_dsh_embedded_closed` 防止迟到回调写已关页面。无 shell 嵌入能力时保留 `exec_()` 兼容分支。 |
| 子文件夹创建 | `FolderRail` 的 `+` / 右键“新建子文件夹” | 页内对话框/输入框（不占覆盖栈） | 侧栏文件夹行 `+`（`railChildAddBtn`，22×22，常态/悬停可见）发 `addChildRequested(folder_id)`，根级「浏览」标题右端按钮发 `addFolderRequested("")`；画师档案页 `_create_folder(parent_id)` 调后端 `/api/folders`，`MAX_FOLDER_DEPTH=3`（第 1、2 层行有 ＋，第 3 层最深无 ＋、后端 400）。新建成功后父级自动展开并显示新夹；**未实现自动选中/滚动**。拖拽入夹仍走原移动路径。 |

- **查看器左右按钮（viewer-dev 13:11 定稿）**：`ImageViewerDialog` 的 `viewerPrev`（`‹ 上一张`）/`viewerNext`（`下一张 ›`）不是压在图片上，而是放在底部「鸟瞰图」caption 行最右（不遮图片/关闭钮），固定高 **34px**、最小宽 **92px**、可访问名与文本一致，由 `_nav_btn()` 创建（`qt_app/widgets/image_viewer.py:1846-1847`，`_nav_btn` 约 1860 起）；响应式由 caption 布局负责。点击分别调用 `_on_prev_clicked/_on_next_clicked` → `go_prev()/go_next()`，与键盘 `←/→` 共用索引边界：首项禁用上一张（仍可见）、末项禁用下一张、单项/空列表两者禁用、**不循环**；禁用时 tooltip 显示“已经是第一张/最后一张”，**禁用后焦点拉回当前 stage/video**，点击后焦点留在查看器内；缩放、鸟瞰缩略图条、复制、打开原帖、视频回退等原有能力保留。内嵌模式下非顶层窗口、`Qt.NonModal`、无 `windowHandle`，由 shell 提供布局并填满 overlay host（最小 900×580）；`show()/resize` 正常，`hide()` 仅隐藏、不销毁、不发 `closed`、不清理，再 `show()` 可继续用；只有 ×/Esc/`close_viewer`/`reject`/`done`/`closeEvent` 才经幂等 `_shutdown` → `closed` 一次 + `finished` + hide，因此关闭查看器会回到下层详情，临时隐藏不会误丢资源与栈状态。普通顶层 `exec_()` 保留旧行为，embedded 下调 `exec_()` 抛 `RuntimeError`（`:3188`）。证据：docs-qa 独立 61/61、owner 旧静态 59/59、旧视频 22/22、真 MainWindow 集成 12/12；见 [qt-verification.md](qt-verification.md) 的 12:10 轮记录。
- **已爬取筛选**：`category_filter.py` 的 `is_crawled_artist(artist)` 只认 `crawler_count > 0`（已抓取作品数，缺失/非法按 0，不把旧字段缺失误判为已爬取）；`crawled_btn` 显示 `已爬取 N`，与主分类/二级分类/搜索/文件夹 AND 叠加，筛选摘要中出现“已爬取”。该筛选只影响显示，不改数据。
- **实现约束**：内嵌 dialog 不得自己 `setWindowFlags(Qt.Dialog)`/`exec_()`；不要直接 `deleteLater()` 一个未出栈的覆盖层；页面刷新通过 shell/信号回主线程；测试用 `overlay_host()`、`overlay_active` 与 `QApplication.topLevelWidgets()` 断言“无新增顶层窗口”。兼容旧的独立 `exec_()` 分支仅用于无 shell 单元测试/历史调用，不能作为真实入口。
- **验收边界**：源码落点与逻辑如上；真 Windows QPA 无闪窗、键盘/焦点、查看器回退、DSH 关闭恢复、子夹创建、已爬取组合筛选与多图抓取的实测结果统一记在 [qt-verification.md](qt-verification.md) 与 [qt-requirements-audit.md](qt-requirements-audit.md)，在 QA 矩阵签字前不把本节当作通过声明。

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
| 纯逻辑/offscreen unittest | `tools/test_qt_taxonomy.py`、`test_qt_artist_dialog.py`、`test_qt_category_filter.py`、`test_qt_dsh_page_poll.py`、`test_subcategories.py`、`test_dsh_classify.py` | 不起真实界面/不连真实 8788；Qt 页面用 Fake API/mock。 |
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
- **12:10 轮验收边界（2026-12-19 14:55 同步 QA 终版）**：`new-features-qa` 于 **14:45:10** 用 PID 46964/Qt 46052 完成 **N01–N10+N00：95/95 PASS**（0 FAIL/errors/flash、29 张 1440×900），隔离写 17/17，owner core 仅只读复跑 27/27；终版以 [`qt-requirements-audit.md`](qt-requirements-audit.md) 顶部与 §13 为准。证据：`data/logs/_nfqa_qt_round26.json`、`_nfqa_qt_round26_backend_iso.json`、`_nfqa_qt_real_guard_before/after.json`（真实 data 6 文件 sha 未变）、`_nfqa_qt_verify_owner_real.log`、`app/screenshots/qt/requirements-audit/round27/`；详见 `qt-verification.md` §12.7。**真实写路径边界保留**：真实 8788 全程只读；真实保存/回滚、Eagle 绑定/解绑/同步、真实外网 Pixiv/Twitter 逐平台与多图抓取、真实登录、真实 DSH 重跑均未执行（DSH 仅只读已完成 171/171）；真实 Eagle 只读 860 夹、linked 3、旧绑定 `MXQEVO0194MDQ` 走 UI fallback。QA 95 项未单列 G 自动填、I 文件夹子夹、J Pixiv 多图，仅保留 owner/独立模块证据（新轮 205/0、folder 45/0、Pixiv 多图 18 OK + mock 45/45）；ArtStation `/artists/zoe` 归一化/`/artists` 拒绝由 QA N04 覆盖。

## 14. 文档索引

- 用户操作：[README.md](../README.md)、[following.md](following.md)、[extension/README.md](../extension/README.md)
- 验收：[qt-verification.md](qt-verification.md)（§12.7 为 12:10 轮终版回填：QA 95/95、隔离 17/17、owner core 27/27、真实写边界；§12.1–§12.6 为 14:25 阶段记录）、[qt-requirements-audit.md](qt-requirements-audit.md)（new-features-qa 主写；14:51 终版，顶部与 §13）、[media-repair.md](media-repair.md)、[following-verification.md](following-verification.md)
- 手工验收：[manual-test.md](manual-test.md)（12:10 十项 + 单窗口；§4 已按 QA §13 14:45 终版回填，§8 列证据与未单列/真实写边界；未单列 G/I/J 与真实写仍需用户/人工签核）
- 启动器：[launcher/README.md](../launcher/README.md)
- 历史：[legacy-web/README.md](legacy-web/README.md)
