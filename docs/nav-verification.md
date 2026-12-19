# 横向顶栏改造 · 独立验收报告（nav-qa）

> 结论：**214 / 214 PASS，0 FAIL**（退出码 0，实测 62.4 s，2026-12-19 02:31:26 +08:00）。
> 验收对象为真实运行中的 `http://127.0.0.1:8788`（未重启/未换端口/未写真实 data），无头 Microsoft Edge + Playwright，`locale=zh-CN`。
> 验收时冻结版本：`app/static/index.html` 1582 B / mtime 01:48:48；`app/static/app.js` 306567 B / mtime 02:09:23 / sha256 `638457d7…29970`；`app/static/cold.css` 207129 B / mtime 02:12:03 / sha256 `aa0c0fe0da14733517cbb5b7b01809d377966d23f6de8acad24b781cad18ac4f`。最终截图生成于 02:31，晚于冻结时间。

## 1. 交付物与证据路径

| 产物 | 路径 | 说明 |
| --- | --- | --- |
| 可重跑只读验收脚本 | `tools/verify_nav.py` | headless Edge；默认写 `app/screenshots/nav/`；非 GET 一律中止并记失败 |
| 机器可读结果 | `app/screenshots/nav/verify_nav.json` | 214 条逐项 check、观测值、真实 API/DOM 计数、事件分类、截图索引 |
| 最终 stdout | `data/logs/_nav_verify_final_out.txt` | 分组 PASS/FAIL 与 exit code 0 |
| 代表性截图 | `app/screenshots/nav/*.png` | 当前 **31** 张唯一 PNG；脚本截图数组 32 条对应 30 张（`home-900x700.png`、`home-860x700.png` 各被矩阵和路由扫描同路径重拍覆盖），另加 1 张补充截图 `settings-plugin-card-1440x900.png` |
| 数据完整性输出 | `data/logs/_nav_check_data.txt` | `python -X utf8 tools/check_data.py`，exit 0，`ALL OK` |
| 插件卡补充截图探针 | `data/logs/_nav_settings_card_probe.txt` | 只读打开设置→滚动到插件卡→截图；无 pageerror |
| 改造前基线 | `data/logs/_nav_qa_before_1440x900.png`、`_nav_qa_before_390x844.png`、`_nav_qa_before_artists_1440x900.png` | 基线截图/脚本 `_nav_qa_before.py`，供对照旧左侧栏 |
| 样式自测旁证 | `data/logs/_nav_style_report.json`、`_nav_style_active.json` 等 | nav-styles 提供；本报告独立数据以 `verify_nav.json` 为准 |

重跑命令（约 62 s；只读；不点抓取/删除/Eagle 同步/保存设置）：

```powershell
python -X utf8 tools/verify_nav.py
# 可选：--out <dir> --base-url http://127.0.0.1:8788 --edge <msedge.exe 路径> --quiet
# 退出码：0 = 全部 PASS；1 = 有 FAIL；2 = Playwright 不可导入
```

脚本安全保护：Playwright 对全部请求加 route guard；只放行 GET/HEAD/OPTIONS，任何非 GET 直接 `abort` 并单独记录（本次 **0 条**，非 GET 尝试也是 0）。唯一 mock：在**独立浏览器上下文**中仅对 `GET /api/following` 返回空 payload（`total=0/new_count=0/archived_count=0/entries=[]`），用于关注空态与“空收件箱无 badge”；真实收件箱未被修改。脚本不保存 settings、不触发导入/抓取/删除/Eagle 同步，不写 `data/` 真实内容。

## 2. 验收汇总（真实 8788）

