# 尤克里里指弹谱 · 每日增量监控（ukulele.the-x.cn + ukuleleba.com）

## 一句话

`scripts/thex_ukulele_monitor.py`：每天检查两个尤克里里谱站点的指弹谱板块，把曲谱库（`G:\音乐文件夹\尤克里里指弹谱`）里没有的新谱
抓谱图 → 转 JPEG + img2pdf → 存入 `G:\音乐文件夹\尤克里里指弹谱\<作者>\<歌名>.pdf`，状态/缓存/日志自动更新。

- 站点 1：`https://ukulele.the-x.cn/acting/solo` 列表页（趣弹音乐 / 桃子鱼仔 / 白熊音乐等），状态在 `state/thex_ukulele/`。
- 站点 2：`https://www.ukuleleba.com`（尤克里里吧，WordPress），状态在 `state/ukuleleba/`。

```bash
python scripts/thex_ukulele_monitor.py                    # 日常增量：两个站点都检查
python scripts/thex_ukulele_monitor.py --site thex        # 只查 ukulele.the-x.cn
python scripts/thex_ukulele_monitor.py --site ukuleleba   # 只查 ukuleleba.com
python scripts/thex_ukulele_monitor.py --dry-run          # 只扫描报告，不下载
python scripts/thex_ukulele_monitor.py --full-scan        # the-x 全量扫全部列表页（补漏/重建基线）
```

---

## 站点 1：ukulele.the-x.cn

### 站点要点（实测 2026-12）

- 指弹列表：`/acting/solo`、`/acting/solo/<页码>`，20 条/页，共 132 页 2630 条；按「最近更新」混排（旧 ID 也会出现在前几十页），
  新条目一般在第 1 页。条目：`<div class="music-score-item">` → `/ukulele/<id>/Solo/<歌名>`。
- 详情页：`<h1>` 歌名；`detail-head` 内第一个 `/author/` 链接 = 公众号/作者（对应本地文件夹名：
  桃子鱼仔ukulele / 趣弹音乐 / 白熊音乐 / 胖子哇Ukulele / 番茄尤克里里 / 喵了个艺）；
  `<span class="song-author">` 原唱；谱图在左侧 `<div class="images">` 内的 `<img src>`（按 DOM 顺序即页序）。
  ⚠ 不要抓右侧「TA的更新 / 随机曲谱」里的缩略图。
- 图片 CDN：`ukulele-cdn.pi.the-x.cn:8090/images/..`（webp，约 200KB/页，1980×2803）；`src` 里可能带 `xx//HASH.webp` 双斜杠，规整成单斜杠可下。
  2023 年一批老谱（id 4484–4540）详情页能打开但 CDN 图片 404（含列表封面），站点资源本身已失效，无法下载。
- 反爬：短时间高频请求后详情页会短暂返回 404；脚本已加请求间隔（0.6s）与退避。
- 状态：`state/thex_ukulele/state.json`（`seen`：in_library / downloaded / no_image / img_dead；`pending`：失败待重试），
  日志 `run.log`、`last_report.txt`，图片缓存 `cache/dl/<id>/`。

### 基线（2026-12-17 建立）

- 站点 Solo 2630 条；本地库已有 2616 条（in_library）。
- 未入库 14 条：24186 Jingle Bells（2026-12-16 新增）已下载 → `桃子鱼仔ukulele/Jingle Bells.pdf`；
  3 条详情页无谱图（24094 蜚蜚、23420 a broken heart heals with time、23082 奇思妙想喜羊羊）；
  10 条 CDN 图片失效（4484、4493、4494、4496、4511、4512、4515、4524、4537、4540）。

---

## 站点 2：ukuleleba.com（尤克里里吧）

### 站点要点（实测 2026-12）

- **枚举**：`/sitemap.xml` → `sitemap-1..5.xml`（4196 篇帖子，`<loc>` 为 `/<id>.html`，按 `lastmod` 倒序，新帖在 `sitemap-1` 最前）。
  脚本每次读全部子 sitemap，与 `state/ukuleleba/state.json` 的 `seen` 比对；不在 `seen` 里的 ID 即新帖，逐篇抓详情。
- **首页列表**：首页「上拉加载更多」= POST `/wp-admin/admin-ajax.php`（`action=loadmore&query=<首页 wp.query>&page=N`），
  18 条/页按发布时间倒序，共 233 页 4178 条（比 sitemap 少 18 条置顶帖，所以枚举仍以 sitemap 为准）。列表仅用于**首次基线**
  按标题初筛（标题含「指弹/独奏/fingerstyle」或发布日期 ≥ 2025-01-01 的逐篇核对），日常增量不再拉列表。
