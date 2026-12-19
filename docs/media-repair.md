# 媒体损坏修复与 `.webm` 动图说明

> 适用：2026-12-19 Qt 原生桌面版。对应代码 `app/media_repair.py`、HTTP 路由 `POST /api/eagle/repair-images`、隔离测试 `tools/test_media_repair.py`、`tools/test_media_routes.py`。  
> 验收原则：**真实 `data/` 不做写测试**；自动/人工验收一律使用临时 data/media 副本与本机 fixture。真实库只做只读检查。
>
> **终版状态注记（2026-12-19 14:55 同步）**：本文件 11:xx–12:05 的实测与 **2228/2228** 为当时只读快照/历史证据；真实服务已于 **14:18:58** 重启为 **PID 46964**（14:21:07 新版 Qt PID 46052），数据与计数动态变化，当前验收口径以 [README](../README.md) 顶部与 [qt-verification.md](qt-verification.md) §12.7 为准。真实修复仍未执行，Eagle 库副本不在修复范围。
>
> **更新 2026-12-19 12:05（晚于首版 08:54–09:05；10:56/11:15/11:20/11:39 口径追记；docs-qa 11:31–11:39、11:52–11:56 落盘）**：修复器覆盖范围已扩至 curated/imported 档案的本地代表作预览（去重；avatar 不纳入；Eagle 库副本不在范围）。最新口径以 **§1.1** 为准，§1/§2 中“只扫 crawler”为首版历史描述。**性能优化后最新实测（11:17–11:19）**：eagle-dev 对检测阶段加入有界线程池（默认 ≤16 线程，小 fixture 串行，`MEDIA_REPAIR_SCAN_THREADS` 可覆盖，仍保留完整解码），报直接真实调用 **22.25s**；**docs-qa 11:18 独立直接调用 `repair_images(dry_run=True)` → 24.21s，`ok=true`、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0（crawler 172 + profiles 2056），`items=[]`**（真实只读，未写 data；日志 `tools/_docsqa_task23_real_dryrun_after_perf.log`）。**docs-qa 11:19 独立复测**：`test_media_repair + test_media_fixes` **70 tests OK（20.277s）**（日志 `tools/_docsqa_task23_media_tests_after_perf.log`）；`test_media_routes.py` **310/310 PASS，exit 0**（日志 `tools/_docsqa_task23_media_routes_after_perf.log`）。旧 109.56s / Lead HTTP 113.9s 与 82/1 均为优化前历史。**最终定稿（Lead 11:27）：不重启 8788、保留在线 PID 21800（11:18 前加载的旧扫描，未加载 11:10 优化）、不动用户桌面；在盘代码含优化，用户完全退出后重开 exe 即可加载。22–24s 为新代码直接只读实测，113.9s 为旧进程历史；docs-qa 未重启/未写真实 data（详见下方最终交付定稿）。** **最终重启后追记（11:52–11:56）**：Lead 11:38:46 已最终重启真实 8788（当前 PID 3036），11:39:41 只读 HTTP dry-run 32.58s、2228 全健康/0 broken；11:42:06→11:46:05 Qt 窗口由用户正常关闭（rc=0）；详见 §1.1 与 README §8。
>
> **上一轮最终交付定稿（历史；Lead 11:42–11:49；docs-qa 11:43 只读核对、11:52–11:56 落盘）**：**11:38:46 Lead 最终重启完成，当时真实 8788 为 PID 3036**（用户 11:32:59 自行关闭旧 Qt 后由 Lead detached 重启；`data/logs/server_final_1138.out.log`、`desktop.log`）；health `ok=true`（当时 462 位/2056 件）、scheduler alive。**Lead 11:39:41 对真实 8788 发只读 `POST /api/eagle/repair-images {"dry_run":true}` → HTTP 200、32.58s**（首扫含磁盘缓存；`data/logs/server_final_dryrun.json`）：checked=2228 / healthy=2228 / broken=0 / would_repair=0 / repaired=0 / failed=0 / items=[]；**并发优化已在最终重启后生效**（113.9s 为优化前历史；22.25s/24.21s 为直接只读基准；32.58s 为最终重启后 HTTP 首扫）。11:42:06 `画师收集器.exe` 启动新 Qt 窗口（当时 pythonw PID 14348，desktop.log reuse backend pid=3036，加载在盘最终代码）；用户已于 11:46:05 正常关闭该窗口（rc=0），不再记为运行中；最终 Qt PID/窗口以交付说明为准。**在盘最终代码**含 11:10 并发优化（owner 22.25s、docs-qa 11:18 独立直接只读 24.21s，均 2228/2228/0）与 `qt_app/pages/artists_page.py` `_closed` 生命周期修复（app-ui 11:21 + Lead 11:19；nfqa 11:23 真 Windows QPA 复验 0 Traceback/0 AttributeError、done 二次静默刷新触发一次）；11:44:06 另有 G2 `_apply_dsh_snapshot` 修复（见 qt-verification）。**11:24:23 快照、PID 21800/35060 及“不重启”决定仅为重启前历史**（11:27 初步口径已被 11:38 最终重启取代）。docs-qa 未重启真实服务、未对真实 8788 发 repair POST、未写真实 data/Eagle（最终重启与 dry-run POST 由 Lead 执行）；数据随用户操作实时变化。