| 分组 | PASS | FAIL | 主要证据数字 |
| --- | ---: | ---: | --- |
| 结构与几何（1440×900） | 16 | 0 | `#sidebar` 在 `#topbar` 内；`aside.sidebar=0`；brand/5 项/添加/同步 chip/刷新均在顶栏 |
| 交互：添加画师弹窗 | 4 | 0 | 打开标题“导入一位新画师”；Esc 关；关闭按钮关；hash 保持 `#/home` |
| 交互：刷新按钮 | 6 | 0 | 独立复测 6/6；6 个 GET、0 非 GET、toast `已刷新`；修复后整体 9/9（见 §4） |
| 路由/激活 | 36 | 0 | 5 路由 + 首页 + brand/prefix 复测；各页唯一 `is-active` + `aria-current=page` |
| 各页基本渲染 | 6 | 0 | 画师/关注/爬虫/Eagle/设置根节点、标题、内容；设置插件卡存在 |
| 交互：抽屉 | 3 | 0 | 第一张卡打开；Esc 关；真实鼠标点遮罩关；hash/active 保持 |
| 交互：关注 badge（真实） | 1 | 0 | `.nav-item[data-nav="following"]` 显示 `99+`，title“176 位关注画师尚未加入档案” |
| 交互：brand | 1 | 0 | `#/settings` → 点击 `.brand` → `#/artists` / active=artists |
| 关注空态 / badge（隔离） | 8 | 0 | 1440：空态标题/4 步骤/0 行；**无 badge**；设置链接→插件卡；390：无横溢、无 badge |
| 响应式矩阵（14 宽） | 90 | 0 | 每宽 6 项检查；无页面横溢/无控件重叠/无标签截断/两行几何/无旧 sidebar 留白 |
| 390 移动导航 | 19 | 0 | 真实 pointer 横滑点击全部 5 项；active 自动滚入；无页面横溢 |
| 响应式路由扫描 | 16 | 0 | 1024×768 / 900×700 / 860×700 / 762×700 的 16 个布局点 |
| 真实数据计数 | 3 | 0 | 导航 badge 51 / 99+ / 3 与 API 及 DOM 行数一致 |
| 错误分类 | 5 | 0 | unexpected pageerror/console/HTTP/requestfailed 全 0；非 GET 0 |
| **合计** | **214** | **0** | 62.4 s；`verify_nav.json` `pass=214, fail=0` |

### 2.1 结构（1440×900，真实初始 `/` → `#/home`）

- `#topbar`：`<header id="topbar" class="topbar">`，`position:sticky`，rect `(0,0,1440,56)`，flex 单行，padding `0 24px`，gap 14，z-index 40。
- `#sidebar`：`<nav id="sidebar" class="nav sidebar-nav">`，**`position:static`、位于 `#topbar` 内**，rect `(146,0,570.1,55)`，`scrollWidth=570 / clientWidth=570`；`document.querySelector('aside.sidebar') == null`，`.sidebar` 类旧 aside 数量 0，旧 `sidebar-inner/sidebar-foot/mobile-menu-btn/topbar-title/topbar-left/sidebarScrim` 均不存在。首页 DOM 中唯一 `<aside>` 是页面自身内容，不属于导航，不计旧侧栏。
- `#main`：rect `(0,56,1440,…)`，`margin-left=0px`，`padding-left/right=24px`；首页首个 view `.hm-view.hm-home` rect 起点 `(24,78)` → **主内容从主区 padding 起，无旧 sidebar 宽度空隙**，view 宽 1392 正好 = 1440−2×24。
- 5 个 `.nav-item` 顺序 `artists → following → crawler → eagle → settings`，href 依序 `#/artists`、`#/following`、`#/crawler`、`#/eagle`、`#/settings`；全部 `tabIndex=0`。
- 1440 横排几何（`y=10.5` 全同、高 34、中心 27.5 与 brand 中心 27.5 一致）：

| 项 | rect x / 宽 | label scrollWidth/clientWidth | badge | 激活（对应路由时） |
| --- | --- | --- | --- | --- |
| 画师档案 | x=146.0 / 125.5 | 53 / 53 | 51 | `aria-current=page` + `.is-active` |
| 关注列表 | x=274.4 / 133.5 | 53 / 53 | 99+（title 完整） | 同上 |
| 爬虫列表 | x=410.9 / 120.5 | 53 / 53 | 3 | 同上 |
| Eagle 档案 | x=534.5 / 108.4 | 64 / 64 | — | 同上 |
| 设置 | x=645.8 / 70.3 | 26 / 26 | — | 同上 |

- 标签无截断：全部 `label.scrollWidth <= label.clientWidth+1`（逐项 53/53、53/53、53/53、64/64、26/26），item 自身 `scrollWidth<=clientWidth+1`；截图中 5 项文字、图标、badge、`Eagle 档案` 均完整可读。
- 右侧控件：brand rect `(24,9.5,108,36)`；add `(1143.2,11.5,93.5,32)`；sync chip `(1244.7,11.5,133.3,32)`；refresh `(1384,11.5,32,32)`。固定控件均在视口内，两两矩形无重叠（leaf 两两检查，含 nav item 与 brand/add/chip/refresh；无重叠 0）；同一 56px 顶栏内水平中线一致。
- 顶栏截图：`topbar-1440x900.png`（clip `0,0,1440×56`）为画师档案激活态；5 项文字与 badge 完整，右侧无覆盖。