- **详情页两版模板混用**：
  - 新版（约 2025 年后的帖子，右侧有 `right-puinfo` 信息卡）：`h2.song-title` 歌名、`p.song-artist` 歌手、
    `类型：` 字段（`指弹谱` / `弹唱谱`，**以此为准**）、`来源：` 字段（公众号）、谱图是 `img.post-img`（按 DOM 顺序即页序）。
  - 旧版（无 `right-puinfo`）：`h1.atitle` 帖子标题、`.article-author` 里 `来源：XXX`、侧栏 `h3.asong-title`/`p.asong-artist`
    （部分老帖没有，则从标题提取歌名：`《X》` 取书名号内，否则截掉「尤克里里/ukulele/指弹谱/独奏…」后缀）；
    类型无字段，按标题含 `指弹|独奏|fingerstyle` 判定（排除只有「吉他谱」没「尤克里里」的帖子；注意 `Solo` 是歌名，
    不能当关键词）。
  - 旧版谱图：`div.left-area.entry-content` 内 `img.ukuleleba.com/wp-content/uploads/...` 的图，优先取
    class 带 `wp-image-` 的（排除视频封面 `single-video-pic`、头像、以及 2019 年插入的无 wp-image 杂图）；
    `alt` 含「吉他」的图（同帖附带的吉他谱）排除；顺序按 DOM。
  - **混合帖**（标题同时有「弹唱」和「指弹/独奏」）：先看曲谱库是否已有（多数 the-x 已收录）；没有的再按 `alt` 含「指弹/独奏」
    筛页——筛到就下；筛不到（老帖图片无 alt）记为 `manual`「混合帖待人工」，不瞎猜页序。
  - 图片 URL 常带 `?x-oss-process=image/format,jpg`，下载时保留 query；alt/文件名里的 `&#039;` 等实体要 `html.unescape`。
- **作者（来源）目录映射**：`来源` 即公众号/编配者，直接对应本地作者文件夹；`桃子鱼仔教室`/`桃子鱼仔` → `桃子鱼仔ukulele`，
  `胖子哇` → `胖子哇Ukulele`，其余同名对应（白熊音乐 / 趣弹音乐 / 喵了个艺 / 番茄尤克里里 …）；
  其他来源（闲识音、莉莉克丝、小小凤尤克里里、网络转载…）在曲谱库新建同名文件夹并在报告里提示。
- **去重（跨站）**：作者目录树内已有同名（`norm_key` 相同，忽略 `(id)` 后缀）且不是本监控下载的文件 → 视为曲谱库已有
  （ukuleleba 与 the-x 大量同源，避免重复入库），记 `in_library`；同名文件若都是本监控此前下载的 → 同名不同版本，
  存 `<歌名> (曲谱ID).pdf`；没有同名 → `<歌名>.pdf`。已知局限：中英文别名（如「圣诞快乐劳伦斯先生」vs
  「Merry Christmas Mr. Lawrence」）按名字匹配不到，可能各存一份。
- **状态**：`state/ukuleleba/state.json`（`seen`：downloaded / in_library / no_image / img_dead / manual / not_solo；
  `pending`：失败待重试；`baseline_done`：首次基线标记），日志 `run.log`，汇总 `last_report.txt`，
  详情页缓存 `cache/html/<id>.html`，图片缓存 `cache/dl/<id>/`。
- 反爬不严：详情页 0.25s 间隔即可，不需要代理。

### 基线（2026-12-18 建立）

- sitemap 4196 条全部核对完毕：按标题初筛直接判非指弹 3366 条；逐篇核对候选 830 条 → 下载入库 182 条（324 页，约 163MB），
  曲谱库已有跳过 362 条，核对后仍为弹唱/非指弹 284 条，弹唱+指弹混合帖图片无标记、待人工 2 条
  （13838 Close To You（艺艺萌）、22027 铃儿响叮当（猫咪音乐）），无谱面图/图片失效/失败 0 条。
- 新增作者文件夹 37 个（邱文辉 34、小小凤尤克里里 15、莉莉克丝、靠谱ukulele、闲识音、小鱼吉他屋、Pillow 等）。
- 详细清单见 `state/ukuleleba/last_report.txt` 与 `run.log`。
- 注意：ukuleleba 的帖子 ID 与 the-x 的曲谱 ID 数值范围重叠，**不能**用文件名里的 ` (id)` 后缀判重（脚本已只认本监控
  自己下载的文件）；中英文别名（如「圣诞快乐劳伦斯先生」vs「Merry Christmas Mr. Lawrence」）按名匹配不到，可能各存一份。

---

## 归类与命名规则（两站共用）

- 作者目录：与作者/来源同名（ukuleleba 经上表映射）；未知作者自动新建文件夹并在报告里提示。
- 简单谱：趣弹音乐按标题标记归 `简单谱/单音谱|一指禅|简单版与入门版`（与 `趣弹音乐/分类说明.txt` 一致）；
  其他作者标题含「单音」才归 `简单谱`，其余留在作者根目录。
- 同名冲突：the-x 按原规则存 `<歌名> (<id>).pdf`；ukuleleba 见上「去重（跨站）」。

## 自动化

- 每日运行 `python scripts/thex_ukulele_monitor.py`（automation id `1b643d75-e912-4876-a794-b633ff25674b`，每天 09:00）。
- 报告分两段：`=== ukulele.the-x.cn 指弹谱（Solo） ===` 与 `=== ukuleleba.com（尤克里里吧） ===`；某站运行出错会单独标
  `[运行出错]` 并继续跑另一站，退出码非 0。
