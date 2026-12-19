# 关注列表（Following）后端实现说明

更新：2026-12-19（含失败预览重试 `failed/only_failed` 契约）。实现范围仅后端/API、curate/check_data 兼容、隔离测试；未改前端、extension、README、真实 `data/`，未触碰真实服务（PID 45344 / 8788）。

## 1. 改动文件

| 文件 | 说明 |
| --- | --- |
| `app/following.py`（新增） | 关注收件箱、视图、导入、手动预览刷新、移除、头像下载安全校验全部实现。不写 Eagle、不触发 Eagle、不自动抓取作品。 |
| `app/server.py`（最小接入） | 顶部导入 `following_api`；`_dispatch_api` 在 `/api/following*` 分派给 `following.handle_api`；`collect` 请求体上限提升到 4MB（其余接口仍 64KB）。沿用 `_send_json` / `ApiError`。 |
| `tools/curate.py` | 支持 `--data-dir` / `ARTIST_DATA_DIR`；保留 following 导入字段（含 `raw_import.imported_via=="following"`）；镜像独有 following 档案可重建；隔离副本中绝对图片路径可按 `images/...` 后缀重定位到 DATA_DIR。默认真实数据行为不变。 |
| `tools/check_data.py` | 支持 `--data-dir` / `ARTIST_DATA_DIR`；following 导入档案在尚未手动刷新前允许缺头像/缺预览/缺 `eagle_folder_id`，只记 WARNING 并计入 `note:`；已有预览的 following 档案仍严格；非 following 旧档案严格校验不变（默认真实档案只读校验，严格项未放宽）。 |
| `tools/test_following.py`（新增） | 隔离端到端 + 进程内单测，mock 抓取/下载，不依赖外网。 |
| `docs/following-backend-notes.md`（本文件） | 实现、差异、风险与测试结果。 |

未新增 `app/following_preview.py`，预览逻辑全部在 `app/following.py`。

## 2. 持久化与原子性

- `data/following_inbox.json`：`{"version":1,"updated_at":"YYYY-MM-DD HH:MM:SS","entries":[...]}`；写入走临时文件 + fsync + `os.replace`，旧文件原子备份为 `.bak`。
- 入档写 `data/curated/artists.json` 并镜像 `data/imported/artists.json`；均原子写并保留 `.bak`。顺序：先 mirror，后 curated；任意一步失败会回滚已写文件、保留旧 curated/镜像字节，返回 `save_failed`。inbox 最后更新；inbox 写失败返回 `inbox_save_failed`（已成功的档案写盘保留，重试 collect/import 可恢复）。
- 头像：`data/images/imported/<id>/avatar.<ext>`；写临时 `.part` 后 `os.replace`，替换扩展名时清理旧 `avatar.*`。未提供可用头像链接或下载失败仍建档（占位图），返回 `avatar_ok:false` + `warning`。
- 写操作受进程内 `_LOCK`/`_REFRESH_LOCK` 串行化，并复用 repo 的锁；`/api/artists` 每次请求重新读盘，写后立即可见。服务重启后从 inbox + curated 恢复，视图一致。
- 图片引用均为相对 data 的路径：`images/imported/<id>/avatar.*`、`images/crawler/<id>/...`；前端 `worksOf` 可直接显示 `representative_works[].image`。

## 3. API（均为 `http://127.0.0.1:<port>`）

成功 JSON 均含 `ok:true`。失败统一 `{ok:false, error:<code>, message:<中文原因>}`，HTTP 4xx/5xx。单条业务失败（如抓取失败、头像失败、条目不存在）在批量接口内以 HTTP 200 + `results[].status=="error"` 返回。

### GET `/api/following`

返回：

```
{ok, updated_at, total, new_count, archived_count, failed_count,
 platforms:[{key,label,count,new_count,failed_count,preview_supported,preview_note}×7],
 entries:[{id, platform, platform_label, user_id, handle, name, profile_url,
   avatar_url, avatar, bio, collected_at, updated_at, source_page,
   in_archive, artist_id, artist_name, preview_count, has_preview,
   preview_supported, preview_note, preview_error, last_preview_update,
   imported_at, owners}]}
```

