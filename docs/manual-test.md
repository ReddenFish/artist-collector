# 画师收集器 · 手工验收清单（Round 31 收尾 / Round 32 增补当前 + §10 Round 31 中期 / §9 round-28 历史）

> 文档建立：2026-12-19 12:35（Asia/Shanghai），task-32。
> **状态说明：本清单是待执行的手工验收步骤与记录模板，不是通过证明。** 本轮（2026-12-19 12:10 用户十项）的最终 PASS / 部分 / 失败 / 未验证结论，由独立验收人 `new-features-qa` 写入 [`qt-requirements-audit.md`](qt-requirements-audit.md)；`docs-qa` 不并发修改该审计报告。自动测试或 QA 矩阵回填后，才把本清单对应项标为完成。
> 适用版本：Qt 5 原生桌面版（`qt_app/`）+ 本地后端 `app/server.py` + `app/crawler.py`。旧网页版 `app/static/` 仅作历史参考，不是当前界面。
>
> **上一轮终版回填（历史；2026-12-19 14:55 同步，已被 17:10 round-28 与 §9 取代）**：上一轮 QA 终版已于 **14:45:10** 落盘：**95/95 PASS、0 FAIL/errors/flash**、29 张 1440×900、真实只读 PID 46964/Qt 46052；隔离写回 17/17、owner core 27/27，真实 data sha 未变。证据与矩阵见 [`qt-requirements-audit.md`](qt-requirements-audit.md) §13 与 [`qt-verification.md`](qt-verification.md) §12.7；**以下正文与 §7 保留 14:25 阶段记录（历史）**，§4 记录表已按终版回填并在 §8 列明未单列/真实写边界。
>
> **Round 31 收尾 / Round 32 增补（2026-12-19 23:05 更新；当前有效，见 §11）**：封面默认自然比例瀑布流（宽高缺失回退六格）、收藏夹分隔条可拉伸（默认 252/220–420/≤35%、双击复位、记忆）、目录颜色最终落盘（`folder.color`，画师卡颜色已移除）、详情中栏优先直读 Eagle 画廊（相册折叠/来源切换/回退）、大师评级 `is_master` 标记+筛选、960 抓取自动展开底部+上浮进度条、爬虫默认直传 Eagle、全站 2.0s 限速+串行、X 关联链接只读 `linked_accounts`、代表作预览压缩。**§11 为待执行的手工核对模板，不是通过证明**；QA 终版报告 `data/logs/qa_round31.md`（沿用 round31 编号，含 Round 32 收尾项）为准。真实环境边界：唯一真实 Eagle 写入为 Lead 手动为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（旧 154 件本地爬虫图保留）；21:52 用户转来 Pixiv 过度访问提醒后停止真实 Pixiv 抓取，未再由 QA/Lead 发起真实 Pixiv 抓取；最终运行态：后端 PID 21800（23:07:43 起；原 1452 已停）/ Qt PID 6612（23:08:56 起；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，docs-qa 23:10 只读核对；非 QA 人工点击验收）；真实数据由用户实时写入 709→可能更多；真实网络登录/真实平台抓取限速链路未真验（FxTwitter 上游限流已加熔断和 Jina 兜底，但 NINE/kanine41 仍可能失败）；真实目录颜色 PATCH/收藏夹删除/真实抓取/同步/登录未由 docs-qa 执行。
>
> **Round 31 中期草稿记录（历史；2026-12-19 20:20 建立 §10，已被上方收尾版取代）**：详情右侧分栏、查看器居中/双关闭/悬浮箭头、首页封面六格/缩放/多选右键/收藏夹删除/含子文件夹收藏、关注页「待采集（未入档）」快捷视图与「更新预览与信息」。**§10 是待执行的手工核对清单与记录模板，不是通过证明**；`new-features-qa` 的 Round 31 最终报告（预计 20:35–20:45 落盘）尚未生成，落盘后由 QA 更新审计报告与本表证据。独立回归计划（regression-runner 20:16 报告）**33 套中 23 rc=0 / 10 rc!=0**，红灯分类与边界见 §10.6，**不写全绿**；Round 31 QA fake 20:16 为 **184/184**，viewer-dev 真 MainWindow 50/50、embed 100/100，following-frontend fake 127/0（均为专项范围，非 QA 最终签字且不抵消旧测试红灯）。**960×700 抓取进度（Lead 20:19 定调）**：高 <1000 默认折叠「爬虫与图片管理」是设计取舍；Lead 已要求 cate-frontend 在抓取开始/轮询中自动展开并保留上浮进度条，旧“默认必须看到进度文字”的断言待更新；cate 落盘前该行为标“待确认”，详见 §10.6。真实 8788 最新只读为 PID 35244 / artists 680（20:14:31，数字随时变化），真实写/登录/外网抓取未由 QA 执行。

> **20:19 用户追加修正（颜色归属；Lead m06246 / task-53、54；终版已落盘，历史阶段记录）**：“不是这里带颜色，我要的是目录带颜色。”颜色应加在**左侧收藏夹目录树**（目录右键「指定颜色」调色板 + 目录行着色，`folder.color` GET/PATCH），不是画师卡。**画师卡右键「指定颜色」/左缘色条属 Round 31 中间态，已废弃/移除**，`artists.color` 仅保留后端字段不显示。20:30 阶段状态：cate-backend 后端（`app/folders.py`、`PATCH /api/folders/<id>`）20:26 已落盘；app-ui 目录调色板/行着色/卡片移除当时仍落盘中；真实 8788 当时 PID 35244 为旧代码、不含 folder color，须待 cate 落盘并重启后由 QA/Lead 终验。验收步骤见 §10 的 10-4、10-9、10-16；未落盘/未重启前一律“待验收/未验证”，不得写目录颜色已通过。

## 1. 验收边界与安全规则

1. **真实库只读**：在线服务 `http://127.0.0.1:8788` 的用户数据（`data/`、Eagle 库）不得用于点击保存、抓取、DSH 运行、破图修复、Eagle 关联/解绑、文件夹新建/重命名/删除、移出爬虫等写操作。真实只读点击与截图可以；**写路径只用内存 Fake API、mock HTTP 或隔离 data 副本**。
2. **隔离副本**：复制 `data/`（包括 `media/` 目录结构）到临时目录；把 `settings.json` 或等价设置中的 `enabled=false`、`sync_eagle=false`；自动验收用独立端口（例如 8797/8813）和临时 media，不占用 8788、8801、8805、8806，不触碰真实 `data/`。结束后停止临时服务、删除临时目录。
3. **真实登录/真实抓取**：需要用户亲自在 Chrome 或软件内完成平台登录。`tools/test_pixiv_multiimage.py`、Qt fake/合同测试与 QA 的只读观测都不应替代真实 Pixiv 多图帖抓取；真实抓取的冒烟由用户或 Lead 在确认备份后决定并另行记录。
4. **不把历史数字当当前值**：画师数、作品数、关注数、Eagle 夹数、PID 均随用户操作变化。需要写实时值时先只读 `/api/health`、`/api/stats`、`/api/eagle/folders` 等并在文中带时间戳；不得沿用旧轮 27 位/155 预览/85 爬虫/旧 PID。

## 2. 测试前准备

| 项目 | 检查 |
| --- | --- |
| 后端 | 只读 `GET /api/health` 返回 `ok=true`，记录 `pid`、`version` 与检查时间。窗口/端口与预期启动方式一致。 |
| Qt 入口 | 使用最新在盘启动方式（安装包 exe 或 `python -X utf8 -m qt_app.main`，以 README §2 为准）；本轮改动需要**完全退出旧进程后重启**才会加载，不能只看开发中进程。 |
| 显示环境 | 1440×900 与 1280×800（尽可能）或至少 1440×900 + 960×700 小宽度；记录 DPI/缩放；检查首屏无旧窗口/旧截图层。 |
| 隔离数据 | 如手工走写路径：临时副本 + 临时端口 + `enabled=false, sync_eagle=false`；Eagle 关联/子文件夹路径只对 mock 或测试目录验证，不点为真实 Eagle。 |
| 记录 | 每项记录：时间、构建/commit、只读 PID、操作步骤、实际结果、截图/日志路径。失败或不确定要保留原始错误文本与复现步骤。 |
| 证据目录 | QA 新轮截图 `app/screenshots/qt/new-round/`；自动化日志/报告归对应 owner；本清单不伪填路径。 |

> 状态图例：`待验收` / `通过` / `部分` / `失败` / `未验证` / `不适用`。**14:55 终版回填：§4 记录表按 QA §13 终版（95/95）逐项填写；未单列的 G/I/J 保持“部分/未验证”并保留 owner 自动证据，不冒充 QA 矩阵通过。** §7 为截至 14:25 的自动/owner 阶段证据（历史），不代替 QA 矩阵、真实登录/写路径或人工签核。

## 3. 十项 + 单窗口手工步骤

### A. 单窗口与无闪窗（用户 m16529、m16546；含详情/查看器/分类）

**目的**：主页点击头像/代表作进入详情、详情内打开作品查看器或分类弹窗、关闭后返回上一层，都不创建独立顶层窗、不出现一闪而过的空白小窗，用户只在一个主窗口完成。

1. 只读启动并记录主窗口标题、尺寸、任务栏窗口数量（例如 Alt+Tab / 任务栏预览）。
2. 在画师档案点画师卡或头像进入详情。观察：主窗内容切为详情覆盖层（或主窗内嵌页），任务栏不增加新窗口，无独立标题栏小窗；关闭后回档案列表且滚动/筛选尽量保留。
3. 在详情点代表作/爬虫作品打开查看器。观察：主窗内显示查看器，不弹新顶层窗；关闭查看器回到该详情，不丢详情打开状态。
4. 在主页/详情再分别打开其他查看器入口（首页、爬虫列表、代表作等）与「分类/DSH」弹窗。观察：分类在覆盖层内显示，标题栏/任务栏无新增；Esc 或关闭按钮逐层返回，不把整个主窗关掉、不残留遮罩/焦点陷阱。
5. 反复开关 5–10 次并快速连续点击。观察：无 `QWidget: Must construct a QApplication`/offscreen 崩溃、无孤立 `QDialog`、无内存/QMediaPlayer 泄漏导致关闭后再开视频卡死。
6. 检查图层栈：详情 → 查看器 → 关闭只退一层；详情 → 分类 → 关闭回详情。窗口标题栏仍是主窗且可拖动；关闭弹层后键盘/滚轮恢复作用于列表。
7. 记录：主窗与 `topLevelWidgets()`/窗口列表变化，或 QA 自动化断言与 Observed 截图。

**期望**：零新顶层窗；零可见闪窗；各弹层关闭后主窗状态正确；Esc/关闭/标题栏行为一致。**真实窗口/offscreen 对比与结果已完成：QA N01 6/6、N00 1/1 通过（14:45:10；见 §4/§8）。**

