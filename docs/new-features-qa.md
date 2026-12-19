# Web 新功能独立验收报告（06:22 基线）

- 验收人：new-features-qa（独立 QA，非 owner 自测）
- 验收窗口：2026-12-19 约 06:57–07:31（Asia/Shanghai）；真实 data 基线 `_nfqa_hash_before.json` 06:22:58。
- 范围：设计稿状态（06:22 落盘）的 Web 新功能：宽屏三栏/代表作位置、软件内登录 UI、Eagle 文件夹关联弹窗、爬虫行「访问」与 URL 解析、关注「刷新抓取失败」、extension popup 400、首页/画廊/关注/设置/灯箱/查看器回归。
- **版本边界**：本报告是 06:22 Web 版本的历史基线验收，独立于后续 Qt Round 31/32；后续产品已多次变更（Qt 桌面、目录色、大师评级、瀑布流等），最终交付须以 `data/logs/qa_round31.md` 与 Lead 最终重启后的真实窗口证据为准。本报告不修改产物源码。

## 1. 结果总览

| 域 | 通过/总数 | 证据 |
|---|---:|---|
| L 宽屏三栏/代表作/1024/1299 边界/1300/390/2560/开关/滚动 | 24/24 | `_nfqa_results.json`，`_nfqa_test_layout.py` |
| B 登录 UI（三平台、状态、清除、手动粘贴折叠、等待/成功/取消/失败终态、390） | 21/21 | `_nfqa_test_login.py` |
| C Eagle 弹窗（真实只读 857 文件夹 + mock 12 文件夹 bind/unbind） | 20/20 | `_nfqa_test_eagle.py` |
| D 爬虫「访问」href/新窗口、URL 样式解析、小红书无 token 提示/后端 400 | 20/20 | `_nfqa_test_crawler.py` |
| E 关注「刷新抓取失败」（真实隔离只读 + route mock 全流程/390） | 22/22 | `_nfqa_test_following.py` |
| F extension popup 400×760 | 10/10 | `_nfqa_test_popup.py` |
| **合计** | **117 条记录全部 PASS**（F-01 重复一条，唯一 ID 116；子域计数含重复） | `data/logs/_nfqa_results.json`（22:16:54 最后写入） |

- 测试数据：隔离 8812 副本（当时真实 243 人/219 预览/inbox 215 的动态状态），`enabled=false`、`sync_eagle=false`；`media` 指向真实 `data/images` 只读。测试期间真实 8788 只读，不写真实 data/Eagle。
- `_nfqa_results.json` 的 `checks[].status == "PASS"`；`areas` 仅记录 f_popup `10/0/0`（轻量分域计数，完整明细以 `checks` 117 条为准）。
- 截图目录 `app/screenshots/new-features/` 共 41 PNG（含 2 张调试探头 `_nfqa_probe_*`；正式证据 39 张）。

## 2. 各域验收与截图

### L 宽屏三栏 / 代表作 / 响应式（24/24）
- 1440×900：三栏（左=档案/链接/爬虫目标+代表作；中=爬虫作品；右=Eagle/操作/页脚）；左栏可独立滚动（滚动后 `scrollTop` 0→700），滚到代表作在左栏可见；Esc、关闭按钮、重开正常；无横向溢出；无 JS pageerror/console error（资源 404 另计，见 §4）。
- 1024（≤1299）：代表作回右栏末尾（Eagle/操作之后），无横向溢出，滚动可见。
- 1299 边界仍右栏；1300 边界切回左栏，无溢出。
- 390×844：单列可用，无横向溢出，滚到代表作/操作/Eagle 可见，关闭按钮可用。
- 2560×1320：宽屏三栏，代表作在左栏，无溢出。
- 截图：`a-wide-1440-drawer-top.png`、`a-wide-1440-works-in-left.png`、`a-wide-1024-works-in-right.png`、`a-wide-390-drawer-top.png`、`a-wide-390-works.png`、`a-wide-390-actions.png`、`a-wide-2560-works-in-left.png`。

