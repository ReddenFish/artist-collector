# 画师收集器 · 新交互轮手工验收清单（12:10 十项 + 单窗口）

> 文档建立：2026-12-19 12:35（Asia/Shanghai），task-32。
> **状态说明：本清单是待执行的手工验收步骤与记录模板，不是通过证明。** 本轮（2026-12-19 12:10 用户十项）的最终 PASS / 部分 / 失败 / 未验证结论，由独立验收人 `new-features-qa` 写入 [`qt-requirements-audit.md`](qt-requirements-audit.md)；`docs-qa` 不并发修改该审计报告。自动测试或 QA 矩阵回填后，才把本清单对应项标为完成。
> 适用版本：Qt 5 原生桌面版（`qt_app/`）+ 本地后端 `app/server.py` + `app/crawler.py`。旧网页版 `app/static/` 仅作历史参考，不是当前界面。
>
> **终版回填（2026-12-19 14:55 同步）**：QA 终版已于 **14:45:10** 落盘：**95/95 PASS、0 FAIL/errors/flash**、29 张 1440×900、真实只读 PID 46964/Qt 46052；隔离写回 17/17、owner core 27/27，真实 data sha 未变。证据与矩阵见 [`qt-requirements-audit.md`](qt-requirements-audit.md) §13 与 [`qt-verification.md`](qt-verification.md) §12.7；**以下正文与 §7 保留 14:25 阶段记录（历史）**，§4 记录表已按终版回填并在 §8 列明未单列/真实写边界。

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

**期望**：零新顶层窗；零可见闪窗；各弹层关闭后主窗状态正确；Esc/关闭/标题栏行为一致。**真实窗口/offscreen 对比与结果待 QA 回填。**

**13:23 实现口径（app-ui 最终消息；非最终验收通过）**：DSH 自动分类弹窗已改为详情覆盖层内嵌，不再 `exec_()` 独立顶层窗。真实 MainWindow（8788，只读、未运行分类任务）点击「DSH 自动分类」：`ClassifyDialog` 720×620，居中 local `[360,140,720,620]`，`isWindow=False`、`isModal=False`、`parent=overlayHost`，`win._overlay_stack` 长度 1，无新增顶层窗/任务栏项；Esc 后 `page._dsh_dialog=None`、覆盖层栈 0、host 隐藏、页面仍为画师档案；再次打开生成新 dialog、再 Esc 正常清理；`dataChanged` 刷新与关闭回调保留。旧的单独构造 `ClassifyDialog.exec_()` 兼容测试仍通过。证据（owner）：`app/screenshots/qt/task28/task28_real_dsh_embedded_1440.png`、`task28_real_after_dsh_closed_1440.png`；`tools/test_qt_classify_embed.py` 41/0；联动回归 image_viewer_embed 61/61、artist_dialog 287、taxonomy 270、dsh_page_poll PASS、eagle_repair_fake 118/0。docs-qa 独立复跑 `test_qt_classify_embed.py` → 41/0（13:11），`test_qt_image_viewer_embed.py` → 61/61（13:10）。完整真主窗/弹层栈矩阵仍待 QA 最终报告，不以此条替代。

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

**13:23 实现口径（app-ui 最终消息；非最终验收通过）**：入口在筛选条右端，初始显示「已爬取 2」且禁用（当前基础集无命中时），点击启用；激活态 `is-active`（蓝框）、`aria-pressed=true`、可访问名「已爬取筛选，已启用，2 位画师」，提示说明统计的是已爬取作品数 >0；摘要追加「已爬取 · 1 项」，计数变为「共 462 位 · 当前显示 2 位」。再点/清空恢复 462。与主分类、二级分类、侧栏文件夹、搜索、平台筛选为 AND；无命中显示「已爬取」筛选空态并可清除；`set_artists` 会重算按钮数字。真实 8788 只读（13:19 左右）462 位中只有 Po2y（`pixiv_126793148`, 18 件）与 可乐米mi（`pixiv_22334948`, 154 件）命中，所以显示 2。旧口径「有目标/有作品/成功记录」已作废。截图 `app/screenshots/qt/task28/task28_real_artists_1440.png`、`task28_real_crawled_on_1440.png`；测试 `tools/test_qt_category_filter.py` 238/0（owner 13:16；docs-qa 13:16 独立复跑 238/0、1.72s，日志 `tools/_docsqa_task28_category_filter.log`）。旧 `test_qt_taxonomy.py` 270、`test_qt_dsh_page_poll.py` PASS 保持全绿（owner 口径）。

