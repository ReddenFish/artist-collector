# 画师档案页「平台 + 排序」迁入左侧分类栏 — 独立只读验收报告（m12087）

- **验收角色**：`rail-tools-qa`（独立只读验收；不参与实现）
- **被测版本**：`app/static/app.js` mtime **2026-12-19 02:51:39**，306684 B，md5 `43435af16504946e613e60ee4389d26d`；`app/static/cold.css` mtime **2026-12-19 02:52:17**，209060 B，md5 `4bad3693513c9868c44224aa21c4e92b`。dev 确认 03:00 收尾后未再变更（验收结束时 mtime/md5 仍一致）。
- **最终功能/几何验收轮次**：**2026-12-19 03:19:07 – 03:19:45（+08:00）**，真实服务 `http://127.0.0.1:8788/#/artists`，系统 Python Playwright + 本机 Edge（headless）。
- **最终结论**：**产品变更验收 PASS，可交付；未发现阻断缺陷或回归 bug。**
  - `tools/verify_artist_sort.py --phase after`：**PASS=249 / FAIL=0 / DRIFT=5**（5 个 DRIFT 全部是「旧冻结基线 51 人/227 作品」与验收时真实数据不一致；见「数据漂移」）
  - 回归 `tools/verify_nav.py`：**PASS=211 / FAIL=3 / 214**（65.6 s）。3 个 FAIL 全部是**外部用户批量刷新导致页面徽标/行数/API 快照彼此不同步**（关注 badge 78 vs 76 vs 215 行；画师徽标 149 vs API 153），不是顶栏、路由、抽屉或响应式布局失败；详见「回归」。该结果不能写成「nav 全绿」，但不构成控件迁移的产品回归。
- **报告与原始证据**：
  - 最终 JSON：`data/logs/_artist_sort_after/artist-sort-after.json`
  - 最终日志：`data/logs/_artist_sort_after.log`（每项检查一行 `[PASS]/[FAIL]/[DRIFT]`）
  - 回归 JSON/日志：`data/logs/_artist_sort_nav_recheck/verify_nav.json`、`data/logs/_artist_sort_nav_recheck.log`
  - 脚本：`tools/verify_artist_sort.py`（只读路由守卫 + 动态期望）

---

## 1. 验收范围、方法与只读证明

### 1.1 做了什么

- 真实浏览器加载真实 `#/artists`，逐项验证：
  1. **结构**：新 `.av-rail-tools` 位置、旧 `.av-toolbar` 无 select、id/`data-filter`/`aria-label`、唯一 DOM；
  2. **几何矩阵**：1440×900、1276×917、1180×800、1024×768、900×700、760×700、390×844（另做了 420px 滚动后的顶栏命中/railsticky 检查）；
  3. **功能（全客户端只读）**：默认 → 平台=小红书 → 平台=全部；六种排序逐项切换并与 app.js 规则独立复刻比对；平台+排序组合；搜索输入同时保持过滤；改排序触发 rail 重建后控件/选中态保持；清空搜索保留过滤；无结果空态 + 「清空筛选」；主标签切换/返回；刷新后默认态；
  4. **回归**：只读运行 `tools/verify_nav.py --out data/logs/_artist_sort_nav_recheck`（不覆盖 `app/screenshots/nav` 与 `data/logs/verify_nav.json`）；
  5. **截图**：真实 viewport（`full_page=False`，非整页长图）。
- 未参与实现，未改 `app/**`、未改其他 `tools/*`、未改真实 `data/**`、未改 settings、未操作 Eagle、未重启服务、未点任何导入/删除/同步/设置按钮。

### 1.2 只读守卫与网络记录（最终轮）

- `context.route("**/*")` 对所有请求生效：仅放行 **GET/HEAD/OPTIONS**；其它方法立即 `abort("blockedbyclient")` 并计数。脚本本身只额外用 Python `urlopen` 做 `GET /api/artists` 取期望快照（GET-only，不写）。
- 最终轮浏览器网络审计（`artist-sort-after.json.net`）：
  - `total_requests = 3769`；`requests_by_method = {"GET": 3769}` → **非 GET/HEAD/OPTIONS = 0**
  - `guard_blocked_count = 0`、`guard_blocked = []`（没有尝试非只读方法）
  - `unexpected_count = 0`、`unexpected_events = []`
  - 已知 404 单独归类：`known_local_avatar_404 = 51`、`known_console_404 = 51`，二者相等且均为「既有本地 imported 头像 404」，**不计 FAIL**；`i.pximg` ORB 未出现（`pximg_known_events = {}`）；`browser_aborted = 29`（页面切换/图片取消，非错误）
  - 访问的 API 全部为 GET：`/api/artists`、`/api/settings`、`/api/sync/status`、`/api/eagle/status`、`/api/crawler/status`、`/api/crawler`、`/api/following`。