- 平台顺序固定：`pixiv, twitter, bilibili, xiaohongshu, weibo, artstation, mihuashi`；`platforms[].count` 为该平台收件箱条数，`new_count` 为未入档条数；`sum(count)==total`、`new_count+archived_count==total`。
- `xiaohongshu`：`preview_supported:false`，`preview_note:"小红书不自动抓取作品，封面使用采集到的头像。"`；其他平台为 `true` / `""`。
- 排序：未入档优先，其次 `collected_at` 降序，再按平台顺序/收件箱顺序。
- `in_archive` 按 curated 的 id 或主页 URL 匹配；入档时 `artist_id/artist_name/avatar/preview_count/has_preview/last_preview_update/imported_at` 取档案派生值；未入档分别为 `""/""/""/0/false/""/""`。
- `count` 为收件箱条数（不因已入档而减少）；`archived_count` 为已入档条数。
- `failed_count`（顶层与 `platforms[]` 均有）：当前支持自动抓取且 `preview_error` 非空的收件箱条目数（已入档/未入档都计入；失败后即便档案预览仍在，也计入重试对象）。`xiaohongshu` 永不失败/重试，`failed_count` 恒为 0。`sum(platforms[].failed_count)==failed_count`；`failed_count<=count`。

### POST `/api/following/collect`

请求：`{platform, mode:"page"|"all", page_url, owner:{user_id,handle,name,profile_url}, entries:[{user_id,handle,name,profile_url,avatar_url,bio}], note?, partial?}`。

- `platform` 支持 7 个；`mode` 缺省/非法按 `page`；`entries` 最多 5000；`note`/`partial` 目前接受但不落盘（差异见 §6）。
- 返回 `{ok:true, platform, platform_label, mode, received, added, updated, skipped, total, platform_total, message}`；`total` 收件箱总条数，`platform_total` 该平台总条数；`message` 如 `已同步 7 位关注：新增 2 位，更新 0 位；关注列表共 4 位。（跳过 5 条无效条目）`。
- 非法条目（无效平台/URL/ID、保留路径、URL 与 ID 不一致、`javascript:`/`file:` 头像）整条跳过并计数；头像 URL 清洗为空但条目保留。重采更新非空字段、合并 `owners`，不覆盖空 name、不改变 `collected_at`/`imported_at`/预览字段。

### POST `/api/following/import`

请求 `{ids:[<canonical id>...]}`（也接受单数 `id` 字符串）；最多 80 个、去重保序。

- 返回 `{ok:true, imported, exists, errors, results, message}`。
- 条目：`{id, status:"imported"|"exists"|"error", artist_id, avatar_ok, avatar_updated, message, warning?, error}`。
- 新档：写 curated + mirror；头像成功 `avatar_ok:true, message:"已加入档案（含头像）。"`；无链接 `avatar_ok:false, warning:"未提供可用头像链接。", message:"已加入档案（未提供可用头像链接，使用占位图）。"`；下载失败 `warning:"<原因>"`。
- 已存在：不覆盖档案资料；若档案无头像且收件箱有 avatar_url，会补下载并更新 `avatar/avatar_updated:true/message:"已在画师档案中（已补头像）。"`；补头像仍失败时 `avatar_ok:false, avatar_updated:false, message:"已在画师档案中（头像下载失败）。"`（无 avatar_url 时为 `"已在画师档案中。"`）。
- 不存在/格式合法但未采集的 id → 单条 `status:"error"`，`message/error:"关注收件箱中不存在该条目。"`。
- 非法 JSON/ids → 400：`invalid_body` / `invalid_ids` / `too_many_ids`（`pixiv_abc` 这类 token 不合法也直接 400，不是逐条 error）。

### POST `/api/following/refresh`

请求（三选一）：

- `{ids:[...]}`：最多 8 个、去重保序；串行执行。
- `{failed:true}` 或 `{only_failed:true}`（兼容 `1`/`"true"`/`"yes"`/`"on"`）：重试当前所有失败预览条目（在刷新锁内取快照，条数不受 8 个上限约束）。
- `{ids:[], failed:true}` 等同 `failed:true`（显式 `ids` 非空时优先于 failed 标记）；两者都没有/非法时仍按 `invalid_ids` 400。