### B 软件内登录 UI（21/21，全程 route mock，无真实账号）
- 三平台行（Pixiv `登录获取 Cookie`、Twitter/X `登录获取`、微博 `登录获取`）初始均「未配置」、无清除按钮、无弹窗。
- 手动粘贴默认折叠；展开可见、空内容保存禁用；填 mock Cookie 后保存 → POST `/api/crawler-auth` body `{pixiv: "PHPSESSID=qa_mock_value_not_real"}`，徽标「已配置 更新于 …」、成功 toast、输入清空、出现清除；清除 → POST `{pixiv: ""}`，回未配置、清除消失。
- Pixiv 点击登录 → 立即等待弹窗，POST `/api/crawler-auth/login` body `{platform:"pixiv"}`；390 弹窗在视口内（x=16,y=189,w=358,h=466），无横向溢出。
- 轮询成功终态：标题「登录成功」、完成按钮、成功 toast、徽标已配置；点完成后 `crawlerLoginRoot` 清空。
- X 独立发起：`{platform:"twitter"}`，标题/提示为 X 平台。
- 取消：POST `/api/crawler-auth/login/cancel` body `{}`；弹窗先「正在取消登录…」取消按钮禁用，后「已取消登录」关闭按钮/info toast，未配置徽标保持；关闭后清空弹窗。
- 失败：微博 POST 500 → 错误终态、错误 toast、关闭/重试按钮；关闭后回未配置。
- 全程 `js_errors=[]`、http_errors=[]；请求均命中 route mock，未访问真实登录。
- 截图：`b-login-card-default-1440.png`、`b-login-manual-open-1440.png`、`b-login-manual-saved-1440.png`、`b-login-waiting-1440.png`、`b-login-waiting-390.png`、`b-login-success-1440.png`、`b-login-configured-after-close-1440.png`、`b-login-cancelling-1440.png`、`b-login-cancelled-1440.png`、`b-login-start-error-1440.png`。

### C Eagle 文件夹关联（20/20）
- **真实只读快照**：857 文件夹、根 `MXTHW8G7OPUXW`、1 个已关联；通过 Playwright route 注入保存的真实只读响应（未访问真实 8788）。弹窗「关联 Eagle 文件夹」打开、857 行、计数「共 857 个文件夹」；已被其他画师绑定的「鈴音白雪」行锁定/禁用且点击不选中；搜索 `AfterForever` → 1/857；选择 → 页脚路径、确认按钮启用；取消关闭、无 POST、隔离 artist 无绑定、无残留遮罩；0/857 空态含清空搜索入口；清空恢复 857；390 弹窗在视口内无横向溢出。全程 `js_errors=[]`（资源噪声 340 另计）。
- **隔离 mock（12 文件夹）**：真实隔离 8812，上游为本地 mock Eagle（仅 GET `/api/folder/list`，其他 405）。切 mock 后二次打开重新 GET 12 行；搜索/选择 `QA_F_A1`；确认关联 POST `/api/artists/pixiv_54587375/eagle-folder` body `{folder_id:"QA_F_A1"}`，隔离状态「已关联」、toast、再次打开显示当前文件夹/禁用同选/解除按钮；解除 POST `{folder_id:null}`，回未关联、linked_count 回 2、toast；关闭后抽屉回未关联。写操作只落隔离 `data/eagle_state.json` 与 artists。
- 截图：`c-real-modal-857-1440.png`、`c-real-search-1of857-1440.png`、`c-real-selected-1440.png`、`c-real-search-empty-1440.png`、`c-real-modal-857-390.png`、`c-mock-modal-12-1440.png`、`c-mock-selected-1440.png`、`c-mock-bound-1440.png`、`c-mock-linked-modal-1440.png`、`c-mock-unlinked-modal-1440.png`、`c-mock-unlinked-1440.png`。

