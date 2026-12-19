# Chrome 关注采集插件 + 软件内手动更新预览：实现契约

> 本文件是 2026-12-18 新增需求的技术契约，供后端、前端、插件、验收并行实现。
> 需求原文（m10732）：「然后可以写一个和Chrome联动的插件，让插件获取我各个网站的关注列表，点一下获取一页，然后也可以直接获取全部，再让我进入软件手动更新预览图，画师档案首页的封面可以把作者的头像也爬进去」

## 1. 边界与原则

- 插件只负责：在已登录的 Chrome 中读取用户主动打开的关注列表页，采集用户条目，并同步到本机软件（`http://127.0.0.1:8788`）。**不自动导入画师档案、不抓取作品、不碰 Eagle**。
- 软件内由用户手动触发「 updating previews 」：可先「加入档案」（仅下载头像、生成无预览档案），也可直接点「更新预览图」（若未建档则先建档再抓 6 张预览）。绝不因插件采集而自动抓取。
- 画师档案卡片封面与首页代表作拼贴要把作者头像展示进去（头像由插件采集、软件在导入/更新时下载到本地 `data/images/imported/<artist_id>/avatar.*`）。
- 不使用任何账号密码；插件只利用用户当前浏览器登录态。小红书不自动抓取作品（沿用此前避免账号异常的约束），仅导入头像/关注关系；其他平台按下列能力表。
- **真实数据保护**：实现和测试不要写入真实 `data/`（真实服务 PID 45344 / 8788，当前 27 位画师、155 预览、85 爬虫作品）。自动化测试必须用隔离副本目录 + 独立端口（建议 8796/8797/8798），不得停止/重启 8788 服务（最终联调由 Lead 负责）。测试结束清理临时进程与临时数据。
- 扩展放在仓库根 `extension/`（Chrome「加载已解压的扩展程序」直接选它）；图标、README、打包脚本也放这里或 `tools/`。

## 2. 关注列表数据模型

持久化：`data/following_inbox.json`（服务端原子读写；测试用隔离 data 目录时同路径相对 data dir）。
条目按规范 artist id 去重，重复采集只更新可变的展示字段与采集时间，保留 `collected_at`/`imported_at` 等；同一条目可被多页重复采集。

规范 id 与主页（与现有档案 id 一致，避免重复建档）：

| platform | 中文名 | 规范 artist id | 规范主页 URL | 采集方式 | 手动更新预览 |
|---|---|---|---|---|---|
| `pixiv` | Pixiv | `pixiv_<uid>`（uid 为数字） | `https://www.pixiv.net/users/<uid>` | API 分页 | 支持（importers `_fetch_pixiv`，6 预览 + 头像） |
| `twitter` | Twitter/X | `twitter_<handle 小写>` | `https://x.com/<handle>` | DOM 滚动 | 支持（importers `_fetch_twitter`，6 预览 + 头像） |
| `bilibili` | Bilibili | `bilibili_<uid>` | `https://space.bilibili.com/<uid>` | API 分页 | 支持（crawler `crawl_bilibili` 取最新 6 个图文作品图作预览） |
| `xiaohongshu` | 小红书 | `xhs_<user_id>` | `https://www.xiaohongshu.com/user/profile/<user_id>` | DOM | **跳过**（不自动抓取；保留采集头像） |
| `weibo` | 微博 | `weibo_<uid>` | `https://weibo.com/u/<uid>` | DOM | 支持（crawler `crawl_weibo` 取最新 6 个作品图；较慢，带浏览器） |
| `artstation` | ArtStation | `artstation_<username 小写>` | `https://www.artstation.com/<username>` | DOM | 支持（crawler `crawl_artstation` 取最新 6 个封面作预览） |
| `mihuashi` | 米画师 | `mihuashi_<id>` | `https://www.mihuashi.com/profiles/<id>?role=painter` | DOM | 支持（crawler `crawl_mihuashi` 取最新 6 个作品图；较慢，带浏览器） |

`gelbooru` 无关注列表，不在采集平台中。

条目字段（服务端入参最小集，其余补齐）：
`platform, user_id（可选，按平台含义：pixiv uid / bilibili uid / xhs id / weibo uid / mihuashi id）, handle（twitter 或 artstation 用户名）, name, profile_url, avatar_url, bio`。
服务端必须自己从 `user_id/handle/profile_url` 校验并生成规范 id 与规范主页；不接受任意本地文件路径；`name` 空时回退到 handle/user_id/规范 id 尾部，最长 120 字符。

