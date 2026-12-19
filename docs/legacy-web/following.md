# 关注采集插件与「关注列表」使用手册

> 适用于 2026-12-18 新增的 Chrome 关注采集插件（`extension/`）与软件内「关注列表」页（`#/following`）；已按 **2026-12-19** 的新界面（作者头像移到姓名区、三栏大详情—代表作在左栏下方/中列爬虫作品、移除旧作品画廊）与新增的**刷新抓取失败重试**、**登录 Cookie / 登录获取 Cookie**、**插画师二级分类/DSH 自动分类** 更新。数据数字均为时间点观察，实时以页面/API 为准。
> 技术契约见 [following-extension-spec.md](../following-extension-spec.md)，关注功能的旧隔离验收见 [following-verification.md](following-verification.md)，本轮新界面/新需求验收见 [new-requirements-verification.md](new-requirements-verification.md)。
>
> **交付校准（最终 07:24–07:25 只读；用户仍在操作，数字动态）**：真实 8788（PID 36060）上用户已完成软件内登录，`data/crawler_auth.json` 真实存在（Pixiv updated 06:44:42、Twitter 06:46:06，Weibo 未配置；`/api/crawler-auth/login` 终态 success/twitter，设置页显示 Pixiv/Twitter“已配置”；`safe_mode=false`）。**DSH 真实进展（07:25 只读）**：首次全量 run `20261219-064517-a6ea58` runner done（218 位快照：processed 217、written 195、保留未分类 22、failed 0、skipped/conflict 1=`pixiv_22334948` 可乐米mi），但期间用户批量导入并发写入以旧快照整文件覆盖了 10 位写回，07:16 当时持久 `classified_by=dsh` 仅 **185** 位；**随后用户 07:19–07:20 用 `ids` 重跑 `20261219-071915-8bbf85`：10/10 written，10 位全部找回**（均插画师+dsh+sub_tags）。首次 `missing_subtags` 补标 `20261219-071202-7f3385` 于 07:12 启动 39 秒后被取消（processed 0/written 0）；**用户 07:20:51 重跑 `20261219-072051-a06298`：done，15/15 written、failed 0（07:24:06 完成）**。**07:24–07:25 最终只读：在册 461 位 / 未分类 251 / 插画师 210（with_subtags 210）/ `missing_subtags` 0；`/api/classify/status` 为 done（run a06298）；`/api/stats` 461 位 / 1734 件；`/api/following` 679（new 219、archived 460、failed 153，updated 07:24:58）；爬虫 1 位 / 154 件；Eagle 859 夹 / linked 2；`.bak-dsh-*` 26 份**。即 **首次全量曾被并发覆盖 10 位（历史缺陷），但已由用户重跑找回；首次补标被取消也已重跑成功；当前不是“丢失/未完成/185”状态**；详见 README §10 与 [new-requirements-verification.md](new-requirements-verification.md) §5.1。**R18 实际受限抓取仍未离线验证，扩展真实关注页采集未冒烟**；用户仍在操作，数字可再变，实时以 API/页面为准。

这套功能解决的是：**你已经在 Chrome 里登录了各个网站并关注了一批画师，想把关注列表带进画师收集器，再自己挑选谁进档案、谁更新预览图**。

- 插件只做一件事：在你**主动打开的关注列表页**里，读取当前登录态可见/可接口分页的关注用户，把「用户条目」同步到本机软件（默认 `http://127.0.0.1:8788`）。
- 插件**不会**自动创建档案、不会抓作品、不会写 Eagle、不会替你点任何按钮。
- 是否加入档案、是否抓 6 张预览图，全部由你在软件「关注列表」里**手动点**。
- **采集插件本身**不使用账号密码、不读取/导出 Cookie；插件只借用你 Chrome 当前登录态读取页面，数据只发往本机回环地址。
- 软件自身另有可选的「登录 Cookie」设置与「登录获取 Cookie」窗口（见 §7.1）：登录态只保存在本机 `data/crawler_auth.json`，用于受限作品抓取/关注预览；不保存在插件里、不上传第三方。不填写 Cookie 也可以正常使用公开范围的功能。

---

## 1. 准备工作

1. 软件已启动：双击 `画师收集器.exe`（或兼容入口 `画师收集器.vbs` / `start.ps1`），浏览器能打开 <http://127.0.0.1:8788/>（后台服务默认端口 `8788`）。`画师收集器.exe --check` 可只读检查运行环境与后端健康。
2. 使用 **Chrome**（或 Chromium 内核、支持 Manifest V3 的 Edge 等）并登录你要采集的站点。
3. 本仓库自带扩展目录 `G:\画师收集器\extension`；分发包为 `dist\画师收集器-关注采集插件.zip`（解压后得到一个含 `manifest.json` 的文件夹；也可以直接选解压目录加载）。

> 扩展目录里的 `extension/README.md` 是插件自身的安装/权限/排障说明；本手册侧重从插件到软件内的完整流程。

---

## 2. 安装 Chrome 插件

1. 在 Chrome 地址栏打开 `chrome://extensions`，打开右上角 **开发者模式**。
2. 点 **加载已解压的扩展程序**，选择文件夹 `G:\画师收集器\extension`（必须是包含 `manifest.json` 的那一层）。
   - 如果使用 zip：先把 `dist\画师收集器-关注采集插件.zip` 解压到任意固定目录，再选那个目录。
   - 仓库路径换了机器就选你机器上实际的 `extension` 目录；软件「设置 → Chrome 关注采集插件」卡里也显示了当前仓库路径并提供「复制扩展路径」。
3. 建议点扩展图标旁的图钉，把「画师收集器 · 关注采集」固定到工具栏。
4. 点扩展图标打开弹窗：
   - 顶部显示「当前页面」：例如「Pixiv · 关注列表」；不在关注页时提示「请先打开关注列表页」；非支持站点提示「当前站点暂不支持」。
   - 显示本机服务连接状态（在线/离线）。默认连接 `http://127.0.0.1:8788`。
   - 如果软件不在默认端口：展开弹窗里的 **连接设置**，填写本地服务地址（例如 `http://127.0.0.1:8790`）并保存。端口改了以后，「打开软件 · 关注列表」也会用同一地址。
   - 弹窗底部有 **获取本页**（次按钮）与 **获取全部**（主按钮）；运行中按钮会禁用，并显示进度（如「正在读取第 2 页… 已采集 48 位」）。
   - 结果卡显示服务端返回的新增/更新/总数；按钮 **打开软件 · 关注列表** 会直接打开 `地址/#/following`。
