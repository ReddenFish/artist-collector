# 画师收集器 Chrome 扩展 · 测试报告

- 生成时间：2026-12-19 08:12:12（本地）
- 测试脚本：`tools/test_extension_adapters.py`；命令：`python -X utf8 tools/test_extension_adapters.py --report`
- 环境：Windows；Python 3.10.8；Playwright Chromium **101.0.4929.0**（`chromium-978106`）：`C:\Users\mimsd\AppData\Local\ms-playwright\chromium-978106\chrome-win\chrome.exe`
- 本次汇总：**25 通过 / 0 失败**（共 25 项；包含真实扩展加载冒烟（headless=False））

> 所有测试只用静态 DOM fixture、Playwright route mock 和本地临时 HTTP stub；不访问真实 Pixiv/X/Bilibili 等站点，不写真实 `data/`，不向真实 8788 或隔离 8795 发起采集/写入。真实服务状态由主控另行只读核验，不属于本测试脚本的行为。

## 结果明细

| 状态 | 用例 | 用时(s) | 说明 |
|---|---|---|---|
| ✅ 通过 | manifest：MV3、权限、图标与无远程脚本 | 0.05 |  |
| ✅ 通过 | 静态：JS 语法（node --check）与 README 契约 | 0.04 |  |
| ✅ 通过 | sites.js：七平台识别、can_collect、owner 与地址校验（真实 Chromium 内执行） | 2.2 |  |
| ✅ 通过 | JS 语法：Chromium parser 校验 background/popup/shared/collector | 0.16 |  |
| ✅ 通过 | Pixiv：本页游标下一页、全部从头、去重/字段映射/缺口回退 | 0.3 |  |
| ✅ 通过 | Pixiv：显示错误与部分成功 | 0.85 |  |
| ✅ 通过 | Pixiv：本页短页继续、游标按 rawCount 推进、全部翻到真正空页、进度 total | 0.3 |  |
| ✅ 通过 | Pixiv：770 位跨 34 次请求完整采集（700+ 场景） | 0.39 |  |
| ✅ 通过 | Pixiv：达到 5000 上限时停止、标记 partial、不误报完整 | 0.78 |  |
| ✅ 通过 | Pixiv：重复页停止 → DOM 自动滚动合并、去重、总数缺口与标记 | 0.35 |  |
| ✅ 通过 | Pixiv：接口 total 偏低不提前停止 → 翻页实收多于 total，DOM 补充 | 0.33 |  |
| ✅ 通过 | Pixiv：中途空页 ≤ total → DOM 兜底合并；DOM 无新增不误报完整 | 0.67 |  |
| ✅ 通过 | Pixiv：首页 API 失败时 DOM 兜底；DOM 也为空则保留 API 错误 | 0.63 |  |
| ✅ 通过 | Bilibili：pn 翻页、total 边界、字段映射/游标复位 | 0.26 |  |
| ✅ 通过 | Bilibili：total=20 边界、登录错误、第二页失败部分成功 | 0.7 |  |
| ✅ 通过 | Bilibili：短页继续、跨页去重、按实际累计人数判断 total | 0.26 |  |
| ✅ 通过 | Bilibili：重复页/空页缺口标 partial，5000 上限不误报完整 | 1.73 |  |
| ✅ 通过 | DOM 本页（已渲染/视口，不滚动、不追加） | 1.22 |  |
| ✅ 通过 | DOM 全部（自动滚动/容器滚动、追加、去重、隐藏/非法/自链接跳过） | 2.38 |  |
| ✅ 通过 | DOM：空列表、重复运行不串数据、不支持站点/非关注页报错 | 3.07 |  |
| ✅ 通过 | DOM 滚动失效：达到 stale 上限时返回 partial 与提示，不误报完整 | 0.58 |  |
| ✅ 通过 | X 2026 新 DOM：无 UserCell、主页链接/备用 @handle 双路径、排除推荐与保留总数 | 0.23 |  |
| ✅ 通过 | X 2026 虚拟列表：全部滚动多批、旧 cell 移除前累计、跨批去重、推荐排除 | 0.75 |  |
| ✅ 通过 | X 错误分类：登录墙/登录提示/验证码/加载中/0 可识别用户，保留已采项并可重试 | 3.84 |  |
| ✅ 通过 | 真实扩展加载：SW、popup 初始 UI、设置地址校验、本页采集、持久化、打开软件 | 2.77 |  |

