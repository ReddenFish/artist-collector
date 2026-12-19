# v2 功能契约（爬虫 / 完整作品 / Eagle / 接口）

> 本文件是 2026-12-18 新需求（m05570）的唯一接口约定。前后端、Eagle 同步、爬虫模块按此对齐；如确需改动，先同步给 lead。

## 1. 用户需求

- 界面简洁、向 Eagle 靠拢：深冷色、图片优先、少文案。
- 画师预览图不再同步 Eagle。
- 画师详情页可把该画师的 **Pixiv / Twitter(X) / Gelbooru** 目标加入爬虫列表；爬虫抓完整作品列表，之后同步到 Eagle。
- 可快捷删除收藏画师（从档案 + 本地图片/抓取结果 + Eagle 中移除）。
- 设置里增加「全年龄筛选」开关（关闭后允许 R-18 / sensitive 等来源返回的内容）。
- 详情页可增删自定义链接（`custom_links`）。
- **不爬小红书、不依赖 Chrome**。

## 2. 数据约定

### 2.1 curated artist（`data/curated/artists.json` 中的原始记录）

新增字段（`app/server.py` 的 `normalize_artist` 透传并规范化；patch 白名单支持 `custom_links`）：

```json
{
  "crawler_targets": {"pixiv": ["24048889"], "twitter": ["AimeeSN7"], "gelbooru": ["aimee_(artist)"]},
  "crawler_last": "2026-12-18 04:40:00",
  "crawler_count": 10,
  "custom_links": [{"label": "个人网站", "url": "https://example.com"}]
}
```

- `crawler_targets` 三键始终存在，值均为去重后的字符串数组；空对象表示不在爬虫列表。
- `crawler_count`：最近一次成功抓取到的完整作品数；`crawler_last`：最近成功时间。
- `custom_links`：最多 20 条；`label` 为空时用「链接」，`url` 仅接受 `http://` / `https://`，≤500 字符；`label` ≤40 字符。
- `social_links` 保留既有结构（`[{label,url}]`），供详情页显示及生成爬虫目标建议。

### 2.2 完整作品文件（`data/crawler/works/<artist_id>.json`）

```json
{
  "artist_id": "artist_001",
  "crawler_last": "2026-12-18 04:40:00",
  "safe_mode": true,
  "sources": {
    "pixiv": {"targets": ["24048889"], "count": 10, "errors": []},
    "twitter": {"targets": [], "count": 0, "errors": []},
    "gelbooru": {"targets": [], "count": 0, "errors": []}
  },
  "works": [
    {
      "key": "pixiv_112457593",
      "source": "pixiv",
      "source_label": "Pixiv",
      "work_id": "112457593",
      "title": "三月七",
      "image": "images/crawler/artist_001/pixiv_112457593.jpg",
      "thumb": "images/crawler/artist_001/pixiv_112457593.jpg",
      "url": "https://www.pixiv.net/artworks/112457593",
      "likes": 120,
      "bookmarks": 456,
      "views": 0,
      "width": 997,
      "height": 577,
      "page_count": 3,
      "rating": "safe",
      "tags": ["崩坏:星穹铁道", "三月七"],
      "created_at": "2023-10-11 12:19:28",
      "author": "Aimeeリア",
      "original_url": "https://i.pximg.net/img-original/..."
    }
  ]
}
```

- `key` 全局稳定唯一：`pixiv_<illustId>`、`twitter_<handle小写>_<tweetId>_<photoIndex>`、`gelbooru_<postId>`。
- `image` 为相对 `data/` 的路径：`images/crawler/<artist_id>/<file>`；前端 URL 为 `/media/<image>`。
- 图片存于 `data/images/crawler/<artist_id>/`；再次抓取可复用已存在且非空的图片。
- 每条作品必须有 `key/source/work_id/title/image/url/tags/created_at`；数值字段缺失用 0；`rating` 取值 `safe|sensitive|questionable|explicit|unknown`。
- 作品按 `created_at` 倒序（缺失排最后），同一来源内稳定。

### 2.3 爬虫运行状态（`data/crawler_state.json`）

```json
{
  "running": false,
  "current": {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": ""},
  "started_at": null,
  "finished_at": null,
  "last_error": null,
  "results": {
    "artist_001": {"status": "ok", "count": 10, "message": "", "updated_at": "2026-12-18 04:40:00"}
  },
  "eagle": {"triggered": false, "message": ""}
}
```