- `tools/verify_nav.py` 自己带只读守卫，输出到隔离目录 `data/logs/_artist_sort_nav_recheck/`（32 张截图 + `verify_nav.json`），未覆盖原 `app/screenshots/nav/`。
- 外部写证据：`data/logs/server.log` 在 02:57–03:20 持续出现用户侧 `POST /api/following/refresh`（约 15–60 s/批），与本验收无关；QA 期间真实数据从 02:57 的 62 人一路涨到 03:20:44 的 174 人。验收代理没有发起这些写请求。
- 说明：`G:\画师收集器` 不是 git 仓库（`git status` 返回 `not a git repository`），因此用文件 mtime/md5 与写入范围核对代替 `git diff`。QA 写入仅限：`tools/verify_artist_sort.py`、`app/screenshots/artist-sort/`、`data/logs/_artist_sort_*`、`docs/artist-sort-verification.md`。

---

## 2. 数据漂移与动态基线（必读）

任务书初始背景为「51 画师 / 227 作品；Pixiv 39 / 小红书 12；未分类 24」。验收期间用户在软件中实际批量刷新/导入关注画师，真实数据持续增长，**该冻结基线自 02:57 起已不可复现**。这是外部数据漂移，不是本次 UI 变更失败；脚本保留 5 项冻结值检查并全部记为 **DRIFT**，不计入 UI FAIL：

| 检查 | 冻结值 | 最终轮观察 |
|---|---|---|
| `data.api_at_after_start.frozen_51_227_39_12_24` | total 51 / works 227 / Pixiv 39 / 小红书 12 / 未分类 24 | 03:19:10 快照 total 165、works 686、Pixiv 153、小红书 12、未分类 137 |
| `fn.default.count_frozen_51` | 51 | 初始 DOM 165 位 |
| `fn.platform_all.count_frozen_51` | 51 | 165 位 |
| `fn.reset.count_frozen_51` | 51 | 165 位 |
| `fn.reload.count_frozen_51` | 51 | reload 后 168 位 |

**最终轮（03:19:07–03:19:45）实际数据快照**：

- **03:19:10 初始 DOM**：`165位画师`，165 张卡；平台 **Pixiv 153 / 小红书 12**；主标签（初始 API 快照）**插画师 17 / 穿搭 8 / Coser 2 / 游戏·资讯 1 / 未分类 137**；作品数 **686**。
- **03:19:10 近加载 API 快照**（`api_snapshot_at_initial_load`，`generated_at 03:19:02`）：total 165，Pixiv 153 / 小红书 12，works 686；与初始 DOM 完全一致。脚本用**该快照**（不是 14 s 几何矩阵之后的快照）推导排序/过滤期望，避免外部写入竞态。
- **03:19:23 几何后 API 快照**：仍为 total 165（服务端快照 `generated_at` 仍 03:19:02）；因此功能轮锁定数据集 = 165（Pixiv 153 / 小红书 12）。
- **03:19:43 reload 后**：DOM `168位画师`、168 卡；Pixiv 156 / 小红书 12；works 698；未分类 140；API 快照 `generated_at 03:19:39` total 168，映射无缺失。
- **03:20:44 验收收尾后实时 API**：total **174**，works **722**，Pixiv **162** / 小红书 **12**（数据仍在增长；小红书始终 12）。
- 早期痕迹：02:57:55 62 人 → 02:58:21 71 → 02:59 87 → 03:00 94 → 03:09 121 → 03:10 128 → 03:12 约 135 → 03:15 约 150 → 03:16 nav 期间 153 → 03:19 165/168 → 03:20 174。`data/logs/_artist_sort_after/` 保留了 03:15 transient 跑批副本。
- **因数据动态变化，本报告的 165/168/174 只是各自时间点快照，不是稳定总数；静态 `51` 不再适用于当前真实服务。**

---

## 3. 结构验收（全部通过）

最终轮结构类检查 7 个宽度全部 PASS（`geom.*` 结构/几何共 177 项 PASS）。

| 断言 | 结果与证据（以 1440×900 为例，7 宽度同构） |
|---|---|
| 仅一套 `.av-rail`、`.av-rail-list`、`.av-rail-tools` | `railCount=1`、`railListCount=1`、`railToolsCount=1`；`.av-rail` children = `[DIV.av-rail-head, DIV.av-rail-list, DIV.av-rail-tools]` |
| `#artistsPlatform`、`#artistsSort` 位于 `aside.av-rail` 的 `.av-rail-tools` 内、`.av-rail-list` 之后 | 两个 `insideTools=true`、`insideRail=true`、`afterList=true`；`toolsAfterList=true`；tools 紧接 list 下方（桌面 gap 12px，≤900 gap 8px） |
| 页面有且仅有一套这两个 select（无重复 DOM） | `#artistsPlatform=1`、`#artistsSort=1`、`#artistsSearch=1`；全页 `select` 恰好 2 个，id 集合 `{artistsPlatform, artistsSort}`；类均为 `input av-select select` |
| 旧 `.av-toolbar` 内只有搜索、无 select | `.av-toolbar` 唯一子元素 `DIV.av-search search-box`；`selectCount=0`、`selectIds=[]`、`hasSelectsWrap=false`、`searchCount=1`、`containsSearch=true`。可交互后代只有 `INPUT#artistsSearch` 与搜索框附属清除按钮 `BUTTON[data-action=clear-artists-search]`（✕，空搜索时带 `is-hidden` 类但仍是搜索框一部分）；**没有任何 select/旧下拉容器** |
| id / `data-filter` / `aria-label` 未变 | 平台：`id=artistsPlatform`、`data-filter=artists-platform`、`aria-label=按来源平台筛选`；排序：`id=artistsSort`、`data-filter=artists-sort`、`aria-label=画师排序方式`；搜索：`id=artistsSearch`、`data-filter=artists-q` |
| 选项完整 | 平台 3 项：全部平台 / Pixiv (153) / 小红书 (12)；排序 6 项：默认顺序 / 名称 A→Z / 获赞最多 / 粉丝最多 / 作品最多 / 最近更新 |
| 桌面标签「平台」「排序」可见 | 1440/1276/1180/1024：`labelsVisible={platform:true,sort:true}`；`display:flex`、`visibility:visible`、`opacity:1`；「平台」文本 rect 38.89×17.59 px 位于 select 左侧；「排序」同；≤900 两个 label `display:none`（移动端有意隐藏，`aria-label` 仍在，见几何矩阵） |
| 搜索仍在顶栏 | `#artistsSearch` 在 `.av-toolbar` 内，宽度 398px（桌面）/ 842px(900)/714px(760)/348px(390)，未被 select 挤出或遮挡 |

