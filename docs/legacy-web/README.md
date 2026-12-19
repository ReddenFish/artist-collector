# 画师收集器 · Artist Archive

一个只在本地运行的画师档案库：收藏喜欢的画师，保存代表作预览，浏览代表作灯箱与完整作品大图查看器，并把**爬虫列表**里画师的完整作品归档进 Eagle。界面为冷色极简中文 Studio，提供原生桌面窗口与 Windows 启动器。爬虫/馆藏支持 **8 个来源**：Pixiv、Twitter/X、Gelbooru、ArtStation、Bilibili、米画师、微博、小红书；另有 **Chrome 关注采集插件 + 软件内「关注列表」**（7 个平台；Gelbooru 无关注列表）。2026-12-19 凌晨起陆续落地了新要求：**原生 exe 启动器/自启动、移除旧作品画廊、作者头像移到姓名区、≥1300px 三栏大详情（代表作移到左栏下方、中列爬虫作品）、爬虫行访问按钮与 URL 规范、登录 Cookie 设置卡与软件内登录、Eagle 文件夹关联弹窗、扩展 popup 商务风/宽度修复、Pixiv 关注分页修复、原图优先/safe_mode 可控、关注列表「刷新抓取失败」重试、插画师二级分类/DSH 自动分类与补标、设置页内登录获取 Cookie**。逐项验收见 [docs/new-requirements-verification.md](../new-requirements-verification.md)，关注插件/列表看 [docs/following.md](../following.md)。

![馆藏首页（新界面，1440）](../../app/screenshots/new-requirements-qa/nr-01-home-1440.png)

> **数据是动态的（本 README 更新于 2026-12-19 07:26 左右）**：真实 8788 为 **PID 36060**；用户 06:44–07:24 在真实界面完成了软件内登录（Pixiv/Twitter Cookie 已保存）、批量导入、DSH 全量自动分类及恢复（被并发覆盖的 10 位重跑找回、补标重跑成功）、爬虫与 Eagle 操作，真实服务与 `data/` 仍在被用户操作。下文「历史快照（06:33–06:43 时间点）」与「交付过程快照（07:14–07:16）」都是历史时间点观察；**最新状态以「最终只读复核（07:24–07:25）」为准**。**07:25 只读：在册 461 位 / 未分类 251 / 插画师 210（with_subtags 210）/ missing_subtags 0 / following 679（new 219、archived 460、failed 153）/ 爬虫 1 位 154 件 / Eagle 实时 859 夹 linked 2。** 07:16:44 曾为 460 位 / 未分类 260 / 插画师 200（with_subtags 185 / missing_subtags 15）/ following 679（220、459、179）；05:31 的 227 位 / 1136 件 / 215 条收件箱、06:25 的 243 位 / 679 条 / 0 爬虫、06:34 的 243 位 / 679 条 / 3 位爬虫等均为历史或时刻值；实时以 `GET /api/health`、`/api/artists`、`/api/stats`、`/api/following`、`/api/crawler`、`/api/eagle/status`、`/api/categories` 与页面为准。旧基线（27 位 / 155 预览 / 85 爬虫件 / 2 文件夹、51/227、87、123 等）只作历史，见「验收与当前结果」与 `app/screenshots/final/`，不要当当前计数。

## 历史快照（2026-12-19 06:33–06:34 文件 / 06:43 API；保留原记录，已不是当前值）

| 项目 | 时间点观察（动态，勿写死） |
| --- | --- |
| 在册画师 | **243** 位（06:33 只读；06:25 同为 243，05:53 曾为 223，05:31 曾为 227）；主标签：未分类 **218**、插画师 **14**、穿搭 **8**、Coser **2**、游戏/资讯 **1**；06:33 时尚无带 `sub_tags` 的档案（自动分类结果以实时为准） |
| 代表作预览 | **1211** 件（`tools/check_data.py` 06:34：curated 243 / works 1211；platforms pixiv 231 + xiaohongshu 12；total_following 87645；`images: 1513 files referenced=1429 unreferenced=84`） |
| 镜像 / 收件箱 | `data/imported/artists.json` 镜像 **218** 位（06:33 只读）。关注收件箱 **679** 条（全部 Pixiv；06:33 只读）；已入档约 **234** 条、待入档约 **448** 条（Lead 06:34 观察：new 448；随实时操作变化，以 `GET /api/following` 的 `new_count/archived_count/failed_count` 为准）；06:33 文件 `preview_error` 25 条，06:43 `/api/following` 返回 `failed_count` **25**；API 口径 `archived_count` **231**（与文件 `imported_at` 非空 234 口径略有差异，以 API 为准）；`platforms[]` 中 pixiv `count=679 / failed_count=25`，其余平台 0。完整数/失败数请实时查 |
| 爬虫列表 | **3** 位（Lead 06:34 观察；06:25 曾为 0 位、更早 4 位；实时以 `/api/crawler` 为准）。`data/images/crawler/` 目录在 06:32 只读时为空，随用户实时重建/抓取变化；不再把 145 件/4 位当当前值 |
| Eagle | 06:33 `data/eagle_state.json`：`root_folder=画师收集器`、`root_folder_id=MXTHW8G7OPUXW`、`folders=[]`、`items_imported=0`、`status=ok`（用户此前操作已清空/重建中；05:26 的 4 夹/145 件只是历史快照）。实时以 `GET /api/eagle/status`、`GET /api/eagle/folders` 为准；真实 Eagle 文件夹列表只读、数量随真实 Eagle 变化 |
| 设置 / Cookie | 06:33 `settings.json` = `{enabled:false, interval_hours:12, sources:[], sync_eagle:false, safe_mode:false, last_run:"2026-12-18 02:28:34", next_run:null}`；真实 `data/crawler_auth.json` **不存在**（06:43 只读 `GET /api/crawler-auth` 返回 `{ok:true,platforms:{},updated_at:""}`、`GET /api/crawler-auth/login` 返回 idle，说明未保存真实 Cookie；真实保存需用户在设置页点击登录并在弹出窗口手动完成） |
| 数据自检 | `tools/check_data.py` 06:34 → **exit 0 / ALL OK**：curated 243 / 1211 works；`images: 1513 files referenced=1429 unreferenced=84`；WARNINGS 266 条（关注画师 Eagle 待关联/头像待补/预览待刷新等待办警告 + 23 条 preview pending，不是结构失败）。`raw/pixiv_profiles.json` 的计数自检已按真实 raw 修正（pixiv raw 16 为旧快照；以最新 `check_data.py` 输出为准）。`tools/verify_eagle.py` 的旧 4 位/145 基线属历史，当前真实 Eagle 空夹时不要期待旧 PASS 数字，以实时只读核对为准 |
| 验收脚本 | 新需求独立验收 `tools/verify_new_requirements.py`（隔离副本 + 独立端口；最新全量 **204/204 通过（0 失败）**，见下文与 `app/screenshots/new-requirements-qa/verify.json`）；旧 `tools/final_verify.py` 的 161 项原断言保留但属 01:24 历史基线（27/155/85、旧 UI、旧数据），当前不适用，不重跑也不当作当前结果；`tools/verify_following.py` 是旧界面断言（1218/1218 历史），新界面验收以新需求脚本为准 |

> 真实数据在 05:23–06:34 期间被用户多次修改（新增/清理爬虫、Eagle 文件夹 4→0、收件箱 215→679、curated 227→243、raw 计数漂移等），与验收脚本并行；我方验收脚本自身不写真实 `data/`、不重启 8788、不写真实 Eagle。上面的数字仅是我方/Lead 的只读时间点观察。

### 最终只读复核（2026-12-19 07:24–07:25；晚于 07:16 表；用户仍在操作，数字随时变化）

> 用户在 07:19–07:24 又实际运行了 DSH 恢复任务（`ids` 重跑 10 位 + `missing_subtags` 补标重跑 15 位），所以 **07:25 最新状态已不是 07:16 的“185 位 / missing_subtags 15 / 补标未完成”**。本节是交付时（07:25–07:26）最终只读值；下面的 07:16:44 表保留为过程记录与时间线对照。用户仍在操作，数字随时变化；实时以 API/页面为准。

- **`/api/health`（07:24:44）**：`ok:true`、`pid:36060`、`version:"1.0.0"`（服务未重启；docs-qa 仅只读 GET + 读文件）。
- **在册 / 作品**：`/api/stats` 的 `stats`（generated_at 07:24:27）：`total_artists` **461**、`total_works` **1734**、platforms `pixiv:460 / xiaohongshu:1`、`total_following:121600`；`data/curated/artists.json` mtime 07:24:27，共 **461 位**；主标签计数：未分类 **251**、插画师 **210**；`classified_by=="dsh"` **210** 且 **210 位均有 `sub_tags`**。
- **`/api/categories`（07:24:44）**：`total_artists 461`、`unclassified 251`、`main_unclassified 251`、`classified 210`、`no_subtags 251`、`with_subtags 210`、**`missing_subtags 0`**。
- **`/api/classify/status`（07:24–07:25 只读）**：**`state:"done"`**，`running:false`，`mode:"missing_subtags"`，`run_id:"20261219-072051-a06298"`，`total:15`、`processed:15`、`written:15`、`failed:0`、`skipped:0`、`images_checked:29`、`read_failures:0`、`started_at 07:20:51`、`finished_at 07:24:06`、`elapsed_seconds 194.6`、`message:"已完成：已处理 15/15 位，写回 15 位，保留未分类 0 位，失败 0 位，跳过 0 位。"`；`results` 15 位均 `ok:true`（含 xhs 1 位与 `pixiv_22334948` 可乐米mi），实际写入 `sub_tags` 等标注、未改主标签。证据 `data/logs/dsh_classify_runs/20261219-072051-a06298/result.json`（mtime 07:24:06）。
- **恢复写回（`ids` 重跑）**：`data/logs/dsh_classify_runs/20261219-071915-8bbf85/result.json`（mtime 07:20:08）：`state:"done"`、`mode:"ids"`、`total 10`、`processed 10`、`written 10`、`failed 0`、`skipped 0`、`images_checked 20`、`attempts 1`、`elapsed_seconds 53.1`、`07:19:15→07:20:08`；`results` 正是 07:16 被并发覆盖的 10 个 id。07:25 只读逐 id 核对：这 10 位现在均 `main_tag:"插画师"`、`classified_by:"dsh"`、有 `sub_tags`（已找回；不再是未分类）。累计 **185 + 10 + 15 = 210** 位 DSH 插画师，均有 `sub_tags`；`.bak-dsh-*` 26 份（随多次运行/批次自动增加；具体分布未逐一核对；07:16 时为 21 份）。
- **关注收件箱**：`/api/following`（updated_at 07:24:58）：`total 679`、`new_count 219`、`archived_count 460`、`failed_count 153`；`data/following_inbox.json` mtime 07:25:19（仍被用户操作，数字随时变化）。07:16:44 曾为 new 220 / archived 459 / failed 179。
- **爬虫**：`/api/crawler`（07:25）：`counts={artists:1, works:154, pixiv:154, 其余 0}`、`running:false`；唯一行仍 `pixiv_22334948 可乐米mi`（07:09:14 以来未见增长）。
- **Eagle**：`/api/eagle/folders`（07:25）：available true、`total 859`、`linked_count 2`、root_exists true、root `MXTHW8G7OPUXW`「画师收集器」；未点击同步/未写真实 Eagle；`data/eagle_state.json` 仍为 07:16 观察的 2 夹 / items_imported 154 / status error（failed 5）。
- **登录 Cookie（未变）**：`/api/crawler-auth`：`updated_at 06:46:06`；platforms：Pixiv `configured:true, updated_at 06:44:42`、Twitter `configured:true, updated_at 06:46:06`、Weibo `configured:false, updated_at:""`；`/api/crawler-auth/login`：`running:false, platform:"twitter", status:"success", finished_at:"2026-12-19 06:46:06"`；`data/crawler_auth.json` 存在（3,256 B，mtime 06:46:06，不读/不展示值）；`/api/settings` 07:16:44 为 enabled:false, sync_eagle:false, safe_mode:false。
- **落盘状态（07:25 只读 `docs/`）**：`docs/new-features-qa.md`、`docs/subcategories-verification.md` 仍未出现；已有文档 `docs/following-verification.md`、`docs/new-requirements-verification.md`、`docs/artist-sort-verification.md`、`docs/nav-verification.md`（后两份由其他成员落盘，本报告不重复其内容/数字）。`docs/following.md`、本 README、`docs/new-requirements-verification.md`、`docs/following-verification.md` 均已在 07:19–07:27 加入 07:16/07:25 校准。