### I. 侧栏 Eagle 式子文件夹创建（用户 m16534）

1. 在画师档案左栏文件夹侧栏：根级「＋」始终在侧栏「浏览」标题右端；每个可继续建下级的文件夹行右侧有可见「＋」（22×22，悬停和常态均可见，不藏在 hover）；右键菜单仍可用作辅助。
2. 在根级（第 1 层）新建文件夹：出现在树中并自动展开；在其子级（第 2 层）新建下一级成功；第 3 层为最深，行内没有「＋」、不可再建下一级（后端也返回 400）。文件夹树上限为 3 层（`MAX_FOLDER_DEPTH=3`；后端 root depth=1，UI 显示深度=后端 depth−1）。
3. 新建后父级自动展开并显示新夹（列表与 grid 更新）；**当前未实现自动选中或滚动到新夹**（原任务只要求自动展开并显示），手工验收不以此作为通过条件，如后续需要可另开小改。空名/重复名/非法字符/过深父级有校验与错误提示且不假成功。
4. 回归重命名、删除（含非空夹确认）、拖拽移动；刷新/重启后新夹持久化（隔离数据）。
5. fake/隔离 API 验证 `parent_id`、层级上限、失败回滚；真实不点新建/删除。检查与 Eagle 实际库写操作的区别：本地文件夹 ≠ 真实 Eagle 夹（不写入真实 Eagle）。
6. 记录截图（根级＋、行内＋、深层不可用）与 fake 测试。

**期望**：入口不再隐蔽，第 1、2 层可建下一级、第 3 层（最深）不可建，新建后父级自动展开并显示、校验/持久化/原有管理不回归。

**13:23 实现口径（app-ui 最终消息；非最终验收通过）**：最终文件 `qt_app/widgets/folder_rail.py`（12:51:02）、`qt_app/pages/artists_page.py`（12:54:20），`py_compile` 三源码均 OK。证据：`app/screenshots/qt/task28/folder_rail_child_add_buttons.png`、`folder_rail_after_create.png`、`artists_page_folder_add_1440.png`（13:20:36 重拍）；`tools/test_qt_folder_tree_new_round.py` 45/0（owner 12:59；docs-qa 13:00 独立复跑 45/0，日志 `tools/_docsqa_task28_folder_tree.log`）。遗留：新夹不自动选中/滚动（外观/便利性，非任务硬要求）。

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

## 4. 记录表（执行时填写）

| 项 | 结果（待验收/通过/部分/失败/未验证） | 证据（截图/日志/测试命令） | 执行人/时间 | 备注/缺陷 |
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

## 7. 阶段证据（自动/owner/docs-qa 只读；非验收签字，截至 2026-12-19 14:25）

