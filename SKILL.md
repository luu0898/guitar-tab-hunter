---
name: guitar-tab-hunter
description: 全网搜集合成"某作者/品牌/歌手/系列"的吉他谱（指弹谱、独奏谱、弹唱谱），按来源核对、去重、分「指弹谱 / 弹唱谱」两类合成 PDF，并生成 manifest、来源说明.txt 与 曲谱目录.csv。当用户要求找谱、下谱、补谱、对某个品牌或作者（如"大树音乐屋""某某编配"）的吉他谱进行全网搜集或查漏补缺时使用本技能。
agent_created: true
---

# 吉他谱全网猎取与分类（guitar-tab-hunter）

把散落在各曲谱站（吉他社、吉他帮、吉他堂、吉他屋、吉他派、吉他园地、E小调、我爱吉他网、谱大师、吉他66、91吉他谱…）的同一作者/品牌的谱子找全，核清来源，去重分类，每首合成一个 PDF，并输出可追溯的清单与说明。

## 输入与输出

- 输入：目标名（品牌/作者/歌手，含别名与常见写法）、输出目录（用户没指定时沿用其偏好盘位，如 `G:\音乐文件夹\<目标>吉他谱`）、可选：只要指弹谱或全部类型。
- 输出目录结构：
  ```
  <输出目录>/
    指弹谱/<歌名>.pdf
    弹唱谱/<歌名>.pdf
    来源说明.txt
    曲谱目录.csv
  <工作区>/<target>/manifest.json       # 每条: song, artist, type, pages, pdf, size, source, id, url, title
  <工作区>/<target>/cache/<site>/...     # 页面缓存，保证可续跑
  ```
- 依赖：Python 3 + `pillow` + `img2pdf`。若 import 报错，先执行 `python -m pip install pillow img2pdf`。

## 流程

### 1. 定位工作区与清单
- 若已有 manifest（用户是来"补漏/再找找"），**先读 manifest 得出已有 `(type, song)` 集合**，只下载新条目，绝不覆盖旧 PDF（除非刻意更新元数据）。
- 若无，新建 `<工作区>/<target>/manifest.json`（初始 `[]`）；并加载 `scripts/tabkit.py` 的 `SRC_NAMES`，新站点先补充显示名。

### 2. 铺开站点，逐站扫描
详细入口、字段、图片规则、坑见 `references/sites.md`（必读，包含 13 个站的实测参数）。执行要点：
- 每站按「先拿全站/栏目/标签/搜索清单 → 缓存到磁盘 → 再筛」三步走，抓取脚本保持在 `<工作区>/<target>/` 下，抓取结果落 JSON，方便中断续跑。
- 按站选择筛选顺序：能按作者/来源直接搜的直接搜；只有详情页带来源的，逐篇抓详情后用 `meta description`/「来源：」/「曲谱来源：」/ 图片 alt 判定；标题带 `指弹|独奏|fingerstyle` 的可先筛标题。
- 务必区分「来源=目标」与「正文仅提及目标」；后者不算，记入排除清单。
- 并发与反爬按 `references/sites.md` 的「并发与反爬经验值」；有 WAF 的站降速、退避，出现人机验证先停。
- 对打不开的站（详情超时、仅 WebFetch 可读文字、微信公众号推文），如实单列为「无法批量下载」，不要伪造或漏报。
- 单站命中后立即写 `hits_<site>.json`；多轮结果合并成「候选清单」：`id, title, song, artist, type, site, url, imgs(可后补), 状态(已入库/重复/待下)`。

### 3. 分类
- 指弹谱：标题/栏目含「指弹、独奏、fingerstyle、指弹吉他谱、指弹教学」。
- 弹唱谱：标题含「弹唱、弹唱六线谱、和弦谱、C调/原调弹唱」或正文为歌词+和弦。
- 同一首歌两种版本**各自保留**；同一歌名不同歌手/版本用括号区分，如 `唯一 (王力宏)`。
- 拿不准时看该站栏目路径（如 `/zhitan`、`/jtduzou` = 指弹）或谱面是否带歌词。