## 3. 服务端 API（app/server.py / app/following.py）

所有响应 `Content-Type: application/json; charset=utf-8`，沿用现有 `_send_json` / `ApiError` 风格。`GET /api/health` 无需变动；旧接口完全兼容。

### 3.1 `POST /api/following/collect`
请求体：
```json
{
  "platform": "pixiv",
  "mode": "page" | "all",
  "page_url": "https://www.pixiv.net/users/76999851/following",
  "owner": {"user_id": "76999851", "name": "木壴寸木壴寸", "profile_url": "https://www.pixiv.net/users/76999851"},
  "entries": [
    {"user_id": "12345", "handle": "", "name": "某某", "profile_url": "...", "avatar_url": "https://...", "bio": ""}
  ]
}
```
校验：platform 必须在表中；`entries` 为 list 且长度 ≤ 5000（允许部分无效条目，跳过并计入 `skipped`；0 条有效仍可 200 返回 added=0，或 400？——统一 200 + added=0 + message）；单条过长/危险 URL 跳过。`mode` 非法按 `page`。
合并去重后返回：
```json
{"ok": true, "platform": "pixiv", "platform_label": "Pixiv", "mode": "page",
 "received": 24, "added": 20, "updated": 4, "skipped": 0, "total": 128,
 "message": "已同步 24 位关注：新增 20 位，更新 4 位；关注列表共 128 位。"}
```
`total` = inbox 全平台条目总数？为免前端混淆，定义 `total` = inbox 条目总数，`platform_total` = 该平台条目数。侧栏取 `new_count`。

### 3.2 `GET /api/following`
返回 inbox 视图：
```json
{
 "ok": true, "updated_at": "2026-12-18 23:50:00", "total": 30, "new_count": 12, "archived_count": 18,
 "platforms": [
   {"key":"pixiv","label":"Pixiv","count":20,"new_count":8,"preview_supported":true,"preview_note":""},
   {"key":"xiaohongshu","label":"小红书","count":3,"new_count":1,"preview_supported":false,"preview_note":"小红书不自动抓取作品，封面使用采集到的头像。"}
 ],
 "entries": [
   {"id":"pixiv_12345","platform":"pixiv","platform_label":"Pixiv","user_id":"12345","handle":"",
    "name":"某某","profile_url":"https://www.pixiv.net/users/12345","avatar_url":"https://...",
    "avatar":"images/imported/pixiv_12345/avatar.jpg","bio":"","collected_at":"...","source_page":"...",
    "in_archive":false,"artist_id":"","artist_name":"","preview_count":0,"has_preview":false,
    "preview_supported":true,"preview_note":"","preview_error":"","last_preview_update":"","imported_at":"","owners":["木壴寸木壴寸"]}
 ]
}
```
- 排序：未入档优先，其次采集时间倒序；同平台聚合。
- `in_archive` 用画师 id 或规范 profile URL 在 curated 中匹配；匹配到时 `artist_id` 为档案 id、`artist_name` 为档案名；`avatar` 为该档案头像。
- `avatar` 在未入档时为空（前端用远程 `avatar_url` 展示，onerror 占位）；入档后为本地相对路径（用于 `/media/...`）。
- `has_preview = preview_count > 0`；`preview_count = len(representative_works)`；`last_preview_update = artist.preview_updated_at` 或 `raw_import.preview_updated_at`。
- 不存在的 platforms 可不返回或 count=0；`platforms` 覆盖表中全部 7 个，方便前端筛选。