## 覆盖范围

### Manifest 与静态契约
- `manifest_version: 3`；permissions 恰为 `activeTab/scripting/storage/tabs`；host_permissions 覆盖 127.0.0.1、localhost 与七个平台域名。
- 后台为经典 service worker（非 module，`importScripts('shared/sites.js')`）；不声明静态 content_scripts，按需由 `chrome.scripting.executeScript` 注入。
- popup 仅加载本地 `shared/sites.js` + `popup.js`；无远程脚本/CSS/字体；无 eval/new Function。
- 16/32/48/128 图标存在、为正确尺寸 PNG；PATH 无 node 时静态用例打印提示跳过 `node --check`，改由后面的 Chromium parser 用例实际解析四个 JS 脚本并全部通过。
- `shared/sites.js`：七平台 host/path 识别、can_collect、owner 提取、X 保留路径、地址规范化/拒绝项、URL 构造。

### Pixiv（mock fetch，同源页面）
- 「获取本页」：首次 `offset=0&limit=24`，sessionStorage 持久游标按本页实际 `rawCount` 推进（短页也继续）；末页写 done；再次调用 0 条且不发请求；提示可「获取全部」。
- 「获取全部」：从 offset 0 重新拉取并翻页（0→24），结果 27 条去重、末页正常结束 note 为空、清游标；之后本页回到第一页。
- 字段映射/缺口回退：`userId/pixivId/userName/profileImageUrl/profileImageSmallUrl/userComment` → 六字段；缺名称使用 ID、缺大头像用小头像。
- 错误：error JSON、HTTP 503 → `{ok:false,entries:[],error}`；第 2 页 HTTP 500 → `{ok:true,partial:true,entries:24,note}`。

### Pixiv 关注列表完整性修复（task-9，mock fetch + DOM 兜底夹具）
- 根因（依据现有代码与公开深分页资料）：旧实现把 `rawCount < 24` 当作最后一页并固定 `offset += 24`。Pixiv 深分页会返回不足 24 人的短页（不一定在末尾）；提前停会只采到 200+，固定步长还可能跳过用户。`total` 也可能滞后/偏低，不宜单独作为停止条件。
- 新策略（全部）：按实际 `rawCount` 推进 offset，短页继续，直到真正空页；按 `user_id` 去重；连续 2 页无新用户停止；保护上限 1000 页 / 5000 位；用 `total` 仅作进度与缺口核对。
- DOM 兜底（全部）：接口在首页失败、中途空页/报错、重复页、或实收数与 `total` 不一致时，用 `collectDom` 的自动滚动结果按 `user_id` 合并去重；返回 `dom_fallback`、`reported_total`、`partial`、`note`。DOM 仍无新增时不谎报完整；首页接口失败且 DOM 也为空时保留接口错误。
- 「获取本页」仍严格只读下一页一页（`rawCount === 0` 才标 done）；不滚动；全部模式结束后本页游标复位到 offset 0。
- 770 位场景：24/页的 32 满页（768）+ 2 位短页 + 空页，共 34 次请求（offset 0,24,…,768,770）；实收 770 唯一、`reported_total=770`、`partial=false`、`note=''`，进度末条 count=770 / percent=99。
- 短页场景：offset 0→24→32→56→60；短页 8、4 人后继续；本页只读一页，全部直到空页，进度按 total=60 更新。
- 5000 上限：mock 每页 500 条 × 10 页恰达 5000 即停止（10 次请求，offset 0..4500），`partial=true`、`dom_fallback=false`、note 含「5000」「上限」，不误报完整。
- 重复页兜底：API 恒返同页 24 人、total=40；连续 2 页无新用户停止，DOM 补 3 位后共 27 唯一，`partial=true`（未覆盖 total）、`dom_fallback=true`，note 同时说明重复页与 DOM 合并。
- total 偏低：API 实收 24 而 total=20，offset 24 空页；DOM 补 2 位（1 位重复去重）后共 26 唯一、`partial=false`、`dom_fallback=true`，note 提示 total 可能未及时更新。
- 中途空页缺口：API 24 人、total=40、offset24 空页；DOM 16 位补足到 40 → `partial=false`、`dom_fallback=true`；DOM 无新增 → `partial=true`、`dom_fallback=false`，note 提示可能不完整。
- 首页 API 失败：DOM 有 3 位则降级成功（`ok:true`、`dom_fallback=true`、`reported_total=null`）；DOM 也为空则 `ok:false` 保留含「Pixiv」「500」的错误。