**13:23 实现口径（app-ui 阶段消息；历史记录，最终 QA 结果见 §4/§8）**：DSH 自动分类弹窗已改为详情覆盖层内嵌，不再 `exec_()` 独立顶层窗。真实 MainWindow（8788，只读、未运行分类任务）点击「DSH 自动分类」：`ClassifyDialog` 720×620，居中 local `[360,140,720,620]`，`isWindow=False`、`isModal=False`、`parent=overlayHost`，`win._overlay_stack` 长度 1，无新增顶层窗/任务栏项；Esc 后 `page._dsh_dialog=None`、覆盖层栈 0、host 隐藏、页面仍为画师档案；再次打开生成新 dialog、再 Esc 正常清理；`dataChanged` 刷新与关闭回调保留。旧的单独构造 `ClassifyDialog.exec_()` 兼容测试仍通过。证据（owner）：`app/screenshots/qt/task28/task28_real_dsh_embedded_1440.png`、`task28_real_after_dsh_closed_1440.png`；`tools/test_qt_classify_embed.py` 41/0；联动回归 image_viewer_embed 61/61、artist_dialog 287、taxonomy 270、dsh_page_poll PASS、eagle_repair_fake 118/0。docs-qa 独立复跑 `test_qt_classify_embed.py` → 41/0（13:11），`test_qt_image_viewer_embed.py` → 61/61（13:10）。14:25 时完整真主窗/弹层栈矩阵仍待 QA 最终报告；后续 14:45:10 QA 终版 95/95（N01 6/6、N00 1/1）已通过，见 §4/§8。

### B. 作品查看器可见上一张/下一张（用户 m16535）

1. 从有至少 3 件的作品列表打开查看器；确认 header 或舞台两侧有**明显可见**的上一张/下一张按钮（不仅依赖键盘）。
2. 首项：上一张禁用或按既有边界停住；点下一张逐件前进，图片/元数据/计数（如 `02 / 06`）同步；末项：下一张禁用或既有约定。
3. 中间项重复点击上一张/下一张；键盘 ←/→ 与按钮行为一致；检查无跳项、无循环越界。
4. 保留：鸟瞰缩略图点击、缩放/平移、复制、打开原帖、关闭；GIF 回退、MP4/WebM 原生播放尝试与失败提示沿用既有行为（不新增自动外部播放器）。
5. 在嵌入模式下关闭查看器后，再从其他入口打开，确认播放器/加载器被释放且按钮状态正确。
6. 记截图（首/中/末项）与键盘/按钮对照结果；记录已知视频边界是否仍存在。

**期望**：按钮清楚可辨（非 hover 才出现）、状态跟随索引、功能与键盘一致，不回归缩放/鸟瞰/GIF/视频既有边界。

### C. 详情逐平台抓取（用户 m16538）

1. 用隔离数据/fake API 打开已导入画师详情，检查爬虫目标区：每行（每个已填平台的网站/目标）出现该行专属抓取按钮；底部仍保留「保存并开始抓取」全部平台入口。
2. 准备至少 Pixiv、Twitter 两行目标。点击 **Pixiv 行**抓取：只应提交 `platform="pixiv"` 与当前全部已填 `targets`，带 `artist_id`、`sync_eagle=True`；不得触发 Twitter 行抓取。其余平台状态与作品不变。
3. 分别测试 Twitter/其他平台行；空目标行、非法平台、`crawler_busy`（已有抓取运行）时按钮禁用/错误提示明确；保存/错误回滚不破坏输入。
4. 抓取成功后作品出现在对应画师爬虫/作品列表与 Qt 爬虫页（隔离数据）；失败/无结果时可见 toast/错误但不静默。
5. 关闭重开详情，目标/状态/结果能恢复；底部「保存并开始抓取」仍走全部平台，不因逐平台入口而回归。
6. 后端合同的 `invalid_platform`、`empty_targets`/`no_targets`、`409 crawler_busy` 由隔离 API 测试验证；记录命令与结果。**未做真实平台抓取。**

### D. 详情 Eagle 关联文件夹搜索（用户 m16541）

1. 打开详情右栏 Eagle 区：原超长下拉列表应变为**可搜索选择器/弹窗**（带搜索框和结果列表），不再靠滚动数百项选择。
2. 输入画师名、文件夹名片段、路径片段分别匹配；核对匹配 `name` / `path` / `linked_artist_name`；结果路径/已关联标记/当前选中状态清楚，空结果有说明且可清空搜索。
3. `860+` 条文件夹列表下输入仍流畅（可记录大致响应）；重新打开保持当前绑定显示。
4. 用隔离/fake API：关联已有文件夹 POST `/api/artists/<id>/eagle-folder`（仅建立本地关联映射，不移动/重命名 Eagle 内容）；解除、更换、刷新、错误（Eagle 不可用/失败）提示；保存后 dirty/取消行为与旧逻辑一致。
5. 不点击真实 Eagle 写路径。验证偏好/真实只读列表只读展示即可。
6. 记录截图（搜索命中/空结果/已选）与 fake 测试名。

**期望**：可搜索、匹配字段齐全、空态/错误清晰、关联/解绑只写本地映射且不破坏真实 Eagle 库。

### E. 详情分类：单一自由标签集合（用户 m16578）

1. 打开详情左栏/分类区：不再按「内容题材/画风」分组标题与固定词组约束；显示**单一集合**的细分类标签：已有标签、内置可选标签、自定义标签在同一集合；保留主分类下拉。
2. 添加自定义普通文字：1–16 字成功（中文、字母数字、常见符号按后端普通文字规则）；空值/超 16 字拒绝；总数到 10 后不可再加，提示清楚。
3. 逐个删除/取消已有标签，编辑已有标签（删除后重加）；添加后计数/选中态实时反映；重复标签不重复计数。
4. 保存：PATCH 写 `main_tag` + `sub_tags`；`style_tags` 保持原值；关闭重开持久化；失败回滚、放弃更改恢复原状。
5. 选择主分类与标签并保存后，检查侧栏/分类筛选/卡片 chips 反映结果（自定义标签筛选可见）；确认旧固定两组布局未残留。
6. 记 UI 截图与后端/前端自动化覆盖；真实保存不点，仅隔离/ fake。

**期望**：单集合、可添加/删除/编辑、≤10 个且每个 ≤16 字、保存保留 `style_tags`；既有主分类/筛选回归。

### F. 手动分类优先于 DSH 自动分类（用户 m16578）

1. 在隔离副本上给某未分类/已有自定义标签的画师手动保存 `main_tag` 与 `sub_tags`（例如原创插画师 + 自定义标签），记录原分类来源。
2. 运行 DSH「未分类」自动分类：已手动分类者不应被改写为其他 main_tag；运行完成/失败/取消状态正常。
3. 运行 DSH「补齐二级」：已有非空 `sub_tags`（特别是自定义标签）不应被覆盖、清空或拒认为非法；只有缺失的插画师才补；`style_tags` 保持独立。
4. 运行中取消/再次运行/锁冲突（409）提示明确，不破坏已有档案；取消后保留已写成功记录（或既有约定）并可再次运行。
5. 保存手动分类后再试用自动分类：界面提示/按钮状态不把已手动结果错误地列入待补；自定义标签在 `/api/categories` 的 `custom_items` 统计中可见。
6. 真实 8788 不运行 DSH；真实只读状态只记录。后端 fake/隔离测试需实际覆盖保护逻辑。

**期望**：手动 `main_tag`/`sub_tags`（尤其自定义）不被自动流程覆盖；DSH 运行/取消/冲突契约保持。`docs-qa` 不把“实现声明”当验收结论，需测试与 QA 证据。

### G. Pixiv 导入画师 ID 自动填入（用户 m16583）

1. 用 fake/隔离数据打开一个 `id` 形如 `pixiv_<数字>`（或含 `pixiv_id`）且 Pixiv 目标输入为空的画师详情：Pixiv 输入框自动填规范数字 ID。
2. 已有 Pixiv 目标（自定义主页链接/其他 ID）不被覆盖；用户手动清空后，不应被自动逻辑反复填回。
3. 自动填入不应无故把表单标记为 dirty/触发保存；若用户保存/抓取，填入的 ID 随 `targets` 正常提交。
4. 非 Pixiv 导入画师不会误填；打开其他详情再回来，值正确且无重复行；自动填入值与后端 Pixiv ID 规范化一致。
5. 记截图与 fake API 断言；真实仅只读查看。

**期望**：仅空值时填、不覆盖不清空不脏；保存/抓取提交正确。

### H. 画师档案「已爬取」筛选（用户 m16542）

1. 在画师档案页找到新「已爬取」筛选入口（明显且可清空，与主分类/搜索/收藏夹/平台筛选可叠加）。
2. 确认口径：最终实现只有 `int(crawler_count or 0) > 0` 才算「已爬取」（`qt_app/widgets/category_filter.py` 的 `is_crawled_artist`）；仅有 `crawler_active`/`crawler_targets`/`crawler_work_count`/`crawler_state` 而 `crawler_count` 为 0 不算。逐项对照已知历史/状态边界。
3. 打开/关闭筛选：结果计数、空态、其他筛选叠加、滚动位置/选中态正确；切换其它筛选不丢失/错误重置。
4. 与勾选收藏、搜索关键词、平台筛选组合；真实只读列表仅观察，不写。
5. 记录实现口径（公式/字段）、截图、fake 测试结果；Total 等动态数字带时间戳。

**期望**：入口明显、状态可清、口径一致可解释、可叠加，计数联动；不误把仅有建议目标或旧字段当已爬取。

**13:23 实现口径（app-ui 阶段消息；历史记录，最终 QA 结果见 §4/§8）**：入口在筛选条右端，初始显示「已爬取 2」且禁用（当前基础集无命中时），点击启用；激活态 `is-active`（蓝框）、`aria-pressed=true`、可访问名「已爬取筛选，已启用，2 位画师」，提示说明统计的是已爬取作品数 >0；摘要追加「已爬取 · 1 项」，计数变为「共 462 位 · 当前显示 2 位」。再点/清空恢复 462。与主分类、二级分类、侧栏文件夹、搜索、平台筛选为 AND；无命中显示「已爬取」筛选空态并可清除；`set_artists` 会重算按钮数字。真实 8788 只读（13:19 左右）462 位中只有 Po2y（`pixiv_126793148`, 18 件）与 可乐米mi（`pixiv_22334948`, 154 件）命中，所以显示 2。旧口径「有目标/有作品/成功记录」已作废。截图 `app/screenshots/qt/task28/task28_real_artists_1440.png`、`task28_real_crawled_on_1440.png`；测试 `tools/test_qt_category_filter.py` 238/0（owner 13:16；docs-qa 13:16 独立复跑 238/0、1.72s，日志 `tools/_docsqa_task28_category_filter.log`）。旧 `test_qt_taxonomy.py` 270、`test_qt_dsh_page_poll.py` PASS 保持全绿（owner 口径）。

### I. 侧栏 Eagle 式子文件夹创建（用户 m16534）

1. 在画师档案左栏文件夹侧栏：根级「＋」始终在侧栏「浏览」标题右端；每个可继续建下级的文件夹行右侧有可见「＋」（22×22，悬停和常态均可见，不藏在 hover）；右键菜单仍可用作辅助。
2. 在根级（第 1 层）新建文件夹：出现在树中并自动展开；在其子级（第 2 层）新建下一级成功；第 3 层为最深，行内没有「＋」、不可再建下一级（后端也返回 400）。文件夹树上限为 3 层（`MAX_FOLDER_DEPTH=3`；后端 root depth=1，UI 显示深度=后端 depth−1）。
3. 新建后父级自动展开并显示新夹（列表与 grid 更新）；**当前未实现自动选中或滚动到新夹**（原任务只要求自动展开并显示），手工验收不以此作为通过条件，如后续需要可另开小改。空名/重复名/非法字符/过深父级有校验与错误提示且不假成功。
4. 回归重命名、删除（含非空夹确认）、拖拽移动；刷新/重启后新夹持久化（隔离数据）。
5. fake/隔离 API 验证 `parent_id`、层级上限、失败回滚；真实不点新建/删除。检查与 Eagle 实际库写操作的区别：本地文件夹 ≠ 真实 Eagle 夹（不写入真实 Eagle）。
6. 记录截图（根级＋、行内＋、深层不可用）与 fake 测试。