### 交付过程快照（2026-12-19 07:14–07:16:44 只读；历史对照；07:25 最新值见上）

> 下列是 docs-qa 在 07:14–07:16 期间**只读** HTTP GET / 文件观察（最后统一取值 **07:16:44**；期间同一指标已多次增长，例如 07:14:26 读到 447 位、07:15:21 读到 453 位、07:16:44 为 460 位）。用户 06:44–07:13 持续在真实界面入档/导入/抓取，**不要在后续验收中把 460/1579/220 等写死**；实时以 `/api/health`、`/api/stats`、`/api/categories`、`/api/following`、`/api/crawler`、`/api/eagle/folders` 为准。本节为**交付校准追加**，不回改上面的 06:33–06:43 历史快照。

| 项目 | 07:16:44 只读值（时间点；正在变化） | 证据 / 说明 |
| --- | --- | --- |
| 服务 | 真实 8788 `/api/health` 200 `ok:true`，`pid:36060`，`version:"1.0.0"` | docs-qa 只读，不重启、不停止；桌面 PID 36736 由 Lead 维持 |
| 在册 / 作品 | `/api/stats`：**460 位**（Pixiv 459 + 小红书 1）、**1579 件代表作**；`/api/categories`：total 460 / **未分类 260** / **已分类 200**（均为插画师）/ `with_subtags` **185** / `no_subtags` **275** / `missing_subtags` **15**；`data/curated/artists.json` mtime 07:16:28 共 460 位，`classified_by=="dsh"` **185** 位（全部 `main_tag=插画师` 且均有 `sub_tags`） | 07:14:26 曾为 447 位 / 未分类 247 / with_subtags 185 / no_subtags 262 / missing_subtags 15；07:15:21 曾为 453 / 253 / 185 / 268 / 15。**missing_subtags 在 15 稳定是「插画师中无 sub_tags」的候选数**（新增插画师未补标使候选保持约 15） |
| 关注收件箱 | `/api/following`：total **679**，new_count **220**，archived_count **459**，failed_count **179**（updated_at 07:16:44）；platforms：pixiv `count=679 / failed_count=179`，twitter/bilibili/xiaohongshu/weibo/artstation/mihuashi 均 0 | 07:14:26 为 679 / new 233 / archived 446 / failed 175；07:15:21 为 679 / 227 / 452 / 176；Lead 07:13 消息的 430+ 与 new 249 是更早时刻。**679 条总量不变，新入档持续增长、待入档减少**；`failed_count` 因包含先前 failed + 新预览失败而增加，以实时 API 为准 |
| 爬虫 | `/api/crawler`：`counts={artists:1, works:154, pixiv:154, 其它平台 0}`，唯一行 `pixiv_22334948 可乐米mi`（`running:false`、`safe_mode:false`）；`data/crawler_state.json` mtime 07:09:14 | Lead 07:14 消息时曾 1 位 / 33 件；07:14:50 与 07:16:44 只读均已是 **154 件**，说明真实爬取仍在增长；勿写死 1/33/154 |
| Eagle | `/api/eagle/folders`：available true、**859 夹**、root_exists true、root `MXTHW8G7OPUXW`（画师收集器）、**linked_count 2**；`data/eagle_state.json`（mtime 07:13:45）：folders **2** 个 = `MXTL0UGKE5XPQ`「插画师/可乐米mi」、`LUWCJCE319PKU`「按作者分类/主要参考/砂锅鱼头」；`items_imported=154`、`status="error"`、`failed=5`、`expected_items=231`（state 仍是 3 位/231 件那次同步的汇总，含 5 个失败项） | 真实 Eagle 夹 859 / linked 2 来自只读 `/api/eagle/folders`；local state 的 `error` 是同步有 5 个失败（失败项在 `state.failures`，不是全成功）；**不写真实 Eagle、不点同步**；与 06:33 state 0 夹/0 件均历史 |
| 登录 Cookie | `/api/crawler-auth`：`updated_at 06:46:06`；**Pixiv configured:true updated_at 06:44:42；Twitter configured:true updated_at 06:46:06；Weibo configured:false**。`/api/crawler-auth/login`：`running:false, platform:"twitter", status:"success", message:"Twitter / X 登录成功，Cookie 已保存（仅存于本机）。", started_at 06:44:51, finished_at 06:46:06`。`data/crawler_auth.json` **真实存在**（3,256 字节，mtime 06:46:06；不读/不展示值） | **用户真实实操**：在软件设置页通过真实弹出的浏览器窗口完成登录，服务保存了 Pixiv/Twitter Cookie（非自动化），设置页显示 Pixiv/Twitter「已配置」；Lead/用户观察 `safe_mode=false`（`/api/settings` 07:16:44 确认 `enabled:false, sync_eagle:false, safe_mode:false, sources:[]`；`settings.json` mtime 03:10:20 共 166B）。**R18 实际受限抓取仍未离线验证**；Weibo 未配置、扩展真实登录采集未冒烟 |
| 分类 / DSH 状态 | `/api/classify/status`（07:16:44）：`state:"cancelled"`, `running:false`, `mode:"missing_subtags"`, `run_id:"20261219-071202-7f3385"`, `total:15`, `processed:0`, `written:0`, `failed:0`, `skipped:0`, `started_at 07:12:02`, `finished_at 07:12:41`；无新写入 | 这是 07:12 启动后 39 秒被取消的**真实补标** run（中文消息“已停止：已处理 0/15 位…已写入的 0 位结果已保留”；`backup_files` 有 `.bak-dsh-20261219-071202`）。此前 **06:45:17–07:09:21 真实全量自动分类** `20261219-064517-a6ea58` 的 `result.json` 为 `state:"done"`，详见 §10 与报告；当前 API 不保留其 done 状态（运行目录/结果文件为证据） |

> 数据变化来源：用户批量导入、关注预览抓取、爬虫与 Eagle 同步、DSH 自动分类/补标并发。docs-qa 在这一轮只做**只读 GET + 读文件/日志**，未写 `data/`、未写真实 Eagle、未触发登录/分类/抓取/同步，也未重启 8788 或桌面进程。

## 2026-12-19 新需求（04:00–06:30，动态验收见 `docs/new-requirements-verification.md`）

### 1. 原生 exe 启动器与登录自启

- `画师收集器.exe`（54,272 字节；SHA-256 `62ca3129b450937d490ad7f0b8e1c9c0cb241bb9889dbb2ee1795fbd3060e677`）是主入口；`画师收集器.vbs`、`start.ps1` 仅保留为兼容 shim → exe；`launcher/README.md` 记录参数与构建。
- 无参数：隐藏拉起 `pythonw app/desktop.py --port 8788` 后立即返回；`--backend-only`：仅启动后台；`--check`：不启动进程，检查自身、`desktop.py`、pythonw 并 GET `http://127.0.0.1:<port>/api/health`（要求 HTTP 200、`ok:true`、`service` 匹配；就绪 exit 0，环境问题 exit 2，后端不健康 exit 3）；`--port N`、`--debug`、`--help`；未知参数 exit 2 不弹窗；`ARTIST_COLLECTOR_PYTHON` 可覆盖解释器。日志 `data/logs/launcher-exe.log`。
- `install_autostart.ps1`：注册当前用户登录计划任务 `ArtistArchive-AutoStart`（Execute=exe，Arguments=`--backend-only`），桌面/开始菜单快捷方式指向 exe。**验收只做 `--check`/隔离启动，不安装真实计划任务、不杀桌面进程。**
- `tools/test_launcher.py` 当前仓库不存在（06:36 确认）；启动器基础由 `verify_new_requirements.py` 的 launcher 项（隔离 `--check`）与 exe-builder 的 `launcher/_build_run.log`、隔离/reuse 记录覆盖。`画师收集器.exe` 54,272 B、SHA-256 `11af65dd…b80a2`、04:10 `--check` OK。05:40 历史实测旧后端 PID 26864 返回 `HEALTHY pid=26864 artists=227`（该快照已过期）。

### 2. 首页与旧 `#/gallery` 作品画廊移除

- 顶部 5 项导航仍为：画师档案 / 关注列表 / 爬虫列表 / Eagle 档案 / 设置（首页 `#/home` 不高亮，品牌指向 `#/artists`）。旧 `#/gallery` **作品画廊已移除**：访问 `#/gallery` 会回落 `#/home`，不再渲染 `#galleryRoot`/画廊列表，也没有「作品画廊」入口。
- 首页 hero 展示经过精选的画师代表作拍立得（`.hm-hero .hm-work`/`.hm-polaroid`）；点击代表作打开**页内灯箱** `.lightbox[data-lightbox-scope="home"]`（不再跳转画廊）。hero 作者头像仍为 `.hm-hero .hm-pol-avatar-img`（本地 `/media/images/.../avatar.*`，在作者姓名区）。
- 首页数据全部实时：`/api/stats`、`/api/artists`、Eagle 状态；hero 精选数/画师数/作品数不写死（历史 05:31 为 3 / 227 / 1136；06:33 为 243 位 / 1211 件）。
- 旧 `tools/final_verify.py` 中依赖 `#/gallery`/画廊灯箱的断言已不适用于新 UI；新的代表作灯箱回归在 `tools/verify_new_requirements.py` 覆盖（首页灯箱、抽屉代表作灯箱）。

### 3. 画师档案：作者头像移到姓名区，封面只用代表作

- 档案卡：作者头像在 `.artist-name-row .artist-name-avatar > img[data-avatar]`（alt「<画师名> 的头像」），右侧为姓名/统计；**不再把作者头像放入封面第一格**（旧 `.cover-avatar-cell` / `.cover-avatar-img` / `.cover-grid.has-cover-avatar` 已移除）。
- `.cover-grid` 仅由 `.cover-cell` 代表作预览组成（最多 6 格）；无代表作的画师显示 `.cover-empty` 占位（有头像时额外有 `.cover-avatar` 小头像水印，无头像只有占位文案；数量按实时数据动态统计：05:31 历史为 21 位无作品、19 有头像、2 无头像；06:33 隔离验收由 `missing_avatar_ids`/`empty_with_avatar` 动态算，不写死）。
- 头像/缺图数量按实时数据动态统计（历史 05:31：227 张卡中 224 张有头像 img、3 位无头像；06:33 的缺失头像文件名单由验收只读算出）。加载失败有回退占位、不导致 JS 错误。
- 左栏筛选仍为主标签 + 平台筛选/排序（原 id 与 `data-filter` 保留，03:12 迁移的布局不变）。

### 4. ≥1300px 三栏大详情抽屉

- 点画师姓名/主区域（`.artist-name` 等）打开大详情 `.drawer[role="document"]`；宽度 ≥1300 视口下内容为**三栏**：`.drawer-cols > [data-testid^="drawer-col"]` 恰 3 列、横向同一行、x 依次递增、每列宽 ≥300、三列总宽 ≥1100。
- 左列：作者头像（`.drawer-hero .avatar-xl img[data-avatar]`）、资料/统计/标签/链接；中列：代表作 `#drawerWorks .dwork`；右列：完整作品 `#drawerCrawler`。点击代表作打开灯箱 `.lightbox[data-lightbox-scope="drawer"]`；点击爬虫作品打开大图查看器 `.cview-dialog[role="dialog"]`（`[data-cview-img]`、`[data-cview-title]`、`[data-cview-counter]`、`[data-cview-action="close"]`；关闭后 `#cviewRoot` 隐藏）。查看器仍保留复制图片、缩放/拖动、鸟瞰图、方向键、Esc 只关查看器。
- 窄屏（390×844）抽屉全屏单列/纵向滚动，无页面横向溢出。

### 5. 爬虫列表：行内「访问」按钮与 10 种 URL/Target 解析