### D 爬虫目标行「访问」/ URL 粘贴解析（20/20）
- 「访问」为 `<a target="_blank" rel="noopener noreferrer">`，href 由站点+规范化目标生成；清空目标后退化禁用按钮并提示；点击可用访问被应用拦截 POST `/api/open-url`（body URL 与 href 一致），不打开真实外链；接口失败降级 `window.open(href,"_blank","noopener,noreferrer")`（stub 记录；无真实页面/外链请求）。
- 解析：Pixiv 纯数字及 `/users/<id>/illustrations` URL → 数字；ArtStation 裸 handle `@LinMurQA` 去 @ 保大小写、`/artists/<handle>` URL 规范小写；Bilibili 数字与 `space.bilibili.com/<UID>?…` → UID；微博 `weibo.com/u/<UID>` → UID；米画师 `/profiles/<数字>` → 数字；小红书带 `xsec_token` 单篇 URL 完整保留、不拆分查询串；多目标中文逗号/分号分隔逐个规范化并用「, 」连接，访问取第一个。
- 小红书无 `xsec_token`：前端保留原文且仍提示「带 xsec_token 的单篇笔记链接（不支持主页）」；后端 `POST /api/crawler` 严格返回 400 `invalid_targets`，message 明确需带 token 并解释支持格式，不启动任务（隔离副本无写入；该 POST 是唯一发送到隔离 8812 的 crawler 写路由且为非法拒绝）。
- 390：目标行与访问按钮在视口内，无横向溢出。
- 截图：`d-crawler-row-default-1440.png`、`d-crawler-xhs-token-1440.png`、`d-crawler-xhs-token-390.png`。
- 观察（非失败）：切换平台下拉只更新占位符/aria-label，不立即重建访问链接；输入/失焦后才按新站目标刷新，旧目标「访问」可能短暂保留上一站链接。按「选站→粘贴→失焦」验收通过；建议 app-ui 评估 `change` 时立即刷新。已在 `data/logs/qa_round31.md` 记为 OBS-1。

### E 关注列表「刷新抓取失败」（22/22）
- **真实隔离实测**：隔离 8812 的 inbox 副本注入 2 条 QA 失败条目（`pixiv_990001/990002`，仅副本），真实数据无注入；`/api/following` 681 条、`failed_count=27`、DOM 失败行 27 与 API failed 集合一致；工具栏 `data-testid="following-refresh-failed"` 文案「刷新抓取失败 27」且可用；失败行按钮「重试抓取」可用、正常行「更新预览图」；390 工具栏按钮/首失败行可见无横向溢出；`js_errors=[]`。**真实隔离上未点击刷新**（会触发真实 Pixiv 外网并修改隔离 inbox），仅 GET + UI 证据。
- **route mock 全流程**：mock 10 行（5 失败 + 5 正常）；点工具栏 → 2 次 POST `/api/following/refresh`，每次 raw body `{"failed":true}`（无 ids）；运行中进度 `running done=0/4/5`、标题「正在重试失败抓取…」、失败按钮 disabled；完成终态 `done=5/5`、kind=refresh、failed-only=true、标题「失败抓取重试完成 5 / 5」、成功 5、含新入档 3、失败 0；成功 toast「失败抓取重试完成：成功 5 位」，无 error toast；失败按钮消失、失败行错误清零、所有行按钮回「更新预览图」；GET 重新拉取 cleared 数据；390 重载重跑同 2 个 POST、无 pageerror。
- 边界：真实隔离只证明 GET/呈现/计数/按钮文案；批量成功与按钮消失为 offline route mock 验证，不声称真实 Pixiv 重抓成功。
- 截图：`e-following-real-failed-toolbar-1440.png`、`e-following-real-failed-toolbar-390.png`、`e-following-mock-failed-before-1440.png`、`e-following-mock-failed-before-390.png`、`e-following-mock-failed-done-1440.png`、`e-following-mock-failed-done-390.png`。