### 2.2 路由点击与 active 高亮（真实 8788）

逐项真实点击 `#sidebar .nav-item[data-nav=…]`，检查 `location.hash`、`.is-active` **唯一且正确**、`aria-current="page"` 同步、页面根节点唯一且渲染、标题/内容与截图：

| 点击 / 到达 | hash | 唯一 active + aria-current | 根节点 / 标题证据 |
| --- | --- | --- | --- |
| 画师档案 | `#/artists` | artists / artists | `.av-view` 可见；h1“画师档案”；51 张 `.artist-card`；title 含“画师档案” |
| 关注列表 | `#/following` | following / following | `.following-view` 可见；h1“关注列表”；真实 215 行；badge `99+` |
| 爬虫列表 | `#/crawler` | crawler / crawler | `.crawler-page` 可见；h1“爬虫列表”；badge `3` |
| Eagle 档案 | `#/eagle` | eagle / eagle | `.eg-view` 可见；h1 含“Eagle 档案”；title 含 Eagle |
| 设置 | `#/settings` | settings / settings | `.st-view` 可见；h1“设置”；插件卡存在 |
| 顶栏 brand（从设置页） | `#/artists` | artists / artists | 真实点击 `.brand` 后 hash/active/aria 正确，`.av-view` 渲染 |
| 初始首页 `/` | `#/home` | 无强制 active（0 项；符合既有权信息架构，首页不在 5 项菜单中） | `.hm-view.hm-home` 可见；title“画师收集器” |

每个路由页同时断言：view 唯一显示、main 单子节点、view 在 topbar 下方（无重叠，首页 view.top−topbar.bottom = 22px top padding 的一部分）、`main.x=0`、main 宽 = topbar 宽。各页 console/pageerror/失败请求归入 §5。

### 2.3 交互

- **添加画师弹窗**：点击 `#topbar .topbar-add-btn` → `#modalRoot .modal-layer` 可见；标题 `导入一位新画师`；关闭按钮 `aria-label` 含“关闭”。按 `Escape` 后 modal 移除、hash `#/home`、body 恢复；重新打开后点击 `.modal-close[data-action="close-modal"]` 同样关闭并回到首页。全程未提交表单、无非 GET。
- **刷新按钮（修复后独立复测 6/6）**：点击 `#topbar .topbar-refresh` 前存在且 enabled；点击后 toast 文本 `已刷新`，class `toast toast-ok`，`data-toast-kind=ok`，`role=status`；本轮实际 API 调用序列：
  `GET /api/artists` → `GET /api/settings` → `GET /api/sync/status` → `GET /api/eagle/status` → `GET /api/crawler/status` → `GET /api/following`，共 **6 个 GET、0 非 GET**；完成后按钮恢复 enabled（无残留下拉/卡死），5 个 nav item 与 `#/home` 视图保持。修复前曾出现 `reloadCatalogAndStatuses is not defined`，由 nav-frontend 修复；其自测报告 **9/9 PASS**（含 in-flight disabled/spin、busy 重派发不新增请求等，QA 独立脚本未重复覆盖这 3 项细粒度检查）。本报告 6/6 + 全程 console 0 unexpected 为修复后独立通过证据。
- **画师档案抽屉**：真实点击 `#main .av-view .artist-card` 第一张（aria-label `打开画师 木壴寸木壴寸 的档案，主标签 插画师`）→ `#drawerRoot .drawer-layer` 可见，`.drawer-name` = `木壴寸木壴寸`，抽屉 720×900 从右展开（稳定后 x=720..1440），关闭按钮 aria-label 含关闭，body 锁定滚动。`Escape` 关闭后 drawer 移除、hash `#/artists`、active 仍 artists。重新打开后，真实鼠标点击稳定后的遮罩点 `(4,4)`（`elementFromPoint` 命中 `.drawer-scrim`）→ drawer 关闭、路由/active/aria 保持、body 恢复。
- **brand**：`#/settings` 点 `.brand` → `#/artists`，唯一 active/aria=artists；390 下同样从 settings 点 brand → artists，且 active 自动滚入导航滚动视口。
- **设置页插件卡**：`[data-testid="settings-extension-card"]` 存在且可见，标题 `Chrome 关注采集插件`，4 个 `.st-ext-step`（打开扩展页并启用开发者模式 / 加载已解压的扩展程序 / 在关注页用插件采集 / 回关注列表整理）。首屏 1440×900 时其 rect 起点 `(24,845,1392,338)`，只露出卡片头部；`scroll_into_view_if_needed` 后 scrollY=283，卡片 rect `(24,562,1392,338)` 完整入视口，截图 `settings-plugin-card-1440x900.png`，页面无 pageerror，active/aria=settings。→ **可到达且内容完整**。
- **关注 badge 真实 vs 空收件箱**：真实 `/api/following`：`total=215, new_count=176, archived_count=39, updated_at=2026-12-19 01:49:41`；DOM 215 行，badge 文本 `99+`，title `176 位关注画师尚未加入档案`，与 `new_count>99` 一致。隔离空收件箱：以下 `/api/following` payload 只在 mock context 生效：`total=0,new_count=0,archived_count=0,entries=[]`；实际 DOM 0 行、`[data-testid="following-empty"]` 可见、`.fg-empty-title` = `关注列表还是空的`、4 步、`.nav-item[data-nav="following"]` 存在、**badge 不存在**（`badgeExists=false`, `badgeCount=0`）；无 console/pageerror。空态里“查看插件安装步骤”是 `#/settings` 链接；点击它到达设置并见插件卡。1440 与 390 mock 截图均已保存（见 §6）。