---

## 4. 几何矩阵（7 宽全部 PASS）

矩形格式：`(left, top) width×height`，单位 CSS px。所有宽度：**`docSW == bodySW == innerW`、`scrollX=0`**（无页面横向溢出）；两个 select 及 wrap 都完全落在 rail 内且完整在视口内；`overlaps=[]`（tools / platform / sort / wrap / label 与所有 `.av-rail-item`、`.artist-card`、搜索框、toolbar 的相交面积均为 0）；`inViewport` 平台/排序/搜索/tools 全 true；`railOverflow={x:0,y:0}`。

| 视口 | 页面宽度 inner/doc/body（scrollX） | `.av-rail` rect / position | `.av-rail-tools` top / h / gap | 平台 select rect | 排序 select rect | 搜索 rect / 顶栏 rect | 首行卡数 | 标签 | 结果 |
|---|---|---|---|---|---|---|---|---|---|
| 1440×900 | 1440/1440/1440 (0) | (24, 128.39) 164×321 sticky | y356.39, h93, gap12 | (68.89, 369.39) 119.11×36 | (68.89, 413.39) 119.11×36 | (219, 129.39) 398×34 / (208,128.39) 1208×36 | 5 | ✓可见 | PASS；首行全在视口 |
| 1276×917 | 1276/1276/1276 (0) | (24, 125.16) 164×321 sticky | y353.16, h93, gap12 | (68.89, 366.16) 119.11×36 | (68.89, 410.16) 119.11×36 | (219, 126.16) 398×34 / (208,125.16) 1044×36 | 4 | ✓可见 | PASS；首行全在视口 |
| 1180×800 | 1180/1180/1180 (0) | (20, 124) 152×321 sticky | y352, h93, gap12 | (64.89, 365) 107.11×36 | (64.89, 409) 107.11×36 | (199, 125) 398×34 / (188,124) 972×36 | 4 | ✓可见 | PASS；首行全在视口 |
| 1024×768 | 1024/1024/1024 (0) | (18, 124) 152×321 sticky | y352, h93, gap12 | (62.89, 365) 107.11×36 | (62.89, 409) 107.11×36 | (197, 125) 398×34 / (186,124) 820×36 | 3 | ✓可见 | PASS；首行全在视口 |
| 900×700 | 900/900/900 (0) | (18, 124) 864×95 static | y168, h51, gap8 | (18, 177) 429×42 | (453, 177) 429×42 | (29, 230) 842×34 / (18,229) 864×36 | 4 | 隐藏(有意) | PASS；首行全在视口 |
| 760×700 | 760/760/760 (0) | (12, 152) 736×95 static | y196, h51, gap8 | (12, 205) 365×42 | (383, 205) 365×42 | (23, 261) 714×34 / (12,257) 736×42 | 4 | 隐藏(有意) | PASS；首行全在视口 |
| 390×844 | 390/390/390 (0) | (10, 150) 370×95 static | y194, h51, gap8 | (10, 203) 182×42 | (198, 203) 182×42 | (21, 259) 348×34 / (10,255) 370×42 | 2 | 隐藏(有意) | PASS；首行全在视口 |

补充逐项证据：