### 3.3 `POST /api/following/import`
请求体 `{"ids": ["pixiv_12345", ...]}`（≤ 80；也接受 `id` 单数）。对每条 inbox 条目：
1. 若档案已存在：返回 `{"id":..., "status":"exists", "artist_id":..., "message":"已在画师档案中。"}`；若已有档案 avatar 为空且本次能下载成功，可补头像并返回 `avatar_updated`（不覆盖已有非空头像）。
2. 否则下载 `avatar_url` 到 `data/images/imported/<id>/avatar.<ext>`（校验图片、≥1000 字节、≤15MB；失败不阻断建档，`avatar=""` 并返回 warning），构造 `url_import` 风格档案写入 curated + `data/imported/artists.json` 镜像；**不抓预览、不写 Eagle、不创建 Eagle 文件夹**。
3. 新档案字段：`id, name, nickname, platform, platform_label, profile_url, avatar, bio, location:"", stats{0,0,0,0}, tags:[], style_tags:[], main_tag:"未分类", category:"未分类", categories:["未分类"], representative_works:[], social_links:[{"label": "<平台名>主页", "url": profile_url}], following_order: 9000+i, is_following:false, unread_count:0, is_artist:true, last_updated, source:"url_import", raw_import:{"platform":..., "profile_url":..., "following":true, "collected_at":..., "source_page":..., "imported_via":"following"}, imported_at:now, preview_updated_at:"", ...平台专属字段（twitter_id/handle/pixiv_id/red_id）}`。
4. curated 写入必须带 `.bak` 备份 + 原子写（沿用现有 helper）；同时更新 `data/imported/artists.json`，以免 `curate.py` 重跑丢失。检查 `curate.build_imported` / `_preserve_existing` 是否保留 `preview_updated_at`、`imported_at`、`avatar`、`representative_works`（如不保留请最小修改 curate.py）。
响应：
```json
{"ok": true, "imported": 2, "exists": 1, "errors": 0,
 "results": [{"id":"pixiv_12345","status":"imported","artist_id":"pixiv_12345","avatar_ok":true,"message":"已加入档案（含头像）。"}, ...],
 "message":"新增 2 位，已在档案 1 位。"}
```
`status`: `imported` / `exists` / `error`。下载失败依然 `imported`，`avatar_ok:false` + message 提示头像下载失败。

### 3.4 `POST /api/following/refresh`（手动更新预览图）
请求体 `{"ids": ["pixiv_12345", ...]}`（1–8 条；前端分批）。逐条处理（顺序执行，加锁防并发写）：
- 若条目尚未入档：先执行 3.3 的建档（含头像下载），然后更新预览；结果 `status:"imported_updated"`。
- 平台能力：
  - pixiv/twitter：调用 `importers.fetch_profile(target, media_dir)`（target 由 `parse_target(规范主页)` 得到；不重复走 `import_from_url`）；用返回 `raw["representative_works"][:6]` 与 `raw["avatar"]` 更新档案；同步 `stats`、`bio`（非空时）、`raw_import.preview_updated_at`、`preview_updated_at`。失败保留原有预览并返回 error。
  - artstation/bilibili/mihuashi/weibo：调用对应 `app/crawler_sites_*.py` 的 `crawl_<platform>(None, [规范主页], artist_id, media_dir, safe_mode=True, limit=6, reporter=None)`；取返回 works 前 6 条转成 `representative_works`（字段 `image`（相对 `images/crawler/<id>/...`）、`title`、`url`、`work_id`、`source`、`author`、`likes`、`bookmarks` 等保留；满足现有 UI `worksOf`）；`image` 必须真实存在；若 0 张可用图则视为失败，保留原预览；`avatar` 仅在原为空且卷积条目有 avatar_url 时下载。大模型/浏览器模块可能耗时 10–60 秒/人。
  - xiaohongshu：`status:"skipped"`，不抓取，message「小红书不自动抓取，封面使用采集到的头像。」
- 仅更新 `representative_works`（以及 avatar/stats/bio/时间戳），不修改 `name/main_tag/categories/custom_links/crawler_targets/crawler_works/eagle_folder_id` 等用户数据。若新预览文件名与旧不同，旧预览文件可保留（check_data 会把未引用作为提示，不阻断）。
- 持久化：写 curated（备份 + 原子）与 `data/imported/artists.json` 镜像（若该 artist 存在于镜像）；首次建档同 3.3。
- 返回：
```json
{"ok": true, "updated": 1, "errors": 0, "skipped": 0,
 "results":[{"id":"pixiv_12345","status":"updated","artist_id":"pixiv_12345","preview_count":5,"avatar_updated":false,"message":"已更新 5 张预览图。","error":""}],
 "message":"已更新 1 位画师的预览图。"}
```
`status`: `updated` / `imported_updated` / `skipped` / `error`。单条失败不影响其他条，HTTP 200；若请求格式非法（空 ids、>8、超长）400。

### 3.5 `POST /api/following/remove`
`{"ids":[...]}` 仅从 inbox 移除记录（不删除档案/图片/Eagle）。返回 `{"ok":true,"removed":n,"message":"..."}`。