5. 更新插件代码后，在 `chrome://extensions` 里点该扩展的 **重新加载**，并刷新已打开的站点标签页。

> 关闭弹窗不会中断后台任务；后台 Service Worker 会继续采集、同步，并在 `chrome.storage.local` 保存 `lastRun`，重新打开弹窗能恢复上次结果。

---

## 3. 在 Chrome 里打开关注列表页

在已登录对应站点的 Chrome 标签页中，打开**你自己的关注列表页**，等列表加载出来后，点插件里的 **获取本页** 或 **获取全部**。

| 平台 | 平台 key | 需要在 Chrome 打开的页面 | 采集方式 |
| --- | --- | --- | --- |
| Pixiv | `pixiv` | `https://www.pixiv.net/users/<你的uid>/following` | 接口分页（当前登录态关注接口 `/ajax/user/<uid>/following`，`offset` 翻页）；接口失败回退当前 DOM 页；已修复跨页与「获取全部」分页 |
| Twitter/X | `twitter` | `https://x.com/<你的handle>/following`（`twitter.com` 亦可） | 当前 DOM 卡片；「全部」自动滚动 |
| Bilibili | `bilibili` | `https://space.bilibili.com/<你的uid>/relation/follow` | 接口分页，每页 20 位 |
| 小红书 | `xiaohongshu` | 任意 `xiaohongshu.com` 页面，点开关注列表浮层 | 当前已加载 DOM 中的用户卡片 |
| 微博 | `weibo` | `https://weibo.com/<你的uid>/follow`（或含 `/follow` 的页面） | 当前可见 DOM |
| ArtStation | `artstation` | `https://www.artstation.com/<你的用户名>/following` | 当前可见 DOM |
| 米画师 | `mihuashi` | 任意 `mihuashi.com` 页面，点开关注列表 | 当前已加载 DOM 中的画师卡片 |

说明：

- **Gelbooru 没有关注列表**，不在采集平台中；需要 Gelbooru 画师请继续用原来的「导入/爬虫/档案」流程。
- 小红书、米画师是「浮层/已加载 DOM」采集：你需要先**手动点开关注列表浮层**并让画师卡片显示出来。小红书只会采集当前已登录用户之外、当前已加载的 `/user/profile/<id>` 用户。
- Pixiv / Bilibili 走页面自己的登录态接口分页；Pixiv 「获取本页」每次取下一未取页面，「获取全部」从第 1 页（offset 0）逐页取到末页。若页面提示未登录，请先在 Chrome 登录并刷新关注页。接口返回未登录、限流或错误时，弹窗会显示错误原因，不会静默成功；Pixiv 接口异常时会回退读取当前页 DOM（只能得到当前页，不等同于全部）。
- Twitter/X、微博、ArtStation、小红书、米画师依赖页面结构；平台改版后适配器可能需要更新（见「排障」）。
- 采集只在**你打开的关注列表页**发生，不会去别的标签页翻关注，也不会抓作品。

---

## 4. 「获取本页」与「获取全部」的区别

| 按钮 | 行为 | 适用 |
| --- | --- | --- |
| **获取本页** | 只采集**当前已渲染/可用的一页**，不自动滚动。Pixiv / Bilibili 这类接口分页平台：每次点「获取本页」取**下一个未取页面**（页面游标按当前登录用户分别记住），取完末页后再点会提示已到末页。Pixiv 修复后每页使用关注接口返回的真实用户列表并带 offset；接口失败时回退当前 DOM（仅当前页）。 | 想边看边挑、或只想要前几十位关注 |
| **获取全部** | 把当前账号关注列表**从头完整采集**：接口平台从第 1 页/offset 0 开始逐页翻到末页（Pixiv 按接口 `next`/offset 增量推进，已修复第二页起遗漏/重复问题）；DOM 平台从顶部自动滚动，边滚边收集，直到连续 3 次滚动没有新增或到底。完成后游标复位/标记已完成并提示。 | 想把全部关注一次性同步进软件收件箱 |

- 同一批关注可以反复采集：服务端按规范画师 id 去重。重复采集只更新展示字段与采集时间，**不会**重复新增，也**不会**自动改变你已经建好的档案。
- 一次采集的条目数有上限：单次同步最多 5000 条，DOM「全部」模式滚动上限约 3000（Twitter/X）/ 2000（小红书）；极端大列表可能采不全，可分批「获取本页」。
- 本页/全部采集结束后，弹窗会显示类似「已同步 24 位关注：新增 20 位，更新 4 位；关注列表共 128 位。」的消息。`关注列表共 N 位` 是收件箱全平台总数。
- 零条不会报错：弹窗会显示原因提示（如「当前页面没有发现可采集的用户」）；部分失败会保留已采集的条目并标注 partial。

---

## 5. 在软件里进入「关注列表」

- 方式一：弹窗里点 **打开软件 · 关注列表**。
- 方式二：在软件顶部横向导航点 **关注列表**（在「画师档案」之后；右侧角标数字是**尚未加入档案**的条目数，为 0 时隐藏；窄屏下导航可横向滑动）。也可在「设置 → Chrome 关注采集插件」卡点「打开关注列表」。
- 方式三：直接打开 `http://127.0.0.1:8788/#/following`。
- **数据是动态的**：05:31 历史为收件箱 215 条全部已入档；06:33 只读为 **679 条**（全部 Pixiv；`imported_at` 234、`preview_error` 25），06:34 Lead 观察未入档约 448 条（`new_count`）。所以页面行数、角标（未入档计数）、“全部加入档案/更新全部/刷新抓取失败”是否显示都以实时 `/api/following` 为准，不要假设固定数字。

页面内容：