- **布局层次**：桌面（>900）rail 为左固定列（sticky，宽 164 at 1440/1276；152 at 1180/1024），结果区从 `x=208`（1440/1276）、`188`（1180）、`186`（1024）开始，位于 rail 右侧；≤900 rail 变为块级全宽 flex 区：`工具条(平台+排序两列) → 搜索栏 → 标签横向滚动条 → 结果区` 依次向下。`.av-rail-tools` 在 `.av-rail-list` 之后、gap 8/12px，未覆盖标签列表（工具在列表下方而非覆盖）。
- **首行未丢/未错位**：1440 首行 5 张卡 `top=252.78`，横向 `x=208..1416`，卡宽约 230.39 gap 14，全部 `insideViewport=true`；首行 top spread 0.0。1276 首行 4、1180 首行 4、1024 首行 3、900 首行 4、760 首行 4、390 首行 2，全部整行在视口内且 `cardsOutsideViewport=0`；结果容器没有被推进 rail 或超出视口。桌面首卡 top(252.78) > toolbar bottom(164.39)；≤900 首行在 toolbar 之下（390：toolbar bottom 297，搜索底 293，tags 列表 150–186，结果首行在其下，不与任何控件重叠）。
- **桌面可读性（164 / 152px rail）**：
  - 1440/1276：select 外框宽 119.11、`clientWidth=117`、`offsetWidth=119`、**可用文本宽 83.11**；平台选项「全部平台」48px、「Pixiv (153)」64.06px、「小红书 (12)」63.73px 全部 fit，最小余量 **19.05px**；排序选项全部 fit，最小余量 **26.71px**；当前选中文本「全部平台/默认顺序」均 `selectedFits=true`。wrap 宽 164 from x24 到 x188，与 rail 右边齐平。
  - 1180/1024：select 外框宽 107.11、`clientWidth=105`、可用文本宽 **71.11**；平台、排序所有选项 + 当前选中 `allOptionsFit=true`、`selectedFits=true`；排序最小余量 **14.71px**，平台最小余量亦为正（检查 PASS）。
  - **箭头/边框**：两个 select 均 `appearance:none`、`border:1px solid rgba(255,255,255,0.094)` 且 `borderVisible=true`、`borderRadius:6px`；箭头由 `background-image: url("data:image/svg+xml,…stroke='%238b9099'…")` 提供（12×12 chevron，`background-position: right 10px 50%`、`background-size:12px 12px`，`hasBgArrow=true`）；旧 `.av-select-caret` 元素为 `display:none`（`caretVisible=false`），所以不必依赖它；视觉截图可见右侧 chevron。
  - 字体/内边距：桌面 `font 600 12px/14.4px`、padding `0 26px 0 8px`、高 36；≤900 `font 600 13px/15.6px`、padding `0 30px 0 10px`、高 42。
- **390 移动端专项**：
  - 两列：平台 `x=10..192`（182×42）、排序 `x=198..380`（182×42），间隔 6px；两列均完整可见，rail 宽 370 from x10；`clientWidth=180`、可用文本宽 140px，排序各选项最小余量 78.9px、`allOptionsFit=true`。
  - 标签横向滚动区：`.av-rail-list` 宽 370、高 36、`display:flex; flex-direction:row; flex-wrap:nowrap; overflow-x:auto; overflow-y:hidden; gap:6px; scrollWidth=584; clientWidth=370` → 溢出可横滚。真实滚轮 `mouse.wheel(delta_x=180)` 后 `scrollLeft: 0 → 208`、`wheel_moved=true`；滚后可见标签含「穿搭、Coser、游戏/资讯」；`docSW=390`、`scrollX=0` 不变（标签滚动不带动页面横溢）。390 截图中可确认两列下拉、搜索框、标签条均在首屏内。
  - 标签隐藏合理：`平台`/`排序` label `display:none`，但 select 的 `aria-label` 保持；`clear button ✕` 在搜索框右侧可见。
- **固定顶栏不受影响/不被遮挡**：7 宽滚动到 y=420 后，顶栏 `position:sticky; z-index:40`；1440 顶栏 `(0,0) 1440×56`，390 为 `(0,0) 390×92`；命中点测试（1440 的 x360/x720/x1080；390 的 x97.5/x195/x292.5）全部 `inTopbar=true`，`topbarHeightUnchangedOK=true`。桌面滚动后 rail 仍 sticky at top=64；≤900 rail 非 sticky 正常随页面滚出（390 滚动 y=420 时 rail top=-270），不被顶栏盖住控件；截面无重叠。

---

## 5. 功能验收（全部通过，客户端只读）

基准锁定数据集：**165 人（Pixiv 153 / 小红书 12）**，取自 03:19:10 近加载快照；所有期望序列由同一浏览器上下文、相同 `zh-Hans-CN` locale/timezone 下独立复刻 `app/static/app.js` 的排序/过滤函数动态计算，然后与真实 DOM 的 `data-id` 顺序全量对比（不仅首屏）。

### 5.1 排序规则（读 `app/static/app.js` 后独立复刻）

- `name`：`a.name.localeCompare(b.name, 'zh-Hans-CN', {numeric:true, sensitivity:'base'})`
- `likes`：`artistWorkLikes(b) - artistWorkLikes(a) || cmpName(a,b)`；`artistWorkLikes` 将 `representative_works`（或 `works`/`latest_works`/`recent_works`）中每个作品 `likes || bookmarks || like_count` 求和，和为 0 时回退 `a.work_likes || a.likes`
- `followers`：`artistFollowers(b)-artistFollowers(a) || cmpName(a,b)`；`artistFollowers` 取 `stats.followers`（非 null），否则回退 `a.followers`
- `works`：`worksOf(b).length - worksOf(a).length || artistWorkLikes(b)-artistWorkLikes(a)`（作品数降序，并列按作品获赞，不按名字）
- `updated`：`(parseDate(b.last_updated)||0) - (parseDate(a.last_updated)||0) || artistIndex(a)-artistIndex(b)`；`artistIndex = Number(following_order)||9999`
- `order`（默认）：`artistIndex(a)-artistIndex(b) || cmpName(a,b)`
- 过滤：`platform` 精确匹配；`mainTagOf` 取 `main_tag`；搜索 `artistSearchText`（name/id/bio/location/platform label/main tag/style_tags/tags/作品标题）小写后按 q 的空白拆词，要求每个词都 `indexOf>=0`；`q` 为空等同无搜索。清空筛选的既有行为见 5.4。