### 4. 下载与合成（统一走 tabkit.py）
取到原图 URL 列表（按页序排好）后，单首或批量调用：
```bash
python <skill>/scripts/tabkit.py add \
  --manifest <ws>/<target>/manifest.json --out "<输出目录>" --work <ws>/<target> \
  --type 指弹谱 --song "兰亭序" --artist "周杰伦" \
  --source jitahome --id 2174 --url "https://www.jitahome.com/2174.html" \
  --title "兰亭序吉他谱_周杰伦_吉他指弹独奏谱_指弹视频教程讲解" \
  "https://cdn.jitahome.com/public/....jpg" "https://cdn.jitahome.com/public/....jpg"
```
批量：把候选整理成 `[{"song","artist","type","source","id","url","title","imgs":[...]}]` 存 JSON 后
`python <skill>/scripts/tabkit.py batch --manifest ... --out ... --work ... --file new.json`。
- tabkit 自动处理：`(type, 归一化歌名)` 去重、Referer 防盗链、非 RGB/PNG 转白底 JPEG q95、`img2pdf` 合成、写 manifest。
- 歌名用 `tabkit.clean_song(title)` 后再人工把关：去掉《》书名号与「指弹吉他谱/独奏六线谱/教学」等后缀；同一歌名不同歌手加括号。
- 图片必须按原页序传入；若排序错乱，PDF 页序就错。

### 5. 校验
```bash
python <skill>/scripts/tabkit.py check --manifest <ws>/<target>/manifest.json --out "<输出目录>"
```
确认：无重复键、无缺失 PDF、size 一致、各类型文件夹 PDF 数=manifest 数。旧条目被同名新版覆盖时要同步修正其元数据。

### 6. 生成说明文档
```bash
python <skill>/scripts/tabkit.py docs --manifest <ws>/<target>/manifest.json --out "<输出目录>" \
  --title "大树音乐屋 吉他谱合集" --notes notes.txt
```
`notes.txt` 写各站扫描口径与无法收录的说明（如 91jtp 被墙、公众号仅推文）。生成 `来源说明.txt` 和 `曲谱目录.csv`。

### 7. 汇报与记忆
- 向用户汇报：新增/总数（按类型）、来源分布、拿不到的清单与原因、文件位置。
- 把新结论（目标完成度、不可达站点、输出目录）追加到工作区 `.workbuddy/memory/YYYY-MM-DD.md`。

## 常见陷阱

- **同名覆盖**：不同来源同名时 manifest 已存在的条目不要再走 `add`（会被判重跳过）；若确实要用新图替换，单独重跑并更新该条 `source/id/url/title/size`。
- **标题即歌名**：`《X》指弹吉他谱_歌手_...` 要先去《》再按 `_` 拆歌手。
- **图片混入杂图**：只取正文容器内大图，过滤站标、二维码、扫码头像、推荐位、`data:` 占位。
- **分页**：列表页只给前 N 条就以为抓全——先找「尾页/共 N 页/sitemap 总数」核对，再决定扫全还是扫新。
- **增量补漏**：用户二次来问时，优先扫「新 ID/新发布 + 上轮标记未覆盖的站点」，别重复全站重抓。
- **未确认的替代下载**：91jtp 这类站点仅正文可读时，不要用其他站的同曲谱冒充其来源；不同站即使同曲也可能编配不同。

## 附：尤克里里指弹谱每日监控（the-x.cn + ukuleleba.com）

`scripts/thex_ukulele_monitor.py` 增量监控两个站点的尤克里里指弹谱，新谱自动下载到
`G:/音乐文件夹/尤克里里指弹谱/<作者>/<歌名>.pdf`（同名不同版本用 `<歌名> (曲谱ID).pdf`）：
- `https://ukulele.the-x.cn/acting/solo`（状态 `state/thex_ukulele/`）
- `https://www.ukuleleba.com`（尤克里里吧，sitemap 增量 + 新旧模板解析，状态 `state/ukuleleba/`）

用法与两站要点见 `references/thex-ukulele-monitor.md`。