返回 `{ok:true, selected, mode, updated, errors, skipped, results, message}`；`mode` 为 `"ids"` 或 `"failed"`，`selected` 为本次选中/尝试的条数。

- 条目：`{id, status:"updated"|"imported_updated"|"skipped"|"error", artist_id, preview_count, avatar_updated, message, error}`。
- `pixiv`/`twitter`：`importers.parse_target(profile_url)` → `importers.fetch_profile(target, Path(cfg.media_dir))`（运行时模块属性 `following.url_importers`；函数调用时才解析，可 monkeypatch）。更新最多 6 张有效图（过滤文件不存在/过小/无图项）、可用新头像、stats 四键、非空 bio；保留 name/分类/ordering/imported_at/main_tag/`raw_import.imported_via`。
- `artstation`/`bilibili`：`following.art_bili.crawl_artstation` / `crawl_bilibili`；`mihuashi`/`weibo`：`following.mihua_weibo.crawl_mihuashi` / `crawl_weibo`；调用签名 `crawl(None, [profile_url], artist_id, Path(cfg.media_dir), safe_mode=True, limit=6, reporter=None)`，接受 `(works, errors, note[, partial])` 或 `works` 列表；只更新 works（旧头像为空时尝试用收件箱 avatar_url 补下载），不改 stats/bio。
- `xiaohongshu`：直接 `status:"skipped"`, `message==XHS_NOTE`，不抓取、不建新档；已入档的返回 `artist_id` 和旧 `preview_count`。
- 未建档的非 xhs 条目先自动 `import`（含头像，失败也建档），再抓取；成功 `status:"imported_updated"`，message `已加入档案并更新 N 张预览图。`，头像失败新档 `avatar_updated:false`；自动建档成功时 `avatar_updated` 亦为 `true`。失败时档案保留、`preview_error` 记录，inbox 行仍 `in_archive:true`、`preview_count:0`、`has_preview:false`。
- 已入档但抓取失败：旧 curated/镜像/预览字节不变；HTTP 200 + `status:"error"`、`message==error`（含 `抓取预览失败：...`）、`preview_count` 为旧图数；inbox `preview_error` 写入（截 300）；成功后清除 `preview_error` 并更新 `preview_updated_at`/`last_preview_update`。写盘失败（`save_failed`）按失败保留处理并在 `message` 中体现。
- `A_REFRESH` 类 crawler works 返回 `(works, errs, note, partial)` 时以 `works` 为准，errs/note 仅在 0 张有效图时作为细节。
- 已从收件箱移除的 id 即使档案还在，也返回 `status:"error"`, `error:"关注收件箱中不存在该条目。"`，不会抓取/改档。
- 顶层 `message` 例：`已更新 5 位画师的预览图。跳过 2 位（小红书不自动抓取）。失败 1 位。`
- `failed:true` 且当前没有失败条目：`{ok:true, selected:0, mode:"failed", updated:0, errors:0, skipped:0, results:[], message:"当前没有抓取失败的画师预览需要重试。"}`。
- `fetch_profile` / `crawl_*` 调用时附带当前设置的 `safe_mode`（`ctx.settings`/`repo.settings`，缺省 false），与设置页一致。
- 失败结果中的 `preview_count` 为**当前档案已有**的有效预览数：未建档先自动 import 后抓取失败时为 0（不是收件箱旧值）；已入档条目为旧 works 数。`artist_id` 为自动建档后的实际 id。

### POST `/api/following/remove`

请求 `{ids:[...]}`（最多 5000）。仅从 `following_inbox.json` 移除；**不删除** curated/镜像/头像/作品图片。返回 `{ok:true, removed, removed_ids, message}`；已移除/不存在的 id 静默忽略；全无匹配时 `removed:0, removed_ids:[], message:"关注列表中没有这些记录。"`。

### 路由错误