- 同一时间只允许一个爬虫任务；任务按队列顺序逐个画师抓取。
- `status`: `ok | empty | error`。
- 每次任务启动/切换画师/结束原子写回。

## 3. 爬虫模块接口（`app/crawler.py`）

```python
PLATFORMS = ("pixiv", "twitter", "gelbooru")

def normalize_targets(targets) -> dict:
    """返回 {"pixiv": [...], "twitter": [...], "gelbooru": [...]}；不合法输入抛 ValueError。"""

def suggest_targets(artist) -> dict:
    """从 artist 的 profile_url / social_links 推导建议目标（不访问网络）。"""

def crawl_artist(artist_id, targets, safe_mode=True, data_dir=None, media_dir=None, progress=None) -> dict:
    """抓取一个画师全部目标；下载图片；写 data/crawler/works/<artist_id>.json；返回该文件同构 dict。
    progress 可选回调：progress(phase, done, total, message)。
    """
```

- 默认 `data_dir = <项目根>/data`，`media_dir = <data_dir>/images`。
- 仅用 `requests`（环境已装）+ 标准库；走系统/本机代理（127.0.0.1:7890 可用，但不强制）；带桌面浏览器 UA；任何来源失败不得让整次抓取崩溃，错误记入 `sources.<source>.errors` 与顶层可选 `errors` 列表。
- 安全模式按现有 `app/importers.py` 的 `_is_sensitive` 口径过滤；`safe_mode=False` 时不过滤（Gelbooru 取全部 rating，Pixiv 尝试 R18、拿不到时记 errors）。
- 上限保护：单来源作品数/页数设合理上限（例如 ≤500 件、分页 ≤30 页），避免无穷循环。
- 图片下载必须校验 content-type/扩展名，防 HTML 误存为图片；文件名用稳定 key。

## 4. HTTP API

### `GET /api/artists` / `GET /api/artists/<id>`（扩展）

- 每个 artist 返回 `crawler_targets`、`crawler_active`（任一目标非空）、`crawler_count`、`crawler_last`、`custom_links`、`social_links`。
- `GET /api/artists/<id>` 额外返回：
  - `crawler_works`: 完整作品数组（读 `data/crawler/works/<id>.json`，没有则 `[]`）；
  - `crawler_suggestions`: `{pixiv:[],twitter:[],gelbooru:[]}`；
  - `crawler_state`: `{status, message, count, updated_at, running}`。

### `PATCH /api/artists/<id>`

- 既有字段 + `custom_links`；`custom_links` 校验规则见 §2.1；返回更新后的 artist。

### `DELETE /api/artists/<id>`

- 快捷删除。删除 curated 记录、imported 镜像、raw 记录、预览图片引用、完整作品 JSON、`data/images/crawler/<id>/` 以及 Eagle 该画师文件夹内条目；更新 `eagle_state.json`。
- 成功返回 `{ok:true, message, deleted:{artist_id, name, eagle_items, works, images}}`。
- 若该画师正在爬取，返回 409；不存在 404。

### `POST /api/open-url`

- body `{url}`；仅 `http/https`；用系统默认浏览器打开；返回 `{ok:true}`。

### 爬虫接口

- `GET /api/crawler`：
```json
{
  "ok": true,
  "running": false,
  "current": {"artist_id":"","artist_name":"","phase":"","done":0,"total":0,"message":""},
  "started_at": null, "finished_at": null, "last_error": null,
  "eagle": {"running": false, "triggered": false, "message": ""},
  "safe_mode": true,
  "counts": {"artists": 2, "works": 15, "pixiv": 10, "twitter": 5, "gelbooru": 0},
  "artists": [
    {
      "id": "artist_001", "name": "Aimeeリア", "avatar": "images/...",
      "category": "插画师", "main_tag": "插画师",
      "crawler_targets": {"pixiv":["24048889"],"twitter":[],"gelbooru":[]},
      "crawler_suggestions": {"pixiv":[],"twitter":[],"gelbooru":[]},
      "crawler_count": 10, "crawler_last": "2026-12-18 04:40:00",
      "crawler_state": {"status":"ok","message":"","count":10,"updated_at":"...","running":false}
    }
  ]
}
```
  `artists` 只列有 `crawler_targets` 的画师；`crawler_suggestions` 给「添加画师到爬虫」时预填。
