# 画师收集器 · 关注采集扩展（Chrome / Edge，Manifest V3，v1.2.0）

把你在七个平台的**关注列表**采集为统一的画师条目，并同步到本机的「画师收集器」软件。扩展只负责采集与发送：不保存账号密码、不直接写任何数据文件；同步落盘由本地软件完成。

**v1.2.0 新增 Chrome 登录态采集桥**：后台常驻为本地软件领取 X / Pixiv 作品采集任务，在已登录的 Chrome 内打开不可见的临时标签页、边滚边采集作品图片并回传；同时把本机 Chrome 中相关站点的登录 Cookie 同步给本机软件，用于其在受保护站点直连。Cookie **只在本机 Chrome 扩展与 `127.0.0.1` / `localhost` 软件之间传输**，不写扩展日志、不存入 `chrome.storage`、不发送到第三方。详见下文“Chrome 登录态采集桥（v1.2.0）”。

> **2026-12-20 01:30 实测补充**：v1.2.0 采集桥已在真实 Chrome（已登录 X / Pixiv）上跑通——X 关注预览 6 图、`@DMFSXQ` 完整 13 件、`@boridongja` 19 件；Pixiv 增量 154 件 / 0 下载（约 7 秒）。本轮针对真实页面补强了 X `/media` 网格选择器、Pixiv `since` 日期预过滤与增量跳过、请求硬超时（单次 50s / 总 250s）、`sign` 等新字段；并加入 `tools/test_browser_collect_fixture.py`（**18/18，276 断言**）。X 仅取网格里的**静态图片**，视频/GIF 跳过，多图推文目前只取首图；其他平台仍由本地软件用 Chrome 同步的 Cookie 直连（小红书不自动抓作品，Gelbooru 仍未接入）。采集失败会返回明确中文原因，不会静默改走匿名接口。
>
> **2026-12-20 19:05 空闲节能更新**：采集桥不再固定每 8 秒心跳、每 1.2 秒轮询。空闲时 **心跳 25 秒 / Cookie 刷新 3 分钟 / 轮询 1.5→3→6→8 秒退避**；有任务时立即领取（进行中 700ms）。弹窗顶部新增「**Chrome 登录态采集桥**」开关：关闭后停止心跳、轮询与 Cookie 同步并显示「已暂停」，重新打开立即恢复。`tools/test_bridge_idle.py` 真实 Chromium 扩展 + 本地 stub **13/0**（空闲 13 秒 1 次轮询、关闭 6 秒 0 请求、重开即恢复）。

> **2026-12-20 16:10 更新（Pixiv 全量分页）**：Pixiv 作品页是客户端分页，原先只滚动 DOM 只能取到第一页（48 件）。现在 `browser_collect.js` 先在已登录的 Pixiv 页面上下文请求 `/ajax/user/<uid>/profile/all` 取得全部基础作品 ID，再逐条读 `/ajax/illust/<id>` 与 `/pages`；接口失败时才回退 DOM 滚动。采集上限提高到 500；支持 `known_ids` 预过滤与 `since` 日期过滤（增量更新更快）。真实实测 Novelance 由 86 件补全为 107 件（67 个基础作品，含 2015–2016 旧作）；`tools/test_browser_collect_fixture.py` 更新为 **21/21（297 断言）**，`dist/` 的 1.2.0 zip 已按最新脚本重新打包。**已加载过扩展的用户请在 `chrome://extensions` 点一次重新加载**，否则仍运行旧脚本（只会抓第一页）。

## 1. 安装（Chrome / Edge 开发者模式）

1. 先启动本机的「画师收集器」软件（默认地址 `http://127.0.0.1:8788`，其 `/#/following` 是关注列表页）。使用 v1.2.0 采集桥时，软件必须也已更新到带 `/api/chrome-bridge/*` 路由的版本；旧版软件不会响应桥心跳，弹窗会显示“未连接”。
2. 在 Chrome 地址栏打开 `chrome://extensions`（Edge 为 `edge://extensions`），启用右上角 **开发者模式**。
3. 点击 **加载已解压的扩展程序**，选择本目录：`G:\画师收集器\extension`（文件夹里应直接看到 `manifest.json`）。
4. 将「画师收集器 · 关注采集」固定到工具栏，点击图标打开弹窗。
5. 首次使用可在弹窗底部「本地服务地址」确认地址，点「保存并测试连接」；状态应显示「服务已连接」。默认 `http://127.0.0.1:8788`，只允许本机回环地址（`127.0.0.1` / `localhost`，含自定义端口），不会向外部主机发送关注数据。

