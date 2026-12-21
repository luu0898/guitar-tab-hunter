# 曲谱站采集手册（实测记录）

以「大树音乐屋」为目标时实测于 2026-12；站点结构可能变化，抓取前先取 1 个样本页确认字段。
通用约定：直连（忽略系统代理）、UA 用桌面 Chrome、并发 6–20（有 WAF 的站降到 4–8）、每站结果落盘缓存
（`<work>/cache/<site>/<id>.html`）以便断点续跑和二次筛选。

| 代号 | 站点 | 定位 | 列表/搜索入口 | 命中判定字段 | 图片提取 | 坑 |
|---|---|---|---|---|---|---|
| jitashe | 吉他社 jitashe.org | 论坛帖，图多、质量高 | 标签页 `/tag/<名称>` 及站内搜索；大树相关标签 ID 9232 / 9479 / 39149 / 32611 | 帖子标题/标签 | 帖子正文原图（attach/album 大图） | 标签名可能是「大树音乐屋 / 大树乐器 / 大树音乐」多种写法，要都试 |
| jitabang | 吉他帮 jitabang.com | 作者页按人聚合 | `/pu/140/` 作者页，4 页 72 首 | 作者页归属即命中 | 谱图高清 PNG | 只有作者页，没有站内搜索也可枚举 |
| jitatab | 吉他堂 jitatab.cn | 综合站 | 站内搜索「大树音乐屋」 | 搜索命中/正文来源 | 正文图 | 全站 sitemap 7655 页扫过，无更多命中 |
| jita5 | 吉他屋乐谱网 jita5.cc | 量最大的搬运站 | 列表 `/jitapu/` 全部 9038 篇 `/jitapu/<id>.html` | `meta description` 含「来源于…」或「曲谱来源：大树音乐屋」；注意仅正文提及≠来源 | `div.article_content-box` 内 `<img src>` | 标题后缀多（指弹吉他谱/独奏六线谱/吉他独奏谱…），要写正则清理歌名；全站逐篇抓约 8400 页 |
| jita5cn | 吉他屋新站 jita5.cn | jita5 分站（指弹专区） | `/fingerstyle/` 列表 + `/fingerstyle/<id>.html`（516 篇） | 页面「吉他谱来源：」/「曲谱来源：」 | 正文图 | 与 jita5 内容有重叠，靠去重 |
| jitapai | 吉他派 jitapai.com | WordPress | `sitemap.xml` 分片（约 4400 篇）→ 逐篇 | `og:author` 或页面「来源：」含大树 | `pic.jitapai.com/images/...` 原图，`<img alt="… - 第N张">` 按 N 排序 | 扫描要 32 线程并中途落盘，否则进程可能被杀 |
| jitahome | 吉他园地 jitahome.com | WordPress | 搜索是 POST `https://www.jitahome.com/search`，表单字段 `key`；`?s=` 无效。`/wp-json` 403。`/zhitan` 不随 `?page=` 翻页。另有连续系列 ID `/<id>.html`（大树系列集中在 2164–2191 等）可扫段 | 正文含「大树音乐」或图片 `alt="…大树音乐屋-N"` | `cdn.jitahome.com/public/...`，alt 末尾 `-N` 为页序 | WAF 限速：并发 ≤6，失败退避；按 ID 扫段较慢 |
| jitacang | 吉他仓库 jitacang.com | EmpireCMS | 搜索必须 POST `/e/search/index.php`，body `keyboard=<词>&show=title&tempid=1&tbname=news&mid=1&dopost=search`；302 到 `/search/<searchid>-0.html`（该地址 GET 404），结果实际用 `/e/search/result/?searchid=<id>&page=N` 翻页 | 搜索结果标题/正文来源 | 正文图 | 需要记录 searchid 再分页 |
| em357 | E小调吉他 em357.com | 静态栏目 | 指弹栏目 `/zhitan.html`、`/zhitan-<n>.html`（23 页）；动态谱 `/dongtaipu-<n>.html`（12 页）；详情 `/gtp/<id>.html` | 正文含「大树音乐」 | `<img class="dp-pic-img" src>` | 歌名/歌手在列表页 `song-name` / `song-singer` |
| iloveguitar | 我爱吉他网 iloveguitar.cn | 静态站 | 指弹专题 `/special/zhitanpu/?page=<n>`（14 页 279 篇）；详情 `/tab/<id>.html` | 页面「来源：大树音乐屋」（注意别整页搜「大树」被侧栏推荐误伤，要定位到来源字段） | `static.iloveguitar.cn/webp/static/upload/...`，只要 `width="353"`/`height="500"` 的大图 | 中文页面可能是 GBK/UTF-8 混杂，先确认编码 |
| jtp100 | 谱大师 jtp100.com | EmpireCMS | 指弹 `/jtduzou/index_<n>.html`（11 页） | 正文含「大树音乐」 | `/d/file/` 或 `/file/p/` 图，按 alt 尾号 `-N` 排序 | — |
| jita66 | 吉他66 jita66.com | EmpireCMS | `/zhitan/index_<n>.html`（32 页）；详情 `/zhitan/<id>.html` | 正文含「大树音乐」 | `/d/file/` 图，alt 尾号 `-N` 排序 | — |
| 91jtp | 91吉他谱 91jtp.com | WordPress/RiPro | 指弹标签 `/tag/指弹谱/page/<n>`（约 360 页 7040 条）；详情 `/<id>.html`；`wp-json` 401；站内搜索有 WAF | 正文「曲谱来源：大树音乐屋」 | 图片在 `pic.91jtp.com/uploads/YYYY/...` | **详情页 `www.91jtp.com` 常对数据中心/本机网络超时**（图片 CDN 却可达）；WebFetch 只能读到文字，拿不到图片链接；OSS 不可列举。仅能记录候选 |
| 微信 | 微信公众号「大树音乐屋」 | 原创来源 | 按首字母索引的指弹合集推文 | 推文内标注 | 只能人工从推文保存图片 | 无公开图片直链，无法批量抓取 |
| ukuleleba | 尤克里里吧 ukuleleba.com | WordPress，尤克里里谱（弹唱/指弹混站） | `sitemap.xml`→`sitemap-1..5.xml`（4196 篇）；详情 `/<id>.html` | 新版模板：`h2.song-title`、`p.song-artist`、右侧 `right-puinfo` 的「来源/类型」字段（`类型：指弹谱`）；旧版模板：`来源：` 文本 + 标题含 指弹/独奏 | 新版：`img.post-img`（`img.ukuleleba.com`）；旧版：`div.left-area.entry-content` 内全部 `img.ukuleleba.com`，排除 `single-video-pic`，按 alt 尾号 `-N` 排序 | 新旧两版模板混用（约各半）；旧版常把弹唱+指弹拼一帖，需按 alt 含「指弹/独奏」筛页，无 alt 的混合帖人工定页；文件名含 `&#039;` 需 `html.unescape`；去重别名多（5↔五、英文↔中文、の↔的） |