### Bilibili（mock fetch，api.bilibili.com）
- 「本页」：`vmid=3546&pn=1&ps=20&order=desc&order_type=attention`；第二次 pn=2；done 后停发并返回空；all 复位 pn=1 并拉 pn 1→2；结果去重 23 条。
- `total=20` 满页但已达 total 即结束（不发 pn=2）；`code=-101` 文案为登录提示；第 2 页 HTTP 502 时保留首 20 条并 partial+note。
- 边界加固（task-9 复核）：短页不再直接当作末页，只有真正空页、累计去重人数达到 `total`（>0）或接口无有效 total 且本页短页才结束；全部模式跨页按 `user_id` 去重；本页游标按累计去重人数推进；不再用 `页码 × 20 >= total` 误判完成。
- 异常边界：连续 2 页无新增可采集用户 → 停止并 `partial=true`、note 提示“可能未到列表末尾”；空页但累计少于 `total` → `partial=true` 并说明实收/total；首页空但 total>0 → `partial=true` 且零结果提示；接口错误沿用首错抛错 / 后续页部分成功；5000 位上限（每页 20 人恰在 pn=250 达到）→ `partial=true`、note 提及 5000/上限。
- 测试覆盖（新增 2 项）：`短页继续、跨页去重、按实际累计人数判断 total` 用 15+15+(10 新+5 重复)=40 位验证本页逐页提示、第 3 页结束、all 收齐 40 唯一且顺序正确；`重复页/空页缺口标 partial，5000 上限不误报完整` 验证重复页 3 次请求、空页缺口 2 次请求及 250 页上限。
- 限制：Bilibili 仍没有页面 DOM 兜底（与 Pixiv 不同），缺口只提示可能不完整；`total` 作为完成目标依赖接口返回准确；未真实登录验证。

### DOM 适配器（静态页面 + collector 注入）
- **Twitter/X 2026 新 DOM 与虚拟列表（新增 3 项夹具测试）**：
  - fixture 模拟改版：主栏用户无 `UserCell`，由 `cellInnerDiv` 承载普通主页链接与备用 `@handle` 文本；同时含侧栏 `sidebarColumn`/“推荐关注”`whoToFollow` 卡与栏内推荐卡，验证推荐（含重复的 `cellInnerDiv`）全部排除。
  - `X 2026 新 DOM`：本页不滚动、不追加、不换批，仅采当前视口内用户；验证 `artist_01..03 + alt_text_only`（无主页链接、只有 `@handle` + “关注”按钮 + `UserDescription` 的备用路径）共 4 条，`hasUserCell=false`、`reported_total=28`、handle/name/profile_url/avatar/bio 与 owner 正确；非用户/保留路径/自身链接跳过。
  - `X 2026 虚拟列表`：全部模式滚主栏滚动容器（`panelScrollTop>0`、`window.scrollY=0`），真实经历 3 批异步换批（初始 9 可见 + 1 隐藏；移除 10+5+6=21 个旧 cell；累计追加 15 张含重复 3/4/5/6），每批在旧 cell 被移除前边滚边收并跨批按 handle 去重，最终累计 1..19 共 19 位、`partial=false`、`note=''`、`reported_total=32`；进度随累计人数增长并携带总数；滚完后本页只采当前挂载的最后一批 4 位（`18/05/06/19`），验证不会混淆历史已移除用户。
  - `X 错误分类`：空列表注入登录弹窗/`loginPrompt`/登录墙正文、验证码弹窗、加载 spinner、空白页；page/all 均返回 `ok:true, entries:[], partial:false` 且 `error_kind` 为 `login/captcha/loading/empty`，对应中文提示正确（仅登录类提示会让 popup 显示“可能未登录”标题；不会把已识别的关注页误判未登录）。已有 4 位用户时遇验证码 → 保留 4 位、`partial:true`、`error_kind=captcha`、note 含“已保留本次采集到的 4 位关注”；移除弹层后重试成功、`partial:false`、无残留 `error_kind/note`。最后验证 8 个 X 非关注/保留路径（home/explore/notifications/i\/flow/login/settings/search?q=following/个人主页/followers）page/all 均拒绝。