- **cate-frontend（task-26）新轮与只读 smoke**：`QT_QPA_PLATFORM=offscreen PYTHONUNBUFFERED=1 python -X utf8 tools/test_qt_artist_dialog_new_round.py` → **205 PASS / 0 FAIL**，`tools/_task26_new_round.log`（14:05:46）；`app/screenshots/qt/new-round/test-result.json` 现为 Lead 14:23:58 最终复跑覆盖（205/0），并非 14:05 首跑文件；16 张 `new_round_*.png`（offscreen + 内存 FakeAPI，不触真实服务/真实写入）；恢复旧 `tools/test_qt_artist_dialog.py` **287/287**、旧 `tools/test_qt_taxonomy.py` **270/270**（`tools/_task26_old_artist_dialog.log`、`tools/_task26_old_taxonomy.log`，14:06）；随后真实只读 smoke `python -X utf8 tools/verify_task26_real.py` → **47 PASS / 0 FAIL，28 reads / 0 mutations**（`tools/_task26_real.log`，14:16；`app/screenshots/qt/task26-real/result.json`、`task26_real_{detail_1440,reps_1440,reps_960,detail_960,eagle_search_1440,eagle_popup_1440}.png` 6 张，1440/960）。覆盖 C 逐平台抓取（仅发所选平台、保留其它平台目标、ArtStation `/artists`→空、`/artists/<handle>`→handle）、D Eagle 搜索（只读 861 夹、搜索「场景」、选择不改值、0 写入）、E 单一自由标签集合（真实分类驱动、0 PATCH）、G Pixiv ID 自动填（真实目标 `126793148`，不覆盖已有/用户清空）。cate-frontend 14:19 已回传最终口径与 `app/screenshots/qt/task26-real/result.json`；非阻塞边界：真实 Eagle 列表缺当前绑定 ID `MXQEVO0194MDQ` 的 fallback、真实 smoke 临时放宽窗最小宽到 960 做紧凑验证（未写真实数据）。以上为 owner 证据，仍非 QA/人工验收签字。
- **cate-backend（task-30）14:08 追加（Lead 口径；docs-qa 未独立复跑）**：PATCH 手动分类标记与 ArtStation 修复，Lead 14:10 汇总 **10 tests OK**、folders **389/0**；13:56 只读日志 `data/logs/test_dsh_classify_manual_lock.log` **18 OK（35.687s）**、`data/logs/test_curated_lock_manual_lock.log` **8 OK（2.715s）**。QA 14:14 指出的「手动主分类保存 PATCH 后 `classified_by` 清空、可能被算未分类/DSH 重算」疑点，Lead 14:08 称已修，**待 QA 最终复测确认**；不提前写关闭。
- **Lead 14:20–14:23 最终运行态与最终套件（docs-qa 14:26–14:27 只读核对日志尾部）**：**14:18:58 后端重启 PID 46964；14:21:07 新版 Qt PID 46052**（旧 42396 已关闭），用户仍在使用；Lead 14:21 live desktop `app/screenshots/qt/final/desktop_live_1422.png`（4 列/侧栏 5 根/关注 218/爬虫 2 为动态显示）。docs-qa 14:20:45–14:21:29 只读：health PID 46964、**462 位**、stats **2128 件**、categories classified 365 / unclassified 97 / missing 0、following 679 / new 218 / archived 461 / failed 87（updated 12:14:30）、crawler 2 位/172 件、folders 5、Eagle total 860 / linked 3、Crawler Auth Pixiv/Twitter 已配置/Weibo 未配置。Lead 最终套件日志（`data/logs/`）：`_lead_final_new_round_qt.log` 14:23:58 → **205**；`_lead_final_new_round_backend.log` 14:23:30 → **Ran 13 tests OK（19.254s）**；`_lead_final_test_qt_category_filter.log` 14:24:24 → **pass=238 fail=0**；`_lead_final_test_qt_taxonomy.log` 14:24:22 → **270**；`_lead_final_test_qt_artist_dialog.log` 14:24:17 → **287**。以上是 Lead/docs-qa 阶段证据，不是独立 QA 签字；new-features-qa 正在用 PID 46964 重跑最终 N01–N10（`data/logs/_nfqa_qt_round26.stdout.log` 14:27 进行中，中途断点不当作终版），**终版矩阵/报告尚未落盘**。
- **new-features-qa 独立 QA（14:14 阶段；非最终矩阵）**：独立 N01–N10 脚本正在落盘/跑真机（只读 8788 + Fake 写回，不改真实 data）。已确认自由标签单输入框、DSH 完成轮询 `_closed` 真机无异常、G2 类目筛选、G5 返回按钮、Eagle 只读 860 项与隔离绑定/解绑通过；14:14 时 8788 **PID 3036 仍是旧后端**（历史；14:18:58 已重启为 PID 46964）。QA 13:06 的 `app/screenshots/qt/new-round/verify.json` 27/27 仅 N01/N03/N06 **部分项历史快照**，不能写成 10 项全通过；QA 预计 **15:00 前**回报最终矩阵/报告路径 `docs/qt-requirements-audit.md` 终版。
- **Lead/真实服务状态（14:18:58 已重启，最终运行态）**：Lead 已于 **14:18:58 重启真实 8788 为 PID 46964**、新版 Qt **PID 46052（14:21:07）**；docs-qa 14:20–14:21 只读 health PID 46964 / 462 位 / 2128 件（快照见上）；用户仍在使用，计数动态。QA 正用重启后的 PID 46964 重跑独立 N01–N10，**终版结果/报告待落盘，不写“全项已验收”**。

**记录表留白原因**：本节是阶段证据，不是独立 QA/人工签核；C/D/E/G 的 owner 自动测试/Lead 最终套件/只读 smoke 通过，但真实写路径（Pixiv 抓取/Eagle 绑定解绑/分类保存）未在真实数据上执行，F/E 的 PATCH manual 疑点（cate-backend 已修、Lead 最终 backend 13 tests OK）与最终真机矩阵仍待 new-features-qa 用 PID 46964 的终版结果确认。因此 §4 仍保持“待验收”，待 QA 最终矩阵/报告落盘后逐项对照；此前 owner/Lead 日志不替代 QA 签字。