**期望**：入口不再隐蔽，第 1、2 层可建下一级、第 3 层（最深）不可建，新建后父级自动展开并显示、校验/持久化/原有管理不回归。

**13:23 实现口径（app-ui 阶段消息；历史记录，最终 QA 结果见 §4/§8）**：最终文件 `qt_app/widgets/folder_rail.py`（12:51:02）、`qt_app/pages/artists_page.py`（12:54:20），`py_compile` 三源码均 OK。证据：`app/screenshots/qt/task28/folder_rail_child_add_buttons.png`、`folder_rail_after_create.png`、`artists_page_folder_add_1440.png`（13:20:36 重拍）；`tools/test_qt_folder_tree_new_round.py` 45/0（owner 12:59；docs-qa 13:00 独立复跑 45/0，日志 `tools/_docsqa_task28_folder_tree.log`）。遗留：新夹不自动选中/滚动（外观/便利性，非任务硬要求）。

### J. Pixiv 多图帖抓全（用户 m16543）

> 本项真实效果须真实 Pixiv 会话/权限冒烟；自动测试只用 mock HTTP + 隔离数据。

1. 审阅实现口径：多图帖如何拆 `works`（逐图）或嵌套媒体；去重键不能把同帖多图压成一张；每件有唯一键、正确标题/作者/原帖链接、以及页面可展示的图片/缩略图。
2. Mock/本地 fixture：2、3 图 Pixiv 帖全部页被解析与下载/登记；原图 URL 优先 `original`，回退/转换 `i_p0`、`i_p1`… 正确；单页坏链不拖垮整帖，失败计入 `sources.errors`；已有单图帖与其它平台兼容。
3. 查看落盘：隔离 `crawler/works/*.json` 与媒体文件数量/字段；重启后数据一致；Qt 爬虫页/详情能看到全部图而非仅第一张。
4. 回归 8 平台/媒体现有测试（至少 29 个 webm 相关 + 63 个媒体测试，以当前在盘命令为准）与 `test_pixiv_multiimage.py`；真实平台抓取不在自动范围。
5. 记录 mock 测试输出、隔离数据样例、已知限制（例如原图受 R18/登录/403 限制时回退规则、超多图帖上限如有）。**未真实抓取前只能记“自动测试通过 + 真实未验证”，不得写已真实抓全。**

### K. 后端合同与回归（配合 C/E/F/H/J）

- `POST /api/crawler` 的 `artist_id`/`targets`/`platform`（及兼容别名）/`sync_eagle`；错误：非法平台 `invalid_platform`、缺目标 `empty_targets`/`no_targets`、运行中 `crawler_busy`（409）；只触发指定平台，不误触发其它平台。
- `PATCH /api/artists/<id>` 对 `sub_tags` 的普通文字校验（≤10、≤16 字）与 `style_tags` 独立；`main_tag` 合法值；`/api/categories` 的 `custom_items`/`subtag_counts`、`missing_subtags` 口径不回归。
- DSH 保护见 F；Eagle `/api/eagle/folders` 返回足够搜索字段（name/path/linked）；`/api/artists` 含「已爬取」可判定字段；文件夹建/改/移/删层级检查不回归。
- 用隔离后端/fake 测试覆盖；未实际重启真实 8788 时不要写“已在真实新代码验证”。

**13:30 自动测试与接口口径（cate-backend 最终消息 + docs-qa 独立复跑；非最终 QA 签字）**：`tools/test_new_round_backend.py -v` → **8 tests OK（17.833s）**，含 DshManualProtectionTests 4 项（unclassified/missing_subtags/ids 手动优先、union merge `manual_locked`/`concurrent_change`）与 ApiContractTests 4 项（方法/参数校验、mock 逐平台抓取、folder/Eagle 解绑、删除）；docs-qa 独立运行日志 `tools/_docsqa_task30_backend.log`。`tools/test_dsh_classify.py -v` → **18 tests OK（35.685s）**，docs-qa 独立运行日志 `tools/_docsqa_task30_dsh_classify.log`。均为隔离 temp + 8813–8825 临时端口，不写真实 data。接口口径：ApiError JSON 为 `{ok:false,error:"<code>",message:"<中文>"}`；PUT 返回 501 HTML（server 仅实现 GET/POST/PATCH/DELETE）。逐平台抓取：`POST /api/crawler` 带 `platform` 时按该平台 source count 判 entry；count=0 且无 errors → `status:"empty"`（如“未找到 Pixiv 作品”），全队列无作品也 `empty`、不是 error；`only_platform` 的 count 仍是作品总数；手动 `/api/crawler/run` 支持 `{artist_id,platform,sync_eagle:false}`。`eagle-folder` 的 `[]` 请求体返回 400 `invalid_json`（不是 `invalid_body`）；`folder_id:""` 本地解绑不触网；`folder_id` 非 str/null → `invalid_folder_id`；删除正在抓取的画师 409 `crawler_busy`。DSH 手动保护：`classified_by=manual/user`、无来源非空 tags、无来源非“未分类” main、dsh 改 main/加自定义/缺 classification、未知来源 → `manual_skipped`；`classification` dict 本身不算人工（legacy 可重跑）；`missing_subtags` 仅补人工空 tags。已知盲区：在 dsh 记录上把原内置标签整组换成另一套内置标签无法与人工区分（产品层如需处理，前端手动编辑后可清除/改写 dsh 来源，待确认）；docs-qa 记入验收边界，不代改产品代码。

### L. 回归与旧 Web 对照

- Qt 五页基本可用：画师档案（列表/筛选/收藏/编辑/代表作战）、关注列表（空态/列表/导入/预览仅只读）、爬虫页、Eagle 页、设置（只读）；不要求触发真实写。
- 旧 web 仅作行为对照（详情抽屉/灯箱/搜索等），本清单不把旧网页版当当前界面；详情见 `docs/architecture.md` 的旧 web 对照与 [`qt-requirements-audit.md`](qt-requirements-audit.md) 的矩阵。
- 回归套件与计数以最新执行结果为准；不在本清单预写通过数字。

## 4. 记录表（QA 终版回填）

| 项 | 结果（通过/部分/未验证） | 证据（截图/日志/测试命令） | 执行人/时间 | 备注/缺陷 |
| --- | --- | --- | --- | --- |
| A 单窗口与无闪窗 | 通过（QA N01 6/6） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| B 查看器左右按钮 | 通过（QA N03 9/9、N09 5/5、N10 5/5） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| C 逐平台抓取 | 通过（QA N04 16/16、N07 6/6；真实外网抓取未执行） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| D Eagle 文件夹搜索 | 通过（QA N05 14/14；真实 Eagle 绑定/解绑未执行） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| E 单一自由标签 | 通过（QA N08 14/14） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| F 手动优先/DSH 保护 | 通过（QA N08 14/14；隔离 17/17） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| G Pixiv ID 自动填 | 部分（QA §13 未单列；owner 205/0、docs-qa 自动填证据通过，待人工签核） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| H 已爬取筛选 | 通过（QA N06 10/10） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| I 侧栏新建子夹 | 部分（QA §13 未单列；owner/docs-qa 45/0；真实 create/rename/delete 未点） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| J Pixiv 多图抓全 | 未验证（QA §13 未单列；docs-qa 隔离 18 OK、owner mock 45/45；真实登录多图抓取未执行） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| K 后端合同回归 | 通过（QA 隔离 17/17；owner core 27/27；Lead 最终套件日志） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |
| L 页面回归/旧 web 对照 | 部分（QA §13 未单列；owner 回归/只读证据与旧 Web 对照已备，人工/真实写未签核） | 见 QA §13 / `qt-verification.md` §12.7 与 §8 证据索引 | QA new-features-qa 14:45:10；docs-qa 14:55 回填 | 真实写/Eagle 写未执行，边界见 §8 |

## 5. 缺陷记录模板

- **现象**：在什么入口、做了什么、实际发生了什么。
- **期望**：对应用户需求编号（m16529/m16534/m16535/m16538/m16541/m16542/m16543/m16546/m16578/m16583）。
- **复现**：冷启动/热启动、隔离数据或 fake、点击序列、是否可稳定重现。
- **证据**：截图绝对路径（首选 `app/screenshots/qt/new-round/`）、日志/测试输出、控制台/Qt 警告原文、只读 PID/时间。
- **影响/严重度**：阻断/重要/外观；是否影响真实数据安全。
- **责任 owner**：Lead / cate-frontend / viewer-dev / app-ui / crawl-media / cate-backend / new-features-qa；docs-qa 只记录，不代改产品源码。
- **处置**：修复 commit/时间、复验结果、是否留作已知限制。

## 6. 已知边界（本轮验收前先读）

1. **真实社交平台抓取/登录与真实 Eagle 写入**：自动测试用 mock/fake；真实 Pixiv/Twitter/微博登录、抓取、Eagle 写操作需用户在真实环境确认，且不应由 QA 在共享真实库上执行。
2. **视频**：Qt 原生对部分 WebM/H.264 测试文件解码失败属既有边界（见 `qt-verification.md`）；本轮不自动启动外部播放器，查看器失败提示/降级保持。
3. **旧网页版**：`app/static/app.js` 等为历史参考代码，不随当前 Qt 主界面加载；旧 web 的 `verify_*` 断言绑定旧 UI/数据，不能对当前真实 8788 运行。
4. **动态数据**：所有真实计数/PID/文件夹数仅时间点快照；真实操作由用户继续改变数据，不应当作验收断言。
5. **本轮尚未验收**：任何实现声明、源码存在、测试脚本新增都不等于通过；结论只认独立 QA 矩阵与可复现证据。

## 7. 阶段证据（自动/owner/docs-qa 只读；非验收签字，截至 2026-12-19 14:25；历史，终版见 §8）