> **12:01 只读复核追记（12:05 同步）**：eagle-dev 对最终 PID 3036 再发只读 `POST /api/eagle/repair-images {"dry_run":true}` → HTTP 200、**21.34s**、checked=2228 / healthy=2228 / broken=0 / would_repair=0 / repaired=0 / failed=0（crawler 172 + profiles 2056）。与 Lead 11:39:41 重启后首次实测 32.58s 的差异属缓存/负载不同；两次均只读，**真实修复仍未执行**。详见 new-features-qa `docs/qt-requirements-audit.md` 12:02 追记与 README 顶部；docs-qa 未代发真实 POST。

## 1. 它解决什么问题

爬虫抓取/导入的本地作品（索引在 `data/crawler/works/*.json`）可能因中断、杀毒、盘满或旧版本转码留下：

- 索引里的 `image` / `thumb` 指向的本地文件缺失、0 字节、过小；
- 文件存在但已损坏：Pillow 无法解码、其实不是图片、视频文件损坏或无法读取；
- 旧版本曾把 Twitter/微博动图保存为 `.mp4`，后续版本统一改存 `.webm`，造成旧索引找不到对应 `.webm` 或旧名未迁移。

媒体修复会扫描这些本地媒体文件：能按原地址重新下载的，优先重试原图地址；成功校验后原子替换；不能修复的明确列为失败并保留原状，不伪造成功。**它不修复收藏档案/Eagle 缩略图，不替代 Eagle 同步，也不会自动触发同步。**

## 1.1 覆盖范围扩展与复核（2026-12-19 10:45 task-23；最新口径）

首版（08:54–09:05）只覆盖爬虫本地媒体；**10:45 报告确认当前 `repair_images` 还覆盖已建档画师的本地代表作预览**。本节晚于 §1、§2 的首版描述，冲突处以本节为准：