- 页头：标题「关注列表」、副标题「由 Chrome 插件从各平台关注页采集 · 手动挑选并更新预览图」。
- 统计 chips：待入档 `new_count` / 已入档 `archived_count` / 共 `total` / 各平台计数；点击平台 chip 可按平台筛选（也支持 `#/following?platform=pixiv`）。
- 顶部按钮：**刷新列表**（重新读收件箱）、**全部加入档案**（只下载头像，不抓作品）、**更新全部预览图**（对所有已入档/可更新预览且平台支持的条目分批更新，可取消；小红书自动排除并提示）；当 `failed_count>0` 时额外显示 **刷新抓取失败 N**（`following-refresh-failed`，只重试上次抓取失败、`preview_error` 非空的条目；无失败时按钮隐藏/禁用；XHS 恒不失败）。行内失败项另有「重试抓取」。
- 顶部进度区：批量更新/重试时显示进度、当前画师、成功/失败计数、取消按钮；失败重试进度带 `data-failed-only="true"`；完成 toast 汇总（如「失败抓取重试完成」/剩余失败数）。
- 每一行/卡片：头像、名字、平台 badge、`@handle` 或 user id、简介、采集来源/时间/采集人（owner）、状态（未入档 / 已入档 / 已有 N 张预览 / 小红书仅头像）、以及操作按钮。
- 列表为空时是友好空态：提示先安装 Chrome 插件、打开关注列表页点「获取本页/获取全部」，并给出安装步骤（扩展路径 `G:\画师收集器\extension`）与「刷新列表」按钮。没装插件也能正常打开这个页面。

---

## 6. 手动「加入档案」与「更新预览图」

### 6.1 加入档案（仅头像）

- 对未入档的条目点行内 **加入档案**，或点顶部 **全部加入档案**（会跳过已入档、小红书等不能更新预览的条目需要自己判断；小红书也可以加入档案，仅头像）。
- 行为：下载该条目的头像到 `data/images/imported/<artist_id>/avatar.<ext>`，并创建一份**无预览**的 `url_import` 风格画师档案：
  - `id` 就是规范画师 id（如 `pixiv_12345`、`twitter_handle`、`xhs_<id>`、`artstation_<name>` 等），与现有档案 id 规则一致，避免重复建档；
  - 平台、主页、简介（如有）、头像、`source: "url_import"`、`raw_import.following: true`、关注顺序 `following_order: 9000+i` 等；
  - 写入 `data/curated/artists.json`（先 `.bak` 备份 + 原子写）并同步 `data/imported/artists.json` 镜像，避免 `tools/curate.py` 重建时丢失。
- **不抓任何作品预览、不写 Eagle、不建 Eagle 文件夹**，所以刚加入的档案在当前阶段**没有代表作预览**（显示为仅有头像的档案）。这是预期行为，不是缺图。
- 若该画师档案已存在（按 id 或规范主页匹配）：不会重复建档，直接返回「已在画师档案中」；如果原档案没有头像而本次能下载成功，会顺带补上头像（不覆盖已有头像）。
- 头像下载失败（防盗链、超时、图片不合法、私网/非法 URL 等）**不会阻断建档**：档案仍创建成功，`avatar` 为空并返回 warning；之后可以再补或手动编辑。
- 安全限制：头像 URL 只接受 `http/https`，拒绝 localhost/内网地址，限制 ≤15MB，校验图片魔数/Content-Type，按平台带 Referer（Pixiv 带 `https://www.pixiv.net/`），超时 (8, 20) 秒，不跟随重定向到私网。

### 6.2.1 「刷新抓取失败」只重试失败项（2026-12-19 新增）

- 触发：某行上次更新预览失败（例如网络错误、平台限流/登录过期、接口改版），行内显示 `preview_error`；`GET /api/following` 的顶层 `failed_count` 与 `platforms[].failed_count` 会计入该条目（XHS 不会计入），顶部就出现 **刷新抓取失败 N** 按钮。
- 点顶部按钮：前端调用 `POST /api/following/refresh {"failed":true}`（不需要传 ids），只重试所有失败项，分批（每批 4 条）并显示专用进度；不碰没失败过的条目。
- 点行内「重试抓取」：只重试该条（`POST /api/following/refresh {"ids":[id]}`）。
- 结果：成功的条目清空 `preview_error`、更新预览与 `failed_count`；失败的保留旧档案/旧预览字节与 `preview_error`，仍会再次计入 `failed_count`，可继续点按钮重试。全部都恢复后按钮消失；没有任何失败项时后端返回 `200 {ok:true,selected:0,mode:"failed",...}` 且不触发抓取（不是 400）。`{ids:[]}` 仍按非法请求 400 处理。
- 若所有失败项都已不在收件箱/已入档变化，`selected` 会按实时列表计算；响应带 `mode:"failed"|"ids"` 与 `selected` 便于核对。

### 6.2 更新预览图（手动）

- 对未入档条目点 **更新预览图**：后端会**先自动建档（含头像下载）再抓预览**，结果状态为 `imported_updated`；无需先点「加入档案」。
- 对已入档条目点 **更新预览图** / **重新更新预览图**：只刷新预览（必要时补头像），不改你的其他档案数据。
- 更新预览会**真实访问对应平台**拉取该画师最近作品，可能需要数秒到 10–60 秒/人（微博、米画师等带浏览器的来源更慢）。按钮会进入行内 spinner/禁用，页面显示进度；请不要重复点击。
- 每次最多更新 6 张预览（`representative_works` 取前 6）；新预览图保存到 `data/images/...`，写入 `preview_updated_at`、`raw_import.preview_updated_at`、`last_preview_update`，并同步 curated 与 imported 镜像。
- 更新所有平台的支持情况见下表。**小红书永远 skipped**（不抓作品，封面用采集头像）；其他平台失败时**保留原有预览**与原有档案字段，行内显示 `preview_error`，不会删掉你已有的图。
- 顶部 **更新全部预览图** 会按平台支持情况把所有可更新条目分批（每批最多 4 条）调用刷新接口，显示「正在更新 2/5…」，可取消；已取消/已完成的批不会回滚，页面结束后刷新列表、档案与导航角标计数。失败项可用上方「刷新抓取失败 N」只重试失败的，无需再全量跑。
- 更新预览只改 `representative_works` 以及可选的 `avatar`、`stats`、`bio`（非空时）、时间戳；不会修改你的 `name`、`main_tag`、`categories`、`custom_links`、`crawler_targets`、`crawler_works`、`eagle_folder_id` 等用户数据，也**不会触发 Eagle 同步**。旧预览文件名不同时旧图可能保留，`check_data.py` 只把未引用图当提示、不算错误。