- **cate-frontend（task-26）新轮与只读 smoke**：`QT_QPA_PLATFORM=offscreen PYTHONUNBUFFERED=1 python -X utf8 tools/test_qt_artist_dialog_new_round.py` → **205 PASS / 0 FAIL**，`tools/_task26_new_round.log`（14:05:46）；`app/screenshots/qt/new-round/test-result.json` 现为 Lead 14:23:58 最终复跑覆盖（205/0），并非 14:05 首跑文件；16 张 `new_round_*.png`（offscreen + 内存 FakeAPI，不触真实服务/真实写入）；恢复旧 `tools/test_qt_artist_dialog.py` **287/287**、旧 `tools/test_qt_taxonomy.py` **270/270**（`tools/_task26_old_artist_dialog.log`、`tools/_task26_old_taxonomy.log`，14:06）；随后真实只读 smoke `python -X utf8 tools/verify_task26_real.py` → **47 PASS / 0 FAIL，28 reads / 0 mutations**（`tools/_task26_real.log`，14:16；`app/screenshots/qt/task26-real/result.json`、`task26_real_{detail_1440,reps_1440,reps_960,detail_960,eagle_search_1440,eagle_popup_1440}.png` 6 张，1440/960）。覆盖 C 逐平台抓取（仅发所选平台、保留其它平台目标、ArtStation `/artists`→空、`/artists/<handle>`→handle）、D Eagle 搜索（只读 861 夹、搜索「场景」、选择不改值、0 写入）、E 单一自由标签集合（真实分类驱动、0 PATCH）、G Pixiv ID 自动填（真实目标 `126793148`，不覆盖已有/用户清空）。cate-frontend 14:19 已回传最终口径与 `app/screenshots/qt/task26-real/result.json`；非阻塞边界：真实 Eagle 列表缺当前绑定 ID `MXQEVO0194MDQ` 的 fallback、真实 smoke 临时放宽窗最小宽到 960 做紧凑验证（未写真实数据）。以上为 owner 证据，仍非 QA/人工验收签字。
- **cate-backend（task-30）14:08 追加（Lead 口径；docs-qa 未独立复跑）**：PATCH 手动分类标记与 ArtStation 修复，Lead 14:10 汇总 **10 tests OK**、folders **389/0**；13:56 只读日志 `data/logs/test_dsh_classify_manual_lock.log` **18 OK（35.687s）**、`data/logs/test_curated_lock_manual_lock.log` **8 OK（2.715s）**。QA 14:14 指出的「手动主分类保存 PATCH 后 `classified_by` 清空、可能被算未分类/DSH 重算」疑点，Lead 14:08 称已修，**当时待 QA 最终复测确认**；不提前写关闭（历史阶段；14:45:10 QA 终版 N08 14/14 已通过，见 §4/§8）。
- **Lead 14:20–14:23 最终运行态与最终套件（docs-qa 14:26–14:27 只读核对日志尾部）**：**14:18:58 后端重启 PID 46964；14:21:07 新版 Qt PID 46052**（旧 42396 已关闭），用户仍在使用；Lead 14:21 live desktop `app/screenshots/qt/final/desktop_live_1422.png`（4 列/侧栏 5 根/关注 218/爬虫 2 为动态显示）。docs-qa 14:20:45–14:21:29 只读：health PID 46964、**462 位**、stats **2128 件**、categories classified 365 / unclassified 97 / missing 0、following 679 / new 218 / archived 461 / failed 87（updated 12:14:30）、crawler 2 位/172 件、folders 5、Eagle total 860 / linked 3、Crawler Auth Pixiv/Twitter 已配置/Weibo 未配置。Lead 最终套件日志（`data/logs/`）：`_lead_final_new_round_qt.log` 14:23:58 → **205**；`_lead_final_new_round_backend.log` 14:23:30 → **Ran 13 tests OK（19.254s）**；`_lead_final_test_qt_category_filter.log` 14:24:24 → **pass=238 fail=0**；`_lead_final_test_qt_taxonomy.log` 14:24:22 → **270**；`_lead_final_test_qt_artist_dialog.log` 14:24:17 → **287**。以上是 Lead/docs-qa 阶段证据，不是独立 QA 签字；new-features-qa 正在用 PID 46964 重跑最终 N01–N10（`data/logs/_nfqa_qt_round26.stdout.log` 14:27 进行中，中途断点不当作终版；以上为 14:25 阶段记录，14:45:10 终版 95/95 已落盘、14:51 报告落盘，见 §8）。
- **new-features-qa 独立 QA（14:14 阶段；非最终矩阵）**：独立 N01–N10 脚本正在落盘/跑真机（只读 8788 + Fake 写回，不改真实 data）。已确认自由标签单输入框、DSH 完成轮询 `_closed` 真机无异常、G2 类目筛选、G5 返回按钮、Eagle 只读 860 项与隔离绑定/解绑通过；14:14 时 8788 **PID 3036 仍是旧后端**（历史；14:18:58 已重启为 PID 46964）。QA 13:06 的 `app/screenshots/qt/new-round/verify.json` 27/27 仅 N01/N03/N06 **部分项历史快照**，不能写成 10 项全通过；QA 当时预计 **15:00 前**回报最终矩阵/报告；后续 14:45:10 终版 95/95 已落盘、14:51 报告落盘，见 §8。
- **Lead/真实服务状态（14:18:58 已重启，最终运行态）**：Lead 已于 **14:18:58 重启真实 8788 为 PID 46964**、新版 Qt **PID 46052（14:21:07）**；docs-qa 14:20–14:21 只读 health PID 46964 / 462 位 / 2128 件（快照见上）；用户仍在使用，计数动态。QA 正用重启后的 PID 46964 重跑独立 N01–N10，**当时终版结果/报告待落盘，不写“全项已验收”**（14:25 阶段历史；14:45:10 终版 95/95 已落盘，见 §8）。

**记录表留白原因（14:25 阶段历史）**：上述阶段记录时（14:25）记录表仍留白，因为它是阶段证据而非独立 QA/人工签核；当时真实写路径（Pixiv 抓取/Eagle 绑定解绑/分类保存）未在真实数据上执行，E/F 的 PATCH manual 疑点与最终真机矩阵仍待 new-features-qa 用 PID 46964 的终版结果确认。**后续（14:45:10 / 14:51 / 14:55）**：QA 终版 95/95 已落盘，§4 已按 QA §13 回填；G/I/J 未单列、真实写路径未执行等边界保留（见 §8）。owner/Lead 日志不替代 QA 签字。

> 变更记录：12:35 建立待验收清单（task-32）；13:24 按 app-ui 13:21 最终口径校准 H（`crawler_count>0`）、I（3 层、第 1/2 层 ＋、自动展开未自动选中/滚动）与 A 的 DSH 内嵌 720×620 实测；13:30 补 K 自动测试/接口口径（cate-backend 最终消息 + docs-qa 独立复跑）。实际 QA 矩阵仍待回填，不更改既有验收边界，也不把 owner/自动测试例当作 QA 签字。 14:18 追加 §7 阶段证据（cate-frontend 新轮 205/0、旧 287/270、只读 smoke 47/0；cate-backend 14:08/13:56 日志线索；QA 14:14 阶段状态与 PID 3036 事实），明确不代替 QA 最终矩阵/验收签字，§4 仍待验收。14:25 收尾阶段同步：更新最终运行态 PID 46964/Qt 46052、14:20–14:21 只读快照、Lead 14:23–14:24 最终套件日志（205/13 tests OK/238/270/287）与 QA 正在跑终版矩阵边界，§4 当时继续留白待 QA 终版。（以上均为 14:25 前阶段记录；**14:45:10 QA 终版 95/95 已落盘、14:51 报告落盘，14:55 已按 QA §13 回填 §4/§8**，历史“待回填/待验收”不再代表当前状态。）

## 8. 上一轮 QA 终版回填（2026-12-19 14:55 同步；历史，最新结论见顶部与 §9）

- **结果**：`new-features-qa` 于 **14:45:10** 用真实只读 8788（**PID 46964**）+ 新版 Qt（**PID 46052**，14:21:07）完成 N01–N10+N00：**95/95 PASS、0 FAIL/errors/flash**，29 张 1440×900 截图；真实 8788 全程只读，写操作仅 Fake/隔离。证据：`data/logs/_nfqa_qt_round26.json`（矩阵）、`_nfqa_qt_round26.stdout.log`、`_nfqa_qt_round26_backend_iso.json`（隔离 17/17）、`_nfqa_qt_real_guard_before.json` / `_nfqa_qt_real_guard_after.json`（真实 data 6 文件 sha 未变）、`_nfqa_qt_verify_owner_real.log`（core 27/27）、`app/screenshots/qt/requirements-audit/round27/`。终版报告：[`qt-requirements-audit.md`](qt-requirements-audit.md) 顶部与 §13（14:51 落盘）；`docs-qa` 未修改该报告。
- **§4 对应**：A→N01（6/6，含单窗口 overlay 栈与 DSH 内嵌）；B→N03（9/9 内嵌查看器）+N09（5/5 键盘/滚动）+N10（5/5 爬虫作品）；C→N04（16/16，含 ArtStation `/artists/zoe` 归一化、`/artists` 拒绝、逐平台抓取仅 Fake、全量保存 Fake）+N07（6/6 目标保存/失败回滚）；D→N05（14/14，真实只读 860 夹、旧绑定 `MXQEVO0194MDQ` 走 UI fallback，bind/unbind 仅 Fake）；E/F→N08（14/14，单一自由文本、PATCH `main_tag+sub_tags`、Fake 保存/失败回滚、DSH 嵌入 ClassifyDialog；DSH 已完成 run 只读 171/171，不重跑）+隔离 17/17（dsh→manual 保护、style/classification/Eagle 保留）；H→N06（10/10，已爬取筛选 2 位、空态/清除）；N00 1 项环境/只读健康；N02 9 项主页/三栏/代表作在左栏。
- **G/I/J 未单列**：QA 95 项与 §13 未单列“Pixiv ID 自动填”“侧栏子夹＋”“Pixiv 多图抓全”的独立矩阵项，故 §4 保持部分/未验证，不写成 QA 通过。保留证据：owner 新轮 **205/0**（覆盖 G 自动填、I 3 层＋/自动展开，不含真实写）、docs-qa 独立 **45/0**（`_docsqa_task28_folder_tree.log`）、**18 OK** Pixiv 多图（`_docsqa_task29_pixiv_multiimage.log`）、owner mock **45/45**；真实 Pixiv 多图抓取、真实 Eagle 写、真实分类保存均未执行。
- **真实写与已知限制**：真实 8788 只读 GET；真实保存/回滚、Eagle 绑定/解绑/同步、真实外网抓取（Pixiv/Twitter）、真实登录、真实 DSH 重跑均未由 QA 执行（DSH 仅只读已完成轮 171/171）。真实 Eagle 只读 860 夹 / linked 3；旧绑定 `MXQEVO0194MDQ` 不在列表走 UI fallback 为已知外观/交互边界；960/2560、视频、exe、旧 Web、Chrome 扩展不属本轮 QA。详见 QA §13.5/§13.6 与 `qt-verification.md` §12.7。§4 的“通过”仅指真机只读+Fake/隔离写回范围内通过。§7 阶段证据（14:25 前）保留为历史。

---

## 9. 上一轮手工核对清单（17:10–17:38 抓取进度 / 闪烁极小窗 / 文件夹树 / Eagle 提速；历史，已被 §10 Round 31 取代）

> 适用：2026-12-19 15:14 后用户反馈的 4 组问题。`docs-qa 17:21` 初稿、`17:38–17:42` 按 QA 最终报告 §14 对齐；**本清单是手工复验步骤与记录模板，不是已验证通过**（下表留白/待验收项保持未人工签核）。自动/独立 QA 证据见 [`qt-verification.md`](qt-verification.md) §13 与最终报告 [`qt-requirements-audit.md`](qt-requirements-audit.md)（**17:35:46 最终版 84,092 B，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；§14 为最新最终口径，§13 为第 12 轮历史**）：QA 独立 **round-28 95/95 PASS、R10 隔离真实 HTTP 21/21（17:22:56）、task-39 进度/轮询 263/263 PASS**；34 项矩阵 通过 25 / 部分 4（R15、R19、R28、R29）/ 未通过 0 / 进行中 0 / 未验证 4（R02、R22、R25、R31）/ 不适用 1（R04）。window 182/0、visual 三档 143/143/142、iso-e2e 40/40 与 G/I/J/E、Eagle 34 tests/bench/dry-run 等为队友/owner 单列证据，不写成 QA 独立通过；真实写/真实 Eagle 写/同步/结构同步/外网抓取/登录/关注重试未执行。真实写操作只在**用户本人确认/备份后的真实环境**或**隔离副本**执行；本清单本身不授权写真实 data/Eagle。

### 9.1 复验前记录