> 也可以把 `dist/画师收集器-关注采集插件.zip`（或同字节 ASCII 副本 `dist/artist-collector-extension-1.2.0.zip`）解压到一个固定文件夹，再用「加载已解压的扩展程序」选择解压后的文件夹。zip 顶层即 `manifest.json` 与运行文件，没有外层 `extension/` 目录；Chrome 不能直接加载 zip，不必也无法用商店安装。`dist/` 中旧的 1.0.0 zip 已移除，请勿再加载旧包。
>
> 升级/改动扩展后，在 `chrome://extensions` 点该扩展的刷新按钮。手动关注列表采集所用的旧标签页需要刷新一次，扩展才能重新注入采集脚本；采集桥会在重载后重新注册后台 service worker 并自动开始心跳/轮询，建议同时刷新已打开的关注页并重开一次弹窗。若本地软件也在升级后重启，先启动软件再打开弹窗点“检测”。

### 从 1.0.x / 1.1.x 升级到 1.2.0

1. 用新版本覆盖 `G:\\画师收集器\\extension`（或加载新 zip 解压出的目录），在 `chrome://extensions` 点本扩展的刷新按钮；若同时存在旧版解压目录，先移除旧条目，避免两个扩展同时轮询。
2. 重启本地服务到带 Chrome 登录态采集桥的新版本（旧进程没有 `/api/chrome-bridge/heartbeat|poll|result|status`）。重启后打开扩展弹窗，确认“Chrome 登录态采集桥 · 已连接”，并核对已同步 Cookie 的平台列表。
3. 在 Chrome 里确认已登录 `x.com`（用于 X `/media`）和 `pixiv.net`（用于 Pixiv 作品）。**真实站点抓取前需刷新一次 `x.com` / `www.pixiv.net` 页面**，让浏览器带上新会话；扩展后台会自动创建并关闭临时采集标签页，不需要用户手动打开作品页。
4. 真实 X 旧问题的验证：`chrome://extensions` 刷新扩展 → 刷新 `https://x.com/<handle>/following` → 弹窗确认“Twitter/X · 关注列表” → 依次点“获取本页”“获取全部”。本地软件的 X 作品拉取则走采集桥（`/media` 网格），详见下文。

### 权限与隐私

- `activeTab`、`tabs`：识别当前标签页的 URL，确认是哪个平台的哪一页，并把采集请求发到该页。
- `tabs` 另用于采集桥创建不可见的临时标签页，并在成功/失败/超时后按 `tabId` 关闭该临时标签页（不会向用户当前标签页注入脚本）。
- `scripting`：关注列表采集时按需向当前标签页注入 `shared/sites.js` 与 `content/collector.js`；作品采集桥按需向自己创建的临时标签页注入 `content/browser_collect.js`。不声明静态 `content_scripts`，不常驻读取网页。
- `storage`：保存本地服务地址、当前运行状态 `activeRun` 和上次结果 `lastRun`，弹窗关闭/重开后仍可恢复。
- `cookies`：v1.2.0 采集桥读取 `pixiv.net`、`x.com` / `twitter.com`、`bilibili.com`、`weibo.com` / `weibo.cn`、`xiaohongshu.com`、`artstation.com`、`mihuashi.com`、`gelbooru.com` 的 Cookie，只随心跳发往用户设置的本机软件地址；不打印、不写入扩展存储；弹窗只显示平台名，不显示 Cookie 值。本地软件负责缓存这些 Cookie 供其抓取使用，请勿把本机服务暴露到公网。
- `alarms`：每 30 秒唤醒扩展 service worker 兜底保活采集桥；采集桥开关关闭时清除该 alarm，不发送任何心跳/轮询。
- `host_permissions`：仅为上述站点域名、`127.0.0.1` 与 `localhost`。API 关注页在页面上下文中带登录态读取「正在关注」数据；DOM 关注页只解析当前页面；采集桥只在自身创建的临时标签页中运行。
- 无远程脚本、无第三方统计、无 eval；弹窗、内容脚本和样式全部本地打包。仅使用本机回环 HTTP，不向外部主机发送采集结果或 Cookie。

## 2. 使用流程