### 3.6 并发与安全
- 复用/参照 `Repository._import_lock`、`_lock`，为 following 增加模块级或 repo 锁，避免多个 refresh 同时写 curated；与 crawler/sync 同时运行时不损坏 JSON（原子写已保证）；refresh 不应触发 `ctx.eagle`。
- API 的 `ids` 只接受 inbox 中存在的规范 id；不任意路径。
- 头像下载：仅 `http/https`、非 localhost/私网地址、≤15MB、必须是图片魔数或 image content-type；`Referer` 按平台设置（Pixiv 用 `https://www.pixiv.net/`）；请求超时(8,20)，不跟随到私网；任何异常降级。
- server.py 仅做路由分派到 `app/following.py`，避免把大段业务塞进 4000 行 `_dispatch_api`。

## 4. 插件（extension/，Manifest V3）

目录建议：`manifest.json`, `popup.html`, `popup.css`, `popup.js`, `background.js`, `shared/sites.js`, `content/collector.js`, `icons/icon16/32/48/128.png`, `README.md`。
- 权限：`activeTab`, `scripting`, `storage`, `tabs`；`host_permissions`: `http://127.0.0.1/*`, `http://localhost/*` 及 7 个平台域名（`*://*.pixiv.net/*`, `*://x.com/*`, `*://twitter.com/*`, `*://*.xiaohongshu.com/*`, `*://*.bilibili.com/*`, `*://*.weibo.com/*`, `*://*.weibo.cn/*`, `*://*.artstation.com/*`, `*://*.mihuashi.com/*`）。
- 架构：popup 仅展示状态/按钮；后台 service worker 负责 `chrome.scripting.executeScript` 注入 `shared/sites.js` + `content/collector.js`（先尝试 sendMessage，接收端不存在则注入重试）、`tabs.sendMessage` 收集、POST `/api/following/collect`、在 `chrome.storage.local` 保存 `lastRun`；进度通过 `chrome.runtime.onMessage` 转发给 popup（popup 打开后先拉取状态）。popup 关闭/重开不丢结果；后台不自动追加导入。
- 本地服务地址默认 `http://127.0.0.1:8788`，可在 popup 的折叠设置里修改，保存到 `chrome.storage.local`；不能写死端口到收藏页链接（用同一 base）。打开软件：`chrome.tabs.create({url: base + '/#/following'})`。
- 页面识别（`shared/sites.js`）：hostname → platform；关注列表页判定：
  - pixiv：`/users/<uid>/following`；
  - bilibili：`space.bilibili.com/<uid>/relation/follow`；
  - twitter：`x.com/<handle>/following`（或 twitter.com）；
  - xiaohongshu：任意 `xiaohongshu.com` 页面允许采集当前已加载的 `/user/profile/<id>` 用户（用户需自己打开关注列表浮层）；提示说明；
  - weibo：`weibo.com/<uid>/follow` 或含 `/follow`；
  - artstation：`/<username>/following`；
  - mihuashi：任意 `mihuashi.com` 页面，采集当前已加载的 `/profiles/<id>` 用户（用户需打开关注列表；若页面无用户则提示 0 条）。
  Popup 顶部显示「当前页面：Pixiv · 关注列表」或「请先打开关注列表页」/「当前站点暂不支持」。