## 3. 响应式宽度矩阵（真实首页 `/`，14 个视口）

每宽至少检查：`documentElement.scrollWidth <= innerWidth` 且 `body.scrollWidth <= innerWidth`；顶栏固定控件在视口内且两两不重叠；5 个 nav 标签/item 不被裁切；>860 单行、≤860 两行；≤860 第二行 nav 可滚动或全部完整可见；点击目标移动端 ≥36px；`#main.x=0`、首 view 左缘 = main padding、右缘不超视口。

| 视口 W×H | docSW / bodySW | topbar 高 | nav sw/cw | 行/项 y | nav 项高 | add / chip / refresh 宽×高 | 首 view left / main paddingLeft | 结论 |
| --- | --- | ---: | --- | --- | ---: | --- | --- | --- |
| 1440×900 | 1440 / 1440 | 56 | 570/570 | 单行 y=10.5 | 34 | 93.5×32 / 133.3×32 / 32×32 | 24 / 24 | PASS（桌面紧凑，设计预期） |
| 1280×800 | 1280 / 1280 | 56 | 570/570 | 单行 y=10.5 | 34 | 93.5×32 / 133.3×32 / 32×32 | 24 / 24 | PASS |
| 1150×800 | 1150 / 1150 | 56 | 570/570 | 单行 y=10.5 | 34 | 93.5×32 / 133.3×32 / 32×32 | 20 / 20 | PASS |
| 1121×800 | 1121 / 1121 | 56 | 570/570 | 单行 y=10.5 | 34 | 93.5×32 / 133.3×32 / 32×32 | 20 / 20 | PASS（断点上沿） |
| 1120×800 | 1120 / 1120 | 56 | 521/521 | 单行 y=10.5 | 34 | 88.5×32 / 129.3×32 / 32×32 | 20 / 20 | PASS（紧凑档） |
| 1024×768 | 1024 / 1024 | 56 | 521/521 | 单行 y=10.5 | 34 | 88.5×32 / 129.3×32 / 32×32 | 18 / 18 | PASS |
| 960×700 | 960 / 960 | 56 | 521/521 | 单行 y=10.5 | 34 | 32×32 / 32×32 / 32×32 | 18 / 18 | PASS（右侧仅图标） |
| 900×700 | 900 / 900 | 56 | 521/521 | 单行 y=10.5 | 34 | 32×32 / 32×32 / 32×32 | 18 / 18 | PASS |
| 861×700 | 861 / 861 | 56 | 521/521 | 单行 y=10.5 | 34 | 32×32 / 32×32 / 32×32 | 18 / 18 | PASS（单行下沿） |
| 860×700 | 860 / 860 | 95 | 836/836 | 两行 y=52 | 36 | 36×36 / 36×36 / 36×36 | 18 / 18 | PASS（断点上沿，无滚动全部可见） |
| 800×700 | 800 / 800 | 95 | 776/776 | 两行 y=52 | 36 | 36×36 / 36×36 / 36×36 | 18 / 18 | PASS |
| 762×700 | 762 / 762 | 95 | 738/738 | 两行 y=52 | 36 | 36×36 / 36×36 / 36×36 | 18 / 18 | PASS（第二行正好全部可见） |
| 760×700 | 760 / 760 | 92 | 740/740 | 两行 y=50 | 36 | 36×36 / 36×36 / 36×36 | 12 / 12 | PASS（≤760 断点，全部可见） |
| 390×844 | 390 / 390 | 92 | **529/370** | 两行 y=50 | 36 | 36×36 / 36×36 / 36×36 | 10 / 10 | PASS；nav 可横滚（maxScroll=159px） |