- 爬虫列表每行 `.crawler-row`：点击行主区（`.crawler-row-main[data-action="open-artist"]`）打开大详情；旧行内 `.crawler-row-visit` 已不在列表行（列表行不直接外链）。详情抽屉的「爬虫 / 完整作品」行 `#drawerCrawler [data-crawler-row]` 含网站下拉 `select[data-crawler-row-site]`、目标输入 `input[data-crawler-row-target]`、**访问按钮** `a.crawler-row-visit[href]`（仅对安全 URL 生成）。
- 访问按钮按平台把 target/URL 规范化（输入框同步规范化、href 指向对应主页/作品页）：
  - Pixiv：作品 `https://www.pixiv.net/artworks/<id>` 保持；主页 `pixiv.net/users/12345` → 输入 `12345` → `https://www.pixiv.net/users/12345`。
  - Twitter/X：`@ArtistName` → `ArtistName` → `https://x.com/ArtistName`；`x.com/artist_name/status/123` → `artist_name` → `https://x.com/artist_name`。
  - Gelbooru：`123456` → `https://gelbooru.com/index.php?page=post&s=list&tags=123456`。
  - ArtStation：artwork URL 保持；Bilibili：space URL → 输入 UID → 原 space URL；米画师：`profiles/abc?role=painter` 原样保持；微博：`u/123456` → `123456` → `https://weibo.com/u/123456`；小红书：带 `xsec_token` 的 profile 链接原样保持。
  - 仅接受 `http(s)` 安全链接；非安全协议/无法解析为对应平台目标时按钮不生成 href（禁用）。
- 动态爬虫行（添加/删除行、每站 ≤10 目标、8 选 1 下拉、仅抓当前行/抓取全部）仍保留；行内抓取/移除/删除有真实副作用，只读验收不点击。

### 6. 设置页 Cookie 卡与登录获取 Cookie

- 设置页新增 `[data-testid="crawler-auth-card"]`「登录 Cookie（进阶）」：说明 Cookie 仅保存在本机 `data/crawler_auth.json`、用于 R18/受限作品完整抓取与关注预览，不上传第三方；状态区只显示是否已配置与更新时间，不回显完整 Cookie 值。
- 三个平台（Pixiv / Twitter / Weibo）各有 password 输入（`crawler-auth-input-<key>`）、状态徽标（`crawler-auth-badge-<key>`：已配置/未配置）、保存 `crawler-auth-save`、清除 `crawler-auth-clear-<key>`；所有输入为空时保存禁用。保存后 toast「已保存…」、徽标变已配置、输入清空；刷新页面仍显示已配置（来自 `GET /api/crawler-auth` 的 `configured/updated_at`，无明文）；清除后 toast「已清除」、徽标未配置、对应键从文件移除。隔离验收写 `<data-dir>/crawler_auth.json`，真实 `data/crawler_auth.json` 由用户自行保存登录态。
- **登录获取 Cookie**（后端 `app/crawler_login.py` + 设置页按钮/状态）：用户在设置页选择平台点击「登录获取 Cookie」后，服务在**本机弹出真实桌面浏览器窗口**（优先系统 Edge，失败回退 Playwright Chromium）；用户在窗口中手动登录/2FA；服务轮询浏览器 cookies，检测到该平台登录 Cookie 后保存到本机 `crawler_auth.json`（Pixiv 需 `PHPSESSID` 且确认已登录；Twitter 需 `auth_token`+`ct0`；微博需 `weibo.com` 域 `SUB`），取消/超时/关窗/启动失败/保存失败一律不写；Cookie 值不出现在状态/响应/日志。**自动化验收仅覆盖 API/UI 状态（模拟启动、取消等），不登录真实账号、不输入凭据；真实登录窗口由用户自行操作。** 接口：`GET /api/crawler-auth/login`（扁平状态 `{ok,running,platform,status,message,error,started_at,updated_at,finished_at}`，status ∈ idle/starting/waiting/saving/cancelling/success/error/cancelled/timeout/closed）、`POST /api/crawler-auth/login` `{"platform":"pixiv|twitter|weibo"}`（200 立即返回 starting；非法 400 `invalid_platform`；运行中 409 `login_busy`）、`POST /api/crawler-auth/login/cancel`（200，进行中→cancelling→cancelled；无会话 200 提示「当前没有正在运行的登录会话。」）。
- **登录态用途**：保存的 Cookie 用于 Pixiv/Twitter 的受限作品（R18、关注页/作品详情）与关注预览/原图下载；Pixiv R18 还需账号设置中允许显示 R18；Cookie 失效需重新登录；不保证第三方接口变更或账号风控下的可用性。详见 [docs/following.md](../following.md) 的 Cookie/登录章节与 [docs/new-requirements-verification.md](../new-requirements-verification.md)。

### 7. 原图优先抓取、safe_mode / R18 可控

- Pixiv 单图原图选择顺序：`original` → `regular` → `small` → `thumb` → `mini`（`app/crawler.py` `_pixiv_detail`）；多图详情取每页 `urls["original"]`。Twitter/X 经 FxTwitter 的 `url` 统一规范 `name=orig`（`_tw_original_image_url`），已是 `name=orig` 的原样保留。Gelbooru/其他站保留其原图字段 `url_original`；ArtStation 仍仅封面（不做详情原图承诺）。
- `safe_mode`（设置「全年龄筛选」）：true 时 Pixiv 过滤 `x_restrict != 0` 或标题/描述/标签命中敏感词的作品；Twitter 过滤 `possibly_sensitive`/敏感词；Gelbooru 查询自动加 `rating:` 过滤；关闭后允许 R18/sensitive 作品，并在有登录 Cookie 时请求受限资源。`crawler.artist entry.crawl_artist(safe_mode)` 接受 bool 或字符串："0"/"false"/"no"/"off"/"" 视为 False，其余为 True。设置只影响后续抓取/更新，不回溯改写已有作品；完全可用性取决于目标站登录态、Cookie 与风控。
- 关注预览更新 `/api/following/refresh` 复用 importers（Pixiv/Twitter）与 crawler（ArtStation/Bilibili/米画师/微博）；关注更新不抓取小红书作品（`skipped`）。

### 8. Eagle 文件夹关联弹窗与旧文件夹复用

- 抽屉（画师档案）新增 Eagle 关联控件与弹窗：`[data-testid="eagle-link-open"]` 打开 `.eagle-folder-modal`（`role=dialog`，当前画师名、`eagle-folder-modal-search`、`eagle-folder-modal-error`、`eagle-folder-modal-confirm`、`eagle-folder-modal-cancel`、`eagle-modal-unlink`、`eagle-modal-stale`）。
- `GET /api/eagle/folders` **只读**列出真实 Eagle 文件夹树（`{ok,available,message,root_folder_id,root_exists,root_name,folders,total,linked_count}`；每项 `id/name/path/depth/parent_id/linked_artist_id/linked_artist_name`）；只读实测 05:31 为 856 个文件夹、06:35 `test_eagle_link` 亦为 856 个（动态；根 `画师收集器 (MXTHW8G7OPUXW)`，真实列表只读、以 `/api/folder/list` 与 `GET /api/eagle/folders` 为准）。弹窗按 `path` 显示、可按名称/path 搜索（如 `匹配 1 / 7 个文件夹`），已被其他画师绑定的文件夹锁定显示（`data-linked-...`）、「当前画师」标记当前绑定；`文件夹名自身含 /` 时按 `path.count("/")` 计算 depth（真实 Eagle 有 `写实/科幻/机械` 这类名称，路径分段可多于 depth，展示自洽）。
- `POST /api/artists/<id>/eagle-folder` `{folder_id}`（null/空=解绑）→ 200 `{ok,message,artist,binding,folder,folders}`；冲突 409 `folder_in_use`、未知文件夹 404 `folder_not_found`、Eagle 不可用 503 `eagle_unavailable`、画师不存在 404 `not_found`、读写故障 500 `eagle_link_failed`。只更新 curated 的 `eagle_folder_id` 与状态映射，**不立即写 Eagle**；之后真实同步时**复用已有文件夹**（不重建新夹），旧关联文件夹可继续复用；Eagle 不可用时 `GET /api/eagle/folders` 仍应 200 且 `available:false` 不崩。
- 隔离验收覆盖：选择/搜索/已占用禁用/当前画师、取消不改数据、确认绑定→共享映射与文件夹复用、旧/失效绑定（stale）提示与解绑再绑、mock Eagle 失败/读写异常、真实 Eagle 只读列表（不 POST 真实 Eagle，不在真实 data 绑定）。真实 Eagle 只读校验：`tools/test_eagle_link.py` 19 项 OK（06:35 读到 856 夹、linked=0、未写入）；`tools/verify_eagle.py` 05:36 的 PASS（4 位/145）是历史快照，06:33 真实 `eagle_state.folders=[] / items_imported=0`。关注画师的 Eagle 文件夹待关联以 `check_data.py` 的 pending 警告实时为准（06:34 共 266 warnings；不是结构失败）。
- 已绑画师删除时的真实副作用与 Eagle 回收仍沿用既有确认/同步语义；验收只 mock。

### 9. Chrome 关注采集扩展（popup 改版、Pixiv 分页修复）

- 扩展 `extension/`（Manifest V3）改为商务风 popup：`popup.html/css/js`、图标 `icons/`、`background.js`/`content/collector.js`/`shared/sites.js` 完整；`extension/README.md` 与 `extension/TEST_REPORT.md` 更新。
- Pixiv 关注分页修复：优先 fetch 当前登录态关注列表接口（`/ajax/user/<uid>/following`），支持 `offset` 翻页并在 `获取全部` 时逐页采集至结束；接口失败时回退 DOM 当前页；去重、限速、不导出 Cookie。其他平台适配同样保留。
- 打包：`python -X utf8 tools/pack_extension.py --check` 通过；`dist/画师收集器-关注采集插件.zip` 与 ASCII 副本 `dist/artist-collector-extension-1.0.0.zip` 均 87,220 字节，SHA-256 `2f9d7d6ee3c4fcdf5312abc33773e458cf0b69357df4c3c351cec4b8b7df0114`（13 个白名单条目，顶层 `manifest.json`）。`tools/test_extension_adapters.py` 22 通过 / 0 失败 / 0 跳过（含真实 Chromium 加载、popup 商务风与状态、stub 站点、Pixiv 分页、持久化/打开软件 smoke；不登录真实社交账号）。真实登录后的站点采集仍由用户/Lead 冒烟。

### 10. 真实交付状态：用户实操登录、DSH 全量运行、并发覆盖与恢复（2026-12-19 06:44–07:25，只读复核）

> **07:25 最新只读（最终交付状态）**：用户 07:19–07:24 又实际运行了恢复任务——`20261219-071915-8bbf85`（mode ids，07:19:15→07:20:08，53.1s，total 10 / processed 10 / **written 10** / failed 0 / skipped 0）把 07:16 丢失的 10 位全部找回（现均 `main_tag=插画师`、`classified_by=dsh`、有 `sub_tags`）；`20261219-072051-a06298`（mode missing_subtags，07:20:51→07:24:06，194.6s，total 15 / processed 15 / **written 15** / failed 0 / skipped 0）补标成功（15 位含 xhs 1 位与可乐米mi）。**07:24:44 `/api/categories`：total 461 / 未分类 251 / 插画师 210 / with_subtags 210 / no_subtags 251 / missing_subtags 0**；`curated` 461 位中 `classified_by=dsh` **210** 且全有 `sub_tags`；`/api/classify/status` 为 **done**（run a06298）。`/api/stats` 461 位 / 1734 件；`/api/following` 679 / new 219 / archived 460 / failed 153（updated 07:24:58）；`/api/crawler` 1 位 / 154 件；`/api/eagle/folders` 859 夹 / linked 2。因此：**06:45 首次全量运行的并发覆盖是真实发生并已记录的缺陷（历史），但到 07:20 丢失的 10 位已由用户重跑找回；首次补标被取消也已于 07:24 重跑成功（15/15）。交付时不再处于“丢失 10 位/补标未完成/185 位”状态；不要写“当前丢失”，也不要抹掉并发缺陷或把首次全量写成完美完成。** 下面的 07:16 段保留为当时快照与时间线。用户仍在操作，数字随时可能再变；实时以 API/页面为准。



> 本节记录**用户真实使用**与 Lead 核验结果，由 docs-qa 07:14–07:16 只读 API/文件/日志复核后写入；与隔离验收（`verify_new_requirements.py` 204/204）分开陈述，**不把真实未完成项算作隔离通过**，也不把真实 DSH 说成“全量完美完成”。