- 采集适配器：
  - **Pixiv（API 分页）**：当前用户 uid 从 `/users/<uid>/following` 取；`fetch('/ajax/user/<uid>/following?offset=<offset>&limit=24&rest=show&lang=zh', {credentials:'include'})`；`offset` 从 0 每次 +24；`body.users[]` → `{user_id:String(u.userId), handle:u.pixivId||"", name:u.userName, profile_url:'https://www.pixiv.net/users/'+u.userId, avatar_url:u.profileImageUrl||u.profileImageSmallUrl, bio:u.userComment||""}`；`error:true` 时返回错误 `body.message || '请确认已登录 Pixiv'`。每页 24。
  - **Bilibili（API 分页）**：uid 从 `space.bilibili.com/<uid>/relation/follow`；`fetch('https://api.bilibili.com/x/relation/followings?vmid=<uid>&pn=<page>&ps=20&order=desc&order_type=attention', {credentials:'include'})`；`code!==0` 返回错误（-101 未登录等）；`data.list[]` → `{user_id:String(m.mid), name:m.uname, profile_url:'https://space.bilibili.com/'+m.mid, avatar_url:m.face, bio:m.sign||""}`；`data.total` 判断末页。每页 20。
  - **Twitter/X（DOM）**：`[data-testid="UserCell"]`；从卡片查找用户主页链接（`a[href^="/"]`，单段 handle；排除 home/explore/search/notifications/i/settings 等保留词及 `/status/`）→ handle；`avatar_url` 取 `img[src*="profile_images"]` 的 `src`（或 img 内 profile 图）；`name` 取卡片文本首行/`[dir="ltr"]` 首 span，拿不到用 handle；`bio` 取 `[data-testid="UserDescription"]`。本页模式仅收集当前 DOM 已渲染卡片、不滚动；全部模式从顶部开始自动滚动（`window.scrollTo`/`scrollBy`）并持续收集可见卡片，直到连续 3 次滚动无新增或到底，上限 3000；进度回报。每轮等待 ~1.2s。
  - **Xiaohongshu（DOM）**：从当前已加载 DOM 收集 `a[href*="/user/profile/<id>"]` 中的用户卡片（排除当前登录用户/当前主页 uid）；`user_id=id`、`name` 取卡片用户名文本（找不到用 `img.alt` 或 id）、`profile_url=https://www.xiaohongshu.com/user/profile/<id>`、`avatar_url` 取卡片/祖先内 `img[src*="xhscdn"]`（或 http(s) img）；页面若在弹层内，仅取可见（`offsetParent!==null`）的链接；本页模式收集当前可见；全部模式滚动弹层/页面收集，上限 2000。
  - **Weibo（DOM）**：收集可见 `a[href*="weibo.com/u/<uid>"]`（仅数字 uid；排除当前 owner uid）；卡片 `li`/容器内 `img[src*="sinaimg"]` → avatar_url；name 取链接文本或 `img.alt`；profile_url 规范 `https://weibo.com/u/<uid>`；本页/全部同 DOM 逻辑。
  - **ArtStation（DOM）**：在 `/following` 页收集可见站内单段用户链接 `a[href^="/"]`（用户名 `[A-Za-z0-9_.-]+`，排除保留路由与当前 owner）；头像取卡片内 `img[src*="artstation"]`/http(s) img；name 取链接文本或 alt；profile_url `https://www.artstation.com/<username>`；本页/全部同 DOM 逻辑。
  - **Mihuashi（DOM）**：收集可见 `a[href*="/profiles/<id>"]`（id 数字或短字符；排除当前 owner）；profile_url `https://www.mihuashi.com/profiles/<id>?role=painter`；name/avatar 同卡片；本页/全部同 DOM 逻辑。
  - 通用 DOM 滚动：`获取全部` 自动滚到列表底部并等待新节点；对虚拟列表（X）边滚边收集；「获取本页」不滚动，只取当前已渲染/可见。API 平台「本页」是取下一个未取页面（`page/offset` 游标保存在 content script 内存/sessionStorage，按 owner 区分；到末页后提示）；「全部」从第 1 页/offset 0 完整拉取并重置游标。全部完成后游标复位或标记已完成，并提示。
  - 任何平台 0 条时返回 `{ok:true, entries:[], note:'...'}` 让 popup 显示原因；API 失败/未登录时返回 `{ok:false, error:'...'}`；部分失败可返回已收集 + `partial:true` + `note`（后台仍尝试同步已收集条目）。
  - 同步 payload：`{platform, mode, page_url: tab.url, owner:{...}, entries, note, partial}`；服务端会忽略未知字段。采集后 popup 显示服务端返回 message 并给「打开关注列表」按钮；`lastRun` 包含 `{ok, platform, platform_label, mode, count, partial, note, server_message, error, at}`。