## 通用套路（找某作者/品牌某类型谱子）

1. **先收全站清单**：sitemap / 列表分页 / 标签页 / 作者页，把 `id → 标题/URL` 落盘成 JSON。
2. **两种筛选顺序**（按站点给的信息选）：
   - 列表标题就能看出类型的（指弹/独奏题）→ 先按标题筛，再逐篇核对来源；
   - 来源只在详情页的 → 只能逐篇抓详情，从 meta description / 来源字段 / 图片 alt 判定。
3. **排除「仅提及」**：正文里出现品牌名（相关推荐、文末鸣谢）不算；必须来源字段/作者/图片水印 alt 指向目标。
4. **类型判定**：标题含 `指弹|独奏|fingerstyle|指弹吉他谱` → 指弹谱；含 `弹唱|和弦|弹唱六线谱|C调/原调` 等 → 弹唱谱；同名曲两种版本各自保留。
5. **图片顺序**：优选用页面里自带的页序标记（alt `-1..-N`、`第N张`），没有就按 DOM 顺序；排除 logo、二维码、作者头像、推荐帖缩略图、试听播放器。
6. **落盘再合成**：原图先缓存；`tabkit.py add/batch` 负责去重、转 JPEG、合成 PDF（`img2pdf` 无损嵌入 JPEG，RGB 直通，PNG/带透明通道转白底 JPEG q95）。

## 并发与反爬经验值

- 静态站（jita5 / em357 / iloveguitar / jtp100 / jita66）：12–20 线程稳定。
- WordPress（jitapai）：32 线程，分段落盘。
- 有 WAF（jitahome、91jtp 搜索）：4–8 线程 + 0.3–1s 退避；出现 403 人机验证立即降速，不要硬怼。
- 详情页被墙但图片 CDN 可解析时：先确认 CDN 能否 curl 200，再评估是否值得从别处拿图片 URL。