1. 在浏览器里登录对应平台，打开**你自己的关注列表页**（各平台地址见下表）。页面需要先加载出来。
2. 点击工具栏的扩展图标，弹窗会显示识别到的「当前站点 / 页面类型 / 当前账号」以及连接状态；非关注页、未支持页面或隐私页（`chrome://` 等）会给出提示，按钮不可用。
3. 选择模式：
   - **获取本页**：只采集当前页面已经渲染、当前可见的列表内容，不滚动页面。
     - Pixiv / Bilibili：走站内 API，分别从本页游标读取「下一页」（Pixiv 每页 24、B 站每页 20），同一标签页的游标保存在 `sessionStorage`，再次点「获取本页」继续往后翻；翻到末页后再点会得到 0 条并提示改用「获取全部」。刷新/关闭标签页会重置游标。
     - Twitter/X：只扫描当前已挂载、且与视口有交集的用户卡片（`UserCell`、`cellInnerDiv` 或主栏用户链接 + 邻近 `@handle`/文本/“正在关注”按钮），不滚动；极短列表可能受当前视口限制。
     - 小红书、微博、ArtStation、米画师：只扫描当前页已渲染且在视口内可见的卡片/链接（小红书额外要求链接未隐藏，`offsetParent !== null`），不滚动、不自动加载。
   - **获取全部**：从头采集完整列表。
     - Pixiv / Bilibili：从第一页（Pixiv `offset=0` / B 站 `pn=1`）重新翻页，跨页按 `user_id` 去重，并重置该平台的本页游标，结束后下次「获取本页」从第一页重新开始。Pixiv 按每页实际返回人数推进 `offset`，短页也会继续，直到真正空页（`total` 只用于进度与缺口核对，避免接口数字滞后导致提前停止）；接口失败、重复页或实收数少于 `total` 时会自动滚动 Pixiv 关注页做 DOM 兜底并按 `user_id` 合并。B 站按实际累计去重人数对齐 `total`，短页继续，到空页/达到 `total` 才结束。两者遇到连续 2 页无新增或达到 5000 位/分页上限时会保留已有结果并标记「部分成功」；B 站没有 DOM 兜底，缺口只提示可能不完整。
     - DOM 平台：自动滚动页面/列表容器加载更多（Twitter/X 滚主栏 `[data-testid="primaryColumn"]` 的可滚动区域或页面滚动容器，微博、ArtStation 滚 window；小红书、米画师滚内部列表容器），直到到达底部、连续多次检测不到新用户、达到上限或最大轮数。停滞后会以「部分成功」提示，不会把不确定的结果说成完整。
   - 只有在受支持的**关注列表页**才能启动采集；小红书和米画师是通用 DOM 采法，**任意受支持页面**可启动，但请先打开对应的关注/发现列表页并确认卡片确是画师，弹窗会给出提示。普通个人主页、首页、作品页等不算关注列表，不能启动。
4. 采集完成后后台会把标准化条目 `POST {本地服务地址}/api/following/collect`，弹窗显示「采集完成，已同步」以及 **新增 / 更新 / 总数** 和服务端返回的说明。成功后结果保存在 `lastRun`：关闭弹窗再打开、或切换标签页后，仍能看到上次结果。
5. 点击 **打开软件 · 关注列表** 会打开 `{本地服务地址}/#/following`，在本地软件里查看/导入/刷新关注画师。

### 弹窗关闭/切换页面会丢吗？

不会。采集由后台 service worker 驱动，进度和结果通过 `chrome.storage.local`（`activeRun` / `lastRun`）与 runtime 消息同步。关闭弹窗不会中止后台采集或取消已发出的同步请求；再次打开弹窗会恢复进度或上次结果。请保持被采集的标签页开启，且不要在采集中刷新/关闭该页。目前没有「取消采集」按钮；如需中止，可在 `chrome://extensions` 刷新扩展并刷新目标页。若浏览器休眠/强杀后台任务，下次打开弹窗时运行状态会被处理为中断并给出提示，可重新采集。

### 采集桥空闲时占资源吗？怎么关？

- **默认开启**：采集桥需要保持在线，软件才能用 Chrome 登录态抓 X / Pixiv。空闲时不会再每 2 秒查询：轮询间隔从 1.5 秒逐步退避到 **8 秒**；心跳 **25 秒**一次；Cookie 每 **3 分钟**刷新一次。真实数据会打开临时标签页，空闲时不会创建标签页，也不会读取页面。
- **开关**：扩展弹窗顶部「Chrome 登录态采集桥」右侧开关。关闭后立即停止后台心跳、任务轮询、Cookie 同步（alarm 一并清除），状态显示「已暂停」，不会产生采集桥请求；已打开的软件设置卡会在约 40 秒后自然显示未连接。重新打开后立即心跳并恢复「已连接」。
- **与关注采集无关**：关闭采集桥只影响 X / Pixiv 的作品抓取与 Cookie 同步；手动「获取本页 / 获取全部」关注采集仍可正常使用。