| 项 | 记录 |
| --- | --- |
| 时间 / 操作者 | 待填 |
| 构建 / commit | 待填（`artist_dialog.py` 冻结 sha256 `c48d10eab14c50591c3651d356b593fc8feb2bb5cc761320b8ee988b2885e504`；`common.py`/`folder_rail.py` 以在盘源码为准） |
| 后端 PID / Qt PID / 是否由 exe 启动 | 待填（只读 `/api/health`；17:05 只读时为后端 41160、Qt 39028 16:59:11 exe；只读计数 462 位/2128 件、classified 365/unclassified 97、following 679/new 218/archived 461/failed 87、Eagle 860/linked 3 — 仅时间点，用户可继续改变） |
| 环境 | 1440×900、960×700（至少）；DPI/缩放；是否真 Windows QPA/桌面可见 |
| 数据安全 | 真实库只读；写路径仅 Fake/mock 或隔离副本（临时端口、settings `enabled=false/sync_eagle=false`），结束清理进程与临时目录 |
| 证据位置 | 截图/日志/JSON 路径：待填（QA round-28 截图在 `app/screenshots/qt/requirements-audit/round28/`，window/visual/iso 日志在 `data/logs/`） |

### 9.2 抓取进度与轮询不闪烁（对应 cate-frontend task-39）

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 打开已有爬虫目标的画师详情（如只读打开 `pixiv_126793148` Po2y），不点真实抓取 | 详情三栏正常；爬虫目标显示已有值，不被空值覆盖；底部阶段/进度区域可见 | 待填；参考只读 `tools/verify_task39_real.py` 19 PASS/0 FAIL、20 reads/mutations=0（`_task39_real_1654.log`，只读运行） |
| 隔离副本或 FakeAPI：点击某一平台抓取（`_start_platform_crawl`） | 只向所选平台发请求；显示阶段与进度文本；轮询期间不整页重建/不闪；已有目标不覆盖、不误触 PATCH | 待填；Fake：`test_qt_artist_dialog_progress.py` 263/0、`test_qt_artist_dialog_new_round.py` 205/0、旧 287/0（`_task39_*`、`_task39_default_*`） |
| 隔离/Fake：失败或取消，再重试 | 中文提示、可重试/取消；无旧错误残留/重复请求；不破坏已有目标/绑定 | 待填；Fake 证据同上。**真实外网抓取未由 QA/docs-qa 执行** |
| 非数字 handle（`pixiv_<id>`/`pixiv_id`） | 空目标时自动填数字 ID；已有值/用户清空后行为按设计（不覆盖已有、不误标 dirty）；非 Pixiv 不填 | 待填；iso-e2e 真 Qt 59/59（12/12 非数字自动填）；Fake 205/0 |

### 9.3 极小原生窗口/闪烁（对应 window-auditor task-33）

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 1440×900 真 Windows 可见桌面：打开/关闭详情、代表作/爬虫作品查看器、分类嵌入面板、Eagle 搜索弹层，快速切换 | 不出现非预期极小原生顶层窗/无主窗消失；仅 MainWindow + 合法 Owner/Modal 顶层；返回/关闭无残留 | 待人工复验；自动化 `test_qt_popup_audit.py` **182/0**（`_window_audit_popup_audit_final.log`）；广域只读探针非 Popup 顶层 Show=0（`_window_audit_full_paths_probe2.log`）；QA round-28 **0 monitor_flash** |
| 详情内触发图片加载/平台抓取状态更新（隔离/Fake 点抓取） | 加载/轮询时不闪极小窗；错误/重试提示仍在详情内 | 待填；源码 `qt_app/widgets/common.py:224-231` 与 `artist_dialog` quiet-clear；窗口动态 watch 仅有限窗口（237 HEARTBEAT/224 空；约 17:21 到期，需重启观察才继续） |
| 说明 | 声音/系统级第三方弹窗（Elgato、通知等）不在本项保证内 | 边界记录；不写成永久监控 |

### 9.4 文件夹树（对应 app-ui task-40）

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 隔离/Fake 侧栏：根级「浏览」右端 `+` 新建顶层夹；已有顶层夹行 `+` 新建子夹（最多 3 层） | 对话框为页内 `QLineEdit`（不再弹 `QInputDialog` 顶层）；Enter 确认、Esc 取消、失焦提交；空名/重名拒绝并提示；新建后父级展开、新夹可见；第 3 层无 `+`，第 4 层不产生 | 待填；Fake：`test_qt_folder_tree_new_round.py` 45/0、`test_qt_folder_tree.py` 120/0、`test_qt_category_filter.py` 238/0；iso-e2e HTTP I 10/10（成功层级、400/409/不存在父、落盘），UI rail fake 45/45 |
| 隔离/Fake：双击文件夹行重命名（含 Esc/空名/重名） | 原地编辑、不新增顶层输入窗；成功刷新、失败回滚/提示；不丢选中/不误移动既有画师 | 待填；Fake 同上；真实 rename 未点 |
| 隔离/Fake：拖拽文件夹改父级/同级排序（拖向自身/后代/第 4 层被拒） | 重挂到合法父级或重排；不产生循环/不超 3 层；顺序持久化在隔离副本；原有画师归属保持不变（拖的是文件夹） | 待填；Fake 同上；**真实拖动/删除/重挂未在真实库点选** |
| 分类筛选：勾选「包含子文件夹收藏」与搜索/主分类/已爬取组合 | 命中父夹及其后代的画师；取消后只按直接收藏；与搜索/分类/已爬取 AND 叠加；计数更新；不改数据 | 待填；`test_qt_category_filter.py` 238/0；J 筛选逻辑见 §4 |

### 9.5 Eagle 提速与收藏集结构同步（对应 eagle-dev task-41；默认仅工具/只读）

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 查看/运行基准（mock loopback，80 items、2 位画师，不连真实 Eagle） | `tools/bench_eagle_sync.py` 输出 baseline workers=1 首轮约 12.85s → workers=4 约 3.785s（3.39×）；仅 mock 基准，不代表真实库/全量同步耗时 | 待填；`data/logs/_t41_eagle_bench_80.json`；`test_eagle_link + test_eagle_tree_sync` 34 tests OK（`_t41_final_unittest.log`） |
| 运行 `python -X utf8 tools/eagle_tree_sync.py --help` 等只读/dry-run（先确认不会写真实 Eagle） | 读取本地 8 夹，输出计划在 Eagle 根「收藏集」创建 9 夹（1 根 + 8 本地夹）；rename/move/adopt/noop/conflict/orphans 计划为 0；`applied=false`；不改图片条目 | 待填；`data/logs/_t41_tree_dryrun_final.json`（16:41:29，`eagle_writes=9` 只是计划）。**工具尚未接 Qt/API；真实结构写入/回滚未执行，须用户/Lead 另行确认与备份** |
| 真实 Eagle 界面检查（只读） | 若用户确认执行后才核对根「收藏集」/是否出现新建夹；未执行前不得写成已同步 | 待填；**未执行真实写入**；真实 Eagle 状态以 Lead/owner 另行只读记录为准 |

### 9.6 全流程回归边界（与 §3–§4 配合）

- 只读真机：QA 最终报告（[`qt-requirements-audit.md`](qt-requirements-audit.md) 17:35:46，84,092 B，sha256 `893767449f4e04cbf2e66d7f9363c86ede616da950d63dad587c57977e0f2902`；顶部 + §14 最终口径，§13 为第 12 轮历史）独立 round-28 **95/95 PASS、0 FAIL、0 errors、0 monitor_flash**（N01 6、N02 9、N06 10、N04 16、N05 14、N07 6、N08 14、N03 9、N09 5、N10 5、N00 1；29 张 1440×900；`data/logs/_nfqa_qt_round28_v2.json`、`_nfqa_qt_round28_v2.stdout.log` 17:06:17），覆盖单窗 overlay、查看器、逐平台/分类/Eagle 搜索、已爬取/文件夹、DSH 嵌入与爬虫作品。34 项矩阵：通过 25 / 部分 4 / 未通过 0 / 进行中 0 / 未验证 4 / 不适用 1；真实 8788 只读（17:36 PID 41160、462 位、scheduler alive）。中间 91/4 首跑为脚本假阴性、非产品失败。
- 写路径仅隔离/Fake：QA 独立 **R10 隔离真实 HTTP 21/21 PASS**（17:22:56 JSON 为唯一最终；8817 克隆 + 8818 mock Eagle；真实 10 文件 sha 前后一致、真实 PID 41160 未变、mock Eagle 零写、副本已清、8817/8818 已关）；QA 首轮 R10 中间 17/4 与 17/17 是 driver 断言/字段口径迭代，非产品失败，不写为当前失败或开放缺陷。QA 另独立复跑 task-39 进度/轮询/重试/取消/不覆盖已有目标套件 **263/263 PASS、RC=0**（offscreen+in-memory Fake；`_nfqa_qt_task39_progress.log`，截图更新至 `app/screenshots/qt/task39` 不计入 QA 29 张）。**队友专项单列、不写入 QA 独立通过数**：iso-e2e 真实隔离 HTTP 40/40（G 真 Qt 59/59、I 10/10、J 10/10、R10 iso-e2e 12/12、E 7/7；真实库 73 文件 changed=0）；owner progress 263/0、new-round 205/0、旧 dialog 287/0、taxonomy 270/0、category_filter 238/0、folder tree 45/0+120/0 等。真实 Eagle 绑定/解绑/同步/结构同步/外网抓取/登录/关注重试未执行；R10 写只在隔离 8817/8818。
- 视觉/窗口（visual-qa task-38 17:30 终版）：960/1440/2560 三档 **143/143、143/143、142/142**，0 error、无 P0/P1；203 张截图 `app/screenshots/qt/visual-audit-2/`，报告 `data/logs/_visualqa_report.md`（约 68 KB）。已知问题不当阻断：**P2-①** 960×700 Eagle 档案右说明卡第 3 步文字垂直裁切（`qt_app/pages/eagle_page.py:491-540/568-588`；1440/2560 正常）；**P2-②** 仅 FakeAPI 极端长分组/标签名 + 960 触发芯片重叠/窗口 960→973（真实数据未触发；edge-long 960 59/62、1440/2560 62/62，不计入三档）；**P3** 960 标签保存按钮在首屏下方、Eagle 选择器 960 较窄、theme dim/placeholder 对比度 3.40/2.94/3.07/3.25:1、2560 固定 292 说明卡/DSH 720 偏小、已爬取“1 项/命中 2 位”文案。**失效绑定**：Po2y `pixiv_126793148` 的 `eagle_folder_id=MXQEVO0194MDQ` 不在当前 Eagle 860 夹快照中，详情 960 显示“文件夹列表未找到”；linked=3 实为 2 有效+1 失效，用户可重选/解除，真实写不代做。
- **未验证/未执行**：真实外网抓取（Pixiv/Twitter）与多图真实帖、真实账号登录、真实关注失败重抓、真实 Eagle 绑定/解绑/同步/结构同步、真实 DSH 重跑、R22；Eagle 提速仅 mock（80 items、3.39×）、结构同步仅 dry-run 计划 create9 未写；G8 P3 旧 `eagle_folder_id` 13 个仍待决定；QA 独立轮仅 1440×900，960/2560 按 visual-qa 证据；P2/P3 与失效绑定按 §9.6 下条已知项保留。

### 9.7 手工记录表（待填）