### 6.3 平台支持表

| 平台 | 采集 | 加入档案（仅头像） | 更新预览图 | 预览来源 |
| --- | --- | --- | --- | --- |
| Pixiv | ✅ 接口分页 | ✅ | ✅ | `importers._fetch_pixiv`，最近 6 件 + 头像 |
| Twitter/X | ✅ DOM 滚动 | ✅ | ✅ | `importers._fetch_twitter`，最近 6 件 + 头像 |
| Bilibili | ✅ 接口分页 | ✅ | ✅ | `crawl_bilibili`，最新 6 个图文作品图 |
| 小红书 | ✅ DOM（已加载卡片） | ✅（仅头像） | ❌ **跳过**，不自动抓取作品；封面用采集头像 | — |
| 微博 | ✅ DOM | ✅ | ✅（较慢，带浏览器） | `crawl_weibo`，最新 6 个作品图 |
| ArtStation | ✅ DOM | ✅ | ✅ | `crawl_artstation`，最新 6 个封面 |
| 米画师 | ✅ DOM（需打开关注浮层） | ✅ | ✅（较慢，带浏览器） | `crawl_mihuashi`，最新 6 个作品图 |
| Gelbooru | ❌ 无关注列表 | — | — | — |

> 小红书为什么只导入头像/关注关系、不自动抓作品：沿用项目此前「避免账号异常」的约束，且自动访问笔记列表容易触发风控。你仍可以在关注列表里把它「加入档案」得到带头像的无预览档案；需要代表作时请在原站自行保存或走已有流程。请遵守平台条款与版权要求，低频、仅处理自己有权保存的内容。

### 6.4 移除记录、打开档案

- **移除记录**：只从 `data/following_inbox.json` 收件箱移除这条记录，**不删除**画师档案、图片或 Eagle 条目。想彻底删除画师请到「画师档案」里走原有删除流程（有二次确认）。
- **打开档案**：已入档条目会显示「打开档案」，点击打开对应画师的大详情抽屉（≥1300px 三栏，头像在姓名区）；可在抽屉里查看头像、代表作灯箱、爬虫作品大图查看器或继续爬虫/关联 Eagle 文件夹。
- 行内状态/失败原因：`preview_error` 会在行内显示，并出现行内「重试抓取」；toast 汇总成功/部分失败/错误原因（如网络失败、接口改版、未登录等）。
- 「刷新抓取失败」只重试 `preview_error` 非空且支持自动抓取的平台条目；不会把从未失败或已成功的条目重新抓取；不会因部分失败回滚已成功项。真实站点限流/登录过期可能让重试继续失败，此时可先解决登录/限流问题再重试。

---

## 7. 作者头像、三栏大详情与界面位置（2026-12-19 更新）

> 旧版曾把作者头像放在画师档案卡封面的第一格；**新要求已取消这种布局**。现在头像统一在「作者/姓名区」，封面只展示代表作。

1. **画师档案卡片**：作者头像在姓名行左侧（`.artist-name-row .artist-name-avatar > img[data-avatar]`，alt「<画师名> 的头像」）；头像从 `avatar` 字段/本地文件加载，失败时回退占位。头像/缺图数量动态：05:31 历史为 227 张卡中 224 张有头像字段、3 位无头像；06:33 为 243 位（真实），隔离验收按缺失文件名单动态统计。`check_data.py` 06:34 有 266 条待办警告（含头像待补/缺失、Eagle 待关联、预览待刷新；不是结构失败）。
2. **封面只放代表作**：`.cover-grid` 只由 `.cover-cell` 作品格组成（最多 6 张预览）；**不再有 `.cover-avatar-cell` / `.cover-avatar-img` / `.cover-grid.has-cover-avatar`**。无代表作时显示 `.cover-empty` 占位；其中若有头像还会显示小头像水印 `.cover-avatar`。05:31 历史为 21 位无作品（19 有头像、2 无头像）；实时数量随数据变化。刚「加入档案」还没更新预览时也走这个占位，属预期（不是缺图）。
3. **首页 hero**：三张精选代表作拍立得的作者姓名前仍有小圆头像 `.hm-hero .hm-pol-avatar-img`（位于 `.hm-polaroid-cap` 姓名区，本地 `/media/images/.../avatar.*`），不占作品格；首页「精选画师」卡头部头像不变。
4. **三栏大详情（最新布局）**：点击画师姓名打开大详情抽屉，≥1300px 视口三栏同一行（`[data-testid="drawer-col-left|center|right"]`，每栏 ≥300px、总宽 ≥1100px）。**左栏**：头部头像/姓名/bio → 资料与链接 → **爬虫作品列表 `#drawerCrawler`** → **代表作 `#drawerWorks`（移到左栏下方，位于爬虫区之下）**；**中栏**：爬虫作品大图区 `#drawerCrawlerWorks`；**右栏**：Eagle 关联、快捷操作、底部元信息。代表作点击打开灯箱；爬虫作品点击打开独立大图查看器（`.cview-dialog`）。更窄视口堆叠/单列，390×844 无横向溢出。
5. **设置页「Chrome 关注采集插件」卡**保留：4 步安装、**复制扩展路径**（`G:\画师收集器\extension`）、**打开关注列表**、平台支持与小红书限制说明；并新增 **登录 Cookie 卡**（见 §7.1）。
6. **插画师二级分类与 DSH 分类/补标**（2026-12-19 新增，详见 §7.2）：在「画师档案」左栏点「插画师」打开二级面板；DSH 自动分类只处理未分类，自动补标只处理缺二级分类的插画师，不自动全量运行，结果可人工改。
6. **爬虫列表的访问按钮**：列表每行只显示信息/打开大详情；真正的外部「访问」链接在详情抽屉的爬虫行（`a.crawler-row-visit`），会按平台将目标规范化为主页/作品页 URL（Pixiv 用户/作品、Twitter/X handle/status、Gelbooru tags、ArtStation、Bilibili、米画师、微博、小红书），仅生成 https 链接。