## 3. 七个平台：打开哪个页面、能拿到什么

| 平台 | 应打开的页面 | 采集方式与范围 | 主要限制 / 提示 |
|---|---|---|---|
| **Pixiv** | `https://www.pixiv.net/users/<你的数字uid>/following` | 站内 API `/ajax/user/<uid>/following?offset=&limit=24&rest=show&lang=zh`；「本页」= 严格读取下一页游标一页，「全部」= 从 offset 0 按实际返回人数推进到真正空页；接口缺口/失败时用关注页 DOM 自动滚动兜底合并 | 需登录并打开自己的关注页；API 返回 error / 401 / 403 / 改写 JSON 时显示错误（若 DOM 能兜底出画师则降级成功并说明）。只采集关注，不含粉丝、作品收藏、画师作品。深度分页下 `total` 可能滞后，不以它单独判尾；真实账号未验证。 |
| **Bilibili** | `https://space.bilibili.com/<你的数字uid>/relation/follow`（`/follow` 或 `/following`） | 站内 API `https://api.bilibili.com/x/relation/followings?vmid=<uid>&pn=<页码>&ps=20&order=desc&order_type=attention`；「本页」按 `pn` 游标读取下一页一页，「全部」从 1 翻页、跨页去重，按实际累计人数对齐 `total`，短页继续 | 需在浏览器登录 B 站；`code=-101` 等会中文提示；`total` 边界、重复页、空页缺口、第二页失败或达到 5000 位上限时会部分成功并提示，不谎报完整；无 DOM 兜底。隐私设置/风控可能导致接口不可用。 |
| **Twitter/X** | `https://x.com/<你的handle>/following`（`twitter.com/.../following` 也可识别；其他 x.com 单段路径可能被识别为个人主页，需以弹窗显示为准） | 2026 新 DOM 的仅 DOM 多候选方案：用户单元支持 `[data-testid="UserCell"]`、`[data-testid="cellInnerDiv"]`、主栏内用户主页链接 `a[href^="/"]` + 邻近文本/`@handle`/头像/关注按钮；排除 `/home`、`/explore`、`/notifications`、`/i/`、`/settings`、`/search`、`/following` 等保留路径、自身主页、多段帖子链接、侧栏/“推荐关注”区域 | 需登录并打开「正在关注」；X 为虚拟化/懒加载列表，自动滚动边滚边累积去重，只能加载站点愿意加载的部分；若有关注总数只用于进度显示，不强依赖。登录墙/验证码/加载中/0 条会区分提示；不采集粉丝页、帖子点赞。真实登录 Edge 尚未由自动化验证，请按下方自测。 |
| **小红书** | 任意受支持页面；推荐打开「关注/发现」中能列出目标画师的页面，若在个人主页则 owner 为该用户 | 通用 DOM：解析 `a[href*="/user/profile/<id>"]` 链接，过滤自身、隐藏/视口外链接，卡片内提取昵称/头像；「全部」滚动内部容器 | 无稳定关注 API，也没有可靠的「关注列表」URL；按**通用页面链接**采，结果取决于当前渲染内容，可能包含推荐/非关注用户，请打开正确列表页并自行核对。页面容器可能非预期，自动滚动不保证到真正底部。 |
| **微博** | `https://weibo.com/u/<你的数字uid>/follow` 或 `/following` | 仅 DOM：解析 `/u/<纯数字>` 用户链接，合并同卡多链接，排除自身与 `/u/not-a-uid` 等非法链接 | 需登录且页面使用桌面版 `/u/<uid>/follow`；昵称/头像取当前列表卡片文本，简介多为空。旧版 `weibo.cn` 域只做支持申明，当前选择器不含 `m.weibo.cn` 专用解析；移动版/改版可能无结果。 |
| **ArtStation** | `https://www.artstation.com/<你的handle>/following` | 仅 DOM：解析单段个人主页链接 `/<handle>`，排除保留路径（首页、作品、挑战、关注等）与自身；多段链接（如作品 `/artwork/...`）忽略 | 新版网站部分账号的 `/connections` 路由会变成 NG04002/跳转，主用法是 `/following`（`/connections` 仅地址识别兼容）；按页面当前 DOM，SPA 初始未渲染时可稍等再点。 |
| **米画师** | 任意受支持页面；推荐打开可列出画师的「关注/发现」列表页，若在个人主页则 owner 为该用户 | 通用 DOM：解析 `a[href*="/profiles/<id>"]`，保留 `?role=painter` 规范链接，排除自身与其它站内路径；「全部」滚动内部容器 | 同小红书：无稳定关注 API，按当前页面通用链接采集，可能包含非关注用户或漏掉未加载项；请确认打开的是目标画师列表。昵称/头像依赖卡片文本与图片。 |