逐宽结果：`docSW == bodySW == innerWidth`，所有 14 宽通过（无页面横向溢出）；`outFixed=[]`、`overlaps=[]`；5 项标签均 `scrollWidth<=clientWidth+1`、item 自身不裁切；>860 的所有宽 5 项全部完整可见且 `canScroll=false`；≤860 的 860/800/762 5 项全部完整可见，760 亦完整可见（`nav sw=cw=740`），390 通过容器内横滚（见 §3.1）。`#main.x=0`、`main.w==innerWidth`，首 view.left 等于对应 padding（24/20/18/12/10），右缘均不超视口 → 无旧 sidebar 留白。响应式检查 6 组×15 宽 = 90 项全 PASS（其中 5 组对应 14 宽 + 每组公共项，实际为逐宽检查）。

**点击目标口径（Lead 02:24 最终拍板）**：仅移动端 ≤860/≤760 的 nav-item 与 add/chip/refresh 要求 ≥36px → 实测 860/800/762：nav 36px、三控件 36×36；760/390：nav 36px、三控件 36×36，**全部达标 PASS**。>860 桌面/紧凑档：nav 34px、add/chip/refresh 32×32（添加按钮宽 93.5/88.5 或 32，chip 133.3/129.3 或 32），属**预期紧凑设计**，不作失败；记录为设计预期备注。1440 画面中这些控件均有足够点击面积与可见标签/图标，无重叠。

### 3.1 390×844 移动导航真实横滑 + active 自动滚入

方法：每轮先由只读 JS 将 `#sidebar.scrollLeft=0` 复位到初始位置；当项不完整在 nav 滚动视口内时，用 Playwright `locator.scroll_into_view_if_needed()`（真实滚动容器，不使用改样式的 hack）后，用**真实鼠标 pointer** 的 `locator.click()` 点击该项；随后等待 hash、视图根节点与数据渲染，读取 post-click DOM 几何。每轮同时记录 `documentElement/body.scrollWidth` 与 active/aria。

| 顺序 | 项 | 初始是否需滚 | scrollLeft 复位 0 → 滚入后 → 路由后 | 点击前项 rect (x,y,w,h) | 点击后 hash / active=aria | 点击后 active 完整在 nav 内 | docSW/bodySW |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 画师档案 | 否（首屏可见） | 0 → 0 → 0 | (10,50,117.8,36) | `#/artists` / artists | 是 | 390/390 |
| 2 | 关注列表 | 否（首屏可见） | 0 → 0 → 0 | (129.8,50,125.5,36) | `#/following` / following | 是（行数 215/ badge 99+） | 390/390 |
| 3 | 爬虫列表 | 否（首屏可见） | 0 → 0 → 0 | (257.3,50,112.5,36) | `#/crawler` / crawler | 是 | 390/390 |
| 4 | Eagle 档案 | **是** | **0 → 93 → 160** | (278.8,50,100.9,36) | `#/eagle` / eagle | 是 | 390/390 |
| 5 | 设置 | **是** | **0 → 160 → 159** | (316.2,50,64.3,36) | `#/settings` / settings | 是 | 390/390 |

- 5 项全部通过真实 pointer 横滑到、点击成功，hash、唯一 active、aria-current 正确，视图渲染，无页面横溢（每轮 docSW=bodySW=390）。
- 两项需要从初始位置横滑：Eagle（0→93）、Settings（0→160）；滚动容器 `overflow-x:auto`，`nav.sw=529, nav.cw=370, maxScroll=159`。因每轮复位到 0，证明两者都能从初始滚动位置独立可达，而非仅依赖上一项残留位置。
- **active 自动滚入**：点击 Eagle 后路由渲染将 `scrollLeft` 从 93 进一步调到 160，active Eagle 完整入滚动视口；Settings 同理最终 `scrollLeft=159`，active Settings 完整可见（本脚本每轮 `active_in_nav_after_click=True`；nav-styles 同布局补测 active rect：Eagle 211.8..314.17、Settings 315.7..379.95，容器右界 380，均在 nav 内）。点击 Settings 后截图 `settings-390x844.png` 可见顶栏第二行自动右移，设置高亮且完整可见；`artists-390x844.png`、`following-390x844.png` 分别显示对应 active。
- 390 品牌点击：从 `#/settings` 点 `.brand` → `#/artists`，active=artists 并自动滚入完整可见。
- 390 关注真实页：215 行、badge `99+`；内容与顶栏无重叠、无页面横溢。