| 编号 | 项目 | 状态（待验收/通过/部分/失败/未验证/不适用） | 操作/结果/证据（截图、日志、时间、PID） |
| --- | --- | --- | --- |
| 9-1 | 抓取进度/轻量轮询不闪 | 待验收 | |
| 9-2 | 失败/取消重试不覆盖已有目标 | 待验收 | |
| 9-3 | 详情加载/抓取无极小顶层窗 | 待验收 | |
| 9-4 | 文件夹顶层/子夹创建与 3 层限制 | 待验收 | |
| 9-5 | 原地重命名 + 空名/重名/失焦 | 待验收 | |
| 9-6 | 拖拽重挂/重排/禁止循环/包含子文件夹筛选 | 待验收 | |
| 9-7 | Eagle 同步 mock 提速基准 | 待验收 | |
| 9-8 | Eagle 收藏集结构 dry-run 计划（不真实写） | 待验收 | |

> 签核：操作者 ______ 日期/时间 ______ 结论 ______（仅记录实际执行范围；未执行项保持“未验证”，不得以本模板或 owner 日志充作真实写/真实抓取验收）。

---

## 10. Round 31 手工核对清单（2026-12-19 19:00 后：详情右侧分栏 / 查看器 / 首页封面与收藏夹 / 待采集快捷视图）

> 适用：2026-12-19 19:00–19:13 用户反馈与在盘 Round 31 改动。`docs-qa` 20:20 建立；**本清单是待执行的手工复验步骤与记录模板，不是通过证明**。自动/独立 QA 证据以 [`qt-requirements-audit.md`](qt-requirements-audit.md) 的 Round 31 最终版与 [`qt-verification.md`](qt-verification.md) §14 为准（Round 31 QA 终版落盘后回填）；`docs-qa` 不改 QA 报告。
>
> **本轮独立回归如实记录（regression-runner 19:45:57–19:51:30，报告 `data/logs/_regression_round31_report.md`）**：33 套中 **23 套 rc=0、10 套 rc!=0**，不能写“全绿”。10 个红灯：3 个仅真实 data 被并发写入触发守护（`test_new_round_backend` 13 测试方法均 OK 但 tearDown 报外部写、`test_media_routes` 309/310、`test_following` 933/934）；1 个真实数据夹具假设失效（`test_folders_favorites` 380/8）；1 个相册字段旧契约（`test_artist_cover` 13/14，`album_*` 新字段）；4 个旧三栏/覆盖层 Qt 测试未同步（`test_qt_artist_dialog` 0/1、`test_qt_artist_dialog_new_round` 72/1、`test_qt_artist_dialog_progress` 45/1、`test_qt_popup_audit` 162/1 后进程 0xC0000005）；1 个真实 QSettings 未隔离（`test_qt_folder_delete` 143/1）。**未发现可独立归因的 Round 31 新功能回归，但 10 个红灯按当前口径仍计入失败**；详见 §10.6。
>
> **真实写边界**：本站真实 8788 只读 GET；真实 Eagle 写、真实 Pixiv/Twitter/微博等外网抓取/登录、真实关注重试、真实 DSH 重跑均未由 QA/docs-qa 执行。回归期间真实 data 的变化（`added=200 removed=1 changed=6`）有证据指向用户/真实 app 的并发 PATCH/refresh（server 日志），非回归测试写入；不能写成“真实 data 前后未变”。写操作只在内存 Fake、mock HTTP 或隔离副本验证。

### 10.1 复验前记录

| 项 | 记录 |
| --- | --- |
| 时间 / 操作者 | 待填 |
| 构建 / 源码基线 | 待填（回归基线 `HEAD=9fdfe23` + Round 31 未提交工作区，43 项 `git status`；不是干净 HEAD 单独复现。以 `qt_app/` 源码 mtime/sha 为准） |
| 后端 PID / Qt PID / 是否由 exe 启动 | 待填（只读 `/api/health`；Round 31 QA 20:14 只读为 PID 35244；20:06 docs-qa 只读 647 位 / 2699 件、following 679/33/646/186 — 仅时间点，用户仍在操作会变化） |
| 环境 | 1440×900 必测；1020×660（产品最小窗口）与 960×700（临时放开最小宽）辅助；DPI/缩放；真 Windows QPA/桌面可见 |
| 数据安全 | 真实 8788 只读；写路径仅 Fake/mock 或隔离副本（临时端口、`enabled=false/sync_eagle=false`、隔离 Eagle 输出）；结束清理临时服务/临时目录；Qt 测试应隔离 `QSettings("ArtistCollector","QtApp")` |
| 证据位置 | 截图/日志/JSON 路径：待填（Round 31 QA 截图/JSON 落盘后填；viewer 专项 `app/screenshots/qt/viewer_shell_{960,1440,1920,2560}.png`、`tools/_probe/qt_viewer/round31/REPORT.md`；关注页 `app/screenshots/qt/round30/round30_01..21_*.png`、`round31/round31_01..04_*.png`、`round31_real_01..05_1440.png`） |

### 10.2 画师详情：右侧分栏、头部横向、代表作中栏、底部可折叠

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 1440×900 打开任一画师档案（卡片或右键「打开画师档案」；优先用隔离/Fake） | 详情出现在主窗**右侧 `detailHost`**，左侧画师列表仍在；中间分隔条可拖动（比例约 0.25–0.80）；不再弹旧三栏覆盖整窗；右侧最小宽 620；不产生额外顶层窗 | 待填；Round 31 QA 布局矩阵 + 截图待回填；viewer-dev 真 MainWindow 50/50 仅覆盖查看器 |
| 拖动分隔条后「收起」，再打开另一画师；切换顶部页面再回来 | 记忆的比例保持（进程内）；「← 返回画师列表」/「收起」/`Esc` 收起右栏；切页先收起，不残留；不闪极小窗 | 待填 |
| 查看顶部横向区（有长简介/多平台链接/多分类标签的画师） | 头像、姓名、平台账号、社交/自定义链接、简介、所属收藏夹、分类与标签均在**顶部横跨整行**；无三栏时的左右挤压/重叠；分类编辑/保存/放弃仍可用 | 待填；分类/标签旧功能回归 `test_qt_taxonomy.py` 270/0、`test_qt_category_filter.py` 238/0（回归 runner） |
| 打开有爬虫作品的画师；再打开无爬虫作品但有代表作的画师 | 前者中栏标题「完整作品」，懒加载/分页正常；后者中栏显示「代表作」，不是左栏底部；**左栏不再有代表作区** | 待填；Round 31 QA 布局截图待回填 |
| 无爬虫作品画师在隔离/Fake 抓取成功返回作品后（不写真实库） | 爬虫作品出现后代表作区隐藏，自动切为「完整作品」；不重复占位/不闪旧三栏 | 待填；真实外网抓取未执行 |
| 1440×900、1020×660 与 960×700（临时放开最小宽）打开详情 | 高度 <1000 时底部「爬虫与图片管理」默认折叠（Round 31 设计取舍）；点标题区按钮可展开/收起；**抓取开始/轮询进行中自动展开底部爬虫面板（cate-frontend 落盘中，待确认）**，全局上浮进度条在折叠时也可见；若用户手动收起，仍可从上浮条看进度；逐平台目标、保存/抓取、Eagle 关联选择器展开后仍可操作 | 待填；Lead 20:19 定调；回归旧 `test_qt_artist_dialog_progress` 的“默认必须看到进度文字”断言待按新布局更新，不计产品回归；cate 落盘前自动展开标“待确认” |
| 详情内触发 DSH 自动分类/Fake 抓取进度、关闭再打开 | DSH 对话框仍为单窗嵌入、后台任务不被关闭取消；抓取进度/错误/重试仍在本窗内；没有旧式三栏宽度错位 | 待填；旧 `test_qt_artist_dialog*` 的 4 个红灯为 Round31 布局/覆盖层断言旧契约，详见 §10.6 |

### 10.3 作品查看器：居中面板、双关闭、黑区关闭、两侧悬浮箭头

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 从右侧详情打开查看器（1440×900） | 居中圆角面板约 **72%×78%**（实测 1037×702 at 201,99），外圈半透明黑遮罩 `rgba(6,8,12,196)`；下方详情页仍可见但不可点；最小 900×580；不铺满整窗 | 待填；viewer-dev 20:11 专项真 MainWindow **50/50**（`tools/test_qt_image_viewer_shell.py`、`shell_results.json`）；截图 `app/screenshots/qt/viewer_shell_1440.png` |
| 分别点左上 ×、右上 ×、黑遮罩、按 Esc；再点图片/标题/缩放条/底部鸟瞰 | 三种关闭都关闭并回到下层详情；Esc 回详情；点击面板内容不关闭；关闭后遮罩/下层状态恢复 | 待填；同上（双关闭、黑区关闭、非关闭区域都有断言）；旧底部按钮不存在 |
| 用左右两侧中部悬浮 `‹` / `›`、键盘 `←`/`→`、缩略图切换；到首/尾再点 | 圆形箭头 46×46、位于舞台两侧中部，不遮关闭钮/缩放条；首项上一张禁用、末项下一张禁用、单项/空列表禁用、不循环；tooltip 边界说明；活动缩略图自动滚入；底部仅“鸟瞰图”+ 缩略图 | 待填；同上（含 1920/2560 几何） |
| 静态加载失败/损坏图、`.webm/.mp4` 视频（隔离 fixture） | 缺图/坏图显示可理解占位；视频仍走 **ffmpeg→临时 GIF→QMovie 回退**，箭头/关闭/切回静态可用；**不要预期 Qt 原生 QMediaPlayer 实播**（本机 DirectShow 仍失败 0x80040266） | 待填；视频 offscreen **19/19** + 真 Windows QPA **22/22**（20:07；`tools/_probe/qt_viewer/round31/video/`）；`tools/test_qt_image_viewer_webm.py` **不存在**，回归套件是探针脚本 |
| 缩放/平移/复制/打开原帖，再关闭 | 原有能力保留；打开原帖不关闭查看器；关闭后再次打开无残留遮罩 | 待填；viewer 专项亦覆盖；旧全屏/底部「上一张/下一张」文字按钮断言已过时 |