统一输出字段（同步给本地软件）：`user_id`、`handle`、`name`、`profile_url`、`avatar_url`、`bio`（缺项为空字符串）。平台、模式、当前页 URL、owner、部分成功标记与说明一并发送。

### Twitter/X 2026 改版采集说明

- **根因与修复**：旧实现几乎只认 `[data-testid="UserCell"]`，且按旧 DOM 判 0；X 关注页改版后/虚拟列表场景下新 DOM 可能没有 `UserCell`，于是被误报为「可能未登录 / 关注列表未展开」。现在改为多候选：
  - `UserCell`、`cellInnerDiv` 内的主栏用户卡；
  - 主栏内 `a[href^="/"]` 单段用户链接（handle 来自链接路径），或卡片内邻近的 `@handle` 文本 + 头像/显示名/`UserDescription`/关注按钮；
  - 始终排除 `nav`、`aside`、`sidebarColumn`、`whoToFollow` 等区域以及“推荐关注 / Who to follow / Suggested / Recommended”卡片；排除保留路径、自身/owner、`/status/...` 多段链接、登录/设置/探索等链接。
- **获取本页**：不滚动、不触发加载，只扫描当前已挂载且与视口有交集的用户单元并去重。若 X 当前只挂载了视口附近的部分用户，本页只能得到这部分，可点「获取全部」继续。
- **获取全部**：定位主栏 `[data-testid="primaryColumn"]` 的滚动容器（找不到时依次退回 `main`、window 滚动）；先回顶部读首屏，再按约 80% 视口逐步滚动，每步等待 1–2 秒让异步 cell 渲染/网络加载；**虚拟列表会边滚边移除旧 cell，所以每步都先把当前 DOM 中可识别用户并入 Map 再继续**，最后按 handle 去重。直到真正到底并 settle 稳定、或连续 `staleLimit=3` 次滚动无新用户（返回 `partial:true` 与说明）、或达到 5000 位/最大轮数。页面右上/标题处的“正在关注 N”只作为 `reported_total` 与进度提示，不会因总数缺口或尚未滚到底就提前停止。
- **错误分类**（`error_kind`）：`login`（登录弹窗/登录提示文本/登录控件）、`captcha`（验证码/人机验证弹窗或 iframe）、`loading`（加载 spinner/加载文案）、`empty`（已正确识别关注页但确实 0 个可识别用户）。已识别为 X 关注页时不会仅因 0 个 UserCell 就误报“未登录”。若在采集中途遇到登录墙/验证码，会保留已经采集到的用户、`partial:true` 并说明数量，用户处理后可重试；重试成功不会残留旧 `error_kind`。
- **人工自测（需在已登录 X 的 Edge/Chrome 中）**：`chrome://extensions` → 刷新本扩展（或重新加载 `G:\画师收集器\extension`）→ 刷新 `https://x.com/<你的handle>/following`，等关注列表显出几行 → 打开弹窗确认显示「Twitter/X · 关注列表」→ 先点「获取本页」，再点「获取全部」。若「获取全部」长时间滚动后仍为 0 或明显偏少，请保留当前页截图、弹窗 `note` 文案和扩展 Service Worker 控制台报错，反馈给开发者按真实 DOM 再补选择器。

### API 字段与本地服务契约

- 请求：`POST http://127.0.0.1:<port>/api/following/collect`，`Content-Type: application/json`，请求体：
  `{ "platform": "pixiv|twitter|bilibili|xiaohongshu|weibo|artstation|mihuashi", "mode": "page|all", "page_url": "...", "owner": {"user_id","handle","name","profile_url"}, "entries": [{"user_id","handle","name","profile_url","avatar_url","bio"}], "note": "", "partial": false }`