- **小红书**：任意页面可采；本页要求链接在视口内且 `offsetParent !== null`（隐藏/视口外跳过，可见去重 4 条）；全部滚动内部 `overflow-y:auto` 容器，批次加载后共 14 条去重。
- **微博**：关注页 `/u/<uid>/follow(ing)`；列表项、同卡多链接合并、非数字 `/u/` 与自身链接跳过；本页视口内 4 条、全部滚动 window 后 14 条。
- **ArtStation**：`/<handle>/following`（以及兼容 `/connections`）；排除保留路径、owner 与多段作品链接；本页视口内 4 条、全部滚动 window 后 14 条。
- **米画师**：任意页面可采；`/profiles/<id>` 链接、排除自身与站内其它路径；本页视口内（含容器）4 条、全部滚动内部容器后 14 条。
- 所有 DOM：已验证结果六字段与名称/头像/URL 映射；显式 `display:none` 卡片不采；空列表本页/全部均 `{ok:true,entries:[],note}` 且连续重复运行不串；重复卡片与追加重复去重。
- 非关注页（X 首页、微博个人页、ArtStation 个人主页、Pixiv 作品页、B 站视频页）与不支持站点在 collector 侧即报错，不发起采集。
- 滚动失效（无新卡）：在 stale 上限后返回 `partial:true`、已有 10 条及提示，不误报完整。

### 真实加载冒烟（隔离临时 HTTP，非真实数据）
- 通过 `playwright.chromium.launch_persistent_context`（headless=False）加载 `extension/`，扩展 ID：`apmfdbolfljalgbdkkaaeamcknlkpphi`；service worker：`chrome-extension://apmfdbolfljalgbdkkaaeamcknlkpphi/background.js`。
- popup（`chrome-extension://apmfdbolfljalgbdkkaaeamcknlkpphi/popup.html`）title、连接状态、当前 Pixiv 关注页识别（平台/页面/按钮启用）正常。
- 设置折叠/展开：非法 `http://example.com:8788` 被前端拒绝并标红，不保存；合法临时地址 `http://127.0.0.1:<临时端口>/` 规范化保存，状态变为「服务已连接」。
- 点击「获取本页」：后台通过 `chrome.scripting.executeScript` 注入 `shared/sites.js` + `content/collector.js`（真实扩展 API，不是测试注入）→ mock Pixiv fetch 24 条 → POST 临时 `/api/following/collect`；popup 展示「采集完成，已同步」，新增 24 / 更新 0 / 总数 24。
- lastRun 持久化到 `chrome.storage.local`（added=24, total=24）；关闭并重新打开 popup 后仍显示结果；activeRun 清空。
- 点击「打开软件 · 关注列表」打开新标签 `http://127.0.0.1:3667/#/following`（base + `/#/following`），临时服务收到页面 GET 并加载首页。
- popup/扩展页 JS pageerror 数：0；popup 页 console error 数：0（未据此判失败，详见运行输出）。

## 未覆盖 / 已知限制