- Popup UI（中文，深色与金色点缀，匹配软件）：标题「画师收集器 · 关注采集」；状态「当前页面」；服务连接状态；两个主按钮 **获取本页**（次按钮）与 **获取全部**（主按钮）；进度文本/进度条（如「正在读取第 2 页… 已采集 48 位」）；结果卡片（新增/更新/共多少；错误提示）；按钮「打开软件 · 关注列表」；折叠「连接设置」（本地地址）；说明文字（登录态、当前关注页、本页与全部区别）。按钮运行中禁用，可重复运行；popup 关闭后任务可继续由后台完成。
- 图标生成脚本 `tools/make_extension_icons.py`（用 Pillow 生成风格化 16/32/48/128 PNG）；`tools/pack_extension.py` 生成 `dist/画师收集器-关注采集插件.zip`（zip 内顶层为 manifest.json 等，便于「加载已解压」或分发）。
- 测试：至少用 Playwright/Chromium 注入 `shared/sites.js + content/collector.js` 到静态 fixture 页面，验证各 DOM 适配器（本页/全部）、Pixiv/Bili mock fetch 分页（stub 页面接口）、popup 静态/交互（可不连真服务），并检查 manifest JSON 有效、无远程脚本。把脚本放 `tools/test_extension_adapters.py`，运行结果写入最终报告。若本机 Chrome/Edge 可加载扩展，尽量做一次真实扩展加载冒烟（可选）。

## 5. 软件前端（app/static）

新增独立 `app/static/following.css` 与 `app/static/following.js`，尽量少改 `app.js`（只加：图标/NAV/路由/渲染入口/头像封面/侧栏计数）。`index.html` 在 `app.js` 之后、`crawler-viewer.js` 之前/后按现有脚本顺序加载（确认 `FollowingUI` 在路由渲染前可用；用普通 script 非 module，避免 file:///CSP 问题）。
- 路由 `#/following`，侧栏项「关注列表」，位置在「画师档案」之后；右侧角标显示未入档数量（`new_count`；>0 显示，0 隐藏；拉取 `/api/following` 失败不阻断）。`renderRoute`/`ROUTE_META`/`renderSidebar` 等按现有方式接入；页面标题「关注列表」。
- 页面结构：
  - 页头：标题「关注列表」、副标题「由 Chrome 插件从各平台关注页采集 · 手动挑选并更新预览图」、统计 chips（待入档 new_count / 已入档 archived_count / 共 total / 平台筛选）。顶部按钮：`刷新列表`（重新 GET）、`全部加入档案`（仅头像；new_count>0 时可用；调用 import，分批/一次≤80；结果刷新）、`更新全部预览图`（对已入档/全部且 `preview_supported` 的条目分批 refresh；显示进度与取消；XHS 除外；需避免重复点击）。
  - 空状态：说明先在 Chrome 安装插件、打开关注列表页点「获取本页/获取全部」；提供「安装说明」提示（列出 `extension/` 路径与步骤）与刷新按钮。
  - 列表：每行/卡片（响应式；移动端 390px 不横向溢出）：头像（本地 `imgUrl(entry.avatar)` 或远程 `avatar_url`，onerror 替换首字母占位；不暴露异常）；名字；平台 badge；`@handle`/user id；简介（截断）；采集来源/时间/owner；状态 pill（未入档 / 已入档 / 已有 N 张预览 / 小红书仅头像）；操作：未入档时「加入档案」（次）与「更新预览图」（主，直接导入+更新；XHS 不显示/禁用并给 note）；已入档时「打开档案」（调现有打开抽屉方法，如 `loadArtistForDrawer`/`openArtist` 现有导出——查 app.js 可调用的全局/事件方式；最简用 `data-action="open-artist" data-id` 若委托已支持）+「更新预览图」（有预览时可显示「重新更新预览图」）；「移除记录」（调用 remove，不删档案/不弹确认可用 toast；移档请到画师档案里删）。预览错误 `preview_error` 显示在行内。
  - 操作进行中行内 spinner/禁用；结果 toast（成功/部分失败/错误原因）；完成后 `refreshCatalog`（现有逻辑：重新获取 `/api/artists` 并重渲染）以及刷新 following 列表/侧栏计数。若现有 `refreshCatalog` 不方便，调用其现有函数名并确保主页/档案显示新头像与新预览。预览更新可能耗时，前端串行分批 4 条/批；每批一个 POST `/api/following/refresh`；批间检查取消标志；实时显示「正在更新 2/5…」；结束后刷新。
  - 支持 `?platform=pixiv` 或页内筛选 chips（全部/各平台计数）；按 `new` / 全部 过滤可选；不做过度复杂。