### 10.4 首页：封面六格、头像、缩放、多选/右键、收藏夹删除与包含子文件夹

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 打开有 ≥6 张爬虫作品的画师卡片；再打开无作品画师 | 封面区显示 `cover_works` 最新最多 **6 张不同作品首图**（≤6 格）；无作品时回退代表作，仍无则占位；圆形头像始终独立在姓名区；不再把头像只当封面 | 待填；`test_artist_cover.py` 回归 13/14 仅旧 `album_*` 契约差（见 §10.6）；Round31 QA 封面对照截图待回填 |
| 拖动「封面大小」滑条从 70% 到 150%，再「重置」；长列表滚动后调整 | 卡片/封面即时按比例缩放；值标签同步（100%）；重置回默认 100%；滚动位置保持；窗口不卡顿/不崩 | 待填；`test_qt_grid_zoom.py` 回归 **177/0** |
| Ctrl/Shift 多选、Ctrl+A，拖多张卡片到左侧自定义收藏夹；同级拖动重排 | 多选集合正确；拖动 MIME 含多个 id；落到目标收藏夹后档案不丢、计数刷新、toast；同级可重排（隔离/Fake）；多选状态下双击卡片能正常打开详情并收敛为所点卡片（Round31 曾因 QPersistentModelIndex 异常不收拢，app-ui 20:14:36 已修） | 待填；QA fake 最终含该真实 bug 复验（20:16 **184/184**，中间产物不作数） |
| **（已废弃）** 右键画师卡片找「指定颜色」、看卡片色条 | **20:19 用户修正**：“不是这里带颜色，我要的是目录带颜色。” 画师卡右键菜单应**没有**「指定颜色」项、卡片左缘应**没有**颜色条；`artists.color` 仅后端保留不显示。Round 31 约 20:00 的卡片右键 8 色/`_color_icon` 修复与左缘色条是中间尝试，已按用户要求移除（以 app-ui 落盘为准），不再作为验收通过项；旧 `test_artist_color.py` 9/0 只对应历史后端字段 | 待填；QA/Lead 重启后的终验核对卡片确实无颜色入口/色条；不写真实库 |
| **（Round 31 追加）** 右键自定义目录（根/子目录）→「指定颜色」选择/清除；切换选中、展开、重启软件 | 调色板从**目录行右键**弹出；选中颜色后该目录行着色，图标/文字/选中态仍可读，子目录不串色（如产品约定）；清除恢复默认；PATCH/GET folder `color` 成功并持久化，重启仍在；后端校验非法色/无权限并提示；对多选卡片无颜色项。写仅在隔离/Fake，**真实后端当前 PID 35244 为旧代码不含目录颜色，需 Lead 在 cate/app-ui 落盘并重启后复验** | 待填；cate-backend `folder.color` 与 app-ui 右键/行着色落盘后由 QA/Lead 最终矩阵回填；本项在落盘前为“待验收/未验证” |
| 右键「重新抓取」（隔离/Fake；真实不点） | 使用该画师已保存 `crawler_targets`；无目标时提示先在详情填写目标；成功启动后刷新状态/封面；不覆盖其它平台目标；真实环境 `sync_eagle:true` 会写 Eagle，禁止在真实库做验收 | 待填；真实抓取/Eagle 写未执行；旧 `test_qt_artist_dialog_progress.py` 相关进度行为见 §10.6 |
| 右键自定义根/子夹 → 删除（先用隔离副本/Fake 建测试夹）；再右键内置根 | 自定义删除有确认框（危险默认取消）；确认后夹删除，其中画师**迁移到父夹且档案保留**；若当前筛选在被删子树则回父级/全部；**内置根不可删除**（当前代码 4 个内置根 `f_root_artist/outfit/coser/news`；至少三根受硬保护），无删除项或明确禁用 tooltip；图标/文字对齐正常 | 待填；`test_qt_folder_align.py` **440/0**、`test_qt_folder_tree.py` 126/0、`test_qt_folder_tree_new_round.py` 45/0；`test_qt_folder_delete.py` 143/1 仅真实 QSettings 偏好污染（见 §10.6）；新 bug 待 QA 布局/真实只读证据回填 |
| 取消/勾选「包含子文件夹收藏」；切换筛选后重开页面；滚动滚轮经过下拉框/滑条 | 默认勾选；每个筛选键记住选择（需隔离 QSettings 验证）；关掉后只显示当前夹，与搜索/平台/分类叠加；滚轮经过下拉框/滑条不会误改值 | 待填；`test_qt_category_filter.py` 238/0、`test_qt_wheel_guard.py` 11/0；**回归发现旧文件夹测试可能短暂写真实 HKCU QSettings，验收前应隔离** |

### 10.5 关注列表：「待采集 · 未入档」快捷视图与「更新预览与信息」

| 步骤 | 预期 | 结果/证据 |
| --- | --- | --- |
| 空态：待采集为 0 / 列表为空时切快捷分段 | 空态文案说明为什么为空（已全部入档/还没新采集/筛选过窄），不报错；「刷新」「查看全部/清除筛选」可用 | 待填；following-frontend fake `test_qt_following_new_round.py` **127/0**、QA fake 待最终回填 |
| 点快捷分段「待采集 · 未入档」（`followingQuick_new`） | 只列 `in_archive=false`；顶部说明横幅显示标题/数量/提示；可与平台标签、搜索叠加；计数来自 API（`new_count`）；不把已入档/失败误入 | 待填；QA fake 最终 184/184 已覆盖；真实只读 20:14 约 680 条动态变化，不写固定值 |
| 待采集视图中的按钮 | 普通批量「更新预览」隐藏，显示 **「更新预览与信息」**（`followingRefreshPending`）；单行仍「更新预览图」/失败为「重试抓取」；小红书行「不支持预览」禁用并有 tooltip；批量「加入档案」「重试失败」「刷新」口径正常 | 待填；same |
| 隔离/Fake：待采集筛选 ≥4 位可预览者点「更新预览与信息」 | 每批 **4 位**顺序处理；后端先自动加入档案（仅头像/基本资料）再抓预览；进度显示当前/总数；完成后已入档者**自动从待采集移出**，计数/横幅同步；其余筛选条件保留；toast/错误可读 | 待填；QA fake 覆盖每批4位自动入档移出；真实预览抓取未执行（仅隔离/mock） |
| 隔离/Fake：只有小红书/仅头像的待采集筛选 | 批量按钮禁用/提示「仅保留头像，不支持自动更新预览；可单行『加入档案』移出待采集」；不以失败阻塞；单行加入后移出并可打开档案 | 待填；same |
| 取消/部分失败/HTTP 中断恢复（Fake/隔离） | 取消后当前项结束即停、已完成不回滚、未开始不处理、按钮恢复；部分失败保留旧预览/头像并标 `preview_error`，可重试；HTTP 中断有中文错误提示，列表可刷新重试，不把待采集清空 | 待填；following-frontend fake **127/0** 声称覆盖；QA fake 最终版待回填 |
| 真实只读 1440 检查 | 当前真实数据（动态）下，快捷分段/统计/列表滚动与重启持久化；不点任何写按钮；记录时间/PID/计数；94 条大数据滚动保持 | 待填；QA 真实只读待回填；following-frontend 19:24 只读 13/13、稳定值 total 679/new 153/archived 526/failed 121 仅其时间点，当前已变 |

### 10.6 全流程回归、红灯与未覆盖边界

- **Round 31 QA 终版**：待 `new-features-qa` 最终 `data/logs/qa_round31.md` / 最终矩阵 JSON 落盘后回填（20:17 告知预计 20:35–20:45；中间 `_nfqa_round31_fake.json` 数字与失败不作为最终）。此前真实只读仅作时间点：PID 35244、680 位（20:14:31）；20:06 docs-qa 只读 647 位/2699 件、following 679/33/646/186。
- **独立回归（regression-runner）**：`data/logs/_regression_round31_report.md`（20:16:18）**33 套，23 rc=0 / 10 rc!=0**；全过套件：`test_animated_webm` 29、`test_artist_color` 9、`test_curated_lock` 8、`test_curated_write_lock` 36（隔离 8817）、`test_dsh_classify` 18、`test_eagle_link` 19（含 1 项真实 Eagle 只读列表）、`test_eagle_tree_sync` 15、`test_fetch_preserves_existing_media` 4、`test_media_fixes` 54、`test_media_repair` 16、`test_qt_category_filter` 238、`test_qt_classify_embed` 41、`test_qt_dsh_page_poll` 3、`test_qt_eagle_repair_fake` 118、`test_qt_folder_align` 440、`test_qt_folder_tree` 126、`test_qt_folder_tree_new_round` 45、`test_qt_following_new_round` 127、`test_qt_grid_zoom` 177、`test_qt_image_viewer_embed` 100、`test_qt_taxonomy` 270、`test_qt_wheel_guard` 11、`test_pixiv_multiimage` 18。10 红灯分类见 §10 顶部与报告 §5；**不得写成全绿**。Round31 QA 184/184 fake、viewer-dev 50/50+100/100 等为不同范围专项，不能抵消这 10 个红灯。
- **960×700 抓取进度（Lead 20:19 定调；自动展开待 cate-frontend 落盘确认）**：`qt_app/widgets/artist_dialog.py` 高度 <1000 默认折叠「爬虫与图片管理」是 Round 31 的设计取舍；`test_qt_artist_dialog_progress.py:297` 旧断言要求 960×700 抓取时默认看到进度文字，应随新布局更新，**不计产品回归**（回归报告仍按当时结果如实记 45/1 红灯；截图 `app/screenshots/qt/task39/task39_progress_running_960x700.png`；1440×1000 正常）。为满足用户“点击抓取要看到进度”，Lead 已要求 cate-frontend 在抓取开始/轮询进行中**自动展开**底部爬虫面板，并保留全局上浮进度条作为折叠/手动收起时可见入口；用户手动收起不强制展开、仍可看上浮条。**该自动展开行为是否落盘及复验结果待 cate-frontend/QA 最终确认，确认前不写“已通过”**；需补测 960×700 抓取中面板展开、手动收起后上浮条仍显示进度。
- **旧测试红灯不是当前失败 UI**：`test_qt_artist_dialog.py` 0/1（旧左栏 380 → 新整行 1404）、`test_qt_artist_dialog_new_round.py` 72/1（旧紧凑 276 → 924）、`test_qt_popup_audit.py` 162/1 后 0xC0000005（旧 H 详情 overlay 断言，新 `_embed_detail` 分栏）；后者的退出崩溃不等于产品稳定崩溃，但需更新测试后复跑确认。`test_artist_cover.py` 13/14 是旧“crawler_works 原样返回”断言与新增 `album_id/index/count/is_album` 相册字段冲突。
- **真实数据**：回归期间真实 data 被外部 app/用户持续写（`added=200 removed=1 changed=6`；server 日志窗口内 62 条非 GET，测试结束后仍有 16 条 PATCH/refresh）；不是回归测试写入，但不能证明真实 data 前后不变；测试使用的真实 QSettings 未完全隔离（`HKCU\Software\ArtistCollector\QtApp\artists\includeSubfolders` 被测试触碰风险）。验收真实写仍须备份/用户确认。
- **未验证 / 不覆盖**：真实 Eagle 绑定/解绑/同步/结构同步、真实外网抓取（Pixiv/Twitter/微博/Bilibili/ArtStation/米画师/小红书公开笔记）、真实账号登录/Cookie 有效性、真实关注重试/收藏、真实 DSH 重跑、真实文件夹删除/颜色修改/多选拖动/重新抓取写库；本清单不授权写真实 data/Eagle。

### 10.7 手工记录表（待填）

| 编号 | 项目 | 状态（待验收/通过/部分/失败/未验证/不适用） | 操作/结果/证据（截图、日志、时间、PID） |
| --- | --- | --- | --- |
| 10-1 | 详情右侧分栏打开/收起/拖宽记忆/切页 | 待验收 | |
| 10-2 | 头部横向信息 + 代表作中栏/完整作品切换 + 左栏无代表作 | 待验收 | |
| 10-3 | 底部爬虫/图片管理默认折叠；抓取中自动展开（待 cate 落盘确认）/上浮进度条可见 | 待验收 | |
| 10-4 | 查看器居中、双 ×、黑区、Esc、悬浮箭头/键盘边界 | 待验收 | |
| 10-5 | 查看器静态/坏图/视频回退与单窗 | 待验收 | |
| 10-6 | 首页 cover_works 最多6张 + 头像独立 + 回退 | 待验收 | |
| 10-7 | 封面大小 70–150%、重置、滚动保持 | 待验收 | |
| 10-8 | 多选/双击收敛/多选拖动/同级重排 | 待验收 | |
| 10-9 | 卡片颜色入口/色条已移除（Round31 中间态废弃） + 右键重新抓取 | 待验收 | |
| 10-10 | 收藏夹右键删除、内置根保护、画师迁移保留、图标对齐 | 待验收 | |
| 10-11 | 包含子文件夹收藏记忆 + 搜索/平台/分类叠加 + 滚轮防误触 | 待验收 | |
| 10-12 | 关注页待采集快捷视图/空态/平台+搜索叠加 | 待验收 | |
| 10-13 | 待采集「更新预览与信息」4位/批自动建档移出/取消/失败恢复 | 待验收 | |
| 10-14 | 小红书排除/禁用/仅头像提示 + 行内加入移出 | 待验收 | |
| 10-15 | 关键旧路径回归（详情分类/DSH/Eagle关联/旧文件夹树/旧 Web 归档） | 待验收 | |
| 10-16 | **目录带颜色（Round31 追加）**：目录行右键指定/清除、行着色、folder.color 持久化、重启保留、非法值/失败提示 | 待验收（cate/app-ui 落盘+重启后 QA/Lead） | |