### 5.2 默认态 / 平台 / 恢复

| 操作 | 结果 |
|---|---|
| 初始默认 | 平台=`全部平台`(value 全部)、排序=`默认顺序`(order)、搜索空、计数 `165位画师` / 165 卡；平台分布 `{Pixiv:153, 小红书:12}`；首 8：`木壴寸木壴寸, 理性全无, dcy11011, 黑猫野也, Komachan, 蕾克Rike, 矢泽律, rucaco/るかこ`；整组顺序与独立复刻一致 |
| 平台=小红书 | 计数 `12位画师` / 12 卡；每张卡平台标签均为 **小红书**（`platforms={"小红书":12}`），无 Pixiv 混入；首 8：`理性全无, 黑猫野也, 矢泽律, 小鼠牙, 让石妖怪, 昏迷客, Emily睡不醒, 御灵`；与期望一致 |
| 平台=全部 | 恢复 `165位画师` / 165 卡，首 8 与初始完全相同；整组与期望一致 |

### 5.3 六种排序（点击切换后实际 DOM 全量结果）

| 排序选项 | 实际首 6 / 关键证据 | 全量顺序 vs 复刻 |
|---|---|---|
| 名称 A→Z (`name`) | `.`, `=C.T.=`, `92M`, `爱吃桔子Shigure`, `安里衣子`, `霸王狗之神`；按展示名 locale 规则 | 165/165 一致 |
| 获赞最多 (`likes`) | `荻pote@1日目東ア04ab` 194820、`ほうき星` 183954、`MyungYi` 134921、`トリダモノ` 123752、`ひみつ` 116552、`sunhyunそんひょん` 105109；单调非增 `true` | 165/165 一致 |
| 粉丝最多 (`followers`) | `理性全无` 99689、`御灵` 92722、`娜娜孖好会穿` 74185、`黑猫野也` 65847、`矢泽律` 26033、`昏迷客` 10339；单调非增 `true` | 165/165 一致 |
| 作品最多 (`works`) | 首 6 与 likes 相同（均 6 部，按作品获赞降序）；作品数序列非增，并列项按作品获赞数 | 165/165 一致 |
| 最近更新 (`updated`) | `age fx`(1797621542000)、`面倒くさい`、`PDXen`、`霸王狗之神`、`Saeulju`、`HAKKUN / ハクン`；`last_updated` 时间降序、同时间戳按 `following_order` 升序 | 165/165 一致 |
| 默认顺序 (`order`) | 恢复首 8 `木壴寸木壴寸, 理性全无, dcy11011, 黑猫野也, Komachan, 蕾克Rike, 矢泽律, rucaco/るかこ`，与初始完全一致；`sort_restored_order` 整组等于初始 | 165/165 一致 |

所有切换后：`sort` 选中值/文本正确、`platform` 仍为全部、搜索仍空、卡片数 165 且是初始 165 个 id 的同一集合（无丢卡/重复卡）、计数文本=卡数。

### 5.4 平台+排序、搜索、空态、清空、重建、刷新

| 场景 | 实际结果（全部 PASS） |
|---|---|
| 小红书 + 名称 | 12 卡且全为小红书；首 8 `黑猫野也, 昏迷客, 理性全无, 娜娜孖好会穿, 清禾, 让石妖怪, 肉桂卷, 矢泽律`；整组=复刻；排序/平台选中文本 `小红书 (12)` / `名称 A→Z` |
| 小红书 + 获赞最多 | 12 卡全小红书；首 8 `矢泽律, 黑猫野也, 理性全无, 御灵, 昏迷客, 娜娜孖好会穿, 天乐, 小鼠牙`；整组=复刻 |
| 恢复平台=全部（排序保持 likes） | 165 卡；首 6 `荻pote…, ほうき星, MyungYi, トリダモノ, ひみつ, sunhyun…`；保持获赞排序而非回默认，整组=期望 |
| 搜索输入（平台=小红书、排序=name、输入 `理性`） | 1 卡 `理性全无`、`1位画师`；仍为小红书/名称；整组=期望。输入搜索**不重建 rail**（`railSame=true, searchSame=true, platformSame=true, activeId=artistsSearch`） |
| 搜索时切换排序（改为 likes） | 仍 1 卡 `理性全无`；平台小红书、搜索词 `理性` 均保持；整组=期望。改排序导致 rail 重建，但新位置控件仍带旧选中态（`platform=xiaohongshu`, `sort=likes`, `search=理性`） |
| 清空搜索（点搜索清除按钮） | search 变空；平台仍 `小红书 (12)`、排序仍 `获赞最多`；12 卡全小红书、首 6 `矢泽律, 黑猫野也, 理性全无, 御灵, 昏迷客, 娜娜孖好会穿`，整组=期望。**清空搜索只清 q，不清平台/排序** |
| 无结果空态（小红书+name，输入 `__qa_no_such_artist_9f3c__`） | 0 卡、`0位画师`、`empty-state` 显示；空态内「清空筛选」按钮可见（`[data-action=reset-artist-filters]` 唯一、可见） |
| 点「清空筛选」 | 既有行为：**平台→全部平台、排序→默认顺序(order)、搜索清空**；恢复 165 卡、首 8=默认；`empty=false`。此与历史 nav/旧版行为一致（与旧版对比未见差异）；平台/排序在清空筛选时也回默认，属现有行为（验收脚本记录，并非新 bug） |
| rail 重建 + 主标签 | 切换主标签「穿搭」触发 `.av-rail` DOM 重建：`railReplaced=true, platformReplaced=true, sortReplaced=true, oldPlatformConnected=false, new controls in new .av-rail-tools=true`；选中态保持（小红书 + name + 主标签穿搭）；结果 8 卡（小红书且穿搭），首 8 `黑猫野也, 理性全无, 娜娜孖好会穿, 清禾, 肉桂卷, 矢泽律, 小鼠牙, 御灵`=期望；返回主标签「全部」后仍保持 xhs+name，12 卡=期望。排序切换触发的 rail 重建同样保留新位置控件与选中态 |
| 回到默认后 reload | 先恢复全部/order（165 卡），再 `page.reload()`：平台 `全部平台`、排序 `默认顺序`、搜索空、active rail=`["全部"]`、计数 `168位画师`/168 卡（数据已由 165 涨到 168）；平台分布 `{Pixiv:156, 小红书:12}`；首 8 为默认顺序；整组与 reload 后 API 快照复刻一致（`missing_from_api=[]`）；新结构仍在（rail 1 个、控件仍在 rail-tools、toolbar select 0、全页 select 2）；计数一致；无 error |