- 成功响应：HTTP 200 JSON，`{ok:true, added, updated, total, message, ...}`（部分兼容字段为 0/空时按实际服务端返回展示）；弹窗主要读取 `added/updated/total/message`，失败优先显示 `message || error`。
- 失败：HTTP 4xx/5xx 或 `{ok:false}` 时显示中文原因并保留采集结果摘要；不会写真实数据以外的任何位置。服务端不接受超过 4MB（5000 条上限）的请求。
- 健康检查：`GET /api/health`，HTTP 200 且 `{ok:true}` 视为「服务已连接」。
- 地址严格规范为 `http(s)://(127.0.0.1|localhost)[:port]` 形式；带路径、查询、外部域名、用户信息均被拒绝。保存后立即测试连接。

## 4. 排障

| 现象 | 处理 |
|---|---|
| 弹窗提示「未识别到支持的站点」/按钮灰 | 当前标签页不是七个平台之一，或 URL 不是关注列表（如 Pixiv 个人主页、B 站视频页、X 首页、ArtStation 个人主页）。切到对应关注页并重新打开弹窗；刷新页面后再试。`chrome://extensions`、新标签页等浏览器内部页不能采集。 |
| 显示关注页但「获取本页/获取全部」仍灰 | 该页面被识别为非可采集页：常见是 X 保留路径、微博未用 `/u/<数字>/follow`、ArtStation 没写 `/following`。看弹窗提示，打开正确的关注列表 URL。小红书/米画师任意页可点，请确认页面内容。 |
| 「服务未连接」/同步失败 | 确认本地「画师收集器」已运行；展开「本地服务地址」检查端口（真实启动通常是 `8788`；若使用隔离测试服务如 `8795`，在此改成对应地址）。本机主服务 8788 当前已由后端升级为新 PID 26864，包含 `/api/following/collect`；若你运行的是自己的旧版进程而返回 404，请更新/重启服务。弹窗只会发请求，不会把旧服务误报为成功。保存地址后重试；仍然失败看错误文案里的 HTTP 状态/中文原因。 |
| Pixiv/B 站提示登录、HTTP 401/403、JSON 无效或请求失败 | 在浏览器实际登录对应站点并刷新关注页，确认账号能看到关注列表；被风控/验证/接口改版时无解，稍后再试。不要使用无痕窗口未登录会话。 |
| 获取全部只拿到部分 / 显示「部分成功」 | 站点懒加载/虚拟列表未加载完、接口翻页中途失败、Pixiv 接口重复页/空页缺口且 DOM 未补足、B 站空页少于 `total`、达到 5000 上限/最大页数，或连续滚动/翻页没有发现新用户（stale）。结果已保留已有部分并显示原因；可刷新页面重试，或先手动加载更多内容再用「获取本页」；部分站点无法保证全量。 |
| DOM 平台采到 0 条 | 确认页面已实际渲染出用户卡片并等待加载完成；看弹窗提示：X 会区分「登录/登录墙」「验证码」「仍在加载」「已识别关注页但 0 个可识别用户」。若 X 明确提示登录/验证码，请先在浏览器登录或完成验证后重试；若提示 0 个可识别用户，可刷新页面、稍等再点「获取全部」；仍失败说明真实 DOM 可能再次改版，请反馈页面截图与弹窗提示。小红书、米画师是通用采法，不保证页面上的链接就是关注画师；微博/ArtStation 改版也可能导致选择器失效，需要更新扩展。 |
| 采集后主页/弹窗没更新 | 后台会持久化 `lastRun`；重新打开弹窗即可恢复。如仍停在旧状态，在 `chrome://extensions` 刷新扩展或检查后台是否被浏览器休眠/报错；保持采集标签页不刷新、不关闭。 |
| 误采了自己或作品链接 | 适配器会排除 owner 自身、保留路径与非用户链接；如页面 DOM 结构与约定不同（例如 ArtStation 新版），请刷新/重试或反馈页面结构。 |
| 加载扩展报 manifest/图标错误 | 确认加载的是 `G:\画师收集器\extension` 文件夹，包含 `manifest.json` 与 `icons/icon16.png`、`icon32.png`、`icon48.png`、`icon128.png`。需要重新生成图标可在仓库根运行 `python -X utf8 tools/make_extension_icons.py`。 |

## 5. 开发、测试与打包

在仓库根（`G:\画师收集器`）执行：