- `GET /api/following/<action>`（import/refresh/remove）→ 405 `method_not_allowed`（带 `Allow: POST`）；`POST /api/following` 或 `HEAD` 外的 `/api/following` → 405（`Allow: GET, HEAD`）。
- `/api/following/unknown` → 404 `not_found`；`/api/following/a/b` → 404。
- 错误码：`invalid_body, invalid_platform, invalid_entries, too_many_entries, invalid_ids, too_many_ids, not_found, method_not_allowed, inbox_save_failed, save_failed`（实际 HTTP 状态随 `ApiError`）。
- 现有 `GET /api/health` 返回 `ok:true, status:"ok", ...` HTTP 200（未改；供 extension 健康探测）。
- CORS：`OPTIONS` 仍返回 204 + `Allow`，未新增 `Access-Control-Allow-*`。扩展 background/popup 依赖 `host_permissions` 访问本地服务；未验证普通网页跨源 fetch。若 popup 实测被 CORS 拦截，再评估加受限头。

## 4. 校验与头像安全

- 平台（小写）：`pixiv, twitter, bilibili, xiaohongshu, weibo, artstation, mihuashi`；平台前缀：`pixiv_, twitter_, bilibili_, xhs_, weibo_, artstation_, mihuashi_`。
- 主页 URL 仅接受各平台合法 host 与 profile 路径，规范化 canonical URL 并去 query；`pixiv` `/users/<digits>`，`twitter`/`x` 非保留 handle，`bilibili` `space.bilibili.com/<digits>`，xhs `/user/profile/<token>`，weibo `/u/<digits>`（另支持已存在的 m.weibo 形态按实现），artstation 非保留 slug，mihuashi `/profiles/<digits>?role=painter`；拒绝任意路径、`/artworks`、`/artists`、`/video`、`/explore`、保留词、`localhost`/`evil.example`、本地路径 `C:/...` 等。
- `parse_canonical_id`：`^(pixiv|twitter|bilibili|xhs|weibo|artstation|mihuashi)_([A-Za-z0-9_.-]{1,80})$`，且 token 必须通过平台规则（如 pixiv 仅数字、twitter/artstation 合法非保留）。
- 头像下载（`download_avatar(url, dest_dir, platform="", *, rel_prefix="", allow_private=None, timeout=..., session=None, max_bytes=...)->(rel, err)`）：仅 http/https；解析 DNS 后拒绝 localhost、`*.local/.internal/.lan/.home.arpa`、私网/回环/链路本地/保留/未指定 IP；自定义重定向处理器对每一跳重新校验；超时 20s、总预算 45s；上限 15MB（先看 Content-Length，再按 64KB 流式累计，超限即拒绝）；大小至少 1000B；校验图片魔数（JPEG/PNG/GIF/WebP/AVIF/BMP）或位图 `image/*` content-type；平台 Referer；失败仅返回原因不抛。
- 测试注入：`allow_private` 参数显式 True，或环境变量 `ARTIST_FOLLOWING_ALLOW_PRIVATE_AVATAR=1` 才允许本地/私网 fixture；**生产默认 False**，对 `127.0.0.1`/localhost 的 collect/import 会降级 `avatar_ok:false`。

## 5. 测试

命令（**不要占 8796**；8796 可能由 frontend 预览服务占用）：

```powershell
$env:FOLLOWING_TEST_PORT="8802"; python -X utf8 tools/test_following.py
```

2026-12-19 最终一轮（run9，09:12，8802）：`PASSED 934 checks, FAILED 0`（含进程内单测 + failed 重试新增用例 B15b/B18b/B21b–g）；真实 data 指纹前后一致；测试进程结束已停止隔离 server（退出码 0）。日志见 `tools/test_following.last.log`。`FOLLOWING_TEST_KEEP=1` 可保留临时运行目录（日志在 `<RUN_DIR>/logs`）。