- **真实应用内登录成功（用户实操，已保存）**：`data/crawler_auth.json` 真实存在（3,256 B，mtime 06:46:06）；`GET /api/crawler-auth` 返回 Pixiv `configured:true, updated_at 06:44:42`、Twitter `configured:true, updated_at 06:46:06`、Weibo `configured:false`；`GET /api/crawler-auth/login` 为 `status:"success"`、`platform:"twitter"`、`finished_at 06:46:06`、消息“Twitter / X 登录成功，Cookie 已保存（仅存于本机）。”；设置页显示 Pixiv/Twitter“已配置”。用户观察 `safe_mode=false`（07:16:44 `/api/settings` 复核 `enabled:false, sync_eagle:false, safe_mode:false`）。**结论**：真实登录窗口→成功保存 Pixiv/Twitter Cookie 已由用户实操验证（此前“真实登录未覆盖”的遗留项据此改判）；**但 R18 实际受限抓取未离线验证，不能写“R18 已验证”**；Cookie 是本机明文凭据，文档/接口/日志不展示明文。

- **真实 DSH 全量自动分类（用户点击）：07:16 历史——runner 终态 done，但当时有 10 位写回被并发覆盖，持久 185；07:19–07:20 已由用户用 `ids` 重跑 10/10 找回**。运行 `20261219-064517-a6ea58`（mode `unclassified`，06:45:17→07:09:21，约 1,443 秒）：入口快照 **218 位**未分类；runner `result.json` 记录 **processed 217 / written 195 / unclassified_kept 22 / failed 0 / skipped 1（`pixiv_22334948` 可乐米mi；被并发改为插画师 + `crawler_targets`，未覆盖）/ attempts 全 1 / images_checked 383 / read_failures 0**；证据 `data/logs/_dsh_real_run_stdout.txt`（末行 `RC=0`）、`data/logs/dsh_classify_runs/20261219-064517-a6ea58/result.json`（含每批 prompts/events/stderr 与 20 份该 run 的 `.bak-dsh-*` 备份路径；07:16 实际 `data/curated/artists.json.bak-dsh-*` 共 21 个，多出的 1 个来自 07:12 取消的补标 run）。**并发覆盖（07:16 历史）**：用户 bulk import 在 DSH 运行期间也写 `data/curated/artists.json`，以旧快照整文件覆盖了批次 13 的 **10 位** DSH 写回；07:16 当时文件仅 **185 位** `classified_by=="dsh"`，这 10 位当时已退回 `main_tag:"未分类"`、`classified_by/sub_tags/crawler_targets` 为空：`pixiv_77234919`、`pixiv_11945252`、`pixiv_11512980`、`pixiv_17004139`、`pixiv_9662157`、`pixiv_73117898`、`pixiv_31257579`、`pixiv_11440557`、`pixiv_69328034`、`pixiv_15408136`（07:15:21 docs-qa 逐 id 只读核对）。07:16 时 218 = 185 持久 + 10 丢失 + 22 保留未分类 + 1 冲突，**不能把首次全量写成完美完成**。**恢复结果（07:25 只读）**：用户 07:19:15–07:20:08 跑 `mode:"ids"` run `20261219-071915-8bbf85`，10/10 written（上述 10 个 id），当前均 `main_tag=插画师`、`classified_by=dsh`、有 `sub_tags`；随后新增/补标 15 位，**07:25 累计 dsh 210 位（185+10+15）**。**并发教训**：先完成导入/抓取后再点 DSH；运行期间不要同时批量导入/写入 curated（并发写回会丢，需重跑）；新近 `url_import` 未分类需再次点击自动分类。运行中 Runner API 状态与进度曾由 Lead 只读观察（07:14 前 `/api/classify/status` 同 run_id `done`）；07:12–07:24 前该接口显示取消的补标 run，07:25 显示重跑成功 `a06298`。

- **真实 missing_subtags 补标：07:12 首次启动 39 秒被取消（无写入）；07:20:51 重跑成功 15/15**。首次 `20261219-071202-7f3385`（mode `missing_subtags`，total 15，07:12:02→07:12:41，`state:"cancelled"`, `processed:0/written:0/failed:0/skipped:0/attempts:0`）；Lead 07:12 因用户 bulk import 正活跃要求先停止；`data/logs/dsh_classify_runs/20261219-071202-7f3385/result.json` 佐证。**07:16 时点真实补标未完成**；随后用户 07:20:51 重跑 `20261219-072051-a06298`：`done`、total 15 / processed 15 / **written 15** / failed 0 / skipped 0 / images_checked 29，07:24:06 完成（`results` 15 位均 ok，含 xhs 1 位与可乐米mi）；**07:25 复核 `missing_subtags=0`、210 位插画师均有 `sub_tags`**。其 pilot/隔离验证（Lead 汇总：pilot 16/16、`test_subcategories.py` 547/0、`test_dsh_classify.py` 16 OK、subcat-qa 的 `verify_subcats` 与 `app/screenshots/subcats/`）仍有效，由 subcat-qa 报告负责，不计为我方隔离 204 的额外通过；`docs/subcategories-verification.md` 截至 07:16 尚未落盘，本 README 不预引用其数字。07:16 时现有 185 位 `sub_tags` 来自全量 run（未受取消影响）；07:25 为 **210 位**（185 + ids 找回 10 + 补标重跑 15），均带 `sub_tags`。

- **真实只读 UI smoke（Lead，约 06:56–07:14，1440×900；docs-qa 仅引用其记录/截图）**：`#/artists` 当时动态显示 280 卡，点左栏「插画师」展开 `#artistSubpanel`（内容题材/画风 chips+counts）；`#avDshClassifyBtn` 运行中禁用、文案“DSH 分类中…”；`#avDshClassifyMissingBtn` 为“自动补标次分类（15）”；状态行“已处理 95/218 · 失败 0 · 跳过 1 / 当前：ごまぴよ / 停止”，无 pageerror；`#/following` 679 行，失败按钮当时“刷新抓取失败 25”；`#/settings` Cookie 卡三行，Pixiv/Twitter 已配置；`#/home` 6 卡；抽屉三栏宽度 [432, 596, 363]，代表作在左栏、Eagle/操作在右栏。截图 `data/logs/_lead_dsh_live.png` 已只读复制到证据目录 `app/screenshots/new-requirements-qa/_lead_real_dsh_live_0656.png`（真实界面，非隔离夹具）；其他 `data/logs/_lead_live_*.png` 为 Lead 的过程证据。以上为当时观察，数字（如 280 卡、失败 25）随用户操作变化，`#/artists` 07:16:44 API 为 460 位。

- **证据/报告落盘情况（07:16）**：`docs/new-features-qa.md`、`docs/subcategories-verification.md` 截至 07:16 仍未出现在 `docs/`，故 README 测试表**尚未**引用 new-features-qa 的通过数或 subcat-qa 的最终报告文件；Lead 汇总的 subcat pilot 16/16、`verify_subcats` 等仅作线索，正式以对应报告落盘内容为准。`docs/following-verification.md` 仍是 01:03–01:27 的旧版独立验收报告（1218/1218、旧 final_verify 166/166 历史），已加交付校准注记指向本节与新版验收报告。

## 关注采集插件与关注列表（2026-12-19 新增，保留）

在原有 8 站爬虫/馆藏之外的一条低频、手动、可控的「关注 → 收件箱 → 挑人选档 → 手动更新预览」流程。关注数据单独存放在 `data/following_inbox.json`；只有在用户于 Chrome 里主动采集、并到软件里手动「加入档案 / 更新预览图」或抓取时才会改动馆藏；本功能自身不写 Eagle，抓取完成后仍走既有自动 Eagle 同步流程。

- **Chrome 插件（`extension/`，Manifest V3）**：用户在 Chrome 里自己登录并打开各站关注页后，点插件「获取本页 / 获取全部」，插件读取当前登录态可见/可分页的关注用户，POST 给本机 `/api/following/collect`。不导出 Cookie/密码，不自动抓作品，不自动建档案，不写 Eagle。Gelbooru 无关注列表，不在关注采集平台中。
- **软件「关注列表」页（顶部导航「关注列表」，`#/following`）**：展示收件箱、未入档计数角标、平台筛选、简介/采集来源与状态；支持行内「加入档案」「更新预览图」「重试抓取」「打开档案」「移除记录」，以及顶部「全部加入档案」「更新全部预览图」（进度/取消，4 位一批；未入档点更新会先自动建档）。「移除记录」只移出收件箱，不删档案、图片或 Eagle 条目。
- **刷新抓取失败（2026-12-19 新增）**：`GET /api/following` 顶层新增 `failed_count`，`platforms[]` 每行也有 `failed_count`（可自动抓取且 `preview_error` 非空的条数；XHS 恒 0，`sum(platforms[].failed_count)==failed_count`；`platforms[].count` 为收件箱总数）。`POST /api/following/refresh` 支持 `{ids:[...]}`（≤8）或 `{failed:true}`/`{only_failed:true}`；失败模式无 ids、只重试失败项，响应增加 `selected` 与 `mode:"ids"|"failed"`；**无失败项时 HTTP 200 `{ok:true,selected:0,mode:"failed",updated:0,errors:0,skipped:0,results:[],message:"当前没有抓取失败的画师预览需要重试。"}`**（不报 400）；`{ids:[]}` 仍 400 invalid_ids。失败保留旧档案/旧预览字节、`preview_error` 非空；成功后清 `preview_error` 并刷新预览更新时间。UI 在 `failed_count>0` 显示「刷新抓取失败 N」（`data-testid="following-refresh-failed"`），进度区 `data-failed-only="true"`，失败行有行内「重试抓取」；无失败时按钮隐藏/disabled。
- **平台支持**：关注采集/预览更新支持 **Pixiv、Twitter/X、Bilibili、小红书、微博、ArtStation、米画师** 共 7 个平台。Pixiv/Twitter 预览更新走 `importers.fetch_profile`（≤6 图 + 头像/简介/统计）；ArtStation/Bilibili/米画师/微博走既有 crawler 模块取 ≤6 图；**Gelbooru 没有关注列表，不在关注采集中**（仍可走原有爬虫/导入流程）。**小红书只有「仅头像」档案：插件只采集关注记录与头像，`refresh` 永远 `skipped`，不自动抓取作品/笔记；「更新全部预览图」自动排除小红书并给出提示。** 新 UI 下已入档行的「打开档案」打开三栏大详情抽屉；头像显示在姓名区，不再占封面格。
- **数据文件**：`data/following_inbox.json`（收件箱，原子写；按规范 id 去重，含 `platform`/`name`/`profile_url`/`avatar_url`/`bio`/`collected_at`/`source_page`/`owners`/`imported_at`/`preview_error`/`last_preview_update` 等）。加入档案写 `data/curated/artists.json`（含 `.bak`）与 `data/imported/artists.json` 镜像；头像/预览图在 `data/images/imported/<artist_id>/`，不改 Eagle。收件箱数量动态变化：05:31 历史 215 条全部入档；06:33 只读 **679 条**（全部 Pixiv；`imported_at` 234、`preview_error` 25），06:34 Lead 观察未入档约 448 条；以 `GET /api/following` 的 `total/new_count/archived_count/failed_count` 为准。旧版 docs 的「0 条」是 01:24 历史。
- **新 API 摘要**：`GET /api/following`（收件箱视图）；`POST /api/following/collect`（`{platform, entries, mode?}`，非法条目跳过，整批非法 400）；`POST /api/following/import`（`{ids}`，≤80，仅下载头像与基本资料，不抓作品）；`POST /api/following/refresh`（`{ids}`，≤8，手动更新预览；未建档自动导入；失败保留旧数据；小红书 skipped）；`POST /api/following/remove`（`{ids}`，只移出收件箱）。详细字段与错误码见 [docs/following-extension-spec.md](../following-extension-spec.md) 与 [docs/following-backend-notes.md](../following-backend-notes.md)。
- **安装步骤（摘要）**：① 启动画师收集器（双击 `画师收集器.exe` 或兼容 `.\\start.ps1`）；② Chrome 打开 `chrome://extensions` → 打开「开发者模式」→「加载已解压的扩展程序」→ 选择 `G:\\画师收集器\\extension`（含 `manifest.json` 的那一层；也可解压 `dist\\画师收集器-关注采集插件.zip` 后选解压目录）；③ 登录站点并打开关注列表页 → 点插件图标 →「获取本页」或「获取全部」；④ 回到软件点导航「关注列表」→ 按需「加入档案」或「更新预览图」。完整图文流程见 [docs/following.md](../following.md)，插件自身说明见 [extension/README.md](extension/README.md)。
- **独立验收（隔离）**：见 [docs/following-verification.md](../following-verification.md)。`tools/verify_following.py` 使用临时 `data` 副本 + 独立端口（默认后端 8797、UI 8798）启动当前代码，不写真实 `data`、不碰真实 8788 服务、不触发真实 Eagle；历史结果 **1218/1218 通过**（2026-12-19 01:03–01:27 旧界面/旧代码基线；后端 1173 + 旧 UI 45；本轮未重跑。旧版 UI 断言已由新版 new-requirements 验收替代，脚本保留可重跑）。新需求的隔离验收见 `tools/verify_new_requirements.py`。

