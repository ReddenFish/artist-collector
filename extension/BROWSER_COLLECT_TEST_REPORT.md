# 浏览器采集内容脚本 fixture 测试报告（browser_collect.js）

- 生成时间：2026-12-20 00:06:10
- 被测文件：`extension/content/browser_collect.js`（SHA256 `88eba275c3416839…`）
- 测试脚本：`tools/test_browser_collect_fixture.py`
- 浏览器：Playwright Chromium `chrome.exe`（headless，阻断全部外网请求；页面 fetch 全为 mock）
- 总计：**17/17 通过**，0 失败，262 条断言，耗时 6.3s

## 测试项

| 结果 | 测试 | 断言数 | 耗时 |
| --- | --- | ---: | ---: |
| PASS | X DOM 提取：资料/原图/去重/limit/滚动加载/稳定 key | 44 | 2330ms |
| PASS | X limit=3 提前截断且 partial=false；preview 上限 6 / crawl 上限 120 | 4 | 185ms |
| PASS | X 登录墙 / Something went wrong / 空页面 → 中文明确错误 | 18 | 156ms |
| PASS | X 无媒体作品：返回空 works + 说明，不报错；非 AC_BROWSER_JOB 消息不拦截 | 8 | 166ms |
| PASS | X 达到最大滚动次数：partial=true + 停止原因 | 6 | 165ms |
| PASS | Pixiv 基础：资料+多页/单图展开+R18 元数据+limit 截断+串行限速 380ms | 73 | 164ms |
| PASS | Pixiv 滚动懒加载：初始 2 件 → 滚动补到 6 件并逐件串行抓详情 | 10 | 185ms |
| PASS | Pixiv 主区排除：aside/推荐/related/bookmark_add/重复链接；回退 main | 1 | 177ms |
| PASS | Pixiv 429：立即停止后续请求，返回已有结果 + errors + partial + 因限速说明 | 9 | 189ms |
| PASS | Pixiv 429/403 首次即失败：ok:false + 错误说明；401 提示重新登录 | 21 | 210ms |
| PASS | Pixiv captcha 异常页：立即停止并保留已有作品 | 6 | 171ms |
| PASS | Pixiv 时间预算：达到上限即停，partial=true + note「因限速仅采集前 N 件」 | 6 | 194ms |
| PASS | Pixiv 分页接口失败：保留首图兜底 + errors + partial | 13 | 194ms |
| PASS | Pixiv 登录墙 / 空页面超时 / 验证码页：中文明确错误，不泄漏 Cookie | 15 | 174ms |
| PASS | 小红书不抓作品；其他站点通用封面兜底；不支持平台明确报错 | 16 | 492ms |
| PASS | 纯函数：原图 URL / 计数解析 / limit / 平台 URL / 限速常量 | 8 | 202ms |
| PASS | 直接调用 collect：无效 job/非法 uid/opts 超时，错误均为中文 Error | 4 | 160ms |

## 覆盖要点

- X：资料（display name/handle/bio/avatar/关注数「1.2万」→12000）、`[data-testid="tweetPhoto"] img` 按 status 链接分组、原图 `?format=...&name=orig`（保留已有 format，缺省 jpg）、同推文重复图去重、跨轮稳定 `twitter_<tweetid>_<mediaIndex>` key、limit=6 截断、渐进滚动触发懒加载、无 tweetText 兜底标题、登录墙/Something went wrong/空页面中文错误、无媒体空结果、达到最大滚动次数 partial+note。
- Pixiv：主作品区容器优先（排除 aside/推荐/related/bookmark_add/重复/0）、滚动懒加载补齐到 limit、串行 `/ajax/illust/<id>?lang=zh` + `/pages?lang=zh`、每次请求间 sleep 380ms（350–500ms 区间断言、精确次数 = 请求数-1）、多页展开 key `pixiv_<id>_p<idx>`（work_id=key）与单图 key `pixiv_<id>`（work_id=id）、R18 `xRestrict`/`rating`/tags 原样保留、limit 按图片数截断（preview 最多 6，crawl 最多 120）、429/403/401/captcha 立即停止并返回已有结果+errors+partial+「因限速仅采集前 N 件」、无已有结果时 ok:false、时间预算（默认 crawl 240s / preview 55s）、分页接口失败首图兜底、登录墙/超时/验证码中文错误。
- 其他：小红书明确不抓作品（ok:false 中文说明）、ArtStation 等通用封面兜底、未知平台明确报错、`AC_BROWSER_JOB` 监听器 return true 异步 sendResponse、非本消息 return false 不拦截。

## 说明与已知限制

- 全程不访问真实社交站：Playwright 路由阻断一切非 data/about 请求；Pixiv 的 `window.fetch` 被页面内 mock 替换；X 的图片加载被阻断，尺寸走 `width/height` 属性（真实环境优先 `naturalWidth/naturalHeight`）。
- 测试通过 `window.__AC_BRIDGE_SLEEP__` 注入零等待，仅记录每次 sleep 的毫秒参数（断言 380ms 与调用次数）；真实运行按真实定时器等待。
- X 走 `/media` 页；登录墙/账号不存在/加载失败统一返回「请确认 Chrome 已登录 x.com 且可打开 @<handle>」。X 滚动上限 30 轮、连续 3 轮无新增即停；达上限仍不足 limit 时 partial=true，确已页面底部且高度不再增长则视为自然结束。
- Pixiv 详情串行、每次间隔 380ms；crawl 总预算 240s，preview 55s（background 超时 preview 60s / crawl 260s）。达到上限时返回已得 works + `partial:true` + note「因限速仅采集前 N 件」；若一件都没完成则抛中文错误。
- 小红书不自动采集作品；bilibili/weibo/artstation/mihuashi/gelbooru 仅通用 og:image 封面兜底（后台可暂不派发这些平台）。
- DOM 选择器基于 2026-12 已知 X/Pixiv 页面结构；真实站点改版时需更新选择器。分页接口失败时首图以单图 key `pixiv_<id>` 兜底并标 partial/errors；分页 429 时丢弃当前未完成作品、仅保留此前完整作品。
- 采集层不做 safe_mode 过滤：R18 标记、tags 完整保留，由后端按 safe_mode 过滤。Cookie 由页面上下文 fetch 自动携带，脚本不读取/不打印/不保存 Cookie。