- **扫描对象**：`data/crawler/works/*.json` 的 `image` / `thumb`，加上 `data/curated/artists.json`、`data/imported/artists.json` 中 `representative_works[].image` / `thumb` 指向的本地预览；按唯一本地路径去重（同一文件被多档案引用只检查一次）。avatar 不纳入（98 个有意缺省、没有预览 URL，不应重下）。
- **修复语义**：共享本地文件只重建一次；`x.mp4 → x.webm` 等改名/路径变化会回写所有引用它的档案（curated、imported、crawler）并各自保留 `.bak`；只有档案预览 `original_url` 像视频但目标应为静态图时，`force_image` 按图片下载并校验（服务器若返回视频字节则失败并保留原图，不把预览写成 webm）；失败项保留并清理临时文件；无 `original_url` 的坏预览只能报告。
- **真实只读离线 dry-run**（eagle-dev 10:42，直接调用 `repair_images(dry_run=True)`，非 HTTP、未写文件）：**checked=2228、healthy=2228、broken=0、would_repair=0、failed=0**；`counts_by_source`: crawler 172、profiles 2056（10:38 新增 `pixiv_126793148` 的 18 件使 crawler 154→172）。真实数据可能在交付期间继续变化，不将该数字写死为断言；该时点真实 8788 的 PID 15252（09:54 旧代码）与 11:18–11:39 的 PID 21800 均为历史；**最终 11:38:46 Lead 重启后在线为 PID 3036，Lead 11:39:41 只读 HTTP dry-run 已实测 32.58s / 2228 healthy / 0 broken（`data/logs/server_final_dryrun.json`）**。
- **Eagle 库副本/缩略图不在修复器范围**：eagle-dev 10:17–10:21 只读探测库内根 152 条 + 外链「砂锅鱼头」16 条目媒体均健康；根 live=152 与期望 154 的结构差异（缺 5、额外 3，疑似手工）属 `eagle_sync` 对账，不是图片损坏，真实清理前需确认 extra，不由 repair 自动删/改。Eagle 自己的坏副本需重新同步或单独修库，不能由本接口保证。
- **测试与当前失败**：
  - eagle-dev `tools/_media_repair_all_tests.log`：`test_media_repair` **16/16 OK**（新增 7 项 Profiles 用例：curated/imported 扫描、跨档案共享去重与回写、`.bak`、视频目标图 force_image、缺 original_url/失败保留等）；`tools/_media_regression_tests.log`：`test_media_fixes` **54/54 OK**（该日志实际仅 54 个该文件用例）。用例明细见 `tools/test_media_repair.py` 与 `tools/_eagle_repair_coverage_report.md`。
  - docs-qa **10:50 独立**：`python -X utf8 -m unittest tools.test_media_repair tools.test_media_fixes` → **Ran 70 tests in 20.072s, OK**（16+54；日志 `tools/_docsqa_task23_media_tests.log`）。
  - docs-qa **10:51 独立（历史）**：`python -X utf8 tools/test_media_routes.py` → 当时 **PASSED=82 FAILED=1 TOTAL=83，exit 1**；唯一失败 `test_media_routes.py:622` `TimeoutError: timed out`（空 body `POST /api/eagle/repair-images` 默认全量真实修复；测试 request timeout=30s）。当时已报 eagle-dev/cate-backend/Lead，不能靠静默放宽断言掩盖；旧 310/310 也是更早历史。
  - **11:09–11:10 修复与独立复测**：eagle-dev 定位真实全量单线程约 109.6s（2056 张预览共约 4.67GB，Pillow verify+load 两次）；`tools/test_media_routes.py` 旧 fixture 只复制 curated/imported JSON、未复制 images 树，task-23 后 2056 个 preview 指向不存在临时路径（旧 fixture 下会 checked=2056/broken=2056/would_repair=912），`:622` 的 `dry_run=false` 会尝试真实外网下载 912 张导致 30s 超时，**不是 server 死锁**。cate-backend 11:09 修复隔离 fixture：`strip_profile_previews`（L375，调用 L456）清空隔离副本的 `representative_works`；未放宽 timeout、未改生产媒体逻辑/真实 data。**docs-qa 11:10 独立复跑 → PASSED=310 / FAILED=0 / TOTAL=310，exit 0（约 30s；隔离端口 8806 已关闭、8788 未动；日志 `tools/_docsqa_task23_media_routes_retest.log`）**。旧 82/1 仅 10:51 历史。
  - **11:17–11:19 性能优化与独立复测（最新）**：eagle-dev 对检测阶段加入有界线程池（默认 ≤16 线程，小 fixture 串行，`MEDIA_REPAIR_SCAN_THREADS` 可覆盖，仍保留完整解码）；其报直接真实调用 **22.25s**、checked/healthy=2228/2228、broken=0，改 `eagle_page.py` dry-run 客户端超时 120s→330s、真实修复 900s（fake UI 118 checks, 0 failed）。**docs-qa 11:18 独立直接调用 `repair_images(dry_run=True)`：24.21s，`ok=true`、checked/healthy=2228/2228、broken=0、would_repair=0、repaired=0、failed=0、counts crawler 172 / profiles 2056；**真实只读未写 data**（日志 `tools/_docsqa_task23_real_dryrun_after_perf.log`）。**docs-qa 11:19 独立复测：`unittest tools.test_media_repair tools.test_media_fixes` → Ran 70 tests in 20.277s, OK；`tools/test_media_routes.py` → PASSED=310 / FAILED=0 / TOTAL=310，exit 0**（日志 `tools/_docsqa_task23_media_tests_after_perf.log`、`tools/_docsqa_task23_media_routes_after_perf.log`）。**最终重启（Lead 11:38:46–11:39:41）**：在盘代码含该并发优化；用户 11:32:59 自行关闭旧 Qt 后 Lead 最终重启，当前在线 **PID 3036**；11:39:41 只读 `POST {"dry_run":true}` HTTP 200、**32.58s**、2228 healthy/0 broken；22.25s/24.21s 为直接只读基准，32.58s 为最终重启后 HTTP 首扫；docs-qa 未重启/未代发 POST。
  - **真实只读 dry-run（Lead 11:08，优化前基线）**：对真实 8788（PID 21800）`POST /api/eagle/repair-images {"dry_run":true}` HTTP 200、耗时 **113.9s**、checked 2228 / healthy 2228 / broken 0 / would_repair 0 / repaired 0 / failed 0 / items []；仅只读，未执行真实修复。
  - **未验证 / 最终边界**：最终重启后 Lead 11:39:41 只读 dry-run 已实测通过（HTTP 200，32.58s，checked/healthy 2228/2228，broken=0，`data/logs/server_final_dryrun.json`）；docs-qa 仅只读核验该日志/JSON，未代发 POST。真实库 broken=0，未执行真实修复写入（失败/保留仅隔离 fixture 演练）；docs-qa 未对真实 8788 发 `POST /api/eagle/repair-images`，未写真实 data/Eagle。下一步仅建议在用户允许的真实坏图出现时，经确认后用单独可回滚隔离路径验证真实修复（当前无 broken，无需动作）。