## 4. 响应式路由扫描（非首页各页无溢出）

对 1024×768、900×700、860×700、762×700 先在首页，再逐项真实点击导航进入对应路由，检查 hash/active/aria、根节点可见、`docSW/bodySW<=width`、根节点左右在视口内、main 全宽 x=0、固定控件不越界/不重叠：

- 1024×768：`/`、`/artists`、`/following`、`/crawler`、`/eagle`、`/settings` 全 PASS（1024×768 共 6 点）。
- 900×700：`/`、`/following` 全 PASS（2 点）。
- 860×700：`/`、`/following` 全 PASS（2 点）。
- 762×700：`/`、`/artists`、`/following`、`/crawler`、`/eagle`、`/settings` 全 PASS（6 点）。
- 合计 16 点 PASS；每点同时记录 active、docSW/bodySW、rootRect、mainRect，截图对应各页文件名见 §6。

## 5. 真实数据与错误/请求分类

### 5.1 只读真实数据快照（最终验收时，页面内 GET；不代表写操作）

`/api/artists`：`total=51`，`stats.total_artists=51`（artists 40 + influencers 11），`stats.total_works=227`，`last_updated=2026-12-19 01:49:26`。
`/api/following`：`total=215`，`new_count=176`，`archived_count=39`，`updated_at=2026-12-19 01:49:41`，每行 entry 数=215（DOM 行数 215）。
`/api/eagle/status`：`state.items_imported=145`，`folders=3`，`crawler_artists=3`，最近同步 01:50 左右。
DOM 导航 badge：画师档案 `51`；关注 `99+`（title 176 位未入档）；爬虫列表 `3`；与 API 一致（3/3 PASS）。真实数据为 51/227/215/3 行 145/3 文件夹，沿用用户 01:49–01:50 真实操作后的状态；未做任何写操作。

### 5.2 错误分类（全脚本所有真实/mock 上下文合计）

| 类别 | 数量 | 处理 |
| --- | ---: | --- |
| unexpected `pageerror` | 0 | FAIL 条件；本次全 0 |
| unexpected `console.error` | 0 | FAIL 条件；本次全 0 |
| unexpected HTTP >=400（本地/外部） | 0 | FAIL 条件；本次全 0 |
| unexpected `requestfailed`（本地） | 0 | FAIL 条件；本次全 0 |
| 非 GET 请求（被 guard 中止） | 0 | 任何非 GET 都记 FAIL；本次 0（即只读保护全程无写请求尝试） |
| 已知：本地用户导入缺失头像 404 | **17 次响应 + 17 条配对 console resource error**，涉及 **5 个唯一 URL** | 单列、**不计导航 FAIL**；既有数据缺口 |
| 外部：`i.pximg.net` 图片 `requestfailed` | **16 条**（`net::ERR_BLOCKED_BY_ORB`） | 外部图床问题，**不计导航 FAIL**；不计本地错误 |

- 已知缺失头像 5 个唯一本地 URL（全部匹配 `/media/images/imported/*/avatar.*`）：`pixiv_105173693/avatar.png`、`pixiv_110135491/avatar.png`、`pixiv_118055679/avatar.png`、`pixiv_120946909/avatar.jpg`、`pixiv_122426849/avatar.png`（均位于 `http://127.0.0.1:8788`）。17 次请求来自页面多轮重渲染/矩阵重载后重复请求；`console "Failed to load resource: 404"` 与其成对，归类 `known_console_404`，不算 JS 逻辑错误。`check_data` 静态审计同时报告 **8 位**关注头像 `pending/missing`（数据层口径），与浏览器实际请求到的 5 个唯一缺失文件不同；两者均属既有数据待办，不是导航改造引入。
- 外部 `i.pximg.net`：16 条图片请求失败 `net::ERR_BLOCKED_BY_ORB`（Chromium OEmbed/ORB 策略，非本地接口）；属外部资源，不计导航失败。未观察到外部 HTTP >=400 或外部 console error。
- `data/logs/_nav_check_data.txt`：`images: 415 files referenced=270 unreferenced=145`；警告共 **40** 条 = 8 following avatar pending/missing + 8 following preview pending(no works yet) + 24 following eagle_folder_id pending；最终 `ALL OK: curated 图片/字段完整，raw 结构完整`，exit 0。数据未变。

## 6. 截图与实际 `read_image` 视觉复核