```powershell
# 关注采集独立验收（隔离副本；不占真实 8788；与旧版界面断言可能已变化）
python -X utf8 tools\\verify_following.py --only all --port 8797 --ui-port 8798 --out tools\\_following_verify_result.json
python -X utf8 tools\\verify_following.py --only ui     --ui-port 8798   # 只跑 Playwright UI（旧界面断言）
python -X utf8 tools\\test_following.py                  # 后端单元/集成（默认自选端口，可用 FOLLOWING_TEST_PORT）
python -X utf8 tools\\test_extension_adapters.py         # 插件适配器/静态/加载测试（见 extension/README.md）
# 新需求独立验收（隔离 data 副本 + 独立端口 8802/8797；不写真实 data/Eagle/8788）
python -X utf8 tools\\verify_new_requirements.py --only all --out app/screenshots/new-requirements-qa/verify.json
python -X utf8 tools\\verify_new_requirements.py --only backend        # 静态/后端/隔离 API/Eagle mock/launcher
python -X utf8 tools\\verify_new_requirements.py --only ui             # Playwright UI 1440/390 + 截图
```

> 真实社交站点登录采集**必须由用户在 Chrome 中操作**（自动化不登录真实账号、不抓真实关注列表）；真实登录态的采集/预览更新、真实 Eagle 关联写入与桌面登录窗口属于用户/Lead 冒烟范围，未由隔离测试覆盖。

## 启动、停止与自启

```powershell
cd G:\\画师收集器

# 日常启动（推荐）：双击 画师收集器.exe，或兼容入口
.\\start.ps1                 # 兼容 shim → 画师收集器.exe：启动桌面并确保后台就绪

# 仅后台服务（http://127.0.0.1:8788）
.\\start.ps1 -BackendOnly     # 等同 画师收集器.exe --backend-only
.\\画师收集器.exe --check     # 检查运行环境+后端健康，不启动/不杀进程
.\\画师收集器.exe --help      # 查看参数

# 停止后台服务（不会关闭桌面窗口，不会触碰 Chrome 或任何浏览器）
.\\stop.ps1

# 安装登录自启（当前用户登录后只拉起后台服务；真实安装由用户执行）
.\\install_autostart.ps1
```

也可双击 `画师收集器.vbs`。服务只监听本机回环地址；页面地址 <http://127.0.0.1:8788/>。日常页面刷新不会触发爬取；抓取只在点击「抓取 / 重新抓取 / 抓取全部」或调用对应 POST 接口时发生，完成后默认自动同步 Eagle。

## 界面与功能（当前 UI）

- **顶部横向导航**：品牌与主导航合并为顶栏横向菜单（画师档案 / 关注列表 / 爬虫列表 / Eagle 档案 / 设置），右侧保留「添加画师」、同步状态与刷新；不再使用左侧竖向主导航栏（画师档案页仍保留左侧筛选栏——主标签 + 平台/排序）。桌面端单行显示，≤860px 自动折为「品牌 + 右侧控件 / 导航横向滚动」两行，390×844 无页面横向溢出。
- **馆藏首页**：人数/作品/平台以实时 API 为准（历史 05:31：227 位 / 1136 件 / 5 主标签 / 2 来源；06:33 只读 243 位 / 1211 件）；Eagle 同步/文件夹数实时（05:26 历史 4 夹 / 145 件，06:33 state 0 夹 / 0 件，实时以 `/api/eagle/status` 为准）；主标签分栏、精选画师与快捷入口；hero 拍立得头像在作者姓名区，点击代表作打开页内灯箱；无「作品画廊」入口，`#/gallery` 回落首页。
- **画师档案**：卡片数 = 实时 curated 数（05:31 历史 227；06:33 243，动态）；左栏为主标签 + 底部平台筛选/排序（`#artistsPlatform`、`#artistsSort`，原 id 与 `data-filter` 保留），主区顶部「搜索画师」+ 细分标签；搜索/平台/排序/标签任意组合即时过滤。**插画师二级分类**：点左栏「插画师」展开 `#artistSubpanel`（内容题材 11 + 画风 10 内置 chips 带 counts；多选 OR、清除细分、再点收起、切主标签自动收起；自定义标签），卡片/抽屉显示 `sub_tags`，抽屉编辑可多选并显式保存（`PATCH {sub_tags}` 保留 `style_tags`）；`sub_tags` 规范化：最多 10 个、单条 ≤16 字、仅主标签“插画师”适用。作者头像移到姓名区（`.artist-name-row`），封面仅代表作；无代表作时用 `.cover-empty` 占位。旧 03:12 左栏排序迁移仍生效（验收见 `docs/artist-sort-verification.md`、`app/screenshots/artist-sort/`）。
- **画师大详情（三栏）**：档案只读视图 + 「编辑档案」、标签、链接（社交 + 自定义链接）、代表作（`#drawerWorks`）、完整作品（`#drawerCrawler`）、Eagle 关联弹窗；≥1300px 三栏并排（每列 ≥300、总宽 ≥1100），窄屏堆叠。自定义链接可添加/删除；删除画师、移出爬虫列表、解除 Eagle 关联等破坏性操作需确认/提示。
- **新增大图查看器（爬虫完整作品）**：在抽屉里点击有本地图片的完整作品（`.crawler-work`）打开 `.cview-dialog[role="dialog"]`（`#cviewRoot`）；代表作（`.dwork` / 首页 `.hm-work`）走灯箱 `#lightboxRoot`，两者互不影响。查看器保留：序号/画师/来源/标题、复制图片到剪贴板、打开原帖（白名单校验）、关闭；放大/缩小/适应、滚轮缩放（50%–600%）、双击缩放/复位、`+`/`-`/`0` 键、放大拖动平移（鼠标/单指；移动端双指）；底部鸟瞰图（当前画师全部完整作品缩略图，`aria-selected`，点击切换、←/→ 翻页）；Esc/右上角/遮罩只关查看器、抽屉保持打开；`body.cview-open` 锁滚动；焦点管理与 load token 防串图。
- **爬虫列表页**：行数/作品数/站点 counts 全实时（历史 05:23–05:36 为 4 位/145 件：dcy11011 65、木壴寸木壴寸 20、Siera🐱 60、ロリロリロ 0；06:34 Lead 观察 3 位，06:32 `images/crawler` 曾为空；以 `/api/crawler` 为准）；全年龄状态、刷新、抓取全部、逐行重新抓取/移出/删除/查看详情；**列表行只打开大详情，访问按钮在详情抽屉的爬虫行**（见上 §5）。**抓取/移除/删除按钮有真实副作用，验收不点击。**验收的爬虫列表/抽屉/查看器/访问按钮用隔离副本中的确定性夹具（1 位画师 + 3 件合成图），不依赖真实数据非空。
- **Eagle 档案页**：只读展示实时 Eagle 同步状态、文件夹映射、导入数、最近同步、日志尾部（05:26 历史为 4 夹 20+65+60+0、145 件；06:33 state 为空、以 `/api/eagle/status` 为准）。爬虫完整作品按画师一一对应文件夹；预览图不进入 Eagle。另有画师详情内的 Eagle 关联弹窗（见 §8）。**「立即同步 Eagle」会真实写 Eagle，验收不点击。**
- **设置**：全年龄筛选 `safe_mode`、自动更新 `enabled`/`interval_hours`、定时同步来源（Pixiv、Twitter/X）、自动刷新后同步 Eagle `sync_eagle`；显示调度器/下次运行/最近同步；**登录 Cookie 卡**（保存/清除/登录获取 Cookie，见 §6）；**Chrome 关注采集插件卡**（4 步安装、复制扩展路径、打开关注列表、平台支持与小红书限制）。只保存设置，不触发同步。
- **移动端（390×844）**：抽屉全屏纵向滚动、爬虫页单列、大图查看器全屏；底部鸟瞰图横向滚动、无页面横向溢出。新需求截图见 `app/screenshots/new-requirements-qa/nr-m1..m5`。

## 八个来源与边界

| 站点 | platform 值 | 目标写法 | 说明与边界 |
| --- | --- | --- | --- |
| Pixiv | `pixiv` | 用户 ID（如 `14974070`）或主页 URL | 作品列表 + 详情公开接口；原图优先（original）；R-18 受 `safe_mode` 过滤与登录 Cookie 影响；关注采集/预览更新支持 |
| Twitter/X | `twitter` | 用户名 / handle（如 `AimeeSN7`）或链接 | 公开抓取（FxTwitter 等），图片 URL 规范为 `name=orig`；单账号取最近作品；无法公开访问时可用 Cookie；关注采集支持 |
| Gelbooru | `gelbooru` | 画师/角色标签或主页 | 通过本机 **Grabber CLI** 抓取；查找顺序：`GRABBER_CLI` → `D:\\Program Files\\Grabber\\Grabber.com` → `C:\\Program Files\\Grabber\\Grabber.com` → `C:\\Program Files (x86)\\Grabber\\Grabber.com` → `%LOCALAPPDATA%\\Programs\\Grabber\\Grabber.com`；参数 `--ignore-error --no-login --json`，超时 240s；safe_mode 自动加 `rating:`；找不到 CLI 会明确报错，不影响其他来源。**无关注列表，不在关注采集中** |
| ArtStation | `artstation` | 用户名或主页 URL | 仅公开列表/封面（cover 尺寸）；受 Cloudflare 与详情接口限制，**不做完整详情**，不声称拿到原图；关注预览取 ≤6 封面；关注采集支持 |
| Bilibili | `bilibili` | 用户 UID / 空间链接 | 公开 **opus**（动态图文）列表；仅公开内容，不登录；关注采集支持 |
| 米画师 | `mihuashi` | 画师主页 / ID | **浏览器辅助会话**（本机 Edge/Playwright 上下文，不要求登录）；页面结构变化可能失效；关注采集支持 |
| 微博 | `weibo` | 用户 UID / 主页 | **浏览器辅助会话**，不要求登录；可用登录 Cookie 辅助；仅首屏/部分作品，非全量历史；关注采集支持 |
| 小红书 | `xiaohongshu` | **单篇笔记分享链接**（需带 `xsec_token`） | 仅单篇笔记/链接解析，**不支持按主页拉取全部笔记**；无有效 share link + `xsec_token` 会报错；依赖公开页面与会话，有风控/限流风险，请低频、仅抓取自己有权保存的内容；关注采集仅记录 + 头像（`refresh` skipped），不抓作品 |

通用：目标支持逗号分隔多个（每站≤10）；抓取在后台任务执行并记录 `/api/crawler/status`；成果保存到 `data/crawler/` 与 `data/images/crawler/<artist_id>/`；Eagle 同步只归档爬虫完整作品，不动代表作预览（旧 `shu_` 预览会被清理）。真实抓取可能改写 `data/` 并触发 Eagle 写入，操作前请确认。

## Eagle 归档

- 根文件夹「画师收集器」（`MXTHW8G7OPUXW`），按关联文件夹归档；05:26 历史有 4 个关联夹（`插画师/木壴寸木壴寸` 20、`插画师/dcy11011` 65、`插画师/Siera🐱` 60、`未分类/ロリロリロ` 0，`items_imported` 145）；06:33 只读 state `folders=[] / items_imported=0 / status=ok`（用户真实操作清空/重建中，动态以 `/api/eagle/status` 为准）。
- 以 `full_*` 键去重；同步脚本会回收多余/旧预览条目、保护非爬虫条目、跳过缺失图片；失败不影响馆藏页面。画师可通过详情弹窗关联已有 Eagle 文件夹，同步时复用而不重建；旧/失效绑定（stale）可解绑重绑。
- `tools/verify_eagle.py` 为只读校验；`POST /api/eagle/sync` 与页面「立即同步 Eagle」会真实运行 `tools/eagle_sync.py`，本验收流程**不会调用**；`GET /api/eagle/folders` 只读列真实文件夹树，允许验收读取但不绑定真实数据。