### F extension popup 宽度（10/10）
- 用指定 Playwright Chromium exe 加载真实扩展（temp profile，headless=False），取得 MV3 service worker `chrome-extension://apmfdbolfljalgbdkkaaeamcknlkpphi/background.js`；打开 `popup.html` 400×760。
- `html/body` 计算宽度均 400px；`html.scrollWidth=body.scrollWidth=400`、无横向溢出；最宽可见元素 `.app` x=0 right=400；`pageerrors=[]`、`console_errors=[]`；popup 未访问真实社交站点/外网（仅扩展资源与本机只读健康检查）；标题「画师收集器 · 关注采集」、服务已连接、主操作可见。
- 截图：`f-popup-400x760.png`（视口 400×760）、`f-popup-fullpage-400.png`（整页宽 400，纵向布局参考）。真实 Chrome popup 高度由 Chrome 按内容决定，不把 760 当高度契约。

### 回归关键（覆盖结果）
- 首页/画廊（243 人动态/219 预览）、关注页、设置页、灯箱/查看器基础开合、页面 JS console/pageerror 均在布局/登录/Eagle mock/following 流程里实际访问并断言；`a_layout.js_errors=[]`、各阶段 `js_errors=[]`。
- 隔离副本部分头像/导入资源 404（media 指向真实 data/images 时 64 条资源噪声）不属于 JS 错误，已在 `_nfqa_results.json` 单列；E 真实加载页另见外部 pximg 403（离线副本无法加载真实头像），未计入 API 失败（`api_http_errors=[]`）。
- 未跑全量 `tools/test_*` 回归套件（由 docs-qa/regression 负责）；本报告只覆盖上述独立浏览器场景。

## 3. 真实 data 隔离 / hash 证明（诚实边界）

- 06:22:58 写入 `data/logs/_nfqa_hash_before.json`：真实 `data/**` 排除 `data/logs` 共 **1530 文件、983 MB**（含 images）的 size+mtime_ns+sha256 基线。
- **局限**：Web 运行结束时未保存配套的 `hash_after` 全量对比文件（现有日志目录仅见 `_nfqa_hash_before.json`）；且 07:30 之后真实数据已被用户/其它进程持续写入，当前无法用该 baseline 做事后全量未变证明。因此本报告**不声称**「整个 06:22–07:30 真实 data 全部文件 hash 不变」。
- 可以证明的隔离事实：所有写操作只发往隔离 8812 或 Playwright route mock；C-20 审计显示 `real_8788_or_default_eagle_urls=[]`、`non_isolated_posts=[]`，全部 POST 为隔离 `http://127.0.0.1:8812/api/artists/pixiv_54587375/eagle-folder`；Eagle 上游 mock 仅 GET `/api/folder/list`；登录/关注刷新/访问接口无真实外链请求；真实 8788 仅被读取（如需进一步证明，需可重跑的独立 hash guard 脚本，本轮未补跑以免触碰真实运行态）。
- 隔离 8812 在 Web 阶段结束后已停；后续 Round 31/32 使用新的隔离副本 `_nfqa_round32_iso` 并已清理（详见 `data/logs/qa_round31.md` §5）。

## 4. 发现的问题与限制

- 功能和回归断言 **0 FAIL**；无未解决 P0/P1。
- OBS-W1（P3 建议 / app-ui）：D 的切换站点后访问链接刷新时机问题（见 D 节）。
- OBS-W2（测试环境）：隔离副本缺部分图片导致 64 条 404 资源噪声；真实隔离关注页还有外部 pximg 403；已从 JS/API 错误区分，不视作功能失败。
- 未覆盖：真实社交账号登录（仅 route mock）；真实 Eagle bind/unbind/sync（仅隔离 mock）；真实关注失败重抓的网络执行（仅 mock 成功路径 + 真实隔离 GET/呈现）；真实爬虫抓取/限速；真实服务重启/最终 PID；移动端真机（仅 390 视口模拟）；全量 `tools/test_*` 回归。
- 后续最终版本变化见 `data/logs/qa_round31.md` 与 docs-qa 的收尾文档；本报告保持为 06:22 Web 基线记录。