## 2. 检测与修复语义

入口（模块公共函数，也可被测试注入）：

```python
repair_images(data_dir=None, artist_id=None, dry_run=False, media_dir=None, downloader=None) -> dict
```

- 默认 `data_dir=<repo>/data`、`media_dir=<data_dir>/images`（若 `data_dir/images` 不存在则回退 `data_dir`）。
- 扫描 `<data_dir>/crawler/works/*.json` 的 `image` / `thumb` 本地路径；同一本地文件只计一次，所以一张图同时是封面和缩略图不会重复计数。默认忽略越界路径（不读/写 data/media 之外）。
- 判定为 damaged/broken：缺失、0 字节、小于 64 字节、Pillow 解码失败、非图片、视频损坏/不可读。阈值故意低于下载器 5KB 门槛，避免把合法小图误判为坏图。
- 真实修复时按作品记录中的 `original_url` 重新下载（复用 `crawler` 的下载/重试/Referer/Cookie/大小上限与 WebM 转码校验）；先写入目标同目录的临时目录校验，再 `os.replace` 原子替换。失败清理临时文件，不留 `.repair-tmp-*` / `.dl-*` / `.part`。
- 当图片记录从 `x.jpg` 修复成 `x.webp`，或旧 `.mp4` 换成 `.webm` 时：先写 `<artist>.json.bak` 备份，再原子更新索引中的 `image`/`thumb`。
- `artist_id` 可选，用于只处理该画师的作品文件/条目；不传或空 = 全部。
- 损坏/无法解析的作品索引：写入 `scan_errors`，dry-run 不改也不修；真实执行会累入失败（`ok=false`, `failed>=1`），不会误报“全部健康”；损坏的索引文件本身保持原样不改。

## 3. 返回结构

JSON 对象，主要字段：

| 字段 | 含义 |
| --- | --- |
| `ok` | 真实执行：`failed == 0`；dry-run：`failed` 恒 0，故 `ok=true`（仍有坏项时 `broken>0`，要看 `would_repair`/`items`）。 |
| `checked` | 检查的唯一本地文件数；`dry_run` 与真实执行均为 `healthy + broken`。 |
| `healthy` / `broken` | 健康数 / 发现的问题数。真实执行时 `broken = repaired + failed`（`failed` 可含无法读取索引数）。 |
| `repaired` / `failed` | 真实执行已修复 / 未能修复数；dry-run 中 `repaired=0`、`failed=0`。 |
| `would_repair` | dry-run 预判可重下的坏项数；不可重下数 = `broken - would_repair`（`failed` 仍为 0）。 |
| `items` | 逐项结果：坏项、dry-run 可修复项、真实 repaired/failed 项；部分 failed 项带 `scan_error: true`（索引损坏）。 |
| `scan_errors` | 无法读取的索引说明列表。 |
| `stats` | 扫描统计（`scanned_files`、`missing`、`empty`、`too_small`、`decode_failed`、`non_image` 等）。 |
| `message` | 中文结果说明，dry-run/真实/全部健康措辞不同；日志与 UI 可直接展示。 |
| `dry_run`、`data_dir`、`media_dir`、`backup` | 模式、实际目录、真实修复写出的索引 `.bak` 列表。 |