- `POST /api/crawler`：body `{artist_id, targets, sync_eagle?}`。校验并保存 targets 到 curated，启动后台抓取；成功抓取后默认自动启动 Eagle 同步（`sync_eagle` 默认 true，不跟随 settings.sync_eagle）。若已有任务返回 409 `crawler_busy`。成功 202 `{ok:true, message, artist, started:true, job}`。
- `POST /api/crawler/run`：body `{artist_id?}`；有 `artist_id` 重爬单个，否则顺序重爬全部爬虫列表画师；成功 202；无画师 400；已有任务 409。
- `DELETE /api/crawler/<artist_id>`：移出爬虫列表：清空 targets、删完整作品 JSON 与 `images/crawler/<id>/`、回收该画师 Eagle 文件夹内条目；保留画师档案；返回 `{ok:true, message, artist}`。
- `GET /api/crawler/status`：返回 `{ok, running, current, started_at, finished_at, last_error, results, eagle}`。

### 设置

- `settings` 增加 `safe_mode`（bool，默认 `true`）；`POST /api/settings` 接受该字段；`get_public` 包含 `safe_mode`。

## 5. Eagle 同步（`tools/eagle_sync.py`）

- 只同步完整作品：对每个 `crawler_targets` 非空的画师，读取 `data/crawler/works/<id>.json`，将存在的本地图片逐件加入其分类/画师文件夹；不再使用 `representative_works`。
- 回收（trash）所有不在期望清单中的旧条目（含既有 185 个预览条目与已移出爬虫的作品）。
- item `id` 用稳定键：`full_<scope>_<work.key>`（或等效唯一稳定规则）；重复同步幂等，只更新变化元数据。
- `state` 中 `folders` 只列爬虫列表画师（或保留原有全部画师文件夹但 count 为完整作品数）；`items_imported` = 完整作品条目总数；`preview_removed` 记录回收数（若结构允许，作为附加字段）。
- 删除/移出画师后，其旧条目需要被同步回收。

## 6. UI 约定（`app/static/`）

- 深冷色 Eagle 风格（新增 `cold.css`，在 `index.html` 中置于 `styles.css` / `studio.css` 之后）；去掉暖色、衬线大标题、长段说明、页脚长文、hero 文案；中文为主，微标签可英文；图片优先、紧凑网格。
- 导航精简为：**画师档案**（`#/artists` 默认）、**爬虫列表**（`#/crawler`）、**Eagle 档案**（`#/eagle`）、**设置**（`#/settings`）；`#/home`、`#/gallery` 重定向到 `#/artists`（或保留旧功能但不占主导航）。
- 画师卡片：头像/预览图为主，名字 + 极简标签/主标签；悬停出现快捷删除按钮；删除前确认（简洁自定义弹窗），删除后刷新列表并 toast。
- 画师详情（抽屉/模态，保持现有编辑能力）：
  - 顶部：头像、名字、主标签/平台、自定义链接（外部打开）、删除此画师按钮；
  - 「加入爬虫」区：Pixiv 用户 ID / 链接、Twitter handle / 链接、Gelbooru tag / 链接 三个输入；按 `crawler_suggestions` 预填；显示当前已加入目标；保存并抓取（POST /api/crawler）按钮、移出爬虫列表按钮；
  - 爬虫状态/进度（运行中轮询）；`crawler_works` 完整作品网格（点击外部打开或放大），显示数量；没有抓取时显示简洁空状态；
  - 既有的编辑入口仍可用；不要出现小红书/Chrome 相关文案。
- 爬虫列表页：顶部统计/操作（全部重爬、Eagle 同步状态）；按画师分组列出目标、作品数、最近抓取、状态；运行中显示任务进度（轮询 `/api/crawler`）；可进入画师详情查看完整作品；空状态简洁引导。
- 设置页：全年龄筛选开关（`safe_mode`）与说明（“关闭后允许 R-18 / sensitive 内容”）；保留原有自动同步、间隔、来源、Eagle 同步选项、下一次同步时间等，但去掉冗长说明；当前用户设置 `enabled=false, sources=[], sync_eagle=false` 不应被重置。
- 仅用原生 JS（无外部 CDN）；保持 `/api/...` 调用与 toast；所有 URL 经 `encodeURIComponent` 等安全转义。

## 7. 验收

- 至少验证：设置 safe_mode 开关可保存并回显；详情页抓取 Pixiv（Aimeeリア 24048889，10 件）完整作品；Eagle 只出现完整作品、旧 185 预览被回收；删除/移出画师清理干净；custom_links 增删；open-url；原 133 项基础功能回归；桌面/移动布局截图。