**事务性/幂等**：每一步切换后 `STATE_JS` 即时读取真实 DOM，全部断言贯穿「实际 DOM id 序列 == 独立复刻期望 id 序列」；最终在过滤态（小红书/名称）结束验收并关闭浏览器，未持久化任何客户端状态到服务端。

---

## 6. 回归 `verify_nav.py`（隔离输出，不覆盖原产物）

命令：`python -X utf8 tools/verify_nav.py --out data/logs/_artist_sort_nav_recheck --quiet`
产出：`data/logs/_artist_sort_nav_recheck/verify_nav.json`（214 checks + 32 张截图），`data/logs/_artist_sort_nav_recheck.log`。耗时 **65.6 s**，运行时间约 03:15:28–03:16:34。

- **总：PASS=211 / FAIL=3 / 214**。
- 分组：结构与几何 16/16、弹窗 4/4、刷新 6/6、路由/激活 36/36、各页基本渲染 6/6、抽屉 3/3、brand 1/1、关注空态/badge 8/8、响应式矩阵 90/90、响应式路由扫描 16/16、错误分类 5/5 全部 PASS；390 移动导航 18/19；关注 badge 0/1；真实数据 2/3。
- **3 个 FAIL（逐条）**，全部是**并发外部数据写入造成的跨时刻计数不一致**，不是布局/功能回归：
  1. `following-badge-real`：`following` 导航 badge 文本 `78` / title `78 位关注画师尚未加入档案`，而同期列表行数 `rows=215`；因真实数据批处理/刷新使关注状态与 badge 不同步。
  2. `mobile-following-content-badge`：390 移动导航 `following` 内容 badge `76`（title 76），`rows=215`；同一并发竞态。
  3. `real-artists-badge-matches-api`：DOM 画师徽标 `149` vs 同一轮 `/api/artists` total `153`；期间真实数据从 149→153 变化。
- **与控件迁移的关系**：顶栏结构、响应式矩阵 90/90、路由/激活 36/36、抽屉/弹窗/刷新/brand/空态/错误分类全部 PASS；未出现 `topbar` 被新 rail 控件遮挡或布局错位。3 个失败均为真实数据不同来源/时刻读取的数值不一致，建议在用户批处理结束后重跑 `verify_nav.py --out` 以确认数值收敛；本报告不把该 3 项写成通过。原始 nav 产物 `app/screenshots/nav` 与 `data/logs/verify_nav.json` 未被覆盖（只读引用旧图 md5 `3adf528986866a97c8fad27a9c7ba050` 作改前对照）。

---

## 7. 截图清单（最终产物 `app/screenshots/artist-sort/`）

全部为真实浏览器 viewport 截图（`full_page=False`，非整页），无修饰、未裁剪；状态标注来自脚本 `screenshots[].state`。大小/尺寸实测如下：