> 更新头像需要网络可达（Pixiv 头像需 Referer）；失败不影响档案/预览。旧头像文件保留时以档案 `avatar` 字段引用为准。旧封面头像格截图/旧验收断言仅作历史对照。

### 7.1 登录 Cookie 与「登录获取 Cookie」（2026-12-19 新增）

**用途**：部分作品/关注页只有登录后才可见（如 Pixiv R18、受限/私密作品，Twitter/X 敏感内容等）。登录 Cookie 仅保存在本机 `data/crawler_auth.json`，用于抓取/更新预览时请求目标站；不会写入插件、不上传第三方。**不填 Cookie 也能用公开内容**。

**当前界面（06:26 最新版）**：设置页「登录 Cookie」卡（`[data-testid="crawler-auth-card"]`）每个平台一行 `crawler-login-row-<pixiv|twitter|weibo>`：徽标 `crawler-auth-badge-<key>`（未配置 / 已配置 更新于 MM-DD HH:MM）、登录按钮 `crawler-login-btn-<key>`（Pixiv 未配置“登录获取 Cookie”、已配置“重新登录获取”；Twitter/微博未配置“登录获取”、已配置“重新登录”）、已配置时行内清除按钮 `crawler-login-clear-<key>`。**手动粘贴区已折叠**为 `<details data-testid="crawler-auth-advanced">` 默认收起；要手动粘贴先点 `crawler-auth-advanced-toggle` 展开，三个 password 输入 `crawler-auth-input-*` 才可见，粘贴后 `crawler-auth-save` 才可点。默认不显示密码输入是正常的，推荐直接用「登录获取 Cookie」。

**手动填写（折叠区）**：展开高级区 → Pixiv / Twitter / Weibo 对应输入粘贴已登录浏览器的 Cookie 字符串 → 点「保存 Cookie」；徽标由「未配置」变「已配置」（含更新时间），输入清空；「清除」移除该平台 Cookie。页面只显示状态与更新时间，不回显完整值；刷新后保留。隔离验收验证该卡写 `<data-dir>/crawler_auth.json` 的 `{platform: {cookie, updated_at}}`；`crawler_auth.json` 初始不存在，需你自行登录/保存。**交付时真实文件已存在**：用户已在软件设置页完成真实登录，Pixiv/Twitter 已配置（06:44:42 / 06:46:06，补充于 07:16 校准；不要读取/展示文件中的明文值）。

**登录获取 Cookie（推荐给不想手动复制的用户）**：
1. 先确认后台服务在运行，打开软件「设置 → 登录 Cookie（进阶）」。
2. 选平台（Pixiv / Twitter / 微博），点对应「登录获取 Cookie / 登录获取」按钮。服务会在**本机桌面弹出一个真实浏览器窗口**（优先系统 Edge，失败回退 Chromium）；页面弹出等待层 `crawler-login-layer`/`crawler-login-modal`，显示“已弹出浏览器窗口，请在窗口中登录并保持窗口打开”与提示 `crawler-login-tips`（4 条，其中第 3 条仅 Pixiv R18），可点 `crawler-login-cancel` 或卡片内联 `crawler-login-inline-cancel` 取消；前端每 1.5 秒轮询登录状态。
3. 在**弹出的浏览器窗口**中手动登录/完成 2FA、如遇验证码按页面提示；不要关闭窗口。**自动化不会替你输入账号或密码。**
4. 服务检测到登录态后保存该平台 Cookie 到本机 `data/crawler_auth.json`，设置页状态变成功/已配置（并刷新徽标）。可取消登录或等待超时；取消/超时/关闭窗口/启动失败/保存失败都不会写入 Cookie。若弹出失败（无可用浏览器），状态显示错误原因，不影响其他功能。
5. 登录成功后等待层变为完成态 `crawler-login-done`，徽标显示“已配置 更新于 …”，按钮变为“重新登录获取”；取消/失败/超时/关窗后等待层显示对应终态文案与“重新登录/关闭”按钮（`crawler-login-retry`/`crawler-login-close`，Esc/背景/`crawler-login-dismiss` 只隐藏弹层、不取消会话），这些情况不写 Cookie。登录完成后可点行内「清除」删除该平台 Cookie；Cookie 过期/被站点下线后需重新登录。
6. **旧后端/模块异常提示**：如果后台仍是旧进程，`GET /api/crawler-auth/login` 返回 404，卡片会显示 `crawler-login-unavailable`（含“重启软件后可用”），点登录不会弹等待层，只出现错误 toast；需重启到新版本后台。若登录模块不可用返回 503，卡片提示“模块不可用”并提供重试；已有登录会话运行时再点其它平台会提示忙碌（409），不会并发打开第二个窗口。

**检测口径**：Pixiv 需 `PHPSESSID` 且账号已登录（`login_ever=yes` 或用户信息接口确认）；Twitter/X 需 `auth_token`+`ct0`；微博需 `weibo.com` 域 `SUB`。Pixiv R18 还需在 Pixiv 账号设置中开启显示 R18；是否可见仍取决于账号权限与站点策略。

**安全与限制**：Cookie 相当于登录凭据，`crawler_auth.json` 是明文敏感文件，请勿分享/上传，不要放在同步盘；只在本机使用。设置页/状态接口只显示是否配置与更新时间，不回显/不写日志。**交付时真实应用内登录已由用户实操成功**（07:16 只读：`crawler_auth.json` 存在、3,256 B、mtime 06:46:06；Pixiv/Twitter 已配置；Weibo 未配置；`/api/crawler-auth/login` 状态 success/twitter、finished 06:46:06）；自动化仍只覆盖 API 状态机（模拟启动/取消/成功/失败/不泄漏）与设置页 UI 状态，不输入真实账号。**R18 实际受限抓取未离线验证**。登录窗口会占用桌面焦点，这是功能的预期交互。

---

### 7.2 插画师二级分类与 DSH 自动分类 / 自动补标（2026-12-19 新增）

