# Qt 关注采集与关注列表 · 独立验收报告

> 验收与文档：docs-qa；更新时间：2026-12-19 09:17（Asia/Shanghai）；**12:00 阶段交付状态复核（历史；14:18:58 起由 PID 46964 取代，见 [qt-verification.md](qt-verification.md) §12.7）**。  
> **12:00 阶段交付状态（历史）**：真实 8788 当时由 Lead 11:38:46 重启为 PID 3036（不是旧 PID 21800，也不是历史 8788 的 36060；**14:18:58 已重启为 PID 46964**）；本报告关注部分自 09:10–09:17 后未再改动，故 09:04–09:05 的只读数字/扩展 SHA/85 项 mock 证据保留为当时证据。整体 Qt 最终验收、G2 修复、最终测试与 11:43 在线快照见 [README §8](../README.md#8-交付时在线快照最终重启后) 与 [qt-verification.md](qt-verification.md) §10.7.1 末尾；以上为 11:xx–12:00 阶段记录，最新 14:45:10 终版（95/95、隔离 17/17、owner core 27/27）以 [qt-verification.md](qt-verification.md) §12.7 与 QA §13 为准。当前数据仍会随用户操作变化，勿把本报告旧快照当实时值。  
> 范围：Chrome/Edge MV3 关注采集插件 → `POST /api/following/collect` → 关注收件箱 → Qt「关注列表」/「设置」插件卡 → 加入档案 / 更新预览 / 重试 / 移除；以及对应的后端单元/集成测试。  
> 用户手册：[following.md](following.md)；扩展说明：[../extension/README.md](../extension/README.md)；当前整套 Qt 验收：[qt-verification.md](qt-verification.md)；旧网页验收原样归档：[legacy-web/following-verification.md](legacy-web/following-verification.md)。  
> 本报告只描述 **Qt 原生桌面版**。旧网页版的 `verify_following.py`（1218/1218）、`final_verify.py`（166/166）、旧 27 位/155 预览/85 爬虫/空收件箱等均是历史证据，报告已归档到 [`legacy-web/`](legacy-web/)；旧脚本 `tools/verify_following.py`、`tools/final_verify.py` 仍留在 `tools/` 作历史参考，**不要对当前真实库运行**，也不再用作当前发布的验收命令。

## 1. 结论速览

| 范围 | 本次证据 | 结果 | 判定 |
| --- | --- | --- | --- |
| Chrome 扩展静态检查 + 打包 | `python -X utf8 tools/pack_extension.py --check`（09:06 独立运行） | 两个 zip 内容一致：13 个文件、95,764 字节、SHA-256 `46b7e7a1916da899706f4b27cdb279f29967304ea4fae0215081322344cb4c7f` | **通过** |
| 扩展适配器/弹窗测试 | `python -X utf8 tools/test_extension_adapters.py`（09:07 独立运行） | **25 通过 / 0 失败 / 0 跳过**，exit 0 | **通过**（见 §2.3 覆盖边界） |
| 关注后端测试 | `python -X utf8 tools/test_following.py`（following-backend 修复阈值后，docs-qa 09:14 复跑） | **PASSED 934 / FAILED 0**，exit 0；隔离副本/端口，真实 data 指纹 PASS，临时目录已清理（§3.3） | **通过** |
| Qt 关注页交互契约 | following-frontend 的 offscreen + FakeApi 证据 `app/screenshots/qt/frontend/following_mock_evidence/` | `qt_mock_report.json` 中 **85/85 checks pass**，无网络、无真实数据写 | **通过**（模拟后端，不等同真实写入 E2E；后续 UI 改动见 §4.2/§7） |
| 真实只读关注状态 | docs-qa 09:04–09:06 对真实 `127.0.0.1:8788`（PID 11312）只读 `GET /api/following` | **679 条**：new **219**、archived **460**、failed **130**，`updated_at` 07:30:41；全部 Pixiv，`entries.length=679` | **读取通过**；未写真实库 |
| 真实写入（导入/更新预览/重试/移除） | Lead/用户真实界面与后端实操 + following-backend 隔离测试；docs-qa 本轮**没有**对真实 8788 发出写请求 | 见 §6 与后端测试；真实库有 679 条且 new/archived/failed 持续变化 | **未由 docs-qa 独立复跑真实写入**；不虚报为自动化通过 |
| 真实 Chrome 登录采集（Pixiv/X/微博/B 站等） | 仅适配器模拟与本地 stub 冒烟 | 未在真实登录账号上采集关注列表 | **未覆盖**，需用户/Lead 冒烟（§8） |

## 2. Chrome 关注采集插件

### 2.1 产物与安装

- 源码目录 `extension/`：`manifest.json`（MV3，`version=1.0.0`，`name=画师收集器 · 关注采集`）、`popup.html/css/js`、`background.js`、`shared/`（站点识别/API/DOM 采集器）。
- 打包产物：`dist/画师收集器-关注采集插件.zip` 与 `dist/artist-collector-extension-1.0.0.zip`；zip 顶层为 `manifest.json`，**13 个文件**，压缩后 **95,764 字节**，SHA-256 **`46b7e7a1916da899706f4b27cdb279f29967304ea4fae0215081322344cb4c7f`**。
- `manifest.json` 权限：`permissions` 4 项（`activeTab`、`scripting`、`storage`、`tabs`）；`host_permissions` 11 项（`127.0.0.1`、`localhost` 与 Pixiv、X/Twitter、小红书、Bilibili、微博/weibo.cn、ArtStation、米画师）；没有 `content_scripts` 键，按需通过 `scripting` 注入。
- 安装步骤、支持平台与权限说明以 [`extension/README.md`](../extension/README.md) 为准；用户流程见 [`following.md`](following.md) §1–§2。

### 2.2 采集约定

- **获取本页**：只读当前可见/已渲染内容，不滚动；Pixiv/B 站按本页游标继续读取下一页（同标签页 `sessionStorage` 存游标），DOM 平台只扫描视口内已挂载卡片。
- **获取全部**：Pixiv/B 站从第一页/第一页游标起翻页并按用户 ID 去重，有上限 5000、连续空页/缺口时返回 `partial:true`；X/微博/ArtStation/小红书/米画师按 DOM 滚动逐步累积，虚拟列表每步先并入已识别用户。
- 采集结果 POST 到本地 `/api/following/collect`；扩展存储只保留服务地址与采集缓存/设置等，不导出浏览器 Cookie，不上传云端。
- 平台边界：**Gelbooru 没有关注列表**，插件不采集；**小红书无稳定关注 API**，按通用页面链接采集，列表结果需人工核对；**更新预览时小红书自动 skipped（仅保留头像/资料）**；ArtStation 用 `/<handle>/following`，`/connections` 在新版可能跳转/NG04002；X DOM 受登录墙/验证码/虚拟列表影响；微博/ArtStation/小红书/米画师可能 `partial`。

### 2.3 自动化证据与边界

- `tools/test_extension_adapters.py`：**25 / 0 / 0**，日志 `tools/_docsqa_test_extension_adapters.log`。包含适配器单测 + 真实 Chromium 扩展加载冒烟：Playwright Chromium `101.0.4929.0`（`chromium-978106`），加载扩展目录、点击真实 popup 的 DOM 操作、经真实 Service Worker/注入脚本采集并 POST 到 **本地 stub** `127.0.0.1:11926`。
- 冒烟结果：`ext_id=apmfdbolfljalgbdkkaaeamcknlkpphi`、`post_count=1`、`opened=http://127.0.0.1:11926/#/following`（旧网页 stub 地址，不是 Qt 窗口）、`console_errors=0`、`page_errors=[]`、`lastRun_added=24/total=24`、请求 `GET /api/health`、`POST /api/following/collect`、`GET /` 与 favicon。
- **不是**真实 Pixiv/X 等登录账号上的采集；不验证平台风控、验证码、真实关注页改版后的 DOM 完整性。真实点击 popup 走页面主世界帮助函数（该 Chromium 版本与 Playwright 1.66 injected actionability 不兼容），不等同原生鼠标事件验证。

## 3. 关注后端

### 3.1 功能与数据文件

- 入口与实现：`app/following.py`；路由位于 `app/server.py`：`POST /api/following/collect`、`GET /api/following`、`POST /api/following/import`、`POST /api/following/refresh`、`POST /api/following/remove` 等。
- 数据文件：`data/following_inbox.json`，与 `data/curated/artists.json` / 媒体目录关联；条目按平台+用户 ID 去重，保留 collected/archived 状态、关联 `artist_id`、预览与错误等。
- 语义：`collect` 对非法单条跳过并报告而非整批失败；`import` 加入/复用档案、不重复建档；`refresh` 未建档者先自动建档、失败保留旧数据并记录错误、小红书 `skipped`；`remove` 只删除关注记录，不删档案/媒体；持久化后重启仍可读；并发写入有保护（后端测试覆盖，见下）。

### 3.2 已验证范围（`tools/test_following.py` 934 项通过）

隔离临时 data/media/settings（`enabled=false`、`sync_eagle=false`）与独立测试端口；不访问外网、不改真实 `data/`。覆盖：collect page/all、去重/更新、非法条跳过；GET 列表/统计/筛选；import（头像等 fixture/无外网）；refresh 的 Pixiv/Twitter/Crawler 多平台路径、XHS skipped、未建档自动导入、失败保留；remove 不删档案；自动分类/curate 相关重建；持久化/重启；并发请求。更早的旧数据库全绿记录（855/0、933/0）属于历史，不与本轮结果混用。

### 3.3 过时基线阈值：发现、修复与复跑（930/3 → 934/0）

09:07 首次独立运行（following-backend 09:13 修复之前）为 **PASSED 930 / FAILED 3**，exit 1：

```
PASSED 930 checks, FAILED 3
  FAIL: A1 隔离基线至少保留 25 位非 following 初始档案 | 14
  FAIL: C4 真实 curated 仍含 >=20 位非 following 初始档案（只读） | 14
  FAIL: C5 真实 curated 仍含 >=20 位非 following 初始档案（只读） | 14
```

- 原因：真实 `curated` 现有 461 位，多数来自关注导入，仅 **14 位**是非 following 初始档案；旧测试把旧数据分布（≥20/25）写成硬阈值。失败均在测试自身的基线断言，不涉及 collect/import/refresh/remove 功能；临时测试目录已清理，真实 `data/` 指纹前后一致。
- 处理：已通知 following-backend（并抄送 Lead），要求改测试夹具/动态基线、**不得改真实 data**。following-backend 09:13 回复已修复（仅 `tools/test_following.py`）：新增 `BASELINE_INITIAL_COUNT`（冻结隔离基线时记录非 following 初始档案数）与 `MIN_INITIAL_ARCHIVES=3`；A1 改为 `base_total == BASELINE_INITIAL_COUNT` 且 `>=3`，C4/C5 改为 `>=3` 并打印实际值，仍保留只读“真实 curated 含非 following 初始档案”和隔离坏旧档案严格校验 C5。
- **09:14 docs-qa 独立复跑**：`python -X utf8 tools/test_following.py`（自带隔离，端口动态）→ **PASSED 934 checks, FAILED 0，exit 0**；日志 `tools/_docsqa_test_following.log`；关键输出含“隔离基线：curated 保留 14 位非 following 初始档案（原 461 位）”、A1/C4/C5 PASS、Z 真实 data 指纹 PASS、临时目录已清理。**当前为全绿，不再有未解的功能或套件失败。**
- 附注：following-backend 同期只读 `tools/check_data.py` 对真实库报告 3 个问题（`artist name empty/duplicate: 柊`、`xhs raw count mismatch`、`pixiv raw count mismatch`）与 129 位 following 待刷新警告；这是真实库数据漂移/待维护，不是关注后端测试失败，docs-qa 未修改真实数据。以实跑 `check_data.py` 输出为准。

## 4. Qt「关注列表」界面

### 4.1 实现与入口

- Qt 外壳 `qt_app/shell.py` 的 5 个页面含「关注列表」；页面实现 `qt_app/pages/following_page.py` 调用本地后端 API，设置页 `qt_app/pages/settings_page.py` 含 Chrome 插件卡（扩展路径、复制路径、打开关注列表、平台支持与小红书限制提示）。
- 行内操作：加入档案、打开档案、更新预览图/重试抓取、移除记录；批量：加入档案、更新预览、重试失败、移除；平台/状态/搜索筛选；异步线程不阻塞 UI，停止/关闭时回收。
- 时效：`qt_app/pages/following_page.py`、`settings_page.py` 在 09:10:57 仍有 late 修改（对比度/文案等）；下面的 85/85 证据来自 09:05 版本（`qt_mock_report.json`），09:10 后的最新 UI 需由 owner/Lead 的最终回归确认，docs-qa 不把 85/85 声称为 09:10 版本的重新结果。

### 4.2 自动化证据：85/85（FakeApi）

- following-frontend 的离屏 mock 证据目录：`app/screenshots/qt/frontend/following_mock_evidence/`（`qt_mock_report.json`、`qt_mock_test.py`、`mock_out.txt`、`README.md` 与截图）。`qt_mock_report.json` 的 `checks` 共 **85 条全部 pass**。
- 覆盖（A–N）：首载与空态 onboarding、首载失败错误态（不误显空态）、平台/状态筛选、搜索、单条/批量加入档案（仅头像、`preview_count=0`、成功后刷新）、小红书仅头像且不自动预览、批量更新预览（每批 ≤4、进度/可取消、结果汇总）、单条失败保留旧数据 + 重试、未建档直接更新先自动 import、移除记录不删档案、刷新失败保留旧数据、设置插件卡（扩展路径/打开关注/平台 chip/小红书限制）、1440 宽与 1020×700 紧凑无横向溢出、XSS/普通文本安全、忙碌/禁用态防重复。
- 局限：FakeApi 在内存中替换后端、`_ask_confirm` 被测试替换；无网络、无真实 data 写入；不能替代真实导入/更新预览/移除或真实 Chrome 登录采集。前端 09:00–09:05 期间仍有修补（空态/对比度），若最终代码再变应重跑其 mock；本轮 docs-qa 读取的是 09:05 的 `qt_mock_report.json`。

### 4.3 真实只读关注页与独立审计

- docs-qa 在 `tools/qt_ui_audit.py`（09:05:53 生成，独立运行）中只读打开真实 8788 的 5 个页面与 3 个只读交互：5 页、**158 个按钮**、**0 个审计错误**；只读交互 `artist_detail_rep_viewer=opened`、`crawler_works_view=opened`、`crawler_work_viewer=opened`。
- 其中关注页被真实打开，数据来自真实 `/api/following`（679 条）。09:05 审计同时报告 **14 项 `warn-low` 对比度告警**：`followingRemoveBtn`「移除记录」×10 为 **3.43**（#6b707b on #1a1c21），`settingsReset` 3.21、`settingsAuthClear_pixiv` 3.34、`settingsAuthClear_twitter` 3.34、`dtBioToggle` 3.67；属可读性/非阻断问题（app-ui 在 09:07/09:10 又有对比度/布局修补，最新剩余数量以重跑 `qt_ui_audit.py` 为准）。09:05 审计时**不写成“0 告警”**。
- 审计 JSON `app/screenshots/qt/audit/qt_ui_audit.json`（mtime 09:06:37）、截图 `app/screenshots/qt/audit/audit_*.png`，docs-qa 日志 `tools/_docsqa_qt_ui_audit.log`。审计工具仅做只读点击（导航/打开查看器），**不点击**导入/更新预览/移除等写按钮。

## 5. 真实只读状态（09:04–09:06，用户仍在操作）

`GET /api/following`（`limit=1000`，只读）：共 **679** 条，`new=219`、`archived=460`、`failed=130`，`updated_at=2026-12-19 07:30:41`，`entries.length=679`，全部来源 Pixiv。与之配套的真实只读快照：`/api/stats` 461 位 / 1869 件；分类 251/210/210/251/0；Eagle 文件夹 859、linked 2；爬虫 1 位/154 件；`/api/classify/status` 最近 run `20261219-072051-a06298` done、15/15 processed/written；后端 PID 11312。完整表见 [`qt-verification.md`](qt-verification.md) §2。

- 这些数字仅代表 09:04–09:06 时间点，用户继续操作会变化，不应写进硬断言。
- 真实库的 679 条关注来自用户此前的真实 Chrome 采集；其中 new/archived/failed 的变化来自用户导入/预览/重试实操。**本轮 docs-qa 未对真实库执行任何写请求**，没有重启或停止真实后端。
- 历史对照：07:16 为 679/new 220/archived 459/failed 179；07:24 为 new 219/archived 460/failed 153；07:30 后 failed 130。旧网页快照里的空收件箱/27 位/155 预览不适用于此版本。

## 6. 与旧网页版的关系

- 旧网页版关注功能的完整报告（含 verify_following.py 1218/1218、旧 UI 45、旧 `final_verify` 166/166、旧 final_verify 161 项口径等）已复制到 [`legacy-web/following-verification.md`](legacy-web/following-verification.md)；旧 README/手册、`legacy-web/tools/verify_following.py`、`legacy-web/tools/final_verify.py` 与旧截图均在 [`legacy-web/`](legacy-web/)。
- 旧网页 UI 在 Qt 交付中已退役：旧 `#/gallery`、旧 hero/封面头像、旧 390 px 响应式、旧 `verify_new_requirements.py`/`verify_following.py` 不再作为当前发布验收。`tools/verify_new_requirements.py`、`tools/verify_following.py`、`tools/final_verify.py` 等旧脚本仍在 `tools/` 作历史参考，报告已标明历史；当前验收以 `qt_app`、本报告、`qt-verification.md`、`media-repair.md` 与 Lead 的 Qt 自动化为准。
- 旧公开测试数字不得与新结果相加或混写；README 当前只保留必要历史说明并指向归档。

## 7. 未覆盖 / 已知限制 / 遗留

1. **真实平台登录采集未冒烟**：自动化只覆盖适配器逻辑、模拟页面与本地 stub；真实 Pixiv/X/微博/B 站/小红书/ArtStation/米画师关注页的登录态、验证码、限流、改版可能影响结果，需在 Chrome 中由用户实测。扩展的“打开关注列表”按钮实际打开旧网页地址 `/#/following`，不会唤起 Qt 窗口；日常请直接使用 Qt 关注列表（已在 README/following.md 说明，扩展 README 由 extension-dev 维护）。
2. **真实写入未由 docs-qa 独立执行**：本轮只读；真实 import/refresh/remove 的端到端结果以用户实操、following-backend 隔离测试和前端 FakeApi 证据为准。真实库的失败条目（failed 130）保留旧数据，具体平台错误随网络/Cookie 变化，不自动删除。
3. **后端套件**：§3.3 的 3 个过时阈值已由 following-backend 修复，docs-qa 09:14 复跑 **934/0**；当前无已知套件失败。真实 `check_data.py` 的数据漂移告警另见 §3.3 附注，不属于本套件失败。
4. **UI**：09:05 审计的 14 项对比度告警（`followingRemoveBtn` 10 处 3.43 等）属非阻断瑕疵；09:10 前后仍有 late UI 修补，**最新结果以重跑审计/mock 为准**，本报告不声称 09:10 之后仍为同样数量。FakeApi mock 不验证真实后端慢速/并发下的最终 UI 表现；Qt 版无 390 px 布局。
5. **小红书限制**：采集依赖通用 DOM，可能含推荐/非关注用户或漏采；更新预览 `skipped`，Qt 仅保留头像/资料；作品需爬虫/手动添加。**Gelbooru 没有关注列表**。
6. **平台依赖**：X 虚拟列表可能导致「获取本页」只拿到当前已挂载/视口内部分；「获取全部」有上限 5000 与 stale 提前停止（返回 partial）；Pixiv/B 站分页依赖登录态与上游接口。扩展完整行为/限制以 `extension/README.md` 与其测试报告为准。
7. **其他 Qt 范围**：`.webm` 在 Qt 查看器的播放能力见 `qt-verification.md`/`media-repair.md` 最新时点；真实 Eagle 修复/同步写入未由 docs-qa 执行；详见相应报告。

## 8. 复跑命令与证据索引

```powershell
# 工作目录 G:\画师收集器；PowerShell；不要指向真实数据跑写测试
python -X utf8 tools\pack_extension.py --check
python -X utf8 tools\test_extension_adapters.py
python -X utf8 tools\test_following.py
```

> 正确命令为这三条；关注后端测试自带隔离临时目录与端口，不应改用 `-m unittest`（该脚本不是 unittest 类，会错误地显示 Ran 0 tests）。

| 证据 | 位置 |
| --- | --- |
| 扩展打包/zip 报告 | `tools/pack_extension.py --check` 输出；`dist/*.zip`、`extension/README.md` |
| 扩展测试日志 | `tools/_docsqa_test_extension_adapters.log`（25/0/0） |
| 关注后端测试日志 | `tools/_docsqa_test_following.log`（934/0，exit 0；首轮 930/3 过程见 §3.3） |
| Qt 关注页 FakeApi 报告 | `app/screenshots/qt/frontend/following_mock_evidence/qt_mock_report.json`（85/85，09:05 版本）及同目录截图/README |
| Qt 全页只读审计 | `app/screenshots/qt/audit/qt_ui_audit.json`、`audit_*.png`、`tools/_docsqa_qt_ui_audit.log` |
| 真实只读关注快照 | 本报告 §5、[`qt-verification.md`](qt-verification.md) §2（09:04–09:06） |
| 旧网页关注验收 | [`legacy-web/following-verification.md`](legacy-web/following-verification.md)、[`legacy-web/README.md`](legacy-web/README.md) |

---

**验收签署**：docs-qa（独立文档与验收）；**结论**：Qt 关注功能的扩展静态/适配器、后端功能路径（docs-qa 09:14 复跑 934/0）、前端 FakeApi 契约（09:05 版本 85/85）与真实只读界面均有可复核证据；真实登录采集与真实写入冒烟不由本报告声称通过，后续 UI 修补与真实数据漂移以最新重跑为准。报告时间点 2026-12-19 09:17。
