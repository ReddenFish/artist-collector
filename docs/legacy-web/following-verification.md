# 关注采集与关注列表 · 独立验收报告

> 验收人：docs-qa（文档与独立验收）；验收日期：2026-12-19（UTC+8，约 01:03–01:27）。
> 范围：Chrome 关注采集插件 → `POST /api/following/collect` → 软件「关注列表」→ 加入档案 / 更新预览 / 移除 / 持久化；以及接入后原有馆藏、画廊、爬虫、Eagle、查看器与移动端回归。
> 用户手册：[following.md](following.md)；契约：[following-extension-spec.md](../following-extension-spec.md)；后端备注：[following-backend-notes.md](../following-backend-notes.md)；插件说明：[../extension/README.md](../extension/README.md)。
>
> **时效说明（2026-12-19 02:15 追记）**：本报告是 01:03–01:27 的验收快照。01:49–01:50 用户在真实界面经关注列表导入 24 位 Pixiv 画师并抓取 Siera🐱 60 件后，实时数据变为 **51 位 / 227 预览 / 收件箱 215 条（未入档 176、已入档 39）/ 爬虫 3 行 145 件 / Eagle 3 文件夹 145 件**。下文中的 27 / 155 / 85 / 0 条收件箱等数字是验收当时状态，已保留不回滚，不应作为当前基线；`tools/final_verify.py` 的旧断言未在数据变化后重跑。当前只读校验 `tools/check_data.py` → ALL OK（40 条关注导入待办 warning，其中 8 个头像待补、8 个预览待刷新）、`tools/verify_eagle.py` → PASS（3 位 / 145 件）见 [README 当前快照](../README.md#当前快照2026-12-19-0205-实时-api0149-0150-用户真实操作后实时为准)。顶部横向导航改造的独立验收见 `docs/nav-verification.md`。

> **交付校准注记（2026-12-19 07:16，只读复核；本报告其余内容为 01:03–01:27 / 02:15 的历史快照，不随真实数据改写）**
>
> - 本报告记录的 **1218/1218**（`verify_following.py` 旧版，含旧版 UI 45 项）、**旧 `final_verify.py` 166/166（更早 161/161）**、旧 `test_following.py` / `test_extension_adapters.py` 数字与 **27 位 / 155 预览 / 85 爬虫 / 0 收件箱**都是**当时历史结果**；不是当前状态，也不应写进“当前验收通过数”。旧版 UI 断言已被 `tools/verify_new_requirements.py` 75 项新版验收替代（本轮全量 **204/204**，见 [new-requirements-verification.md](new-requirements-verification.md)）；旧脚本保留可重跑。旧 `final_verify.py` 本次未对真实新后端/新数据重跑（其断言假设 27/155/85 空收件箱，保留 161 项原断言；当前真实数据与 UI 已巨变）。以下“真实基线未变：27 位 / 155 预览...”等只适用于 01:24 当时，不再是当前真实值。
> - **关注功能本轮新测试**（2026-12-19 06:37–06:41，docs-qa 复跑）：`tools/test_following.py` **933 / 0**（隔离副本，端口 8813）；`tools/test_extension_adapters.py` **22 通过 / 0 失败 / 0 跳过**（真实 Chromium smoke 仅本地 stub；**真实关注页登录采集未冒烟**）。关注/收件箱当前真实快照与用户实操结果见 README §10、new-requirements-verification §5.1。
> - **交付时真实状态（07:16:44 只读，用户仍在操作，动态）**：真实 8788 为新后端 PID 36060；`/api/stats` **460 位 / 1579 件**；`/api/categories` 未分类 **260** / 已分类 **200**（with_subtags **185**）/ `missing_subtags` **15**；`/api/following` **679 条 / new 220 / archived 459 / failed 179**（全 Pixiv；`data/following_inbox.json` 已存在，不再是“0 条/不存在”）；`/api/crawler` **1 位 / 154 件**（`pixiv_22334948 可乐米mi`）；`/api/eagle/folders` 实时 **859 夹 / linked 2**，`data/eagle_state.json` 2 夹、items_imported 154、status error（failed 5）。
> - **真实应用内登录已由用户实操成功（06:44–06:46）**：`data/crawler_auth.json` 真实存在（3,256 B，mtime 06:46:06，不展示明文）；`/api/crawler-auth`：Pixiv configured true / updated_at **06:44:42**、Twitter configured true / updated_at **06:46:06**、Weibo configured false；`/api/crawler-auth/login` 终态 **success / twitter**、finished_at 06:46:06、消息“Twitter / X 登录成功，Cookie 已保存（仅存于本机）。”；设置页显示 Pixiv/Twitter 已配置；`safe_mode=false`。因此本报告 §7 中“真实登录→保存需用户冒烟/未覆盖”的遗留项**已由用户实操改判为成功**（自动化仍未登录真实账号）；**Weibo 未配置；R18 实际受限抓取仍未离线验证；扩展真实关注页采集仍未冒烟**，不虚报。
> - **真实 DSH 全量自动分类（用户点击，runner done 但并发覆盖 10 位）**：run `20261219-064517-a6ea58`（06:45:17–07:09:21，mode unclassified、入口快照 218）：processed 217、written **195**、unclassified_kept 22、failed 0、skipped 1（`pixiv_22334948 可乐米mi` 被并发改为插画师+crawler_targets，未覆盖）；但期间用户批量导入写入 curated 以旧快照整文件覆盖了 10 位 DSH 写回，持久 `classified_by=="dsh"` 仅 **185**（218 = 185 + 10 丢失 + 22 保留 + 1 冲突；10 位已退回未分类，重新点自动分类可补）。**不要写成全量完美完成**；并发期间别同时导入/跑 DSH，建议先完成导入再点 DSH。证据 `data/logs/_dsh_real_run_stdout.txt`、`data/logs/dsh_classify_runs/20261219-064517-a6ea58/`。**真实 missing_subtags 补标** run `20261219-071202-7f3385`（total 15）07:12:02 启动、07:12:41 被取消：processed 0/written 0/failed 0，无写入；**真实补标未完成**。
> - **本文档分工/时效**：`following-verification.md` 保留 01:03–01:27 关注功能独立验收历史；本轮新 UI/新需求验收（含关注列表失败重试、二级分类/DSH、登录 Cookie 卡等）以 `new-requirements-verification.md` 和 `verify_new_requirements.py` 为准。`docs/new-features-qa.md`、`docs/subcategories-verification.md` 截至 07:16 未落盘，本报告不预引用其数字。docs-qa 在 07:14–07:16 仅只读，未写真实 data/Eagle、未重启 8788/桌面进程。

> - **07:25 最终交付校准（晚于上方 07:16 快照）**：用户 07:19–07:24 又在真实界面运行恢复任务并全部成功。① `mode:"ids"` run `20261219-071915-8bbf85`（07:19:15→07:20:08，53.1s）：total 10 / processed 10 / **written 10** / failed 0 / skipped 0，results 正是 07:16 丢失的 10 个 id；07:25 逐 id 只读核对：`pixiv_77234919,pixiv_11945252,pixiv_11512980,pixiv_17004139,pixiv_9662157,pixiv_73117898,pixiv_31257579,pixiv_11440557,pixiv_69328034,pixiv_15408136` 均 `main_tag=插画师`、`classified_by=dsh`、有 `sub_tags`（已找回）。② 重跑 `mode:"missing_subtags"` run `20261219-072051-a06298`（07:20:51→07:24:06，194.6s）：**done、total 15 / processed 15 / written 15 / failed 0 / skipped 0**（results 15 位均 ok，含 xhs 1 位与 `pixiv_22334948` 可乐米mi）；`/api/classify/status` 07:25 为 done（同 run）。**最终 07:24–07:25 只读：`/api/categories` total 461 / 未分类 251 / 插画师 210 / with_subtags 210 / no_subtags 251 / missing_subtags 0；`curated` 461 位中 `classified_by=dsh` 210 位且全有 `sub_tags`（185+10 找回+15 补标）**；`/api/stats.stats` 461 位 / 1734 件（Pixiv 460 + 小红书 1）；`/api/following`（updated 07:24:58）679 / new 219 / archived 460 / failed 153；`/api/crawler` 1 位 / 154 件；`/api/eagle/folders` 859 夹 / linked 2；auth 未变（Pixiv 06:44:42、Twitter 06:46:06、Weibo false；login success/twitter）。**首次全量 195 written 中的 10 位被并发导入覆盖是已发生的真实缺陷与历史教训（07:16 时持久 185），不能写成首次全量完美；但 10 位已重跑找回、首次被取消的补标已重跑 15/15 成功，当前不再是“丢失/未完成/185”状态。** R18 实际受限抓取、扩展真实关注页采集仍未冒烟；用户仍在操作，数字可再变。证据：`data/logs/dsh_classify_runs/20261219-071915-8bbf85/result.json`、`.../20261219-072051-a06298/result.json`。详见 README §10、`docs/new-requirements-verification.md` §5.2。

## 1. 结论速览（最终状态）

| 验收项 | 命令 / 证据 | 结果 |
| --- | --- | --- |
| 关注功能独立验收（隔离副本 + 临时端口） | `tools/verify_following.py --only all`；`tools/_following_verify_result.json`、`_following_verify_run.log` | **1218 / 1218 PASS，0 失败，约 16.8 秒**（后端 1173 + Playwright UI 45） |
| 正式验收（**真实 8788 服务 + 真实 data + 真实 Edge UI**） | `tools/final_verify.py`；`app/screenshots/final/verify.json`、`tools/_final_verify_run_166.log` | **166 / 166 PASS，0 失败，exit 0，约 45.0 秒**（旧 161 项全部通过未弱化 + 新增 5 项只读关注/头像检查） |
| 后端单元 / 集成测试 | `FOLLOWING_TEST_PORT=8803 python -X utf8 tools/test_following.py`；`tools/_following_unit_run2.log` | **PASSED 855 checks，FAILED 0**，exit 0（约 3 分钟） |
| 扩展适配器 + manifest/zip + 真实 Chromium 加载 smoke | `python -X utf8 tools/test_extension_adapters.py`；`tools/_extension_adapters_run3.log`、`extension/TEST_REPORT.md` | **13 通过 / 0 失败 / 0 跳过**，exit 0（首轮 10/3 的 3 个问题已由 extension-dev 修复并经本地复跑确认） |
| 打包完整性与校验和 | `python -X utf8 tools/pack_extension.py --check` | 通过：`dist/画师收集器-关注采集插件.zip` 13 个白名单条目、顶层 `manifest.json`、81,562 字节，SHA-256 `6a9a8923e914c6962f15ac4cd1496333099c9b0f3a31a6d44d09891a79e11960` |
| 既有数据/图片/raw | `python -X utf8 tools/check_data.py` | **exit 0，`ALL OK`**；curated 27 位 / 155 代表作 / 267 图片文件（182 引用 + 85 爬虫图）/ xhs raw 12 / pixiv raw 16 / extra 7 |
| 真实馆藏快照 | `GET /api/health`、`/api/artists`、`/api/crawler`（final_verify 与只读探测） | **27 位（Pixiv 15 + 小红书 12）/ 155 预览 / 2 位爬虫画师 85 件（dcy11011 65 + 木壴寸木壴寸 20，全 Pixiv）/ Eagle 2 文件夹 85 条——未变化** |
| 真实收件箱 | `GET /api/following`、文件系统 | **0 条**；`data/following_inbox.json` 仍不存在（首次真实采集后才生成），未写真实 data |

真实基线未变：27 位 / 155 预览 / 85 爬虫作品 / 267 图片；真实 8788 服务与真实数据未由隔离套件触达，`tools/final_verify.py` 只执行其原有受控写入（临时自定义链接 PATCH 与 `safe_mode` 开→关→开，均恢复并断言）。

## 2. 运行环境与隔离边界

- Windows 11 + PowerShell / git-bash；`python -X utf8`。本机 Playwright 自带 Chromium 不可用/不完整，UI 自动化显式定位 **Microsoft Edge**：`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`（`EDGE_PATH` 可覆盖；`tools/final_verify.py` 的自动查找同源）。extension smoke 使用本机 Playwright 缓存的 Chrome for Testing（`chromium-978106`）。
- 真实服务：`http://127.0.0.1:8788`（PID 26864，验收期间未停止；`/api/health` `ok:true`、27 位）。docs-qa **没有**对真实 8788 / 真实 `data` 执行任何采集、导入、刷新、移除、删除、Eagle 同步或真实抓取；只做了 `final_verify.py` 的受控验收与只读 GET/DOM 探测。
- `tools/verify_following.py`：把真实 `data/` 复制到临时隔离目录（含 `media` 目录结构；`settings.json` 写入 `enabled=false`、`sync_eagle=false`，Eagle 输出隔离），用 `python app/server.py --data-dir <tmp> --media-dir <tmp>/... --port 8797 --no-scheduler` 启动当前代码；UI 在独立端口 8798（Edge 真实渲染）。当前代码对后端进行 monkeypatch/测试注入与本地 avatar fixture，**不依赖外网**；不触发真实 Eagle。临时服务与临时 data 已在验收后停止/清理，8797/8798 不再监听。
- `tools/test_following.py`：独立临时 data 目录与自选端口（本次用 `FOLLOWING_TEST_PORT=8803`），不与 8788/8796/8797 冲突；结束后清理。
- 扩展自动化：`test_extension_adapters.py` 的真实 Chromium smoke 只连本机 **stub 服务**（`http://127.0.0.1:6894`，验证 `GET /api/health`、1 次 `POST /api/following/collect`、`GET /` 等）并只加载本地 fixture 页面；**没有**向真实 8788、也没有向隔离端口 **8795** 发送任何采集/写入请求；未登录真实社交站点；未写真实 `data`。扩展 smoke 结束后 stub 已停。
- 真实写入限制：`final_verify.py` 的唯一写入是 dcy11011 临时自定义链接（PATCH 两次：写入与 cleanup/回退）与 `safe_mode` 开→关→开（POST 两次）；`verify.json.ui_mutations` 也只有这 4 条，无 `/api/following/collect|import|refresh|remove`、无 crawler/eagle/sync 请求。`GET /api/following` 为只读。

## 3. 独立验收：`tools/verify_following.py`

命令（PowerShell，仓库根目录）：

```powershell
python -X utf8 tools\verify_following.py --only all --port 8797 --ui-port 8798 --out tools\_following_verify_result.json
python -X utf8 tools\verify_following.py --only ui --ui-port 8798    # 45 项 UI 单跑
```

最终结果：`total=1218, passed=1218, failed=0, seconds=16.8`（见 `tools/_following_verify_result.json`；UI 单跑 `_following_ui_result.json` 为 45/45、11.1 秒）。

### 3.1 后端行为（1173 项检查，全部走真实 HTTP + 临时隔离数据）

- **collect**：page / all 两种模式、规范化 id 与条目字段、幂等去重、非法条目跳过与整批校验（非法时 400/字段错误码），`owners`/`source_page`/采集时间写入；GET `/api/following` 视图（`total`/`new_count`/`archived_count`/`entries`/状态/头像/简介/来源）。重复/并发采集不产生重复条目。
- **import**：单条/批量（含上限校验）、仅头像与基本资料、不抓作品；头像下载走隔离 fixture（成功/失败、本地头像文件落盘与引用）；写 `curated/artists.json`、`.bak`、`imported/artists.json` 镜像；已入档再导入幂等；错误 id 返回逐项状态。
- **refresh**：Pixiv/Twitter 走 `importers.fetch_profile` 注入（≤6 图、头像/简介/统计更新）；ArtStation/Bilibili/米画师/微博走隔离 monkeypatch 的 crawler 模块；**小红书永远 `skipped`（artist_id 保留、preview_count 0、不调用抓取/头像下载）**；未建档先自动导入（`imported_updated`）；**失败保留旧预览与旧档案，写入 `preview_error`，后续成功清除**；批量 8 条上限、空/非法 id 校验、重复 id 去重；`avatar_updated`/`preview_count` 逐项断言。
- **remove**：只从收件箱移除，**不删画师档案、不删图片、不写 Eagle/不改 curated**；不存在的 id 返回 `removed 0`（200）；参数校验（空/非字符串/非列表/超 5000/超批量 8 等）；重复 id 去重；移除顺序按收件箱。
- **持久化 / 重启 / curate**：重启临时 server 后收件箱、档案、预览、`preview_error` 保持一致；`curate.py --data-dir` 重建后 following 导入的 15 位（含仅头像档案）保持逐字段相等，镜像合法，无数据丢失；`check_data` 风格一致性断言。
- **并发**：并发 collect（6 个线程）不丢不重；并发 refresh 同一条目被串行化，计数正确；并发 import 同一条目恰一个 `imported`、另一个 `exists`，不产生重复档案。
- **安全**：所有测试仅连临时端口与临时 data；验收后无后台 Python 残留占用 8797/8798/8799 等。

### 3.2 Playwright UI（45 项检查，Edge 无头；1440×900 与 390×844）

覆盖路径（用隔离真服务 + 本地路由 mock/测试注入确保可重复）：

1. 真实空收件箱空态：顶部导航「关注列表」、空态 4 步引导、复制/返回设置/刷新入口、无角标。
2. 用真实 `POST /api/following/collect` 注入测试收件箱后：刷新、4 行列表、计数/汇总、头像与来源/简介展示、平台筛选（Pixiv/Twitter/微博/小红书/全部）；空列表不残留旧行。
3. 行内「加入档案」→ 真实 `POST /import` → 行状态变为已加入（`已加入档案`）与「打开档案」入口；打开仅头像的档案抽屉，头像/无预览占位正常。
4. 行内「更新预览图」与顶部「更新全部预览图」→ 隔离真 API（测试注入外部返回）；4 位一批进度条/当前姓名/取消/关闭；未入档自动建档；小红书行禁用并说明「小红书仅采集，不更新预览 / 跳过」。
5. 错误态：导入或更新失败的 toast/行内错误/已入档保持可恢复；网络/接口错误提示；取消批处理；不残留 busy 状态。
6. 「移除记录」只移出收件箱（档案保持），空态恢复；批量加入后 badge/计数刷新。
7. 接入回归：关注导入画师进入画师档案（头像封面格与 hero 头像）、首页 hero 作者头像 `avatar` 图、设置页插件卡（4 步/复制/打开关注列表/小红书说明）、从设置卡跳转关注列表、390 宽响应式（无横向溢出、行操作可用）。
8. console error、pageerror、失败请求（忽略 ERR_ABORTED）均 0；非 GET 请求仅预期的 collect/import/refresh/remove（隔离环境内）。

UI 截图（`app/screenshots/following-docs/`，全部来自**隔离临时 data**，不是真实馆藏）：

| 文件 | 内容 |
| --- | --- |
| `empty-1440.png` / `empty-390.png` | 关注列表空态 4 步引导（桌面 / 390×844） |
| `following-1440.png` / `following-390.png` | 注入收件箱后：计数、筛选、4 行（含小红书 skipped 状态）与操作区 |
| `artist-drawer-1440.png` | 关注导入（仅头像）的档案抽屉/头像封面 |
| `xhs-drawer-1440.png` | 小红书仅头像档案抽屉（不抓作品说明） |
| `home-hero-1440.png` | 首页 hero 拍立得作者头像 |
| `settings-extension-1440.png` | 设置页「Chrome 关注采集插件」卡片 |
| `ui-error-debug.png` | 调试期（01:03）错误态截图，保留作过程证据；不属于最终必需截图 |

`_following_verify_result.json.summary.ui.ui_rows=4`，`ui_checks_scope` 记录了覆盖范围。

## 4. 真实服务正式验收：`tools/final_verify.py`（166/166）

- 首轮（改脚本前）对真实 8788：**161/161 PASS，42.2 秒**（`tools/_final_verify_run.log`），证明新功能接入未破坏旧基线。
- 为覆盖接入画面，在不改动/不弱化任何旧断言的前提下**新增 5 条只读检查**（`tools/final_verify.py`）：
  1. `GET /api/following` → 200、`ok=true`、`total=0`、`new_count=0`、`archived_count=0`、`entries=[]`（真实收件箱空、无真实采集）。
  2. 首页 `.hm-hero .hm-pol-avatar-img` ≥1 张，全部 `complete && naturalWidth>0`、可见、`src` 为本地 `/avatar`（实测 3 张）。
  3. 画师档案 27 张卡：`.cover-grid.has-cover-avatar`=27、`.cover-avatar-cell`=27、`.cover-avatar-img`=27；27 张的头像 cell 均在封面首位；27 张头像全部加载成功（nw>0）、`src` 含 `/avatar`、无缺失/坏 src。
  4. 设置页 `[data-testid="settings-extension-card"]` 可见；4 个 `.st-ext-step`；复制按钮 `data-testid="extension-copy-path"` 的 `data-copy` 含 `extension`；`extension-open-following` href `#/following`；文案含 `chrome://extensions`、`获取本页`、`获取全部`、`仅采集，不更新预览`、`仅以头像作为封面`。
  5. 点击设置卡的「打开关注列表」→ hash `#/following`；真实空态：`following-empty` 可见、0 行、`0 位画师`、4 个引导 `li`、「刷新全部」不可用（空态不渲染可用的 refresh-all）、空态刷新存在、返回设置链接 `#/settings`、顶部导航无角标；截图 `app/screenshots/final/18-following-empty.png`。
- 第二轮实跑（2026-12-19 01:24:31，`tools/_final_verify_run_166.log`）：**total=166 / passed=166 / failed=0 / duration=45.0s，exit 0**；`app/screenshots/final/verify.json` 已刷新（18 张截图，含 `18-following-empty.png`；console/pageerror/failed_requests 全 0；`ui_mutations` 仅 2 次 PATCH `/api/artists/pixiv_14974070` + 2 次 POST `/api/settings`）。
- 运行前后真实数据 SHA-256 对比（`tools/_final_verify_baseline_before.json` 为新脚本跑前基线）：`data/curated/artists.json` `6ff8b8ff…efb7b` **一致**；`data/settings.json` `a43ed20c…d68b1` **一致**；`data/eagle_state.json` `122a39f4…69500` **一致**；`data/following_inbox.json` 仍不存在；`data/imported/artists.json`、`data/crawler/*.json` 仍不存在。**说明**：服务端保存时按既有逻辑把保存前内容备份到 `data/curated/artists.json.bak`，因此该 `.bak` 的 mtime 与内容相对跑前刷新（89455 字节，SHA-256 `96df6521…b92597`）；这是受控临时链接写入产生的备份副作用，live `artists.json` 内容字节级恢复为基线，馆藏、设置、Eagle 状态无漂移。
- 旧验收的 161 项（27/155、Eagle、动态爬虫行、查看器/剪贴板、灯箱、画廊、移动端、安全与恢复）全部继续通过，无适配、无删除、无放宽断言；原有 17 张 final 截图全部刷新。

## 5. 后端测试 855/0 与扩展 13/13

- **`tools/test_following.py`**：`FOLLOWING_TEST_PORT=8803 python -X utf8 tools/test_following.py` → `PASSED 855 checks`、`FAILED 0`、exit 0（`tools/_following_unit_run2.log`）。此前 following-backend 在其配置端口 8802 也报 855/0；两次为最终代码，docs-qa 复跑确认无冲突端口占用。覆盖 collect/import/refresh/remove/curate/check_data/并发/重启等（见 §3.1；测试细节以 `tools/test_following.py` 与 `extension/TEST_REPORT.md` 为准）。
- **`tools/test_extension_adapters.py`**：先于 01:15 复跑为 10 通过 / 3 失败（① manifest 远程 URL 检查误报本地 `127.0.0.1:8788`；② 微博 DOM 本页 fixture 可见数 4 与断言 9 不一致；③ 真实扩展 smoke 中 `#btnSettings` 的 Playwright actionability 报 `Cannot read properties of undefined (reading 'call')`）。extension-dev 于 01:23–01:24 修复（urlparse 允许本地回环、可见数统一 4/不追加、smoke 改用主世界 DOM 帮助函数绕过 Chromium 101 + Playwright 1.66 的 actionability 缺陷并修异步等待）；docs-qa 01:25 复跑 **13 通过 / 0 失败 / 0 跳过**（`tools/_extension_adapters_run3.log`）。扩展 `extension/README.md` 19,112 字节、`extension/TEST_REPORT.md` 已更新。
- **打包**：`tools/pack_extension.py --check` → exit 0；`dist/画师收集器-关注采集插件.zip` 与 `dist/artist-collector-extension-1.0.0.zip` 字节相同（81,562 B，SHA-256 `6a9a8923e914c6962f15ac4cd1496333099c9b0f3a31a6d44d09891a79e11960`）；`dist/SHA256SUMS.txt` 两条均匹配；zip 顶层第一个条目 `manifest.json`，无 `extension/` 外层、无 `__MACOSX`、无目录占位；13 个文件 = manifest、background.js、popup.html/css/js、shared/sites.js、content/collector.js、icons ×4、README.md、TEST_REPORT.md。`extension/SHA256SUMS.txt` 为 0 字节（空占位），校验和以 `dist/SHA256SUMS.txt` 为准。
- **真实扩展 smoke 摘要**（`tools/_extension_adapters_run3.log`）：扩展 id `apmfdbolfljalgbdkkaaeamcknlkpphi`；popup/SW 加载；stub `GET /api/health`、1 次 `POST /api/following/collect`、`added=24, total=24`；打开 `http://127.0.0.1:6894/#/following`；popup console error 0、pageerror 0。只连本地 stub 6894，不连真实 8788 与隔离 8795。

## 6. 文档变更（docs-qa 独占 scope）

- `README.md`：顶部新增「关注采集插件与关注列表（2026-12-19 新增）」章节（功能/平台支持与小红书限制/数据文件/API 摘要/安装摘要/测试命令/独立验收结果）；数据与目录树加入 `app/following.py`、`static/following.js|css`、`docs/following*.md`、`tools/verify_following.py|test_following.py|test_extension_adapters.py|pack_extension.py`、`app/screenshots/following-docs/`、`data/following_inbox.json`（真实尚无）与 `dist/` 分发包说明；「验收与当前结果」更新为 2026-12-19 01:24 的 **166/166**（此前 161/161 标为历史），并写入关注隔离验收 1218/1218、后端 855/0、扩展 13/13、zip 校验；验收截图表新增 `18-following-empty.png` 与 `following-docs/` 清单；原有 8 站爬虫/查看器/27 位/155 预览/85 爬虫快照/Eagle 内容保留并校准。原顶部「161」若在其它历史段落出现，均属于明确标注的历史记录或单轮旧数字，当前结果以本节为准。
- `docs/following.md`：用户操作手册（装插件 → 登录并打开关注页 → 获取本页/全部 → 关注列表 → 加入档案/更新预览 → 常见问题/排障；强调真实登录采集需用户在 Chrome 中操作，Gelbooru 无关注列表，小红书仅头像）。本次把自动化覆盖描述从「360/390」校准为实际 **1440×900 与 390×844**，并把扩展真实浏览器 smoke（本地 stub，不含真实登录）与未覆盖项写清。
- `docs/following-verification.md`（本文件）：验收结果、证据、截图、限制与未覆盖。
- `extension/README.md`、`extension/TEST_REPORT.md`、`docs/following-backend-notes.md`、`docs/following-extension-spec.md` 由各自 owner 产出，docs-qa 未改动其内容；已核对本次引用与数字。

## 7. 已知限制与未覆盖（需用户 / Lead 真实冒烟）

1. **真实社交登录态采集未由自动化覆盖**：Pixiv/Twitter(X)/Bilibili 接口与登录 cookie、微博/ArtStation/米画师/小红书登录页 DOM 滚动与真实页面改版，均需用户在真实 Chrome 登录后手动「获取本页 / 获取全部」验证；`verify_following.py` 的采集走真实 `POST /collect` 但条目由测试注入，扩展测试只用本地 fixture 页面与 stub 服务。
2. **真实预览更新与头像下载未连外网验证**：`verify_following.py` 用 monkeypatch/本地 fixture 模拟 `fetch_profile`、crawler 与头像；真实 Pixiv/Twitter 请求、ArtStation/微博/米画师实际网络返回与 Referer/URL 过期、限流、Cloudflare/验证码、XSS token 失效等未覆盖。真实 `data/images` 未因关注流程新增文件。
3. **真实 8788 上的关注写入链路未执行**：collect/import/refresh/remove 只在隔离临时 data 验证；真实收件箱保持 0 条、`data/following_inbox.json` 不存在；真实 Eagle 未写。**真实 8795 未被扩展自动化写入或访问**（stub 仅 6894；扩展测试不碰 8795）。
4. **小红书**按契约仅采集关注记录与头像：`refresh` 永远 `skipped`、不抓作品/笔记、加入档案后头像作封面；「更新全部预览图」自动排除并提示。**Gelbooru 无关注列表**（仍仅走原有爬虫/导入流程）。
5. **`final_verify.py` 的真实收件箱空态检查以当前 0 条为基线**：若日后用户在真实环境采集了关注，`GET /api/following` 空收件箱断言、关注列表空态断言会按预期失败——此时应先备份/确认真实收件箱，并把脚本改为按实际条数验收（或清空收件箱后再跑），不应视为功能回归。日常关注功能回归用隔离 `verify_following.py`。
6. **环境相关**：本机 Playwright 内置 Chromium 不可直接启动，UI 验收依赖系统 Microsoft Edge 路径（及扩展 smoke 的 Playwright 缓存 Chrome）；无 Edge 的机器需设置 `EDGE_PATH` 或安装浏览器。UI 截图为无头 Edge 输出。
7. **验收中真实写入副作用**：`final_verify.py` 的两类受控写入及 `curated/artists.json.bak` 刷新（见 §4）；`verify_following.py` 过程中在临时目录内的写入随临时 data 清理，不触及真实 `data`、真实 8788、真实 Eagle。

## 8. 复现命令与证据文件

```powershell
cd G:\画师收集器
# 只读数据/DOM 基线（不要对真实服务点采集/导入/更新）
python -X utf8 tools\check_data.py
# 关注功能：隔离副本 + 临时端口（默认后端 8797、UI 8798；用后自动清理）
python -X utf8 tools\verify_following.py --only all --port 8797 --ui-port 8798 --out tools\_following_verify_result.json
# 后端测试：临时目录 + 专用端口
$env:FOLLOWING_TEST_PORT='8803'; python -X utf8 tools\test_following.py
# 扩展适配器 / manifest / zip / 真实 Chromium smoke（仅本地 stub 6894）
python -X utf8 tools\test_extension_adapters.py
python -X utf8 tools\pack_extension.py --check
# 真实服务正式验收（先确认 8788 正常运行、真实收件箱为 0；会在 finally 恢复临时变更）
python -X utf8 tools\final_verify.py
```

证据文件：

- 正式验收：`app/screenshots/final/verify.json`（166 项逐项结果）、`app/screenshots/final/01-home.png`…`18-following-empty.png`、`tools/_final_verify_run.log`（旧 161/161）、`tools/_final_verify_run_166.log`（新 166/166）、`tools/_final_verify_baseline_before.json`（跑前 data 指纹）。
- 隔离验收：`tools/_following_verify_result.json`、`tools/_following_ui_result.json`、`tools/_following_verify_run.log`、`tools/_following_ui_run.log`、`app/screenshots/following-docs/*.png`（8 张正式 + `ui-error-debug.png` 过程图）。
- 后端测试：`tools/_following_unit_run2.log`、`tools/_following_unit_run.log`。
- 扩展：`tools/_extension_adapters_run3.log`（13/13）、`tools/_extension_adapters_run2.log`（修复前 10/3，保留为修复证据）、`extension/TEST_REPORT.md`、`extension/README.md`、`dist/SHA256SUMS.txt`、`dist/画师收集器-关注采集插件.zip`。
- 文档：`README.md`、`docs/following.md`、`docs/following-verification.md`；契约与后端备注：`docs/following-extension-spec.md`、`docs/following-backend-notes.md`。