## 4. HTTP API：`POST /api/eagle/repair-images`

- **方法**：仅 `POST`；`GET` 等返回 `405 method_not_allowed`（带 `Allow`）。路由已接入 `app/server.py`。
- **参数**（JSON body 可选；空 body 等价 `{}`；query 也支持 `dry_run`、`artist_id`，同名字段以 body 为准）：
  - `dry_run`: 布尔值；省略/`null` = `false`。body 若给非布尔值 → `400 invalid_dry_run`；query 仅接受 `true/false`、`1/0`、`yes/no`、`on/off`（空 = false），否则 `400 invalid_query`。
  - `artist_id`: 字符串或 `null`；去首尾空白，空串 = 全部；query 仅单个字符串。类型非法 `400`。
  - 未识别的 body 字段会被忽略（与 `/api/classify/run` 的宽松约定一致）；非对象 JSON → `400 invalid_json`。
- **成功**：HTTP `200`，返回第 3 节 JSON。**业务结果（包括真实修复里部分/全部失败、`ok=false`）仍是 HTTP 200**，由 `ok`、`failed`、`items`、`message` 表达；调用方不能只看状态码。
- **错误**：
  - `405 method_not_allowed`：非 POST；
  - `503 media_repair_unavailable`：修复模块未加载（不应出现在正常发布包）；
  - `500 media_repair_failed`：未预期异常，安全中文提示；只记异常类型，不把可能含签名的 URL/令牌写日志；
  - 400 参数校验错误见上。
- **路径与安全**：使用该服务实际生效的 `--data-dir` / `--media-dir`，不是硬编码仓库 data；请求线程内修复，进程级互斥锁串行化修复请求，不持有 repo 锁、不阻塞其它 HTTP 请求。
- **Eagle**：此接口只修本地爬取媒体与已建档画师的本地代表作预览（10:45 扩展，见 §1.1），不修 Eagle 库内副本/缩略图，**不会**自动同步 Eagle、不会访问 Eagle 文件夹/桌面；需要更新 Eagle 时用户另行在 Eagle 页手动同步。

### 调用示例（PowerShell，隔离服务）

```powershell
# dry-run：只扫描并报告，不改任何文件
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8797/api/eagle/repair-images' `
  -ContentType 'application/json' -Body '{"dry_run": true}'

# 真实修复单个画师（不带 artist_id 则全部）
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8797/api/eagle/repair-images' `
  -ContentType 'application/json' -Body '{"artist_id": "pixiv_123456", "dry_run": false}'