> 签核：操作者 ______ 日期/时间 ______ 结论 ______（仅记录实际执行范围；未执行项保持“未验证”，不得以本模板或 owner/QA 日志充作真实写/真实抓取验收；Round31 QA 最终矩阵与遗留问题由 QA 报告负责人更新）。

## 11. Round 31 收尾 / Round 32 增补手工核对清单（2026-12-19 22:30 后落盘）

> **本表为待执行模板，不是通过证明。** 独立 QA 终版报告已落盘：`data/logs/qa_round31.md`（2026-12-19 23:03:36，22,652 B，sha256 `176a0ecd…2bf277`；沿用 round31 编号，含 Round 32 收尾项；22:59 证据窗口 **586 PASS / 0 FAIL**；无未解决 P0/P1、1 条 P3 观察）；截图目录 `app/screenshots/qt/round31-qa/` 28 文件；最终运行态：后端 PID 21800（23:07:43 起，原 1452 已停）、Qt PID 6612（23:08:56 起；Lead 截图 `app/screenshots/qt/final_desktop_live.png`，docs-qa 23:10 只读核对 health/进程，未做真实 UI 点击）；真实数据由用户实时写入 709→可能更多。详见 [qt-verification.md](qt-verification.md) §15.1/§15.2 与 QA 报告 §5.3 未验证清单。以下步骤绝不在真实 `data/`/Eagle 上做写操作；真实 Eagle 直读只读可在 Lead 确认后由用户/QA 用只读 GET 观察；真实 Eagle 写入/真实抓取/登录/同步须用户或 Lead 实体冒烟。

### 11.1 复验前记录

| 项目 | 实际值（执行时填写） |
| --- | --- |
| 日期/时间（Asia/Shanghai） | |
| 后端 PID / `/api/health` / scheduler | |
| Qt 进程 PID / 启动时间 / 是否 Lead 最终确认 | |
| 真实快照（只读 GET）：artists / works / following / folders / Eagle available | |
| 使用隔离副本或 Fake API（端口/临时目录） | |
| 证据路径（截图/日志/JSON） | |
| 操作者/签核 | |

### 11.2 手工项

| 编号 | 项目 | 预期/检查点 | 状态（待验收/通过/部分/失败/未验证/不适用） | 操作/结果/证据（截图、日志、时间、PID） |
| --- | --- | --- | --- | --- |
| 11-1 | 目录颜色（最终） | 左侧目录行右键「指定颜色」选色→目录行着色；可清除；重启保留；非法值 400/错误回滚；**画师卡右键无「指定颜色」、卡片无左缘色条**；`folder.color` GET 返回；真实只读 39/39 带字段。写操作只用隔离/Fake/克隆。 | 待验收 | |
| 11-2 | 收藏夹分隔条拉伸 | 14px 握把拖动即时调宽；默认 252、最小 220、最大 420、≤页宽 35%；松手 `artists/railWidth` 记忆，重启保留；双击复位；缩窗只钳制不改写保存值。 | 待验收 | |
| 11-3 | 封面瀑布流 | 有宽高的封面按自然比例排 justified rows（最多 3 行），不再固定六格；尺寸缺失/旧数据回退六格；`cover_works` 优先；70–150% 缩放滚动位置保持；不裁成统一方块（以 app-ui 最终实现为准）。 | 待验收 | |
| 11-4 | 大师评级 | 详情「收藏/置顶/大师评级」独立；标记后首页「大师评级」筛选只显示已标记，取消后移出；PATCH 持久化、重启保留；与分类/平台/搜索/文件夹/已爬取可叠加；不改其他字段。 | 待验收 | |
| 11-5 | Eagle 画廊直读（只读/Fake） | 已关联且有 Eagle 作品的画师详情优先显示 `eagle_works`；同一 `(source, album_id)` 折叠「相册 · N」可展开；来源切换（Eagle/爬虫/代表作）；无 Eagle/失败回退爬虫/代表作；缩略图/原图走 `/api/eagle/media/<item_id>`，HEAD/Range 正常。真实只读可由 Lead/QA 以 GET 核验（Lead 已冒烟砂锅鱼头 16 张缩略图/原图 HEAD 200）；docs-qa 不执行真实写。 | 待验收 | |
| 11-6 | 960 抓取自动展开/上浮进度条 | 960×700（或 960 高度场景）点抓取/轮询：底部「爬虫与图片管理」自动展开，上浮进度条可见且不被遮挡；用户手动收起后上浮进度仍可见；抓完/失败后状态正确；FAKE/offscreen 验证，真实 8788 不做真实抓取。 | 待验收 | |
| 11-7 | 爬虫直传 Eagle（隔离/Fake） | 未关联 Eagle 文件夹：POST 抓取返回 400 `eagle_folder_missing` 可读提示；已关联：抓取成功后新作品入 Eagle、图片 urls 指向 `/api/eagle/media/...` 直读、本次本地临时图清理；Eagle 失败/异常保留旧 works/旧图并返回错误；旧本地图仍显示；已有 `eagle_item_id` + http(s) 不重复上传。真实写入仅用户主动抓取。 | 待验收 | |
| 11-8 | 全站 2.0s 限速/串行 | 公网来源默认共享 ≥2.0s 最小间隔；`ARTIST_COLLECTOR_CRAWL_INTERVAL` 非法回退 2.0、≤0 关闭、合法值覆盖；loopback 不等待；爬虫单 worker、米画师/微博下载 worker=1、importers Pixiv 详情串行。仅 Fake/隔离；21:52 后不发起真实 Pixiv 抓取。 | 待验收 | |
| 11-9 | X 关联链接只读 | 仅当抓 Twitter 资料成功时写 `data/crawler/profiles/<artist_id>.json`（原子写、保留旧字段/handle、失败不影响作品）；`GET /api/artists/<id>` 顶层 `linked_accounts`（无/损坏 → `[]`；列表接口不返回；`crawl_artist` 非空才带）；只展示不自动抓取/合并/改 curated；无合并 UI。真实 X 抓取未由 docs-qa 执行。 | 待验收 | |
| 11-10 | 代表作预览压缩（离线） | 归属说明：3281 个文件中压缩 3225、跳过 56（not_smaller 33 + format_or_small 23）；8.93GB→1.82GB（-79.68%）；最长边 ≤1600、JPEG q85。抽检压缩后代表图清晰可用、未压缩项未被误改；这是离线任务结果，不代表实时自动压缩；docs-qa 未重跑离线任务。 | 待验收 | |
| 11-11 | 终版真实只读复核/最终进程 | Lead 确认最终后端 PID 21800（23:07:43 起；原 1452 已停）/ Qt PID 6612（23:08:56 起）；docs-qa 23:10 只读核对 `/api/health` ok、last_tick 23:10:50、artists 709，Get-Process 6612 标题「画师收集器」Responding True、21800 存在；Lead 截图 `app/screenshots/qt/final_desktop_live.png`（23:09:44）；真实数据用户实时写入 709→可能更多；最终原生窗口未由 docs-qa 交互。 | 通过（只读核对；人工交互未验） | 23:10 只读 health/进程；desktop.log 23:08:56–57 reuse backend 21800 / opening；取证时点（23:02）无 Qt 的历史见 QA 报告 §5.3 与 qt-verification §15.2 |
| 11-12 | 全流程回归/清理 | 隔离服务/临时目录清理；无后台 Python 占用测试端口；真实 data sha/文件未因 docs-qa 变化；旧 key 路径（详情分类/DSH/Eagle 关联/文件夹删除/关注）关键回归通过；最终 QA/Lead 结论一致。 | 待验收 | |

### 11.3 记录与边界

- 本表仅覆盖 Round 31 收尾 / Round 32 增补项；Round 31 中期手工项保留在 §10（历史）；Round 28 等保留 §9 及以前。不要把 §10 中待验收状态当作当前功能不存在/失败，也不要把本模板写成已通过。
- 证据归属：owner 专项（rail resize 39、Eagle gallery 178/0、mosaic 59/0、crawl policy 85/85 等）与 QA 独立矩阵（A/B、C、D、E、G、I 等）分开写；最终以 `data/logs/qa_round31.md` 为准，docs-qa 不修改该报告。
- **最终运行态与边界（23:12 更新）**：Lead 确认后端 PID 21800 / Qt PID 6612 为交付最终版（不再重启）；docs-qa 23:10 只读 health `ok=true`、scheduler alive（last_tick 23:10:50）、artists 709，Get-Process 6612「画师收集器」Responding True；Lead 截图 `app/screenshots/qt/final_desktop_live.png`（23:09:44）；真实数据由用户实时写入 709→可能更多；docs-qa 未做真实 UI 点击、未写真实 data/Eagle、未重启服务/Qt。
- 真实边界：唯一真实 Eagle 写为 Lead 22:11 前手动为「可乐米mi」绑定文件夹 `MXTL0UGKE5XPQ`（旧 154 件本地爬虫图保留）；唯一真实只读 Eagle 直读由 Lead 冒烟（砂锅鱼头 16 张缩略图/原图 HEAD 200）；21:52 后未再由 QA/Lead 发起真实 Pixiv 抓取；真实目录颜色 PATCH、收藏夹删除、真实重新抓取、真实登录/同步均待用户/Lead 实体冒烟，不属于 docs-qa 验收范围。
- QA 终版：已落盘（23:03:36）`data/logs/qa_round31.md`（22,652 B，sha256 `176a0ecda48ad4303f934b7513ebe5bbef689fe4d995830af0d97947fe2bf277`；报告时间 23:02/证据冻结约 22:59）：独立矩阵 **586 PASS / 0 FAIL**；D 遮挡、H clamp、拼图偏移三处 P2 均已修复复跑；无未解决 P0/P1、1 条 P3 观察（站点切换后「访问」href 延迟）。§11 仍为手工步骤模板，本表不写成真实手工签核；最终运行态（后端 21800 / Qt 6612）已由 Lead 23:09 截图确认、docs-qa 23:10 只读核对（非完整人工交互验收）；真实账号登录/Eagle 写/抓取/全局限速与 X 关联链接/Eagle 画廊 UI 及 22:59 后新增项/DSH 实际重抽等保持未验证/待用户实体签核；真实网络登录/真实平台抓取限速链路未真验，FxTwitter 上游限流已加熔断和 Jina 兜底但 NINE/kanine41 仍可能失败；真实数据由用户实时写入 709→可能更多。

> 签核：操作者 ______ 日期/时间 ______ 结论 ______（仅记录实际执行范围；未执行项保持“未验证/待验收”，不得以模板或 owner/QA 日志充作真实写/真实抓取验收）。