所有 PNG 位于 `app/screenshots/nav/`（31 张唯一）：

- 1440×900：`home-1440x900.png`、`artists-1440x900.png`、`following-1440x900.png`、`crawler-1440x900.png`、`eagle-1440x900.png`、`settings-1440x900.png`；顶栏特写 `topbar-1440x900.png`（1440×56 clip）；补充 `settings-plugin-card-1440x900.png`（滚动后插件卡完整）；隔离空态 `following-empty-mock-1440x900.png`。
- 1024×768：`home-1024x768.png`、`artists-1024x768.png`、`following-1024x768.png`、`crawler-1024x768.png`、`eagle-1024x768.png`、`settings-1024x768.png`。
- 900×700：`home-900x700.png`、`following-900x700.png`。
- 860×700：`home-860x700.png`、`following-860x700.png`。
- 762×700：`home-762x700.png`、`artists-762x700.png`、`following-762x700.png`、`crawler-762x700.png`、`eagle-762x700.png`、`settings-762x700.png`。
- 390×844：`home-390x844.png`、`topbar-390x844.png`（390×92 clip）、`artists-390x844.png`、`following-390x844.png`、`settings-390x844.png`、`following-empty-mock-390x844.png`。

本 QA **实际用 `read_image` 逐张查看了**：1440 的首页、顶栏特写、画师、关注、爬虫、Eagle、设置、插件卡补充；1024 首页；860 首页；762 首页与 Eagle；390 首页、390 顶栏特写、390 画师、390 关注、390 设置、390 空态；以及 1440 空态。复核结论：

- **通过（视觉）**：横排顶栏在 1440 视觉层级清楚——左 brand（蓝色图标+“画师收集器”）→ 5 项横排（图标+完整标签+badge，间距均匀、基线/中线对齐）→ 右侧蓝描边“添加画师”、胶囊同步状态、刷新图标；激活项蓝色文字/图标 + 底部蓝色激活线清楚、每页唯一；主内容紧贴顶部横栏下沿开始，无旧侧栏空带。1024 档仍单行、内容起始约 x=18，无挤压重叠。860 两行：第一行 brand 左 + 右侧三图标；第二行五项齐全、36px 高、文字完整。762 同样两行，`home-762x700.png` 与 `eagle-762x700.png` 可见 5 项完整、标题层级清楚、无覆盖。390：第一行 brand + 三个 36×36 图标按钮（添加/状态/刷新），第二行 3 项清楚可见；`artists-390x844.png`、`following-390x844.png`、`settings-390x844.png` 分别显示对应 active 完整可见，页面内容从 92px 顶栏下开始、无横向溢出。空态 1440/390 视觉正常，关注 badge 在空态消失而图标/标签仍在。
- **备注（均非阻断，按 Lead 02:24 最终口径记录，不改 CSS/不记 FAIL）**：
  1. **390 可发现性**：第二行横向滚动无渐隐/无箭头、滚动条不可见；初始仅前三项完整可见，Eagle 仅露极小图标边缘（nav-styles 精确为 8.2px 截断提示），Settings 完全在视口外；在截图中“可横滑”的提示不算醒目。实际 pointer 横滑（§3.1）与 active 自动滚入均工作；设置激活时顶栏左端会把部分前列文字裁掉（截图为 `settings-390x844.png`，属正常滚动偏移）。键盘 Tab 会把获焦项滚入（nav-styles 旁证；本脚本未单独改按键测，仅验真实 pointer 与 active 自动滚入）。建议未来可加纯 CSS 右缘渐隐或箭头，但本次明确保持 CSS 冻结、不要求修复。
  2. **桌面紧凑点击目标**：>860 时 nav-item 高 34px、add/chip/refresh 为 32×32（其余宽按 §3），是桌面紧凑设计预期，不作为失败；移动 ≤860/≤760 均 36px，达标。此两列已在 §3 分列。
  3. **设置页插件卡首屏位置**：1440×900 首屏截图 `settings-1440x900.png` 中卡片从 y≈845 开始，仅头部露出（底边以下在首屏外）；需要页面纵向滚动约 283px 才能完整看到 4 个步骤。已用只读滚动补充 `settings-plugin-card-1440x900.png` 证明卡片完整可读（rect 24,562,1392,338；4 steps；无 pageerror），属页面长度而非导航遮挡；390 首屏同样需下滚属正常。若希望首屏直接看到插件安装卡，可作为独立设置页 UX 优化另行评估，不影响导航验收。
  4. **画师档案页内容观察（非 nav 范围，不判回归）**：`artists-1440x900.png` 右侧分类筛选条末端 chip 在视口边缘视觉截断，但 `docSW/bodySW=1440`（无页面横溢，应为该筛选条自身的横向滚动）；部分卡片封面出现“无”占位（既有预览/头像数据缺口，check_data 有 preview pending 警告）。此两项与顶栏改造无关，本报告仅留 Hawkeye 观察，交 Lead 评估是否另行处理；不作为本次 nav FAIL。