- **位置**：软件顶部「画师档案」→ 左栏主标签点 **插画师** → 展开 `#artistSubpanel` 二级面板（`subcats.js`/`subcats.css`）；卡片与抽屉显示 `sub_tags` 标签；抽屉编辑状态可多选/输入自定义标签并点保存（`PATCH {sub_tags}`，保留 `style_tags`）。再点「插画师」收起，切到其它主标签自动收起。
- **规则**：`sub_tags` 仅对主标签“插画师”适用；规范化：最多 10 个、每条 ≤16 字，内置 21 项（内容题材 11 + 画风 10）+ 自定义，按内置规范名去重。多选二级细分按 OR 过滤；清除细分恢复该主标签全部。
- **DSH 自动分类**（`#avDshClassifyBtn`，文案“用 DSH 自动分类未分类画师（N）”）：仅处理主标签为“未分类”的画师；结果写分类/次分类；**不会自动全量跑**，需要你点击；运行中每 1.8 秒轮询状态、可取消，刷新页面可恢复进度；完成后刷新档案/分类计数。
- **DSH 自动补标**（`#avDshClassifyMissingBtn`，仅当 `GET /api/categories.missing_subtags > 0` 时显示；`missing_subtags` = 主标签“插画师”且无 `sub_tags` 的候选数，不受未分类是否清零影响）：只给缺二级分类的插画师补 `sub_tags` 等标注，**不改 main_tag/主分类**；与自动分类共用状态机/取消。按钮的 `title` 说明仅写 `sub_tags`，不修改主标签。真实 06:34 左右该数为 14（动态，以实时 API 为准）。
- **人工修改**：自动分类/补标结果可随时在抽屉编辑里改（显式保存），或清除/重选细分；不会强制锁死。自动分类的耗时与模型消耗由本机 DSH 运行决定，长目录可能数分钟，请勿重复触发；运行中再次触发会被后端拒绝（409）。
- **接口**：`GET /api/categories`（顶层含 `missing_subtags`、`no_subtags`、`unclassified`、`classified`、`with_subtags`、`main_*`、`total_artists` 等；`no_subtags` 是全部 curated 中无 `sub_tags` 数=total-with_subtags，`missing_subtags` 仅插画师口径）；`POST /api/classify/run {mode:"unclassified"|"missing_subtags"|"ids", ids?, limit?}`、`GET /api/classify/status`、`POST /api/classify/cancel`。非法 mode→400 `invalid_mode`；`mode:"ids"` 空 ids→400 `invalid_ids`；运行中再次启动→409；DSH 未配置/不可用会返回中文错误（不崩服务）。Lead 06:42 已把真实 8788 切换为新后端 PID 36060；06:43 只读实测 `GET /api/categories` 200（当时 total 243 / 未分类 218 / 插画师 14 / missing_subtags 14 / no_subtags 243 / with_subtags 0）；docs-qa 当时未触发真实 DSH。**用户随后在真实界面实际运行（06:45–07:24，只读复核）**：① 全量 `unclassified` run `20261219-064517-a6ea58` runner done（06:45:17→07:09:21，1443.4s；processed 217/218、written 195、保留未分类 22、failed 0、skipped/conflict 1=`pixiv_22334948` 可乐米mi 被并发改为插画师+crawler_targets 未覆盖）；但运行期间用户批量导入以旧快照整文件覆盖了 10 位写回，**07:16 当时持久 `classified_by=="dsh"` 仅 185 位**（218 = 185 + 10 丢失 + 22 保留 + 1 冲突），10 位曾退回未分类。② 用户 07:19:15→07:20:08 用 `mode:"ids"` run `20261219-071915-8bbf85` 重跑这 10 位：processed 10 / written 10 / failed 0 / skipped 0（53.1s）；07:25 只读逐 id 核对这 10 位均 `main_tag=插画师`、`classified_by=dsh`、有 `sub_tags`（已找回）。③ 首次补标 `20261219-071202-7f3385` 于 07:12:02 启动（total 15）、07:12:41 被取消（processed 0/written 0/failed 0）；用户 07:20:51→07:24:06 重跑 `20261219-072051-a06298`：state done、processed 15/15、written 15、failed 0、skipped 0（194.6s；results 15 位均 ok，含 xhs 1 位与可乐米mi）。**07:24–07:25 最终：total 461 / 未分类 251 / 插画师 210 / with_subtags 210 / missing_subtags 0；210 位均 dsh 且有 `sub_tags`（185+10 找回+15 补标）**。**并发限制/教训**：自动分类/补标与批量导入或其他写 `curated` 的操作同时进行时，后写者可能整文件覆盖前者导致丢写回（首次全量即发生 10 位丢失）；应先完成导入/抓取再点 DSH，运行中勿同时写 curated，有并发写入后需重跑检查。丢失的 10 位已重跑找回、补标已重跑成功；首次全量不能写成完美完成，但当前不应写成“丢失/未完成”。完整详情、证据与 10 个 id 见 README §10、[new-requirements-verification.md](new-requirements-verification.md) §5.1。
- **自动化**：`tools/verify_new_requirements.py` 的 `backend-classify-smoke`（API 接线/校验/409/idempotent 等，不启动真实 DSH）+ `ui-desktop-subcats-dsh`（左栏面板/DSH 按钮/补标显示口径/空闲状态只读）+ 静态检查；`tools/test_subcategories.py` 547/0；`tools/test_dsh_classify.py` 16 tests OK；更完整 runner/取消/并发/补标深测见 subcat-qa 的 `tools/verify_subcats.py`、`app/screenshots/subcats/` 与其报告。**真实 DSH（用户实操，07:25 只读复核）**：首次全量 195 written、10 位被并发导入覆盖、07:16 时持久 185——为历史 partial 缺陷；用户 07:19–07:20 用 `ids` 重跑 10/10 找回，07:20:51–07:24:06 重跑补标 15/15 成功；**07:25 最终 461 位 / 未分类 251 / 插画师 210（均带 sub_tags）/ `missing_subtags` 0**。请用户自行点击并注意耗时/模型消耗（全量 218 位约 24 分钟）；**不要在批量导入/抓取期间同时跑 DSH**，完成导入后再点，避免并发覆盖；并发丢写回需重跑；DSH 可用性依本机安装配置。

---

## 8. 数据落在哪里