## 数据与目录

```text
G:\\画师收集器
├─ README.md / 画师收集器.exe / 画师收集器.vbs / start.ps1 / stop.ps1 / install_autostart.ps1 / requirements.txt
├─ dist/                          # 扩展 zip 分发包、SHA256SUMS.txt
├─ launcher/                      # exe 启动器源码/构建脚本/README/隔离测试记录
├─ docs/v2-crawler-spec.md        # v2 初始接口契约（爬虫/完整作品/Eagle）
├─ docs/following.md / following-verification.md / following-extension-spec.md / following-backend-notes.md
├─ docs/new-requirements-verification.md  # 本轮新需求独立验收报告（覆盖项/结果/已知限制）
├─ docs/nav-verification.md / artist-sort-verification.md  # 03:00/03:14 历史只读验收
├─ app/
│  ├─ server.py                 # 本地 HTTP 服务（仅回环地址；含 following/eagle/settings/crawler-auth/classify 路由）
│  ├─ following.py              # 关注收件箱、导入、手动预览更新、头像下载
│  ├─ eagle_links.py            # Eagle 文件夹只读列树、画师↔文件夹绑定/解绑/复用
│  ├─ crawler_auth.py           # 登录 Cookie 存储/状态（data/crawler_auth.json，原子写、不回显明文）
│  ├─ crawler_login.py          # 设置页登录获取 Cookie：桌面浏览器窗口 + 轮询/校验/保存
│  ├─ dsh_classify.py           # DSH 自动分类/补标 runner（unclassified / missing_subtags；调用本机 DSH）
│  ├─ crawler.py                # 抓取调度、8 站 PLATFORMS、目标/结果归一化、原图优先/safe_mode
│  ├─ crawler_sites_art_bili.py / crawler_sites_mihuashi_weibo.py / crawler_sites_xhs.py
│  ├─ importers.py              # 导入、添加画师、关注预览 fetch_profile、Cookie 注入
│  ├─ desktop.py                # 原生桌面窗口
│  ├─ static/
│  │  ├─ index.html             # 引入 styles.css / studio.css / cold.css / crawler-viewer.css / following.css / subcats.css
│  │  ├─ app.js                 # 馆藏、首页 hero、三栏抽屉、爬虫行/访问按钮、Eagle 关联弹窗、设置 Cookie 卡
│  │  ├─ following.js / following.css  # 「关注列表」页、筛选、批量操作、刷新抓取失败、设置插件卡
│  │  ├─ subcats.js / subcats.css  # 插画师二级分类左栏面板/卡片/抽屉编辑 + DSH 自动分类/补标按钮/轮询
│  │  ├─ crawler-viewer.js / crawler-viewer.css  # window.CrawlerViewer：大图 / 复制 / 缩放平移 / 鸟瞰图
│  │  ├─ styles.css / studio.css / cold.css / favicon.svg
│  ├─ screenshots/final/        # 01:24 历史基线正式验收截图与 verify.json
│  ├─ screenshots/following-docs/  # 关注功能隔离验收截图（1440 / 390×844）
│  ├─ screenshots/new-requirements-qa/ # 本轮隔离验收截图（18 桌面 1440 + 5 移动 390）、verify.json；_probe* 临时探测图
│  ├─ screenshots/subcats/      # subcat-qa 的二级分类/DSH 深测截图（隔离）
│  ├─ screenshots/nav/ / artist-sort/   # 03:00 / 03:14 历史只读快照
├─ extension/                    # Chrome MV3 扩展源码、README.md、TEST_REPORT.md、popup/html/css、background/content/shared、icons
├─ tools/
│  ├─ final_verify.py            # 旧版正式验收（27/155/85 历史断言；当前数据不适用，保留历史）
│  ├─ verify_new_requirements.py # 本轮独立验收（静态/后端 E2E/UI Playwright/截图/JSON）
│  ├─ verify_following.py / test_following.py / test_extension_adapters.py / pack_extension.py
│  ├─ test_subcategories.py / test_dsh_classify.py / verify_subcats.py / test_icon.py
│  ├─ test_eagle_link.py / test_media_fixes.py / test_crawler_auth.py / test_crawler_login.py（`test_launcher.py` 当前不存在）
│  ├─ check_data.py / verify_eagle.py / curate.py / sync_all.py / eagle_sync.py / build_launcher.py
├─ data/
│  ├─ curated/artists.json      # 06:33 只读 243 位画师、1211 代表作（+ .bak；动态）
│  ├─ imported/artists.json     # 06:33 只读关注导入镜像 218 位（+ .bak；动态）
│  ├─ raw/                      # 采集快照（xhs/pixiv/extra 等；counts 以 check_data 的 raw/pixiv_profiles 校验为准；旧 xhs 12/pixiv16/extra7 是历史）
│  ├─ images/                   # 06:34 1513 文件（引用 1429 / 未引用 84；动态）；imported 头像+预览、crawler/<artist_id>/ 完整作品
│  ├─ crawler/                  # 作品 JSON、works/、报告等
│  ├─ crawler_state.json        # 06:33 为空对象左右（384B；动态，无隐藏/移出记录）
│  ├─ eagle_state.json / eagle_sync_state.json / settings.json / sync_state.json / ...
│  ├─ following_inbox.json      # 06:33 只读 679 条（全部 Pixiv；imported 234 / preview_error 25；动态）
│  ├─ crawler_auth.json         # 当前不存在；保存 Cookie 后才生成（仅本机）
│  └─ logs/                     # 运行/隔离测试日志（含 e2e_20261218_2012 等历史隔离 E2E）
```

> 分发包在 `dist/`：`画师收集器-关注采集插件.zip`（ASCII 同字节副本 `artist-collector-extension-1.0.0.zip`，`dist/SHA256SUMS.txt`；22 项扩展测试/打包校验见上）。`data/images/crawler/` 的目录数与内容随用户真实操作变化（05:23–05:36 历史为 3 个有图目录/145 件，06:32 只读为空；勿写死）。

## 主要接口

- 健康/统计/档案：`GET /api/health`、`GET /api/stats`、`GET /api/artists`、`GET /api/artists/<id>`、`PATCH /api/artists/<id>`、`DELETE /api/artists/<id>`、`POST /api/import`、`GET /api/feed`。
- 爬虫：`GET /api/crawler`（列表与 8 站 counts）、`POST /api/crawler`（body `{artist_id, targets, platform?}`；只抓 `platform`）、`DELETE /api/crawler/<id>`（移出爬虫列表）、`GET /api/crawler/status`、`POST /api/crawler/run`（body `{artist_id?, platform?}`）。
- 关注：`GET /api/following`（含 `total/new_count/archived_count/failed_count`、`platforms[]`）、`POST /api/following/collect`、`POST /api/following/import`、`POST /api/following/refresh`（`{ids}` 或 `{failed:true}`；响应含 `selected/mode`）、`POST /api/following/remove`（详见 `docs/following-extension-spec.md` 与 [docs/following.md](../following.md)）。
- 二级分类 / DSH：`GET /api/categories`（含 `missing_subtags`、`no_subtags`、`unclassified/classified/with_subtags/total_artists` 等；`sub_tags` 规范化与内置 21 项由服务端/前端共享规则）、`POST /api/classify/run`（`{mode:"unclassified"|"missing_subtags"|"ids", ids?, limit?}`）、`GET /api/classify/status`、`POST /api/classify/cancel`（运行/状态/取消/400/409 语义见 `docs/new-requirements-verification.md`）。
- Eagle：`GET /api/eagle/status`（**不是** `/api/eagle`）、`GET /api/eagle/folders`（只读真实文件夹树）、`POST /api/artists/<id>/eagle-folder`（绑定/解绑 `folder_id`，null=解绑；409/404/503/500 语义见 §8）、`POST /api/eagle/sync`（真实写 Eagle；验收不调用）。
- Cookie/登录：`GET|POST /api/crawler-auth`（状态/保存/清除）；`GET|POST /api/crawler-auth/login`、`POST /api/crawler-auth/login/cancel`（§6 状态机）。
- 设置/同步/外部：`GET|POST /api/settings`、`GET /api/sync/status`、`POST /api/sync`、`POST /api/open-url`（仅 http/https 白名单）。
- 静态与图片：`/`、`/static/*`、`/media/images/...`；没有 `/api/gallery`（旧画廊已移除；代表作来自 `/api/artists`）。

## 验收与当前结果

> 下面所有**真实数据的数字**都是 2026-12-19 06:25–06:36、07:14–07:16 与 07:24–07:25 期间的只读时间点观察；真实 8788/data 仍被用户/实时服务操作，随时会变，勿当固定值。**交付校准（07:16:44 + 07:24–07:25 只读）**的最终值见上方「最终只读复核」/「交付过程快照」与下表新增两行；真实用户实操登录/DSH 结果（含并发覆盖与恢复）见 §10。验收脚本自身不写真实 data、不写真实 Eagle、不重启真实 8788。

```powershell
cd G:\画师收集器
# 只读真实数据（不写）
python -X utf8 tools\check_data.py
# 本轮新需求独立验收（隔离 data/media 副本 + 独立端口；自动停止隔离进程）
python -X utf8 tools\verify_new_requirements.py --only all      # 全量 backend + UI + launcher 等；结果写入 app/screenshots/new-requirements-qa/verify.json
python -X utf8 tools\verify_new_requirements.py --only backend  # 仅隔离 API/静态/launcher 部分
python -X utf8 tools\verify_new_requirements.py --only ui       # 仅 Playwright UI 部分（约 70 秒）
# 关注列表独立验收（旧界面断言；隔离 clone；本机端口需空闲）
$env:FOLLOWING_TEST_PORT="8813"; python -X utf8 tools\verify_following.py --only all
# 相关单测（按当前存在的文件；均不写真实 data/crawler_auth.json / Eagle）
$env:FOLLOWING_TEST_PORT="8813"; python -X utf8 tools\test_following.py
python -X utf8 tools\test_extension_adapters.py
python -X utf8 tools\test_media_fixes.py -v
python -X utf8 tools\test_eagle_link.py -v
python -X utf8 tools\test_crawler_login.py
python -X utf8 tools\test_subcategories.py
python -X utf8 tools\test_dsh_classify.py
# 参考：subcat-qa 的 DSH/分类深测（隔离）
python -X utf8 tools\verify_subcats.py
```

### 本轮已实际执行（docs-qa 独立复跑，2026-12-19 06:25–06:37）