为了不依赖真实 `data/` 当前状态（Lead/前端做真实冒烟后 curated/inbox 会变），测试在复制到临时目录后执行**基线冻结**：只保留非 following 的旧档案（并同步 mirror），临时 `following_inbox.json` 清空；临时 `data/raw/*profiles*.json` 的 `count` 归一为 `len(users)`。真实旧档案样本（2 位 pixiv、1 位 xhs）在运行时动态挑选；测试绝不改写真实 `data/`。**基线数量不写死 25/27**：A1 断言隔离基线 `total == BASELINE_INITIAL_COUNT`（=本次复制时真实 curated 的全部非 following 初始档案数；2026-12-19 09:12 为 14 位）且 `>=3`（2 pixiv + 1 xhs 选样下限）；C4/C5 只要求真实 curated 仍含 `>=3` 位非 following 初始档案并打印实际数。`check_data` 对真实默认数据只要求只读可跑：若真实数据/raw 漂移导致 exit=1 会记为 `[NOTE]` 并在 `tools/test_following.last.log` 保存输出，不计入 following 回归失败。

覆盖：
- 进程内：canonical id / URL 校验；头像 SSRF/重定向/魔数/ctype/过小/超 15MB/超时/404 降级；`_norm_image_ref`；`_commit_archives` 两阶段失败回滚。
- 隔离服务（复制整份 `data/` + `tools/` 到临时目录；默认复制后已把 settings enabled=false；临时 `--port`、`--no-scheduler`；绝不请求真实 8788）：plain 与 mock 两套 server（mock runner 运行时替换 `following.url_importers.fetch_profile`、`following.art_bili.crawl_*`、`following.mihua_weibo.crawl_*`、`following.atomic_write_json` 以注入失败）。
- 阶段 A：空视图、collect 合法/去重/非法条目/真实 pixiv 已入档、真实 xhs skipped 字段、未入档头像不下载且 localhost 被拒、import 建档/镜像/复导入/非法 id/404/405。
- 阶段 B：7 平台 collect 分页数据、排序/计数/字段、import 带图/无图/404 头像降级、re-import 补头像、refresh 成功（pixiv 6 图+stats+bio；auto-import；twitter 失败建档+恢复；bilibili 6 图；weibo/artstation/mihuashi 3 图；xhs skipped）、失败保留旧档案/inbox preview_error、写失败注入各目标（mirror/curated/inbox）逐字节保留与 `.tmp` 清理、remove 不删档案、已移除条目 refresh/import 报不存在、最终一致性。
- 失败重试：`build_view` 的顶层/平台 `failed_count`；twitter/T_FAIL 与 artstation/A_REFRESH 失败后 `{failed:true}` 重试成功（`selected/mode`、`preview_count`、重试后 `preview_error==""`、`avatar_updated` 布尔值）、无失败条目时消息、`{ids:[],failed:true}` 等价、显式 `ids` 优先、非法 `failed` 值仍按 ids 校验、`{ids:[]}` 仍 400；重试后再次 refresh 失败时旧档案/字节保留。
- 阶段 C：plain server 重启后 `/api/following` 与重启前完全一致，`/api/artists` 字段/预览持久化。
- check_data / curate：隔离 `--data-dir`；following 待更新仅 WARNING、ALL OK、exit0；坏的非 following 旧档案仍 exit 非 0；curate 重建隔离档案并保留 following 字段（含 `raw_import`/`representative_works`/`preview_updated_at`/`following_order`）；镜像独有 following（pixiv/xhs）重建找回；真实默认 `check_data` 只读运行（当前真实 raw 漂移 exit=1 记 NOTE），真实 curated 未由本测试修改。

## 6. 与契约/前端的差异与说明