| 位置 | 内容 |
| --- | --- |
| `data/following_inbox.json` | 关注列表收件箱（服务端原子写）：条目按规范 id 去重，含平台、`user_id`/`handle`、`name`、`profile_url`、`avatar_url`、`bio`、`collected_at`、`source_page`、`owners`、`imported_at`、`preview_error`、`last_preview_update` 等；`updated_at`。 |
| `data/images/imported/<artist_id>/avatar.<ext>` | 导入/更新时下载到本地的作者头像（只接受图片且 ≥1KB、≤15MB）。 |
| `data/imported/artists.json` | 手动导入画师的镜像（含 following 导入的档案），`tools/curate.py` 重建时保留。 |
| `data/curated/artists.json`（+ `.bak`） | 画师档案主体；following 建档/更新预览会原子写入，旧内容备份为 `.bak`。 |
| `data/images/...` | 预览图（Pixiv/Twitter 保存在原 importer 目录，crawler 来源在 `images/crawler/<artist_id>/`）。 |
| `data/crawler_auth.json`（仅本机） | 可选登录 Cookie：`{platform: {cookie, updated_at}}`，仅 Pixiv/Twitter/Weibo；软件设置卡或「登录获取 Cookie」成功后写入；初始不存在；明文敏感，不在插件/日志中回显。登录窗口取消/超时/关窗/启动失败/保存失败均不写。 |
| `data/crawler_login_state.json` 等运行状态 | 登录窗口的当前状态（idle/starting/waiting/saving/cancelling/success/error/cancelled/timeout/closed）在进程内管理；不保存 Cookie 值到状态/响应/日志。 |
| `data/curated/artists.json` 的 `sub_tags` 等字段 | 二级分类/DSH 自动分类结果写入 `sub_tags`（规范化 ≤10 条、每条 ≤16 字）；自动补标只写标注字段不改主标签/分类；人工可改。 |
| `chrome.storage.local`（浏览器内） | 扩展设置（本地服务地址）、`lastRun` 上次采集结果、页面游标；不上传第三方。 |
| `data/settings.json` | `enabled=false`、`sync_eagle=false` 等既有设置；关注采集不会修改它们，也不触发定时同步。 |

- 模块：后端 `app/following.py`（收件箱/导入/刷新/失败重试/头像下载）、`app/crawler_auth.py`（Cookie 存储）、`app/crawler_login.py`（登录获取 Cookie 窗口）、`app/dsh_classify.py` + `app/server.py` 的 `/api/classify*`/`/api/categories`（二级分类/DSH），路由在 `/api/following*` 与 `/api/crawler-auth*`；前端 `app/static/following.js`、`following.css`、`subcats.js`、`subcats.css` 与 `app.js`/`index.html` 接入；插件在 `extension/`。
- 测试隔离：自动化验收永远用**临时副本 data 目录 + 独立端口**（如 8797），不写真实 `data/`，不碰真实 `8788` 服务，不触发真实 Eagle 写入。

---

## 9. 常见问题与排障

**Q1：弹窗提示「本机服务未连接 / 无法连接」？**
- 确认软件已启动（双击 `画师收集器.exe`，或兼容 `start.ps1` / `画师收集器.vbs`）；也可运行 `画师收集器.exe --check` 检查环境+后端健康，`http://127.0.0.1:8788/api/health` 应返回 `ok:true`。
- 若改过端口，展开弹窗 **连接设置** 改成本机实际地址（`http://127.0.0.1:<port>`）；端口只在本机回环生效，不要填局域网/公网地址。
- 公司代理/安全软件可能拦截 `127.0.0.1` 的 POST；先试着直接打开软件首页。

**Q2：顶部显示「请先打开关注列表页」或「当前站点暂不支持」？**
- 确认当前标签页的 URL 是上表对应的关注列表页（如 `pixiv.net/users/<uid>/following`、`x.com/<handle>/following`、`space.bilibili.com/<uid>/relation/follow`）。
- 小红书/米画师需先手动点开关注列表浮层，让用户卡片渲染出来，再点插件按钮。
- 若平台改版换了 URL，可先尝试手动滚到列表顶部/底部后重试；仍失败请记录 URL 与页面提示反馈。

**Q3：提示未登录 / 接口错误 / 只采到 0 条？**
- 先在 Chrome 里直接刷新关注页确认已登录且能看到关注列表。
- Pixiv/Bilibili 走你当前页面请求；登录过期、验证码、限流都会让接口返回错误，弹窗会显示原因。
- 关注列表本身为空、页面尚未加载完、或当前页是别的用户主页，都可能 0 条；等页面加载完或手动滚一下再试。
- 平台频繁请求可能触发风控，请降低频率，勿在自动化脚本中循环刷。

**Q4：「获取本页」和「获取全部」为什么结果不同？**
- 「获取本页」只取当前可见/当前一页且不滚动；Pixiv/Bilibili 再次点击是取**下一页**。想从头获取全部请点「获取全部」。游标按当前登录用户（owner）分别记录；到末页会提示。

**Q5：加入档案后，画师档案里为什么没有代表作/预览？**
- 「加入档案」按设计只下载头像、建无预览档案，不抓作品；刷新档案页后能看到带**姓名区头像**与封面占位（`.cover-empty`，有头像时带小头像水印）的档案卡；作者头像不再放封面第一格。要预览请回「关注列表」点该条目的 **更新预览图**（或顶部「更新全部预览图」）。

**Q6：更新预览图失败 / 长时间没反应？**
- 预览更新真实访问公开接口或带浏览器抓取，10–60 秒/人属正常；请等行内 spinner 结束、不要重复点。
- 失败时原有预览会保留，错误显示在行内 `preview_error` 与 toast；可稍后点顶部 **刷新抓取失败 N** 或行内「重试抓取」只重试失败项，或换网络/稍后再试。微博、米画师带浏览器更慢，ArtStation 受 Cloudflare 影响可能失败。
- 小红书不抓预览是**预期行为**（会显示 skipped 与说明），不是失败。

**Q7：画师头像没显示 / 显示首字母占位？**
- 未入档条目展示远程 `avatar_url`，可能因平台防盗链或链接过期显示占位；加入档案后由服务端尝试下载到本地（Pixiv 带 Referer）。下载失败不会阻断建档，只是 `avatar` 为空，可稍后在更新预览时补或手动编辑。
- 头像 URL 为私网/非图片/超大文件会被安全策略拒绝，这是预期。