> 变更记录：12:35 建立待验收清单（task-32）；13:24 按 app-ui 13:21 最终口径校准 H（`crawler_count>0`）、I（3 层、第 1/2 层 ＋、自动展开未自动选中/滚动）与 A 的 DSH 内嵌 720×620 实测；13:30 补 K 自动测试/接口口径（cate-backend 最终消息 + docs-qa 独立复跑）。实际 QA 矩阵仍待回填，不更改既有验收边界，也不把 owner/自动测试例当作 QA 签字。 14:18 追加 §7 阶段证据（cate-frontend 新轮 205/0、旧 287/270、只读 smoke 47/0；cate-backend 14:08/13:56 日志线索；QA 14:14 阶段状态与 PID 3036 事实），明确不代替 QA 最终矩阵/验收签字，§4 仍待验收。14:25 收尾阶段同步：更新最终运行态 PID 46964/Qt 46052、14:20–14:21 只读快照、Lead 14:23–14:24 最终套件日志（205/13 tests OK/238/270/287）与 QA 正在跑终版矩阵边界，§4 继续留白待 QA 终版。

## 8. QA 终版回填（2026-12-19 14:55 同步；当前结论）

- **结果**：`new-features-qa` 于 **14:45:10** 用真实只读 8788（**PID 46964**）+ 新版 Qt（**PID 46052**，14:21:07）完成 N01–N10+N00：**95/95 PASS、0 FAIL/errors/flash**，29 张 1440×900 截图；真实 8788 全程只读，写操作仅 Fake/隔离。证据：`data/logs/_nfqa_qt_round26.json`（矩阵）、`_nfqa_qt_round26.stdout.log`、`_nfqa_qt_round26_backend_iso.json`（隔离 17/17）、`_nfqa_qt_real_guard_before.json` / `_nfqa_qt_real_guard_after.json`（真实 data 6 文件 sha 未变）、`_nfqa_qt_verify_owner_real.log`（core 27/27）、`app/screenshots/qt/requirements-audit/round27/`。终版报告：[`qt-requirements-audit.md`](qt-requirements-audit.md) 顶部与 §13（14:51 落盘）；`docs-qa` 未修改该报告。
- **§4 对应**：A→N01（6/6，含单窗口 overlay 栈与 DSH 内嵌）；B→N03（9/9 内嵌查看器）+N09（5/5 键盘/滚动）+N10（5/5 爬虫作品）；C→N04（16/16，含 ArtStation `/artists/zoe` 归一化、`/artists` 拒绝、逐平台抓取仅 Fake、全量保存 Fake）+N07（6/6 目标保存/失败回滚）；D→N05（14/14，真实只读 860 夹、旧绑定 `MXQEVO0194MDQ` 走 UI fallback，bind/unbind 仅 Fake）；E/F→N08（14/14，单一自由文本、PATCH `main_tag+sub_tags`、Fake 保存/失败回滚、DSH 嵌入 ClassifyDialog；DSH 已完成 run 只读 171/171，不重跑）+隔离 17/17（dsh→manual 保护、style/classification/Eagle 保留）；H→N06（10/10，已爬取筛选 2 位、空态/清除）；N00 1 项环境/只读健康；N02 9 项主页/三栏/代表作在左栏。
- **G/I/J 未单列**：QA 95 项与 §13 未单列“Pixiv ID 自动填”“侧栏子夹＋”“Pixiv 多图抓全”的独立矩阵项，故 §4 保持部分/未验证，不写成 QA 通过。保留证据：owner 新轮 **205/0**（覆盖 G 自动填、I 3 层＋/自动展开，不含真实写）、docs-qa 独立 **45/0**（`_docsqa_task28_folder_tree.log`）、**18 OK** Pixiv 多图（`_docsqa_task29_pixiv_multiimage.log`）、owner mock **45/45**；真实 Pixiv 多图抓取、真实 Eagle 写、真实分类保存均未执行。
- **真实写与已知限制**：真实 8788 只读 GET；真实保存/回滚、Eagle 绑定/解绑/同步、真实外网抓取（Pixiv/Twitter）、真实登录、真实 DSH 重跑均未由 QA 执行（DSH 仅只读已完成轮 171/171）。真实 Eagle 只读 860 夹 / linked 3；旧绑定 `MXQEVO0194MDQ` 不在列表走 UI fallback 为已知外观/交互边界；960/2560、视频、exe、旧 Web、Chrome 扩展不属本轮 QA。详见 QA §13.5/§13.6 与 `qt-verification.md` §12.7。§4 的“通过”仅指真机只读+Fake/隔离写回范围内通过。§7 阶段证据（14:25 前）保留为历史。