1. `collect` 的 `note`/`partial` 不持久化、不在响应返回；`mode` 非法按 `page`；`received` 为提交 entries 数，`total` 为收件箱总数，`platform_total` 为该平台收件箱条数。
2. `collect` 对非法条目不报错而是 `skipped` 计数；整批非法（平台/entries 结构/超 5000）才 400。批量 import/refresh/remove 中格式非法的 id 整批 400；格式合法但不在收件箱的 id 在 import/refresh 为 HTTP 200 + error 条目，remove 静默忽略。
3. 错误码集合见 §3，并非全部 `invalid_request`；如 `invalid_json`（body 非 JSON）、`invalid_body`、`invalid_ids`。`message` 为中文，`error` 为稳定机读码。
4. 已存在档案的 re-import 仅在档案头像为空且条目有 avatar_url 时下载补头像；不改 name/bio/分类等。重新 collect 只更新收件箱视图字段，不改 curated 档案，直到 import（补头像）或 refresh。
5. 已移除（remove）的档案保留，但对它的 refresh/import 返回 error `"关注收件箱中不存在该条目。"`；不再抓取/改档。
6. `following_order` 新档为 `9000 + 该 id 在 import 当时收件箱中的索引`；不重排旧档案。`is_following` 为 `false`；`main_tag/category/categories` 为 `"未分类"`/`["未分类"]`；空档案 `representative_works:[]`。
7. 头像扩展名按图片魔数优先、其次 content-type；真实 xhs 已入档档案的头像来自 curated（可能是 `images/xhs/...`），未入档/导入的 following 头像写入 `images/imported/<id>/avatar.*`。
8. `refresh` 已移除 id 的行为、以及未建档条目自动 import 的 `avatar_updated` 语义按代码固定，与早期口头描述如有出入以本文件与 `tools/test_following.py` 断言为准；前端联调可参考 `final_view.json`/`final_artists.json`（临时 RUN_DIR/logs）。
9. CORS 未放宽（见 §3）；扩展具备 `host_permissions` 时 background 正常；普通网页/无权限跨源不在支持范围。
10. `tools/check_data.py` 新警告文案为英文：`following avatar pending/missing: <name> ...`、`following preview pending (no works yet): <name>`、`following eagle_folder_id pending: <name>`；汇总 `note: N following 档案待刷新预览（仅警告，不视为失败）`。验收脚本请按此匹配（或 `"following preview pending"`）；非 following 旧档案不触发这些警告。
11. 数据目录可隔离：`tools/check_data.py --data-dir <dir>`（或 `ARTIST_DATA_DIR`）、`tools/curate.py --data-dir <dir> [--quiet]`（或 `ARTIST_DATA_DIR`）；默认均指向仓库 `data/`，真实数据行为不变。

## 7. 已知风险 / 未覆盖

- 真实网络冒烟仅由 Lead 在 8795 做过（pixiv/twitter/bilibili 成功样本）；本测试全部 mock，不验证 pixiv/twitter/微博/米画师/ArtStation 的线上抓取可用性、真实限流/登录/验证码与真实头像下载。若平台改版导致 0 图/超时，刷新会以 error 保留旧档案并写 `preview_error`。
- `collect` 的 `note`/`partial`、扩展的 popup CORS、CSRF/Origin 防护未实现；本地服务现有安全模型假定只绑定 127.0.0.1。
- 真实 `data/` 会被真实冒烟/爬虫持续写入（09:13 只读：461 位 curated、1869 works，非 following 初始 14 位、其余含 following/crawler 并入）；只读运行 `python tools/check_data.py` 当前 exit=1，`PROBLEMS (3)` 为 `artist name empty/duplicate: 柊`、`xhs raw count mismatch`、`pixiv raw count mismatch`（raw 的 `count` 与 `users` 数不一致，另有 129 位 following 待刷新等警告）。这些真实数据/旧 raw 漂移与 following 后端代码无关，不在本次代码范围；未修改真实 data。真实 `curated/artists.json` 的 `stats` 等旧值同样可能陈旧。
- 头像下载 DNS 解析在连接前校验，理论上仍存在 DNS rebinding TOCTOU（urllib 连接时重新解析）；对本地个人工具风险可接受，若要更强需将已验证 IP 固定到连接。
- 后端未对并发递归刷新做单条去重（同一 id 同批去重；跨请求由 `_REFRESH_LOCK` 串行）；`MAX_REFRESH_IDS=8`。
- 真实 data 的 following 相关视图/档案未由本测试写入（真实数据由 Lead/前端真实冒烟更新）；真实 curated 的 `stats` 等旧值可能陈旧，属既有数据问题，不在本次修改范围。