## 7. 回归命令执行情况

| 命令 | 执行 | 结果 / 说明 |
| --- | --- | --- |
| `python -X utf8 tools/verify_nav.py` | **已执行**（最终输出 `app/screenshots/nav/`） | exit 0，**214 PASS / 0 FAIL**，62.4 s；`data/logs/_nav_verify_final_out.txt` + JSON |
| `python -X utf8 tools/check_data.py` | **已执行** | exit 0，`ALL OK: curated 图片/字段完整，raw 结构完整`；40 条既有警告（8 avatar / 8 preview / 24 eagle_folder_id），数据完整未动；`data/logs/_nav_check_data.txt` |
| `python -X utf8 tools/final_verify.py` | **未运行（按 Lead 02:24 明确指示）** | 原因：脚本硬编码旧基线 **27 位画师 / 155 件作品 / 85+ 空收件箱**，与用户 01:49–01:50 真实操作后的当前数据 **51 / 227 / 145 件 Eagle + 215 条收件箱（非空）** 冲突，旧断言不能代表新布局回归；改由只读导航矩阵/交互验证 214 项 + API/DOM 动态计数 + `check_data` + `verify_eagle` 覆盖。本脚本未运行、未修改 `tools/final_verify.py`；如后续需要，应由 Lead 决定是否按当前真实数据更新其预期。 |
| `python -X utf8 tools/verify_eagle.py` | 未由 QA 执行 | Lead/相关 agent 报告 PASS，可作旁证；本报告未将其计入 214 项独立结果。 |
| `python -X utf8 tools/verify_following.py --only ui` | 未执行 | 时间窗口与隔离运行风险控制考虑；关注页 + 空态/badge 已由 `verify_nav.py` 在真实 8788（mock 空收件箱仅独立上下文）覆盖，未动真实数据。 |

**未覆盖/限制**：
- 键盘全流程（Tab/Enter/Space 走查）与屏幕阅读器未逐项自动化；仅验证锚点 `tabIndex=0`、`aria-current`、`role/aria-label` 属性存在与 Esc 关闭；390 键盘 Tab 自动滚入引用 nav-styles 自测，非本次独立断言。
- in-flight 时刷新按钮 disabled/spin 动画与并发点击抑制：nav-frontend 自测 9/9 覆盖，本 QA 最终脚本验了完成后 enabled、toast、6 GET、无错误；未单独在请求延迟下测 spinners。
- 只对指定 14 宽 + 路由扫描 4 宽扫描；未穷举 320–389、520、548 等其他宽度（nav-styles 自测已覆盖部分边界，见其 JSON）。
- 空收件箱是通过隔离上下文 mock `GET /api/following` 验证，不是真实清空数据；真实收件箱 215 条正常。
- 视觉判断为人工 `read_image` 抽样复核，非像素级自动回归。
- 外部 `i.pximg.net` 失败与本地既有 5 个缺头像 404 属环境/数据现状，已分类排除；未修复头像文件。

## 8. 给 Lead 的收尾

- 最终：**214 / 214 PASS，0 FAIL**；无阻断项；所有 Lead 02:24 最终口径（移动端 36、桌面 34/32 备注、390 无渐隐备注、`final_verify` 不跑及原因、既有 404 分类）均已写入本文档并落盘。
- 交付文件：`tools/verify_nav.py`、`app/screenshots/nav/verify_nav.json`、`app/screenshots/nav/` 31 张唯一 PNG、`docs/nav-verification.md`、`data/logs/_nav_verify_final_out.txt`、`data/logs/_nav_check_data.txt`、`data/logs/_nav_settings_card_probe.txt`。
- 残留仅非阻断观察：390 无渐隐/箭头（已接受）；设置页插件卡需纵向滚动（补充截图可读）；画师档案筛选条/封面占位属页面自身/数据现状，不判 nav 回归。未改 `app/**`、`tools/final_verify.py` 或其他测试脚本、真实 `data/` 内容、README/既有 docs；仅新增本文件、`tools/verify_nav.py` 与 QA 证据产物。