```

> 不要对正在使用的真实 8788 发真实修复请求；验收请用隔离副本/独立端口。

## 5. `.webm` 媒体：后端存转与 Qt 播放现状

- 新旧记录转换：Twitter/微博等动图/视频统一以 `.webm` 保存；媒体修复负责把旧 `.mp4` 记录迁移到 `.webm`（或重新生成缺失的 `.webm`），并保持 `image` / `thumb` 指向可用文件。
- 服务端静态媒体支持 `.webm` MIME（`video/webm`）及图片/视频媒体白名单；`/media/**` 对单段 Range 返回 206，不可满足返回 416，供浏览器/播放器按需 seek。详细契约与验收见 `tools/test_media_routes.py`。
- **09:05 时点**：Qt 原生查看器只显示静态图（`image_viewer.py` 当时只用 `QPixmap/QImageReader`，无视频实现）。该时点 Qt 内 `.webm` 播放未实现/未验收。
- **09:18:38 起实现、09:24 最终实测（viewer-dev；Lead 09:27 定稿；docs-qa 只读核对证据）**：`qt_app/widgets/image_viewer.py` 已支持 `.webm/.mp4` 视频条目，默认 `QMediaPlayer/QVideoWidget` 原生路径，并提供 `ffmpeg → 临时 GIF（QMovie）` 备用解码；`_VideoPanel` 含播放/静音/重试，错误/无媒体/远程失效有可见提示，退出清理临时目录，静态图查看保持可用。
  - **实际通过的测试口径**：`data/logs/_probe/qt_viewer/probe_video.py` → **19/19 PASS、errors=0**（`video_probe.log` mtime 09:24:43，末行 `SUMMARY passed=19/19 errors=0`；`video_probe_results.json` 的 `time=2026-12-19 09:27:43`，09:27 重存证据后时间更新，19 项一致）：备用动画真实渲染/帧推进/暂停恢复、状态栏「备用解码 · 正在播放」、损坏/远程失效/无媒体友好错误、重试、切回静态图、关闭清理临时文件等；截图 `app/screenshots/qt/viewer_video.png`（1440×900 备用 GIF 帧）。静态图回归 `probe_viewer.py` → **59/59 PASS、errors=0**（`static_rerun.log`，09:24:59）。
  - **限制（不得写成原生实播通过）**：本机 Qt5 DirectShow 对测试 VP9 WebM 与 H.264 MP4 均返回 InvalidMedia（`0x80040266`）；**Qt 原生路径在本机未跑通/未验证**，实际可用的视频画面来自 ffmpeg→GIF 备用路径（依赖本机 ffmpeg）。未验证真实库视频数据/真实抓取；在 offscreen 探针环境运行，真实桌面人眼/声音未单独验收。09:05 的“未实现”和 09:21 的“待独立验收”均为历史状态；详见 [`qt-verification.md`](qt-verification.md) §10.4。
- 本报告的隔离套件 `tools/test_media_repair.py` 真实调用 ffmpeg 验证 `mp4 → webm` 转码、旧名迁移和缺失 `.webm` 重新生成；`tools/test_media_routes.py`（cate-backend 提供；**09:05 旧版 310/310、10:51 的 82/1 均为历史；11:09 修隔离 fixture 后 docs-qa 11:10 独立复跑 310/310 PASS，见 §1.1**）覆盖 `.webm` 静态服务与 Range/206/416/HEAD/If-Range/If-None-Match 等；Qt 播放口径以上一条 viewer episode/probe 为准，不由 `test_media_routes.py` 覆盖。

> **Qt Eagle 修复入口（09:09:46 后续落地）**：`qt_app/pages/eagle_page.py` 页头已提供 `eagleRepairBtn`「检测并修复图片」：先 `dry_run:true` 只读检测，只有发现破损并经用户确认才 `dry_run:false` 修复；健康则只提示“全部健康”，不弹确认。eagle-dev/Lead 的真实只读探针（09:16，`app/screenshots/qt/eagle_repair_probe.json`）显示 859 文件夹、检查 154 张全部健康、broken=0、未修改文件；真实破损修复与真实 Eagle 同步仍未验证。本报告前文“按后端接口调用”的说明仍适用于 API/旧网页，Qt 已有独立入口，详见 [`qt-verification.md`](qt-verification.md) §10.3。

## 6. 验收方法与结果（docs-qa）

```powershell
python -X utf8 tools\test_media_repair.py
```

- **2026-12-19 08:54 首版独立运行（历史）：9 tests，9 OK，0 失败，11.819s**（日志 `tools/_docsqa_test_media_repair.log`）。**10:45 覆盖扩展后套件为 16 tests；docs-qa 10:50 独立复跑 `test_media_repair` 16 + `test_media_fixes` 54 = 70 tests OK（20.072s，日志 `tools/_docsqa_task23_media_tests.log`）；新增 7 项 Profiles 用例见 §1.1 与 `tools/_eagle_repair_coverage_report.md`。**
- 全部使用临时目录与本机 `127.0.0.1` HTTP fixture（下载器 mock 或真实 HTTP + ffmpeg），不读写真实 `data/`、不访问外网、不触碰真实 8788/Eagle。
- 08:54 首版 9 个用例覆盖（历史；当前 16 个）：
  1. dry-run 对缺失/空/文本伪图/小 PNG/健康图按唯一文件去重检测、不落盘不发送请求；
  2. 真实修复：健康小图 lenient、HTML 伪图/无原图/下载失败项保留、临时文件清理、`.bak`；
  3. 再次运行全部健康仍保留 `.bak`；
  4. 注入 downloader 的旧 `.mp4 → .webm` 迁移并同步 `image`/`thumb`（`injected_downloader_old_mp4_to_webm_updates_image_and_thumb`）；
  5. 注入下载器失败：不留下半成品/残留临时目录，保留 `.bak`（`injected_downloader_failure_no_partial_and_bak`）；
  6. 下载器返回非法字节被拒绝（`downloader_returning_invalid_bytes_is_rejected`）；
  7. 真实 HTTP + ffmpeg：`mp4 → webm` 修复并把旧名迁到 `.webm` 且重新生成缺失的 `thumb`（`real_http_mp4_to_webm_migrates_old_name_and_regenerates_missing_webm`）；
  8. 损坏 works 索引：dry-run 仅 `scan_errors` 且 `ok=true/failed=0`；真实执行 `ok=false`、`failed` 计入、索引原字节不变、不误报全部健康（`corrupt_works_index_dry_run_ok_and_real_message`）；
  9. `artist_id` 过滤限制扫描范围（`artist_filter_limits_scan`）。
- 入口环境：Python 3.10 / Pillow / ffmpeg 可用；缺 ffmpeg 时视频转码用例会按测试前置条件失败，不能混同为修复逻辑失败。
- **未覆盖 / 已知限制**：
  - **路由验收现状（最终）**：09:05 首次 310/310（历史）；**10:51 独立重跑 82/1 的历史根因**是空 body 默认全量修复在优化前超过 30s 客户端超时（`tools/_docsqa_task23_media_routes.log`，非死锁；11:09 修隔离 fixture 后复跑 **310/310 PASS**，11:19 性能优化后复跑仍 **310/310 PASS**，日志 `tools/_docsqa_task23_media_routes_retest.log`、`tools/_docsqa_task23_media_routes_after_perf.log`；旧 8806 已关闭、临时目录已清理）。覆盖 `POST /api/eagle/repair-images` 参数校验/错误码/锁、`/media` Range/206/416、隔离 data 前后哈希不变、隔离 server 等。**最终重启后**（Lead 11:38:46 完成，真实 8788 PID 3036）：Lead 11:39:41 只读 POST dry_run=true → **HTTP 200、32.58s、2228 检查/2228 健康/0 坏**、无真实修复写入（`data/logs/server_final_dryrun.json`、`data/logs/server_final_1138.out.log`）；docs-qa 全程只读核对，未对真实 8788 发 POST、未写真实 data/Eagle（最终重启与 dry-run POST 由 Lead 执行）。
  - 不修损坏的 works JSON 本身，只报告；不修 Eagle 里的既有缩略图/旧夹，不同步；没有 `original_url` 或平台已删除/需登录的坏图无法修复，只能保持失败项。
  - 真实外网下载受代理/平台限流/Cookie 过期影响；本套件不验证真实外网与真实 Cookie。
  - `would_repair` 只是预判，真实下载仍可能失败；真实修复后须查看 `ok/failed`，不要只看 HTTP 200。
  - 真实 `data/` 本次未执行任何修复或 dry-run 写入；不得把本报告当作真实库已完成修复的声明。

## 7. 证据索引

| 内容 | 路径 |
| --- | --- |
| 隔离测试脚本 | `tools/test_media_repair.py` |
| HTTP 路由/静态 Range 隔离测试 | `tools/test_media_routes.py`（cate-backend 提供；09:05 的 310/310 与 10:51 的 82/1 均为历史；11:09 修隔离 fixture 后 docs-qa 11:10 独立复跑 310/310 PASS） |
| task-23 覆盖扩展报告（eagle-dev） | `tools/_eagle_repair_coverage_report.md` |
| 真实只读离线 dry-run 日志 | `tools/_eagle_repair_real_offline_dryrun.log`（checked 2228 / healthy 2228 / crawler 172 + profiles 2056） |
| task-23 修复套件日志（docs-qa 10:50，70 OK） | `tools/_docsqa_task23_media_tests.log` |
| task-23 路由套件日志（docs-qa 10:51 历史 82 PASS/1 FAIL） | `tools/_docsqa_task23_media_routes.log` |
| task-23 路由套件复测日志（docs-qa 11:10，310 PASS/0 FAIL） | `tools/_docsqa_task23_media_routes_retest.log` |
| docs-qa 运行日志 | `tools/_docsqa_test_media_repair.log` |
| docs-qa 路由运行日志 | `tools/_docsqa_test_media_routes.log` |
| 模块实现 | `app/media_repair.py` |
| HTTP 接线 | `app/server.py`（`/api/eagle/repair-images` 分派） |
| 相关旧媒体回归（历史） | `tools/test_media_fixes.py`（旧网页版媒体修复，54 OK 历史记录见归档） |