**Q8：更新预览后首页/档案仍显示旧图？**
- 页面会自动刷新 catalog；若没刷新，点一下顶部「刷新列表」或浏览器刷新（F5）。仍不对请确认是否真的更新成功（toast/行内状态、`/api/artists` 返回）。

**Q9：如何移除关注记录？会删掉我的画师档案吗？**
- 行内 **移除记录** 只删收件箱条目；档案、图片、Eagle 都不受影响。要删除画师请去「画师档案」原有删除入口（有二次确认）。

**Q9.1：登录 Cookie / 登录获取 Cookie 怎么用？为什么没弹出窗口或显示失败？**
- 打开「设置 → 登录 Cookie（进阶）」，可手动粘贴并保存，或点「登录获取 Cookie」按提示在**本机弹出的浏览器窗口**中登录。自动化/文档不会替你输入账号。
- 若窗口没弹出：确认软件为最新版本并重启后台；系统可能拦截弹窗或 Edge 不可用（会回退 Chromium）；关闭窗口/取消/超时都会显示对应状态且不保存 Cookie。可重新点击再试。
- Cookie 只写本机 `data/crawler_auth.json`（初始不存在；交付时真实文件已存在，Pixiv/Twitter 已由用户登录保存，见 §7.1）；Pixiv 需已开启 R18 显示；Cookie 过期需重登；清除后回到未配置。若担心安全，用后可点「清除」。
- 真实应用内登录已由用户实操验证（Pixiv 06:44:42、Twitter 06:46:06 保存成功）；自动化不输入真实账号。**R18 实际抓取仍未离线验证**，需要你按需在真实桌面自行确认。

**Q10：如何更新/卸载插件、重置设置？**
- 更新：`chrome://extensions` → 该扩展 → 重新加载；随后刷新关注页。如果换了 `extension/` 位置，需要重新「加载已解压的扩展程序」。
- 重置设置：弹窗折叠区「连接设置」改回 `http://127.0.0.1:8788` 保存；或在 `chrome://extensions` 的扩展详情里清除站点数据/移除后重装。移除扩展不会删除软件里已采集的收件箱与档案。
- 更详细权限/隐私说明见 `extension/README.md`。

**Q11：自动化验收覆盖了什么，哪些必须我手动做？**
- 自动化测试覆盖：收件箱/去重/校验、导入（头像成功/失败、镜像与 curate 重建）、手动更新（用测试注入/本地 fixture 模拟外部抓取，含失败保留、小红书 skipped、自动建档）、前后端 UI 交互（1440×900 与 390×844 视口）、扩展适配器 fixture、`manifest.json`/zip 打包校验，以及在真实 Chromium 中加载未打包扩展的 smoke（本地 stub 站点与 stub 服务：popup/SW/本页采集/POST/持久化/打开软件；不连真实社交站点）。
- **未覆盖（需要用户/Lead 真实冒烟）**：真实社交账号登录态下的采集（Pixiv/Bilibili 接口、X/Twitter/微博/ArtStation/小红书/米画师 DOM 滚动与真实登录页）、真实平台预览更新（ArtStation/微博/米画师等 crawler 实际网络返回）、真实头像下载（含 Pixiv Referer）、以及扩展连接真实 8788 服务后写入真实 `data` 的完整链路；**真实「登录获取 Cookie」桌面窗口的完整登录→保存流程**（自动化只验证 API 状态机/UI mock 及 Edge live launch→cancel smoke，不输入账号）——**补充：交付时该流程已由用户真实登录完成并成功保存 Pixiv（06:44:42）/Twitter（06:46:06）Cookie，不再是未验证项；Weibo 未配置、R18 实际抓取仍未离线验证**；**真实 DSH 分类/补标**：用户 06:45–07:24 实际跑过——首次全量 runner done 但 10 位写回被并发导入覆盖（07:16 持久 185）；用户 07:19–07:20 `ids` 重跑 10/10 找回、07:20:51–07:24 补标重跑 15/15 成功（首次 07:12 补标曾取消无写入）；**07:25 最终 210 位插画师均有 sub_tags、missing_subtags 0**；并发覆盖缺陷是真实教训，建议先完成导入/抓取再点 DSH；**真实失败预览→重试恢复**（后端隔离 API 覆盖；UI 用 Lead 模拟探针与静态断言，不触发真实外网抓取；07:16:44 真实收件箱 `failed_count=179`，07:24:58 为 153，失败重试按钮可继续使用）。
- 详细命令、通过数、证据与未覆盖项见 [following-verification.md](following-verification.md)。

---

## 10. 相关文件

- `extension/`：Chrome MV3 扩展（`manifest.json`、`popup.*`、`background.js`、`shared/sites.js`、`content/collector.js`、`icons/`、`README.md`）。
- `dist/画师收集器-关注采集插件.zip`：由 `python -X utf8 tools\pack_extension.py` 生成的分发包。
- `app/following.py` / `app/static/following.js` / `app/static/following.css`：后端收件箱与手动导入/刷新、前端关注列表页。
- `tools/verify_following.py`：关注功能的独立隔离 E2E（后端 + Playwright 前端 + 截图；UI 断言为旧封面头像布局时代，当前新界面以 `tools/verify_new_requirements.py` 为准）。
- `tools/verify_new_requirements.py`：本轮新界面/新需求隔离验收（首页/灯箱/姓名区头像/三栏详情/访问按钮/Cookie 卡/Eagle 关联弹窗/扩展 popup/Pixiv 分页/原图与 safe_mode/launcher）；报告 `docs/new-requirements-verification.md`。
- `tools/test_following.py`：后端单元/集成测试（最新 933/0）；`tools/test_extension_adapters.py`：扩展适配器/fixture 测试（22/0/0）；`tools/test_crawler_login.py`（833/0）、`tools/test_subcategories.py`（547/0）、`tools/test_dsh_classify.py`（16 tests OK）、`tools/test_media_fixes.py`（54 OK）、`tools/test_eagle_link.py`（19 OK）。
- `app/screenshots/new-requirements-qa/`（1440/390 新界面与 DSH 面板截图）、`app/screenshots/subcats/`（subcat-qa DSH 深测）、`app/screenshots/following-docs/`（旧界面时代关注验收截图，保留对照）。
- 本手册 `docs/following.md`；契约 `docs/following-extension-spec.md`；验收报告 `docs/following-verification.md`。