- 未访问真实 Pixiv/X/Bilibili/小红书/微博/ArtStation/米画师页面：各站真实登录态、风控、反爬、DOM A/B 改版、跨域/CORS 细节均未实测；fixture 只证明适配器逻辑与已约定的选择器。
- **Twitter/X 2026 改版未在真实已登录 Edge 中验证**：根因是旧采集过度依赖 `[data-testid=UserCell]` 且虚拟列表会移除旧 cell；本轮已改为多候选 `UserCell/cellInnerDiv/主栏用户链接+邻近 @handle/文本/关注按钮`，排除推荐与保留路径，边滚边累计去重，并区分登录/验证码/加载中/0 条。但真实 X 页面的 DOM 变体、滚动容器触发节奏、虚拟列表挂载速度、登录/验证码/关注总数文案均未实测；若真实页面差异过大仍可能 0 条、偏少或 `partial:true`，需用户按 README「Twitter/X 人工自测」在已登录 Edge 验证并反馈截图/DOM。
- DOM「获取全部」依赖滚动加载和网站实际行为；无限滚动/虚拟列表/需要点击展开/登录墙/验证码等可能只拿到部分数据。stale 或轮次/上限达到会返回 `partial:true` 与提示；不保证全部站点都能滚到真正的底部。
- XHS、米画师按契约使用通用 DOM 采集：任意页面可采、无稳定「关注」语义，结果取决于页面已渲染/可滚动的用户链接；可能与预期关注列表不一致，UI 会提示打开对应关注/发现页并确认页面内容。
- ArtStation 实测 `/connections` 路由在新版会跳 NG04002；适配器保留兼容但主用法为 `/<handle>/following`；请以 `/following` 页面为准。
- 微博/小红书/米画师未公开稳定粉丝/关注接口，仅 DOM 适配，字段（bio/部分头像/精确 ID）以当前页面文本与链接为准。
- Pixiv 新分页策略只在 fixture/mock 中验证，未用真实登录账号验证：真实接口的短页规律、`total` 滞后程度、是否存在 offset 上限/风控、以及页面 DOM 兜底能否在真实登录态滚到全部关注均属假设。若真实接口在短页后返回空页且 DOM 也拿不到更多用户，结果会标 `partial=true` 并提示可能不完整，不会把 200+ 谎报为完整。
- DOM 兜底仅适用于 Pixiv 页面当前登录态能滚出的关注列表；虚拟列表、懒加载失败、访问受限/风控/登录过期、大量关注导致滚动超时都可能让兜底不完整。对真实 700+ 用户，DOM 兜底需要实际滚到列表底部，耗时可能较长；受 1000 页 / 5000 位安全上限约束（正常 24/页约 209 页先触达 5000 位上限；若每页人数很少则可能先触达 1000 页上限；触达任一上限都会标 `partial=true`）。
- 其他平台分页边界复核结论：Bilibili 已有短页继续、跨页去重、重复页/空页缺口/上限的 partial 提示，但没有 DOM 兜底，仍依赖 `data.total` 准确；X/微博/ArtStation 依赖页面滚动与 stale 上限，可能受平台 200/800 条可见上限、虚拟列表、懒加载影响（X 已做 2026 多候选与虚拟列表边滚边收增强，`reported_total` 仅作进度，不强依赖）；小红书/米画师为通用 DOM 链接采集，无关注语义；ArtStation 新版 `/connections` 报 NG04002。上述均未真实登录验证。
- 本轮未写真实 data；真实 8788/8795 服务由主控/后端管理；扩展自动化测试仅使用隔离临时 HTTP stub 与静态 DOM，从未向真实 8788 或隔离 8795 发起采集/写入。
- 真实加载 smoke 为 Chromium 101.0.4929.0 `headless=False` 持久化 context；旧 Chromium 101 与 Playwright 1.66 的 injected actionability 计算不兼容，因此冒烟用页面主世界 DOM 帮助函数（`page.evaluate` 中触发 `click()`、`input` 事件与可见性计算）驱动真实 popup，仍通过真实扩展 SW/注入/API/存储验证；未用 Playwright 原生鼠标点击。若测试机无桌面会话可能不可用，可用 `--no-browser` 或 `--only static` 单独跑静态/fixtures。
- `node --check` 依赖 PATH 中 node；无条件时脚本会打印提示跳过（语法仍可被浏览器加载测试间接验证）。
- 本轮扩展自动测试未向真实 8788 发 POST、未登录真实站点、未验证真实平台登录态/DOM 改版、未在浏览器 UI 中人工逐个点击七个平台；这些属于未覆盖项，详细列表见 `extension/README.md` 与 `extension/TEST_REPORT.md`。

## 复现

```powershell
cd G:\画师收集器
python -X utf8 tools/test_extension_adapters.py --report
# 或只做静态契约（无需浏览器）
python -X utf8 tools/test_extension_adapters.py --no-browser
```

说明：测试中的临时 HTTP 服务绑定 `127.0.0.1:0`，仅接受 extension 冒烟期间的 GET/POST，结束后关闭，不持久化任何数据。