| 文件（`app/screenshots/artist-sort/`） | 像素尺寸 | 状态/说明 | 大小 | md5 |
|---|---|---|---|---|
| `artists-1440x900.png` | 1440×900 | 改后默认态（平台全部/排序默认/搜索空/主标签全部） | 985,170 B | `c14526bed1cf249c59f3152f68ca5db2` |
| `artists-1276x917.png` | 1276×917 | 改后默认态（对应用户截图尺寸） | 1,058,835 B | `1a53cee4ad03e8dc5fbfbfe30292c140` |
| `artists-1180x800.png` | 1180×800 | 改后默认态（152px rail 边界） | 786,756 B | `e31a2a4cb210dd788421f064a964dab3` |
| `artists-1024x768.png` | 1024×768 | 改后默认态（152px rail） | 690,102 B | `23ca5c3c396eb998f5054ec921b92dff` |
| `artists-900x700.png` | 900×700 | 改后默认态（≤900 全宽两列 + 标签横滚） | 494,055 B | `1ff849c6efb36b61cd1058eb87da8422` |
| `artists-760x700.png` | 760×700 | 改后默认态（窄屏两列；顶栏两行 92px） | 372,100 B | `4ea7bd3217d92129f58124bf7d520892` |
| `artists-390x844.png` | 390×844 | 改后默认态（移动两列 182px；搜索/标签/卡首行可见） | 265,770 B | `c91e55f762c305e415925ff16e6a8584` |
| `artists-1440x900-filtered-labeled.png` | 1440×900 | 小红书 + 名称 A→Z 过滤后（12 人；选中态与结果） | 474,968 B | `88816fe6b07673b7953c733c1d7ef035` |
| `before-1440x900.png` | 1440×900 | **改前对照**（旧布局：平台/排序在顶部 toolbar；164px 左栏只有分类） | 1,149,754 B | `0ae907fd70bd926611d4657804fae8db` |
| `before-390x844.png` | 390×844 | **改前对照**（旧布局移动端：平台/排序在 toolbar；分类条下无工具） | 273,152 B | `de93197b7e47b2d9c5802d6516f1fa93` |

- **改前对照来源与限制**：`before-*` 两张为 `rail-tools-dev` 在旧 `app.js/cold.css` 下于 2026-12-19 02:48:56~57 采集（`data/logs/_rail_dev_before_1440x900.png`、`_rail_dev_before_390x844.png`），QA 仅原样复制并核对 md5 一致；**不是 QA 独立拍摄**。QA 自己的改前探针在 02:51 留下 `data/logs/_artist_sort_probe.py` 与 `_artist_sort_probe.out.txt`（当时仍为旧布局，记录了旧 toolbar select 行为）。
- **没有 `before-1276x917.png`**：dev 当时只拍了 1440/390；旧版 nav 截图 `app/screenshots/nav/artists-1440x900.png`（02:30，旧布局 toolbar 内可见两个 select，md5 `3adf528986866a97c8fad27a9c7ba050`）可作第三对照引用（不复制）。任务书红框截图本身未入库，仅作需求参照。
- 视觉抽查：QA 实际打开查看了 `artists-1440x900.png` 与 `artists-390x844.png`：1440 下平台/排序位于左栏分类下方、native 下拉带 chevron；390 下两列完整、✕ 与搜索框可见、标签为横向条、首行两卡正常。截图中的真实人数 165 是 03:19 快照（之后已增长）。

---

## 8. 验收迭代/异常记录（透明性，非产品缺陷）

1. **脚本首跑 03:09:29–03:10:19**：`EXIT=2`、PASS=226/FAIL=12/DRIFT=4，未写出 JSON（`KeyError: 'activeRail'` 于 03:10:19 停在 reload 检查）。其中 7× `toolbar_only_search_no_select` 是脚本把搜索框的清除按钮计成「额外交互」；7× `first_row_present_not_lost` 是脚本误要求桌面左栏 tools 在卡片上方；`updated` 第 97 位差异是复刻输入用了 DOM 默认顺序而非 API 原始顺序（同时间戳+同 following_order 的稳定排序 tie）。均为 QA 脚本问题，已修正；日志续存在 `_artist_sort_after.log`（被最终轮覆盖）与 transient 副本。
2. **03:14:15–03:14:47 轮**：所有 249 项检查 PASS、5 DRIFT，但脚本写 JSON 时 `report["audit"]` 放了不可序列化的 Audit 对象，`TypeError: Object of type Audit is not JSON serializable` 导致 `EXIT=2`、JSON 未落盘；已移除该对象字段并重跑。
3. **03:15:28–03:16:09 轮（已落盘，保留为 transient 副本）**：`EXIT=1`、PASS=244/FAIL=5/DRIFT=5，JSON 为 `data/logs/_artist_sort_after/artist-sort-after-run_0315_transient.json`，日志副本 `data/logs/_artist_sort_run_0315_transient.log`。5 个 FAIL 是 `fn.sort.likes.order_matches_appjs_rule`、`fn.sort.likes.metric_monotonic_non_increasing`、`fn.sort.works.order_matches_appjs_rule`、`fn.sort.works.metric_monotonic_non_increasing`、`fn.combo.all_likes.keeps_sort`。**原因**：该轮初始 DOM 03:15:31 为 149 人，脚本在 14 s 几何矩阵之后的 03:15:45 才取 API 快照（服务端 `generated_at 03:15:32` total 150）；期间外部用户批量操作更新了既有画师的作品/获赞数据（149→150 及指标变化），导致以「较新 API」推导的期望与「页面较早加载的 store」实际排序不一致，并非排序功能回归。当时立即用独立复现核验：03:17:34 现场页面/API 均 158 人时 likes、works 实际与复刻全量一致、无单调性违例；03:19:10 最终轮把快照提前到初始 DOM 刚加载完（与页面同代数据 165），likes/works 等全部 249 项 PASS。该副本保留供审计，不应当作最终结论。
4. **最终轮 03:19:07–03:19:45**：`EXIT=0`，PASS=249/FAIL=0/DRIFT=5，JSON 成功落盘（`artist-sort-after.json`）；本报告结论以此轮为准。
5. **其他已知限制**：
   - 数据仍在用户批量更新（03:20:44 已达 174 人/722 作品）；本报告的数值仅代表对应时刻。重跑时所有“当前人数”类断言会动态跟随 API 快照，只有冻结基线五项会继续 DRIFT。
   - `updated` 排序在同时间戳且同 `following_order` 的 tie 上依赖原始 catalog 顺序（app.js 比较器没有名字 tie-break）；QA 复刻使用同轮 API 原始顺序作为稳定排序输入，故最终轮一致。这属于现有排序规则/既有数据形态，不是本次控件迁移引入的 bug。
   - 截图未做像素级 diff（改前/改后页面数据量不同，不能直接 diff）；对照为视觉/布局结构对照。
   - 本机无真实触摸屏输入；390 标签横滚用 Playwright 真实 wheel 事件 + `scrollLeft`/`scrollX` 数据验证（未模拟手指触摸手势）；下拉选项通过原生 select 程序设置 + 真实 `input/change` 事件并读回 DOM，未对原生下拉弹层做像素测试。
   - `verify_nav` 的 3 个计数类 FAIL 未在批处理结束后重跑收敛（时间与外部数据持续变化）；结论仅限「非布局/路由/抽屉回归」，不作 nav 全绿声明。
   - before 截图由 dev 采集、非 QA 独立改前拍摄；无 1276 改前图（见截图清单）。