```powershell
# 1) 重新生成图标（Pillow；兼容 Pillow 9.x）
python -X utf8 tools/make_extension_icons.py

# 2) 适配器 + 真实扩展加载冒烟测试（Playwright Chromium 101；冒烟需桌面会话，headless=False）
python -X utf8 tools/test_extension_adapters.py --report

# 只跑静态/契约测试（不需要浏览器）
python -X utf8 tools/test_extension_adapters.py --no-browser

# 只跑 DOM 平台 fixtures
python -X utf8 tools/test_extension_adapters.py --only dom

# 3) 生成 dist zip 并校验结构/SHA-256（固定时间戳/顺序，重复打包字节可复现）
python -X utf8 tools/pack_extension.py

# 只校验已有 dist zip，不重新打包
python -X utf8 tools/pack_extension.py --check

# 4) 作品采集脚本与真实页面 DOM 夹具 / 桥任务契约（不联网、不写真实 data）
python -X utf8 tools/test_browser_collect_fixture.py
python -X utf8 tools/test_chrome_bridge.py

# 5) 其他平台 Chrome Cookie 直连（mock）
python -X utf8 tools/test_cookie_sites.py

# 6) 采集桥空闲退避/开关（真实 Chromium 扩展 + 本地 stub，约 35 秒）
python -X utf8 tools/test_bridge_idle.py
```

- 测试完全离线：Pixiv/Bilibili 用 Playwright route mock（`fetch` 同源/跨源拦截），DOM 用本地静态 fixture 页面注入 `shared/sites.js` + `content/collector.js`（Chromium 实际执行），真实加载冒烟用临时本机 HTTP stub 接收扩展的 `/api/health`、`/api/following/collect` 和 `/#/following` 页面；不访问真实平台、不写真实 `data/`、不向真实 8788 或隔离 8795 发起采集/写入（真实服务状态由主控另行只读核验）。详见 `extension/TEST_REPORT.md`。
- 浏览器可执行文件查找顺序可用环境变量 `AC_CHROME` 覆盖；冒烟需桌面会话（`headless=False` 才能加载 MV3 扩展）；若不可用，可用 `--only static` 或 `--no-smoke`，结果以最近一次真实加载记录为准。
- `node --check` 只在 PATH 有 node 时运行；无 node 时脚本会提示并用 Chromium 的 JS parser 校验四个脚本语法。
- 关注列表适配器实测记录（2026-12-19）：**25 通过 / 0 失败 / 0 跳过**（2 项 manifest/静态契约 + 23 项 Chromium fixture/加载测试；含 3 项 X 2026 新 DOM/虚拟列表/错误分类测试与真实扩展加载冒烟），zip 结构/SHA-256 校验通过。最新结果、扩展 ID、随机端口与复现输出见 `extension/TEST_REPORT.md`。
- 作品采集桥记录（2026-12-20）：`tools/test_browser_collect_fixture.py` **18/18，276 断言**（真实 X `/media` 无 `primaryColumn`/`tweetPhoto` 的 DOM 样本、Pixiv 详情/分页/`since` 预过滤/429 停止、多图与去重、超时回传、小红书拒绝、通用封面兜底）；`tools/test_chrome_bridge.py` **8/8**；`tools/test_bridge_idle.py` **13/0**（空闲 13s 1 次 poll、0 heartbeat；关闭 6s 0 请求；重开立即恢复；无 JS 异常）。真实 Chrome 实测：X 关注预览 6 图、`@DMFSXQ` 13 件、`@boridongja` 19 件；Pixiv 增量 0 下载；真实抓取时 Chrome 需保持打开并已登录。

### 目录结构

```
extension/
  manifest.json          MV3 清单（action popup + background service worker）
  background.js          点击/运行时消息、注入、发消息驱动采集、POST、存储 lastRun/activeRun、健康检查
  bridge.js              Chrome 登录态采集桥：Cookie 同步、心跳/轮询、临时标签页、任务执行与结果回传
  popup_bridge.js        弹窗中的桥状态/授权/重连控件
  popup.html / .css / .js 深色中文弹窗：站点识别、连接、设置、进度、结果、打开软件
  shared/sites.js        七平台 URL 识别、can_collect、owner、地址规范化/校验、构造关注页 URL
  content/collector.js   DOM/API 适配器；返回统一六字段；带进度、分页、去重、partial/note
  content/browser_collect.js X / Pixiv 页面采集脚本（仅响应 AC_BROWSER_JOB；不读取 Cookie 值）
  icons/                 icon16/32/48/128 + 生成脚本产出的额外尺寸与预览
tools/test_extension_adapters.py  自动测试与 TEST_REPORT 生成
tools/test_browser_collect_fixture.py  作品采集脚本夹具/契约测试（18/18，276 断言）
tools/make_extension_icons.py     Pillow 生成图标
tools/pack_extension.py           zip 打包 + 结构/SHA-256 校验
dist/画师收集器-关注采集插件.zip             可交付压缩包（规范名；顶层 manifest.json）
dist/artist-collector-extension-1.0.0.zip  与规范 zip 同字节的 ASCII 副本
dist/SHA256SUMS.txt                        两个副本的 SHA-256
```