- 头像封面：
  - `artistCardHTML`（画师档案页卡片）：有头像且无预览 → 现有全幅头像；有头像且有预览 → cover-grid 第一格放 `.cover-cell.cover-avatar-cell` 头像图（带小「作者」徽标或细金环，alt 可为空/名字），其余取 `works.slice(0,5)`；这样 6 格封面含 1 头像 + ≤5 作品；无头像保持原逻辑。CSS 要保证第一格头像仍占原首格布局（2 行高主位），移动端/全部封面不破版。
  - 首页精选 `hm-artist-card` 已有头部头像；首页 hero 三张拼贴的 `.hm-polaroid-cap` 在作者名前加小圆头像（从 catalog 按 artistId 找，找不到不显示）并可点击进入档案（若在 `<a>` 内嵌套交互需避免嵌套 a/button，保持简单 `span` 头像即可）；保证不破版。可同时为首页 hero 标题下说明加一句头像来源。首页 hero 的 polaroid 如果无头像则保持原样。
  - 设置页新增「Chrome 关注采集插件」卡片：步骤 1 打开 `chrome://extensions` 开发者模式；2「加载已解压的扩展程序」选 `G:\画师收集器\extension`（路径从当前环境无法由前端获取，用固定显示；另提供复制路径按钮，复制 `G:\画师收集器\extension`）；3 登录各站点打开关注列表页，点插件「获取本页/获取全部」；4 回到本页关注列表手动更新预览图。按钮：「复制扩展路径」（`copyTextValue` 可复用）、「打开关注列表」；说明支持平台与小红书限制。样式与其他设置卡一致。
  - 所有新增可见文案中文；不破坏现有 161 项验收的 DOM/行为（原画廊/爬虫/灯箱/设置/移动端）。新页面移动端 390×844 需验证无横向滚动、按钮可点、字号可读；桌面 1440 截图。

## 6. 验收脚本与文档
- `tools/verify_following.py`：隔离副本 + 独立端口（建议 8797）启动服务，覆盖：
  - collect：单页/全部 mode、去重、新增/更新计数、非法条目跳过、平台校验、inbox 持久化；
  - import：建档（头像下载 mock 或本地公共图/隔离 fixture）、重复 exists、镜像与 curate 重建保留、已入档匹配（用现有 27 位档案中的 pixiv 用户或已有 profile URL）；
  - refresh：mock/真实可控的预览更新（至少 pixiv/artstation/bilibili 走真实或 monkeypatch；小红书 skipped；失败保留旧数据）；为避免外部网络依赖，可用隔离 server 的测试注入或直接 monkeypatch 模块函数（推荐在隔离进程中通过模块函数或本地 HTTP fixture）；Lead 会做真实网络冒烟；
  - inbox view 动态字段、remove 不删档案、并发/错误处理；
  - 前端：Playwright 打开 `/#/following`，验证空态、注入 collect 数据后列表、批量/单条按钮、mock refresh 响应、卡片头像封面含头像格、首页 polaroid 头像、设置页插件卡、移动端 390×844 无横向溢出；截图存 `app/screenshots/following/`；`tools/final_verify.py` 的旧 161 项仍应 PASS（如新增的 check_data 规则要求，适度更新 `final_verify.py`，不弱化既有断言；若修改了 README/docs 行号或计数，更新断言）。
  - 真实服务 8788 与真实数据 **不要**在自动验收中写入；最终由 Lead 在隔离环境和对真实只读检查后交付。
- 文档：更新 `README.md`（新增「Chrome 关注采集插件」「关注列表」「手动更新预览图」「头像封面」章节与安装步骤、数据文件 `data/following_inbox.json`、新 API 简述、平台支持表；保持核心既有内容）；`extension/README.md` 详细安装/使用/排障；`docs/following-extension-spec.md` 为内部契约（可补实现备注）。README 末尾保留架构说明；不要覆盖掉既有 8 站爬虫/查看器等内容。
- 最终交付物：扩展文件夹 + zip、运行中的软件（最终 Lead 重启）、截图、验证报告、更新后的 README。

## 7. 平台滑块/测试注意
- 不要为了测试登录真实社交网站；DOM fixture 或公开 JSON 即可。Pixiv 头像下载可使用现有 raw 中的 `https://i.pximg.net/...`，但需 Referer；测试头像下载用隔离本地数据或公共图片 URL，不要改动真实数据。
- 验收不能要求用户先安装插件才能通过原有 161 项；新页面空态必须友好。
- 若扩展与后端接口/字段有差异，以本契约为准；发现契约不合理请立即在 Team 消息中告知 Lead 并同步给受影响 Agent，不要各自静默改动字段。