| 项目 | 命令/日志 | 结果 |
| --- | --- | --- |
| **新需求独立验收（全量）** | `python -X utf8 tools\verify_new_requirements.py --only all` → `tools/_verify_nr_all_run.log`、`app/screenshots/new-requirements-qa/verify.json` | **204 / 204 通过，0 失败**，rc=0，85.5 秒（06:33:25–06:34:50）；`only=all`。内含静态/文档、媒体/Cookie/safe_mode 探针、真实只读核对、Eagle mock、Cookie API、关注失败重试、分类 API 冒烟、launcher/exe 基础、UI 桌面 18 张 + 移动 5 张截图等 |
| 新需求独立验收（backend 单跑） | `--only backend` → `tools/_verify_nr_backend_run2.log` | **127 / 127 通过，0 失败**（06:29:54，rc=0） |
| 新需求独立验收（UI 单跑） | `--only ui` → `tools/_verify_nr_ui_run2.log` | **75 / 75 通过，0 失败**（06:33:04，rc=0）；比首轮 72 项新增 DSH 面板/补标按钮只读检查、三栏新布局列归属检查、静态刷新失败按钮；首轮 72/72 日志 `tools/_verify_nr_ui_run1.log` |
| 新需求验收截图 | `app/screenshots/new-requirements-qa/` | **18 张桌面 1440×1000 + 5 张移动 390×844**：`nr-01`…`nr-18-subcats-dsh-1440.png`、`nr-m1`…`nr-m5`（清单见 `docs/new-requirements-verification.md`）；`_probe_*.png` 是过程探针，不是交付截图 |
| 关注后端单测 `test_following.py` | `tools/_docsqa_final_test_following_r2.log` | **PASSED 933 checks, FAILED 0**，rc=0（06:37，空闲端口 8813；真实 data 指纹前后不变）。首次 8804 端口被其他进程占用→rc=1、仅过 84 项（环境端口冲突，非产品失败；日志 `tools/_docsqa_final_test_following.log`） |
| 扩展 `test_extension_adapters.py` | `tools/_docsqa_final_test_extension.log` | **22 通过 / 0 失败 / 0 跳过**，rc=0（06:35）；含真实 Chromium 加载、popup 商务风/状态、stub 本页/全部采集、Pixiv 分页、持久化/打开软件；无真实社交登录 |
| 登录 Cookie `test_crawler_login.py` | `tools/_docsqa_final_test_crawler_login.log` | **PASSED 833, FAILED 0**，rc=0；含 fake Playwright 状态机/保存/取消/超时/关窗/启动失败/保存失败/持久化/重启与真实 Edge 窗口 live launch→cancel smoke；未输入账号、未写真实 `crawler_auth.json`、8808 已释放 |
| 媒体修复 `test_media_fixes.py` | `tools/_docsqa_final_test_media.log` | **Ran 54 tests, OK**，rc=0；原图优先、safe_mode/R18 可控、Cookie 注入（mock）等 |
| Eagle 关联 `test_eagle_link.py` | `tools/_docsqa_final_test_eagle.log` | **Ran 19 tests, OK**，rc=0；真实 Eagle 只读 856 夹/graph 只读、未写任何数据；隔离 19 项 |
| 二级分类 `test_subcategories.py` | `tools/_docsqa_final_test_subcategories.log` | **通过 547 / 失败 0 / 合计 547**，rc=0（含 missing_subtags/自动补标语义、真实 data hash 前后不变） |
| DSH 分类 `test_dsh_classify.py` | `tools/_docsqa_final_test_dsh_classify.log` | **Ran 16 tests, OK**，rc=0（14.358s，06:37）；DSH runner/状态/取消/ids/limit/CLI 等（stub，不启动真实 DSH/不写真实分类） |
| 启动器 `test_launcher.py` | — | **当前仓库无 `tools/test_launcher.py`**（06:36 查询）；launcher/exe 基础由 `verify_new_requirements.py` 的 launcher 项与 exe-builder 的 `launcher/_build_run.log`、隔离/reuse 验证覆盖。Lead 提及的 `test_launcher 28` 如为 exe-builder 侧新增脚本，待其落盘后引用其日志；不虚报为已跑 |
| **真实 8788 新后端只读 smoke**（Lead 06:42 切换后） | 06:43 docs-qa 直接 HTTP GET（只读） | PID **36060**、`/api/health` 200 ok；`/api/categories` 200：total 243 / unclassified 218 / **missing_subtags 14** / no_subtags 243 / with_subtags 0；`/api/crawler-auth/login` 200 扁平 idle（ok:true, running:false, platform:"", status:"idle", 各时间为空）；`/api/crawler-auth` 200 `{ok:true,platforms:{},updated_at:""}`（未保存真实 cookie）；`/api/following` 200 total **679** / new **448** / archived **231**（API 口径；文件里 `imported_at` 非空 234）/ failed **25**（pixiv 679/25，其余平台 0）；`/api/classify/status` 200 `{ok:true,running:false,mode:null,processed:0,total:0,error:null}`；`/api/eagle/status` 200 ok；`/api/eagle/folders` 200 available true / total **856** / root_exists true / linked 0。只读未写入、未重启、未启动登录或分类任务。 |
| **最终交付只读复核**（用户真实操作期间，docs-qa） | 07:24:44–07:25 只读 HTTP GET/文件/结果 JSON（不写、不重启、不触登录/分类/同步） | **07:24–07:25**：health PID 36060；`/api/stats.stats` **461 位 / 1734 件**（Pixiv 460 + 小红书 1）；`/api/categories` 未分类 251 / 已分类 210 / with_subtags 210 / no_subtags 251 / **missing_subtags 0**；`data/curated/artists.json` 461 位、`classified_by=dsh` **210**（均插画师且带 sub_tags）；`/api/classify/status` **done**：run `20261219-072051-a06298`、mode missing_subtags、total 15 / processed 15 / **written 15** / failed 0 / skipped 0（07:20:51→07:24:06）；恢复 ids run `20261219-071915-8bbf85` 10/10 written（原丢失 10 位全部找回：`pixiv_77234919…pixiv_15408136` 均插画师+dsh+sub_tags）；`/api/following` 679 / new 219 / archived 460 / failed 153（updated 07:24:58）；`/api/crawler` 1 位 / 154 件；`/api/eagle/folders` 859 夹 linked 2；auth Pixiv 06:44:42/Twitter 06:46:06 已配置、login success/twitter；`.bak-dsh-*` 26 份。**首次全量 195 written 被并发覆盖 10 位是历史缺陷（当时持久 185），已由用户重跑恢复；首次补标取消已重跑 15/15。最终 210 位插画师均有 sub_tags、无待补标。** |
| **交付时真实只读复核**（用户真实操作期间，docs-qa） | 07:14–07:16 只读 HTTP GET + 文件/日志（不写、不重启、不触登录/分类） | **07:16:44**：`/api/health` PID 36060 ok；`/api/stats` **460 位 / 1579 件**（Pixiv 459 + 小红书 1）；`/api/categories` 未分类 260 / 已分类 200 / with_subtags 185 / no_subtags 275 / missing_subtags 15；`/api/following` 679 / new 220 / archived 459 / failed 179；`/api/crawler` 1 位 154 件；`/api/eagle/folders` 859 夹 linked 2；`/api/crawler-auth` Pixiv 06:44:42、Twitter 06:46:06 已配置（`crawler_auth.json` 存在）；`/api/classify/status` 为 cancelled 的 missing_subtags run（total 15 / processed 0 / written 0）；`data/eagle_state` folders 2 / items 154 / status error（failed 5）。以上均时间点动态值；**用户实操结果与并发缺陷见 §10**。 |
| 真实数据只读 | `tools/check_data.py` 06:34 → `tools/_check_data_docs_0634.log` | **exit 0 / ALL OK**：curated 243 / works 1211；images 1513 files referenced=1429 unreferenced=84；WARNINGS 266（Eagle 待关联/头像待补/预览待刷新等 pending 待办 + 23 条 preview pending，不是失败）；`data/raw/pixiv_profiles.json` 计数校验已修正，具体 raw 数实时以该命令输出为准 |
| 真实快照（只读） | 06:32–06:34 直接读文件/API | curated **243**（未分类 218、插画师 14、穿搭 8、Coser 2、游戏/资讯 1；sub_tags=0 人）；imported 218；inbox **679** 全 Pixiv（`imported_at` 234、`preview_error` 25，`new≈448` 为 Lead 06:34 观察）；爬虫 **3** 位（Lead 06:34；06:25 曾 0，更早 4）；Eagle state folders 0 / items_imported 0 / status ok；settings `{enabled:false,interval_hours:12,sources:[],sync_eagle:false,safe_mode:false}`；真实 `crawler_auth.json` 不存在。以上均动态 |
| 旧 `tools/final_verify.py` | `app/screenshots/final/verify.json` | **历史基线**：01:24 的 166/166（更早 22:56 的 161/161），当时 27/155/85 且为旧左侧栏/旧画廊/空收件箱；真实数据与 UI 已变、8788 已是新进程，该脚本未在新数据重跑，不能当当前通过结果；旧断言保留作历史对照 |
| 旧 `tools/verify_following.py` | `tools/_following_verify_result.json` | 历史 **1218/1218**（后端 1173 + 旧 UI 45，01:08，01:12 后端复核）；其 UI 断言是“头像在封面格”的旧界面，新 UI 验收以 `verify_new_requirements.py --only ui` 为准；旧脚本保留可重跑（注意旧端口/旧基线可能需按现数据调整，不计入本轮失败） |

**复跑说明**：`test_following.py` 首次用 `FOLLOWING_TEST_PORT=8804` 时 8804 已被其他进程占用，启动 `server_plain` 报 `port 8804 is still in use`（已过 84 项）；改用空闲 `8813` 重跑，日志 `tools/_docsqa_final_test_following_r2.log`，最终结果见其末行（不把端口冲突当产品缺陷）。

### 验收截图

- **本轮新界面（隔离副本，非真实馆藏）**：`app/screenshots/new-requirements-qa/`，18 张桌面 1440×1000（`nr-01-home-1440.png`、`nr-02-home-lightbox-1440.png`、`nr-03-artists-cover-avatar-1440.png`、`nr-04-drawer-three-cols-1440.png`、`nr-05-drawer-lightbox-1440.png`、`nr-06-drawer-crawler-viewer-1440.png`、`nr-07-crawler-list-1440.png`、`nr-08-settings-cookie-1440.png`、`nr-09-settings-extension-1440.png`、`nr-10-following-list-1440.png`、`nr-11-following-xhs-filter-1440.png`、`nr-12-following-open-artist-1440.png`、`nr-13-eagle-real-modal-1440.png`、`nr-14-eagle-mock-picked-1440.png`、`nr-15-eagle-mock-stale-1440.png`、`nr-16-eagle-mock-search-1440.png`、`nr-17-eagle-mock-rebind-picked-1440.png`、`nr-18-subcats-dsh-1440.png`）与 5 张移动 390×844（`nr-m1-home`、`nr-m2-artists`、`nr-m3-drawer`、`nr-m4-following`、`nr-m5-settings`）；逐项断言、console/pageerror/失败请求、截图路径在 `verify.json`。另有 subcat-qa 深测截图 `app/screenshots/subcats/`（DSH 运行/取消/补标等）与 app-ui 登录 mock 截图 `app/screenshots/new-requirements/ui-settings-cookie-login-*`。
- **关注功能隔离截图（旧界面时代）**：`app/screenshots/following-docs/`（`empty-1440.png`、`following-1440.png`、`artist-drawer-1440.png` 等，由 `verify_following.py` 在临时副本生成；旧头像封面格保留作对照，不代表当前 UI）。
- **01:24 历史基线**：`app/screenshots/final/`（旧界面 27/155/85，只作历史）。

### 本轮新需求验收要点（逐项详情/证据见 `docs/new-requirements-verification.md`）