---

## 9. 重新运行命令

在仓库根目录 `G:\画师收集器`（Windows，系统 Python 已装 Playwright + 本机 Edge）：

```bash
# 最终验收轮（约 40–50s；自动截 7 宽 + 过滤态图，更新 JSON/LOG；只读，不写业务数据）
python -X utf8 tools/verify_artist_sort.py --phase after \
  --out data/logs/_artist_sort_after \
  --shots app/screenshots/artist-sort \
  > data/logs/_artist_sort_after.log 2>&1

# 也可指定独立目录留档（不覆盖上一轮）：
python -X utf8 tools/verify_artist_sort.py --phase after \
  --out data/logs/_artist_sort_after_recheck \
  --shots data/logs/_artist_sort_after_recheck/shots

# 改前探针模式（只做旧布局探针记录；注意：当前仓库已是新布局，现在跑不会还原改前 DOM，
# 仅用于在回退到旧静态文件时复现改前证据）
python -X utf8 tools/verify_artist_sort.py --phase before --out data/logs/_artist_sort_before_probe

# 顶栏/路由/抽屉回归（约 66s；务必用隔离 --out，避免覆盖 app/screenshots/nav 与 data/logs/verify_nav.json）
python -X utf8 tools/verify_nav.py --out data/logs/_artist_sort_nav_recheck --quiet \
  > data/logs/_artist_sort_nav_recheck.log 2>&1
```

- 脚本参数：`--base-url`（默认 `http://127.0.0.1:8788`）、`--edge`（默认 `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`）、`--phase after|before`、`--out`、`--shots`、`--json-out`。
- 退出码：after 模式 `FAIL>0` 返回 1；异常返回 2；全 PASS 返回 0。DRIFT 不影响退出码（单列）；`verify_nav.py` 的 FAIL 返回非 0（本次因其 3 个外部计数竞态返回 1）。
- 期望的冻结基线（`FROZEN`）为 `{51, 227, 39, 12, 24}`，仅用于 DRIFT 标注；真实人数/比例按运行时 API 动态取。

---

## 10. 最终判定

| 验收维度 | 结果 |
|---|---|
| 结构（rail-tools 位置、旧 toolbar 无 select、唯一 DOM、属性、桌面标签） | **PASS（7/7 宽度）** |
| 几何（7 宽无横溢/无重叠/全在 rail 与视口内/首行未丢/桌面可读/390 双列+标签横滚+搜索/顶栏） | **PASS（177 项结构+几何全 PASS）** |
| 功能（默认 165、小红书 12 全小红书、全部恢复、6 排序、组合、搜索保持、清空搜索、空态重置、rail 重建选中态、reload） | **PASS（65 项 fn PASS）** |
| 网络/错误只读（3769 GET、0 非只读、0 guard block、0 unexpected、51 本地头像 404 单独归类、0 i.pximg） | **PASS** |
| 数据只读/外部漂移（5 项冻结值 DRIFT） | **DRIFT，不计 FAIL**；外部用户批量导入所致，非 QA 写入 |
| nav 回归 | 211/214 PASS；3 FAIL 为外部并发数据计数竞态（badge/row/API 不同步），无顶栏/路由/抽屉/响应式失败 |
| 总体 | **产品功能与布局验收通过，可交付**；无阻断 bug、无待修复项。建议在用户批量导入结束后重跑一次 `verify_nav --out` 确认 3 个计数类 FAIL 消失。 |

*报告生成：rail-tools-qa，2026-12-19 03:22 (+08)。*