## 6. 已知限制与未验证点

- 真实平台页面/账号/登录态未在自动化中访问：Pixiv、Bilibili 的 mock 验证了 URL/分页/字段/错误/部分成功逻辑，但真实接口的 CORS、Cookie、风控与字段演进需在登录浏览器实测；DOM 平台 fixtures 只验证约定选择器与逻辑，真实站点改版、A/B、虚拟列表、懒加载延迟、登录墙、验证码都会影响结果。
- **Twitter/X 2026 改版修复只在新的静态 fixture/虚拟滚动夹具中验证**：未使用真实已登录的 Edge 账号访问 `x.com/<handle>/following`，因此无法保证真实页面某次 A/B 的所有 DOM 变体、`role="dialog"` 的具体文案、虚拟滚动触发节奏或“正在关注 N”的文本格式与夹具完全一致。真实虚拟列表加载速度/滚动容器/总数文案若差异过大，可能出现 0 条、偏少或 `partial:true`；请按上文「Twitter/X 人工自测」验证并反馈截图/DOM。自动化覆盖了无 `UserCell` 的主栏链接与备用 `@handle` 路径、侧栏/推荐排除、三批换批移除旧 cell 的累计去重、登录/验证码/加载中/0 条分类、已采项保留与重试。
- Pixiv 的深分页策略（短页继续、按 `rawCount` 推进 `offset`、不单独以 `total` 判尾，并在缺口时用 DOM 兜底）与 B 站短页/去重/缺口边界只在 mock 与夹具中验证；真实登录账号的 700+ 关注是否完整采齐、接口是否存在 offset 上限/风控、Pixiv DOM 兜底能否在真实登录态滚到全部，仍属未验证项。若真实接口短页后直接返回空页且 DOM 也没有新增，结果会标 `partial:true` 并提示可能不完整，不会谎报完整。
- 小红书、米画师按契约**通用 DOM 采法**：不是通过关注 API，且任意页面可采不等于任意页面都是关注列表；请只打开目标列表页核对结果，必要时回软件里移除误采条目。
- ArtStation `/connections` 在新版会大概率跳转/报 NG04002；请用 `/<handle>/following`。
- 微博仅测试桌面 `weibo.com/u/<uid>/follow(ing)` 的 `/u/<数字>` 链接；`weibo.cn`/移动端、X 的 `/following` 内部 GraphQL/分页接口等未适配（X 采用 DOM 边滚边采，不依赖接口）。X 的 `total` 文本未被夹具之外的真实页面验证，仅作进度参考；登录/验证码文案匹配也是基于常见中英文文案，真实变体可能漏判。
- 「获取全部」的完整性受站点可加载性限制；`partial:true` 和 `note` 表达不确定，5000 条硬上限；无取消按钮；后台休眠/强杀可能中断（弹窗恢复时显示中断提示，需重采）。
- 真实加载冒烟依赖 Playwright 可用 Chromium/Edge 与可见桌面窗口。本轮环境为 Playwright Chromium **101.0.4929.0**（`chromium-978106`）；它和 Playwright 1.66 的 injected actionability 计算不兼容，所以冒烟通过页面主世界 DOM 帮助函数（`page.evaluate` 内触发 click/input 与可见性计算）操作真实 popup，仍走真实扩展 SW、脚本注入、collector、API 与 storage；不是对 Playwright 原生鼠标点击的验证。当前脚本对 `playwright` Sync API 与共享连接做了兼容，若执行环境受限请用 `--no-smoke` 并参考 `TEST_REPORT.md` 中的最近记录。
- 未在 Chrome 商店上架，也未实现自动更新、图标徽章/自动采集；只支持手动点击。数据落盘、去重、合并、头像下载等由本地软件负责，扩展端只做采集端去重与字段规范化。