- **旧 `#/gallery` 移除**：路由/导航已无画廊；访问 `#/gallery` 回落 `#/home`；代表作灯箱（home/drawer）与爬虫独立查看器可用。
- **首页/画师列表**：卡片点击进详情；封面只用代表作、不再有 `.cover-avatar-cell`；作者头像在姓名区 `.artist-name-avatar img[data-avatar]`（缺失文件回退占位）；无横向溢出（1440/390）。
- **三栏大详情 + 新布局**：≥1300 下三栏同一行；`#drawerWorks` 在左栏并位于 `#drawerCrawler` 下方，`#drawerCrawlerWorks` 在中栏；`nr-18` 证明二级分类面板；`nr-04` 为三栏。
- **爬虫访问按钮/URL**：列表行只打开大详情，访问按钮在抽屉爬虫行（`.crawler-row-visit`）；9 类平台 URL 解析（含 Pixiv/Twitter/微博/ArtStation/米画师/Bilibili/Gelbooru/XHS）通过（外部打开被拦截校验，不真实离站）。
- **Cookie 卡/软件内登录**：设置页登录 Cookie 卡、3 平台登录按钮/徽标/清除、手动粘贴高级区默认折叠、404/503/等待/成功/取消/409 等由实现方 mock 截图/单测覆盖；**交付时用户已完成真实 Edge 登录并成功保存 Pixiv/Twitter Cookie（06:44/06:46，见 §10）**，自动化仍未登录真实账号。`test_crawler_login.py` 833/0 隔离验证（未写真实 data）。**交付时真实应用内登录已由用户实操完成并成功保存 Pixiv（updated 06:44:42）/Twitter（06:46:06）Cookie**：真实 `crawler_auth.json` 存在、设置页显示已配置；自动化仍未登录真实账号，R18 实际抓取仍未离线验证（见 §10）。
- **Eagle 弹窗**：真实列表只读（06:35 `test_eagle_link` 只读读到 856 夹；无写入），弹窗搜索/选夹/当前画师/占用锁定/stale 解绑再绑/旧夹复用/新建不可用/mock 故障全部通过隔离/route mock；不写真实 Eagle/真实 state。
- **扩展**：popup 22/0 含宽度商务风与状态；`tools/pack_extension.py --check` 通过（13 白名单条目、顶层 manifest、87,220B、SHA-256 `2f9d7d6ee3c4fcdf5312abc33773e458cf0b69357df4c3c351cec4b8b7df0114`）；真实登录关注采集需用户在 Chrome 操作（未冒烟）。
- **关注「刷新抓取失败」**：GET `/api/following` 顶层+`platforms[].failed_count`；`POST /api/following/refresh {failed:true}`（`mode:"failed"`、`selected`）仅重试 `preview_error` 条目；无失败时 200/selected=0 不抓取；恢复后清 `preview_error`、`failed_count=0`。后端隔离 `verify_new_requirements` 7 项通过；UI 静态断言按钮/载荷通过，真实失败→恢复 UI 由 Lead 桌面探针 `data/logs/_lead_follow_failed_ui.py` 截图（`_lead_follow_failed_before/after.png`）见证；本脚本 UI 不触发真实外网抓取。
- **二级分类 + DSH**：`GET /api/categories`（含 `missing_subtags` 独立口径 = 插画师且无 sub_tags；`no_subtags` = 全 curated 无 sub_tags）、`POST /api/classify/run|status|cancel`；`sub_tags` 规范化 ≤10 个、单条 ≤16 字、内置 21 项（内容题材 11 + 画风 10）+ 自定义，仅主标签“插画师”适用；DSH 两模式 `unclassified`（未分类）/`missing_subtags`（只补插画师 sub_tags，不改主标签/分类）；`mode:"ids"` 空 ids→400 invalid_ids、非法 mode→400、运行中→409；自动分类只处理未分类/补标、不自动全量跑、结果可人工改；Lead 06:42 已把真实 8788 切换为新后端 PID 36060；06:43 只读实测 `GET /api/categories` 200（**当时** total 243 / unclassified 218 / missing_subtags 14 / no_subtags 243 / with_subtags 0）等；docs-qa 当时未触发真实 DSH、未写真实 data。**用户随后在真实数据上实际操作（只读复核）**：① 全量 run `20261219-064517-a6ea58` runner 终态 done（processed 217/218、written 195、保留未分类 22、failed 0、skipped/conflict=`pixiv_22334948` 可乐米mi 被并发改为插画师+crawler_targets 未覆盖）；但 **10 位**写回在运行期间被并发批量导入整文件覆盖，**07:16 当时持久 `classified_by=dsh` 仅 185**（218 = 185 + 10 丢失 + 22 保留 + 1 冲突）；**不能把首次全量写成完美完成**。② 07:19:15–07:20:08 用户用 `mode:"ids"` run `20261219-071915-8bbf85` 重跑这 10 位：processed 10 / **written 10** / failed 0 / skipped 0（53.1s）；07:25 复核 10 位均为 `main_tag=插画师`、`classified_by=dsh`、有 `sub_tags`（已找回）。③ 首次补标 run `20261219-071202-7f3385` 于 07:12:02 启动、07:12:41 被取消（total 15 / processed 0 / written 0）；07:20:51–07:24:06 重跑 `20261219-072051-a06298`：**done、total 15 / processed 15 / written 15 / failed 0 / skipped 0**（194.6s；results 15 位均 ok，含 xhs 1 位与可乐米mi）。**07:24:44 最终只读：total 461 / 未分类 251 / 插画师 210 / with_subtags 210 / missing_subtags 0；`classified_by=dsh` 210 位均有 `sub_tags`（185+10+15）。** 并发覆盖是真实发生的缺陷与教训（先完成导入/抓取再点 DSH；运行中勿同时写 curated，否则丢写回需重跑），但丢失 10 位已恢复、补标已成功，**当前不应写成“丢失/未完成/185”**。`verify_new_requirements` 5 项 API 接线 + 2 项 UI 只读 + 2 项静态通过；`test_subcategories.py` 547/0；`test_dsh_classify.py` **Ran 16 tests, OK**；完整 runner/状态机/取消/并发/补标深测见 subcat-qa 的 `tools/verify_subcats.py`/报告（`docs/subcategories-verification.md` 截至 07:25 未落盘，不预引用数字）。
- **软件内登录 Cookie / 原图顺序 / safe_mode**：`test_crawler_login` 833/0、`test_media_fixes` 54 OK；`verify_new_requirements` 含 Cookie API 隔离 16 项与 safe_mode 真实 API 传递 8 项、mock 探针；见报告。
- **exe 启动器**：`画师收集器.exe` 存在（54,272 B，SHA-256 `11af65dd…b80a2`，04:10 `--check` OK，详见 `launcher/_build_run.log`/exe-builder 报告）；隔离 `--check` 指向隔离 server 通过；不验证真实自启注册/杀软/签名。

## 已知边界

- 小红书、米画师、微博、ArtStation 等来源受公开页面/Cloudflare/会话影响，只保证当前探测到的公开范围；页面改版、风控、缺少 `xsec_token` 都会令对应行报错，其他行和馆藏不受影响；不要把「8 站全支持」理解为每站都能无限翻页/拿原图。
- 小红书**不支持按主页全量抓取**，只解析带 `xsec_token` 的单篇分享链接；关注采集仅记录+头像、`refresh` 始终 `skipped`；当前真实爬虫列表无小红书目标（预期状态）。Gelbooru 依赖本机 Grabber CLI；无关注列表；真实数据当前无 Gelbooru 目标。
- ArtStation 只取公开封面，不做完整详情/不承诺原图；Bilibili/米画师/微博依赖公开页面或浏览器辅助会话，页面结构变化或登录/风控会导致失败；各站「原图优先」不等于任何情况下都能拿到最高分辨率或绕过 R18/权限限制。
- **登录 Cookie / 登录获取 Cookie**：必须由用户在设置页点击后于弹出的真实桌面浏览器中手动登录/2FA；Cookie 仅保存在本机 `data/crawler_auth.json`（明文敏感文件，请勿分享），不回显/不上传；R18 还需 Pixiv 账号设置开启显示 R18；Cookie 会失效需重新登录；登录窗口/真实社交登录、真实 R18 抓取与真实关注页采集**未由自动化覆盖**。**交付时真实应用内登录已由用户于 06:44–06:46 实操成功保存 Pixiv/Twitter Cookie**（`data/crawler_auth.json` 存在，07:16:44 只读 `/api/crawler-auth`：Pixiv updated 06:44:42、Twitter updated 06:46:06、Weibo 未配置；`/api/crawler-auth/login` 终态 success/twitter；`safe_mode=false`）；但 **R18 实际受限作品抓取仍未离线验证**、扩展真实关注页采集未冒烟，不虚报为已验证。隔离验收仅用 mock/stub，不输入真实账号或 Cookie。
- 自动登录窗口可能被系统/浏览器策略拦截或窗口关闭；取消/超时/关窗/启动失败/保存失败不写入 Cookie；浏览器不可用（无 Edge/Chromium）时状态置 error，不影响服务其他接口。真实桌面窗口会抢占前台，这是该功能的预期交互。
- 真实 Eagle 文件夹列表随用户操作动态变化（05:23 前 849 → 05:31/06:35 856；local `eagle_state.folders` 在 05:26 为 4 个、06:33 为 0）；弹窗读取真实树**只读**；验收只对隔离/ mock Eagle 进行绑定/解绑，不写真实 Eagle、不改真实 curated 的 `eagle_folder_id`。真正同步仍会写 Eagle，`POST /api/eagle/sync` 与「立即同步 Eagle」验收不点击。Eagle 文件夹名含 `/` 时 path 分段可多于 depth（depth=path.count("/")）；旧/失效绑定（文件夹被删/移走）会在弹窗提示并可解绑重绑。
- 真实馆藏是**动态数据**：历史时刻 05:31 为 227 位/1136 件/1569 文件/收件箱 215 条；05:53 223 位；06:25–06:34 为 243 位/1211 件/1513 文件/收件箱 679 条（new≈448、preview_error 25）/爬虫 3 位/Eagle state 0 夹；之后用户继续操作会变化。`check_data.py` 06:34 的 266 条 warning（关注画师 Eagle 待关联/头像待补/预览待刷新等 pending 待办 + 23 条 preview pending）是待办不是失败；隔离 E2E 的 377 件只在 `data/logs/_e2e_20261218_2012/` 副本。
- **DSH 自动分类/智能分类**：全量自动分类会调用本机 DSH，耗时与模型 token 消耗由实际运行决定（首次全量 218 位约 24 分钟）；仅处理“未分类”或“缺二级分类的插画师（补标）”，不会自动全量跑；结果写入 `sub_tags`/`classification` 等后可人工在抽屉编辑修改（保留 `style_tags`）；`missing_subtags` 只写 `sub_tags` 等标注字段、不改主标签。**真实 DSH 运行（用户实操，07:25 只读复核）**：① 全量 `unclassified` run `20261219-064517-a6ea58`（06:45:17→07:09:21，1443.4s，入口 218）：processed 217、written 195、保留未分类 22、failed 0、skipped/conflict 1（`pixiv_22334948` 可乐米mi）；用户 bulk import 并发写入以旧快照整文件覆盖了批次 13 的 **10 位**写回，**07:16 时点仅 185 位 dsh**（218=185+10丢失+22保留+1冲突），**首次全量不能写成完美完成**。② 用户 07:19:15→07:20:08 用 `ids` run `20261219-071915-8bbf85` 重跑 10 位：10/10 written、failed 0（53.1s）；07:25 复核 10 位全为插画师+dsh+sub_tags（找回）。③ 首次补标 run `20261219-071202-7f3385`（07:12:02→07:12:41）被取消：total 15、processed 0、written 0；用户 07:20:51→07:24:06 重跑 `20261219-072051-a06298`：done、15/15 written、failed 0（194.6s；15 位均 ok）。**最终 07:24:44：461 位 / 未分类 251 / 插画师 210 / with_subtags 210 / missing_subtags 0；dsh 210 位（185+10+15）全有 sub_tags。** 并发教训：DSH 与批量导入/其它写 curated 同时进行会丢写回，需重跑；建议先完成导入/抓取再点 DSH，运行中别同时写 curated。真实补标现已成功（首次取消→重跑 15/15），不要写成当前未完成；并发缺陷、首次全量 partial 与恢复过程如实保留。完整状态机/取消/错误见单测；证据 `data/logs/_dsh_real_run_stdout.txt`、`data/logs/dsh_classify_runs/20261219-064517-a6ea58/`、`...-071202-7f3385/`、`...-071915-8bbf85/`、`...-072051-a06298/`。
- 二级分类仅适用于主标签“插画师”；其它主标签不展示子分类面板/不参与 `missing_subtags` 补标。自定义标签按规范化规则（最多 10 个、单条 ≤16 字、去重/修剪/非法字符拒绝）校验；06:33 时真实 curated 尚无 `sub_tags`（0 位）；07:16:44 为 185 位（均插画师）；**07:24:44 为 210 位插画师均有 `sub_tags`、`missing_subtags` 0**（185 + ids 找回 10 + 补标 15）；未分类 251 位；均为动态值，不写死 14/0/185/210。
- **关注失败重试 UI**：自动化 UI 检查只验证按钮/静态载荷/后端 7 项隔离 API；真实外网抓取失败→恢复的 UI 流程未在自动化中触发外网请求（失败项由 Lead 桌面探针模拟见证）；真实站点失败/限流可能使重试仍失败，失败会保留 `preview_error` 可再次重试。
- 验收会改动真实数据的旧脚本只有 `tools/final_verify.py`（且属 01:24 历史基线，当前不适用）；当前新需求验收 `verify_new_requirements.py` 仅在隔离 data 副本与独立端口运行，不改真实 `data/`、真实 Eagle、8788 服务或桌面进程。旧 `verify_following.py` 的 UI 部分是实现旧封面头像格时代的断言；新界面由本报告主验收覆盖。若中途强杀脚本可能遗留 `tools/_nr_*` 临时目录/临时服务，需检查并清理（脚本自带 finally 停止隔离进程）。
- `tools/check_data.py` 的 `curated stats`、`/api/health`、`/api/stats` 随真实保存变化；历史缓存值仅出现在旧文档/旧日志，勿当当前数字。Eagle `state.message` 可能保留历史同步文案，归档以 `state.folders`/`state.items_imported` 与 `tools/verify_eagle.py` 为准。
- 旧 `#/gallery` 作品画廊已按新需求移除，旧截图 `app/screenshots/final/05-gallery.png` 等仅历史对照；首页/抽屉的代表作灯箱保留且已回归。顶部横向导航仍为 5 项菜单、`#/home` 不高亮、品牌指向 `#/artists`；画师档案页筛选栏主标签在上、平台/排序在下（03:12 迁移）。
