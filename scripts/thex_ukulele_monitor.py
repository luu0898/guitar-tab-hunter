#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
thex_ukulele_monitor.py
-----------------------
每日增量监控两个尤克里里指弹谱站点：
  1) https://ukulele.the-x.cn 的「指弹谱（Solo）」板块：
     - 扫描指弹谱列表页，发现本地曲谱库（G:\\音乐文件夹\\尤克里里指弹谱）里没有的新条目；
     - 抓详情页，取谱面图片（<div class="images"> 内 <img>，按 DOM 顺序），转 JPEG 后 img2pdf 合成单份 PDF；
     - 状态、缓存与日志落在 state/thex_ukulele/ 下。
  2) https://www.ukuleleba.com（尤克里里吧）的指弹谱：
     - 通过 WordPress sitemap 枚举全部帖子，与 state/ukuleleba/state.json 比对发现新条目；
     - 详情页区分新旧两版模板：新版按右侧「类型：指弹谱」判定并取 img.post-img，旧版按标题含「指弹/独奏/fingerstyle」
       判定并取正文 div.left-area.entry-content 内含 wp-image 的谱图（排除视频封面、吉他谱图）；
     - 状态、缓存与日志落在 state/ukuleleba/ 下。
  两个站点都按作者归入「G:\\音乐文件夹\\尤克里里指弹谱\\<作者>\\」，转 JPEG 后 img2pdf 合成 PDF；支持断点续跑。

用法:
  python thex_ukulele_monitor.py                 # 日常增量（两个站点都检查）
  python thex_ukulele_monitor.py --site ukuleleba  # 只检查 ukuleleba.com
  python thex_ukulele_monitor.py --site thex       # 只检查 ukulele.the-x.cn
  python thex_ukulele_monitor.py --full-scan     # 全量扫描（首次建基线/补漏用）
  python thex_ukulele_monitor.py --dry-run       # 只扫描报告，不下载
"""
import argparse
import datetime
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tabkit  # noqa: E402  同目录工具箱：http_get / safe_name / norm_key / img_to_jpeg_bytes
import img2pdf  # noqa: E402

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

BASE = 'https://ukulele.the-x.cn'
UA = tabkit.UA
OUT_ROOT = r'G:\音乐文件夹\尤克里里指弹谱'
STATE_DIR = os.path.normpath(os.path.join(HERE, '..', 'state', 'thex_ukulele'))
STATE_FILE = os.path.join(STATE_DIR, 'state.json')
LOG_FILE = os.path.join(STATE_DIR, 'run.log')
LAST_REPORT = os.path.join(STATE_DIR, 'last_report.txt')
CACHE_DIR = os.path.join(STATE_DIR, 'cache')

# ---- ukuleleba.com（尤克里里吧）状态目录与常量 ----
UKB_BASE = 'https://www.ukuleleba.com'
UKB_DIR = os.path.normpath(os.path.join(HERE, '..', 'state', 'ukuleleba'))
UKB_STATE_FILE = os.path.join(UKB_DIR, 'state.json')
UKB_LOG_FILE = os.path.join(UKB_DIR, 'run.log')
UKB_LAST_REPORT = os.path.join(UKB_DIR, 'last_report.txt')
UKB_CACHE_DIR = os.path.join(UKB_DIR, 'cache')

# ukuleleba「来源」→ 曲谱库作者文件夹名（其余来源按原名建/用文件夹）
# 同公众号常见异写（简繁、带不带「尤克里里/教室」后缀、大小写）合并到同一文件夹
UKB_AUTHOR_MAP = {
    '桃子鱼仔教室': '桃子鱼仔ukulele',
    '桃子鱼仔': '桃子鱼仔ukulele',
    '胖子哇': '胖子哇Ukulele',
    '胖子哇尤克里里': '胖子哇Ukulele',
    '邱文輝': '邱文辉',
    '闲识音学社': '闲识音',
    '靠谱尤克里里': '靠谱ukulele',
    '柠檬音乐课': '柠檬音乐',
    '莉莉克丝Leleex': '莉莉克丝',
    'Hemolele尤克里里实验室': 'Hemolele',
    '小小凤工作室': '小小凤尤克里里',
    '小小凤教室': '小小凤尤克里里',
    '小小凤ukulele教室': '小小凤尤克里里',
    'TODO': 'TODO尤克里里',
    '歌芮拉': '歌芮拉尤克里里',
    '一树一花': '一树一花尤克里里',
}
UKB_AUTHOR_MAP_L = {k.lower(): v for k, v in UKB_AUTHOR_MAP.items()}
UKB_SOLO_RE = re.compile(r'指弹|独奏|fingerstyle', re.I)
UKB_MIXED_RE = re.compile(r'弹唱')
# 新版模板（右侧带「类型：指弹谱/弹唱谱」字段）集中在近一两年，基线时这段时间的帖子逐篇核对类型
UKB_RECENT_SINCE = '2025-01-01'

OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 趣弹音乐简单谱细分（依据「趣弹音乐/分类说明.txt」）
QT_SIMPLE_RULES = [
    (('单音',), os.path.join('简单谱', '单音谱')),
    (('一指禅',), os.path.join('简单谱', '一指禅')),
    (('简单版', '入门版', '二指禅'), os.path.join('简单谱', '简单版与入门版')),
]

ZERO_WIDTH_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\ufeff]')


# ------------------------------------------------------------------ 基础 IO

def now_str():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def today_str():
    return datetime.date.today().isoformat()


def clean_title(s):
    s = ZERO_WIDTH_RE.sub('', s or '')
    s = s.strip()
    return tabkit.safe_name(s)


def fetch(url, tries=4, timeout=30, delay=0.6):
    """带节流与退避的抓取。站点对短时间高频请求会短暂返回 404/403，需放慢并拉长退避。"""
    last = None
    for i in range(tries):
        time.sleep(delay)
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': BASE + '/'})
            with OP.open(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:  # noqa
            last = e
            code = getattr(e, 'code', None)
            if code in (403, 404, 429, 503):
                time.sleep(4.0 * (i + 1))      # 大概率是限流，等久一点
            else:
                time.sleep(1.0 + i * 1.5)
    raise last


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding='utf-8') as f:
            return json.load(f)
    return {'seen': {}, 'created': now_str()}


def save_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


# ------------------------------------------------------------- 列表/详情解析

def parse_list(h):
    out = []
    for blk in re.split(r'<div class="music-score-item">', h)[1:]:
        m = re.search(r'href="(/ukulele/(\d+)/(\w+)/[^"]*)"', blk)
        if not m:
            continue
        if m.group(3) != 'Solo':          # 只要指弹谱
            continue
        rid = int(m.group(2))
        url = htmllib.unescape(m.group(1))
        h2 = re.search(r'<h2><a[^>]*>(.*?)</a></h2>', blk, re.S)
        title = htmllib.unescape(re.sub(r'<[^>]+>', '', h2.group(1))).strip() if h2 else ''
        am = re.search(r'<span class="author">([^<]*)</span>', blk)
        author = htmllib.unescape(am.group(1)).strip() if am else ''
        sa = [htmllib.unescape(x).strip() for x in re.findall(r'<span class="song-author">([^<]*)</span>', blk)]
        out.append({'id': rid, 'title': clean_title(title), 'author': author,
                    'song_author': sa, 'url': url})
    return out


def has_next(h):
    return bool(re.search(r'href="/acting/solo/\d+">Next<', h))


def parse_detail(h):
    """返回 {title, author, song_author, imgs}"""
    d = {}
    m = re.search(r'<h1>(.*?)</h1>', h, re.S)
    d['title'] = clean_title(htmllib.unescape(re.sub(r'<[^>]+>', '', m.group(1)))) if m else ''
    # 作者：detail-head 内第一个 /author/ 链接
    i = h.find('detail-head')
    j = h.find('class="contnet"', i)
    head = h[i:j] if (i >= 0 and j > i) else ''
    am = re.search(r'<a href="/author/[^"]*">\s*([^<]+?)\s*</a>', head)
    d['author'] = htmllib.unescape(am.group(1)).strip() if am else ''
    d['song_author'] = [htmllib.unescape(x).strip() for x in re.findall(r'<span class="song-author">([^<]*)</span>', head)]
    # 谱面图片：只在左侧 <div class="images"> 内取，避开右侧「TA的更新/随机谱曲」缩略图
    imgs = []
    k = h.find('<div class="images">')
    if k >= 0:
        e = h.find('<div class="right-part">', k)
        if e < 0:
            e = h.find('</main>', k)
        seg = h[k: e if e > k else len(h)]
        for mm in re.finditer(r'<img\b[^>]*?\bsrc="([^"]+)"', seg):
            src = htmllib.unescape(mm.group(1)).strip()
            if not src or src.startswith('data:'):
                continue
            if src.startswith('//'):
                src = 'https:' + src
            elif src.startswith('/'):
                src = BASE + src
            sp = urllib.parse.urlsplit(src)
            path = re.sub(r'/+', '/', sp.path)
            src = urllib.parse.urlunsplit((sp.scheme, sp.netloc, path, sp.query, ''))
            imgs.append(src)
    d['imgs'] = imgs
    return d


# --------------------------------------------------------------- 目录与命名

def author_dirs():
    """现有作者文件夹映射（小写->真实名）。"""
    m = {}
    if os.path.isdir(OUT_ROOT):
        for n in os.listdir(OUT_ROOT):
            p = os.path.join(OUT_ROOT, n)
            if os.path.isdir(p) and n not in ('ukulelecn指弹谱',):
                m[n.lower()] = n
    return m


def resolve_author_dir(author, state, new_authors):
    amap = author_dirs()
    key = (author or '').strip().lower()
    if key in amap:
        return os.path.join(OUT_ROOT, amap[key])
    # 去掉空格/大小写差异再试
    for k, v in amap.items():
        if k.replace(' ', '') == key.replace(' ', ''):
            return os.path.join(OUT_ROOT, v)
    name = tabkit.safe_name(author or '') or '其他来源'
    new_authors.add(name)
    return os.path.join(OUT_ROOT, name)


def route_subfolder(author, title):
    """按标题标记（保守规则）决定是否归入「简单谱」子目录；拿不准就留在作者根目录。"""
    t = title or ''
    if author == '趣弹音乐':
        for keys, sub in QT_SIMPLE_RULES:
            if any(k in t for k in keys):
                return sub
        return ''
    if '单音' in t:
        return '简单谱'
    return ''


def all_pdfs_under(folder):
    out = []
    for dp, dn, fn in os.walk(folder):
        for f in fn:
            if f.lower().endswith('.pdf'):
                out.append(os.path.join(dp, f))
    return out


def choose_target(author, title, rid, state, new_authors):
    """返回 (abs_pdf_path, rel_path_from_OUT_ROOT) ；若已存在则返回 (None, ...)"""
    adir = resolve_author_dir(author, state, new_authors)
    sub = route_subfolder(author, title)
    target_dir = os.path.join(adir, sub) if sub else adir
    base = tabkit.safe_name(clean_title(title))
    if not base:
        base = '未命名_%d' % rid
    id_tag = ' (%d)' % rid
    # 该 ID 是否已存在于作者目录树（任何文件名以「 (id).pdf」结尾）
    for p in all_pdfs_under(adir):
        if p[:-4].endswith(id_tag):
            return None, os.path.relpath(p, OUT_ROOT)
    # 同名冲突检查（作者目录树内，去掉 (数字) 后缀后按 norm_key 比较；忽略大小写/标点/空格）
    tkey = tabkit.norm_key(base)
    conflict = False
    for p in all_pdfs_under(adir):
        stem = os.path.basename(p)[:-4]
        stem = re.sub(r'\s*[\(（]\d{2,}[\)）]$', '', stem)
        if tabkit.norm_key(stem) == tkey:
            conflict = True
            break
    name = (base + id_tag if conflict else base) + '.pdf'
    out = os.path.join(target_dir, name)
    if os.path.exists(out):                     # 极端情况兜底
        return None, os.path.relpath(out, OUT_ROOT)
    return out, os.path.relpath(out, OUT_ROOT)


# ------------------------------------------------------------------ 下载合成

def dl_cache_dir(rid):
    d = os.path.join(CACHE_DIR, 'dl', str(rid))
    os.makedirs(d, exist_ok=True)
    return d


class ImageGone(Exception):
    """谱面图片 URL 在 CDN 上 404（站点自身图片已丢失，重试无意义）。"""


def fetch_images(rid, imgs):
    d = dl_cache_dir(rid)
    blobs = []
    for i, u in enumerate(imgs):
        ext = os.path.splitext(urllib.parse.urlsplit(u).path)[1].lower()
        if ext not in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp'):
            ext = '.jpg'
        fp = os.path.join(d, '%02d%s' % (i + 1, ext))
        if not (os.path.exists(fp) and os.path.getsize(fp) > 3000 and os.path.exists(fp + '.ok')):
            try:
                b = tabkit.http_get(u, referer=BASE + '/', timeout=40)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise ImageGone('img 404: %s' % u)
                raise
            if len(b) < 3000:
                raise RuntimeError('image too small (%d bytes): %s' % (len(b), u))
            with open(fp, 'wb') as f:
                f.write(b)
            with open(fp + '.ok', 'w') as f:
                f.write(str(len(b)))
        with open(fp, 'rb') as f:
            blobs.append(f.read())
    return blobs


def process_item(it, state, new_authors):
    """处理单个新条目；返回 dict 结果（status: downloaded/no_image/dup/error）。"""
    rid = it['id']
    url = BASE + urllib.parse.quote(it['url'], safe="/%()'-_.~!*:@&=+$,;")
    h = fetch(url)
    d = parse_detail(h)
    title = d['title'] or it['title']
    author = d['author'] or it['author']
    base = {'id': rid, 'title': title, 'author': author, 'url': url,
            'song_author': d['song_author'] or it.get('song_author', [])}
    if not d['imgs']:
        base['status'] = 'no_image'
        base['note'] = '详情页无谱面图片（站方未上传谱图）'
        return base
    target, rel = choose_target(author, title, rid, state, new_authors)
    if target is None:
        base['status'] = 'dup'
        base['file'] = rel
        return base
    try:
        blobs = fetch_images(rid, d['imgs'])
    except ImageGone as e:
        base['status'] = 'img_dead'
        base['note'] = '谱面图片 CDN 返回 404（站点图片已失效）：%s' % str(e)[:160]
        return base
    datas = [tabkit.img_to_jpeg_bytes(b) for b in blobs]
    pdf = img2pdf.convert(datas, title=title)
    if len(pdf) < 5000:
        raise RuntimeError('pdf too small (%d bytes)' % len(pdf))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(pdf)
    os.replace(tmp, target)
    base.update({'status': 'downloaded', 'file': rel, 'pages': len(datas), 'size': len(pdf)})
    return base


# ------------------------------------------------------------------ 扫描主流程

def scan_new(max_pages, full_scan, state):
    """扫描指弹谱列表，返回 (new_items, pages_scanned, listed_total)"""
    seen = state['seen']
    new_items, seen_ids = [], set()
    clean_streak = 0
    pages = 0
    listed = 0
    p = 1
    while p <= max_pages:
        h = fetch('%s/acting/solo/%d' % (BASE, p))
        items = parse_list(h)
        if not items:
            break
        pages = p
        listed += len(items)
        unknown = [it for it in items if str(it['id']) not in seen and it['id'] not in seen_ids]
        for it in unknown:
            seen_ids.add(it['id'])
            new_items.append(it)
        if not full_scan:
            if not unknown:
                clean_streak += 1
                if clean_streak >= 2:
                    break
            else:
                clean_streak = 0
        if not has_next(h):
            break
        p += 1
    return new_items, pages, listed


def append_log(rec):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def run_thex(a):
    """ukulele.the-x.cn 扫描主流程，返回报告文本（行为与原脚本一致）。"""
    max_pages = a.max_pages or (200 if a.full_scan else 30)

    os.makedirs(STATE_DIR, exist_ok=True)
    state = load_state()
    state.setdefault('seen', {})
    state.setdefault('pending', {})

    ts = now_str()
    new_items, pages, listed = scan_new(max_pages, a.full_scan, state)
    # 上一轮失败待重试的条目前置
    pend_ids = set()
    for pid, pitem in list(state['pending'].items()):
        if pid not in state['seen'] and pid not in {str(x['id']) for x in new_items}:
            pend_ids.add(pid)
            new_items.append({'id': int(pid), 'title': pitem.get('title', ''), 'author': pitem.get('author', ''),
                              'song_author': pitem.get('song_author', []), 'url': pitem.get('url', ''),
                              'pending': True})
        elif pid in state['pending'] and pid in state['seen']:
            state['pending'].pop(pid, None)
    new_items.sort(key=lambda x: (not x.get('pending'), x['id']))

    downloaded, no_image, img_dead, dups, errors = [], [], [], [], []
    new_authors = set()

    if new_items and not a.dry_run:
        for it in new_items:
            try:
                r = process_item(it, state, new_authors)
            except Exception as e:  # noqa
                errors.append({'id': it['id'], 'title': it['title'], 'author': it['author'],
                               'error': str(e)[:300]})
                state['pending'][str(it['id'])] = {'title': it['title'], 'author': it['author'],
                                                   'song_author': it.get('song_author', []),
                                                   'url': it['url'], 'ts': now_str(),
                                                   'error': str(e)[:200]}
                save_state(state)
                print('ERR  %s | %s | %s' % (it['id'], it['title'], str(e)[:120]))
                continue
            st = r.pop('status')
            r['ts'] = now_str()
            state['pending'].pop(str(it['id']), None)
            if st == 'downloaded':
                state['seen'][str(it['id'])] = {'status': 'downloaded', 'title': r['title'], 'author': r['author'],
                                                'file': r['file'], 'pages': r['pages'], 'size': r['size'],
                                                'url': r['url'], 'date': today_str(), 'ts': r['ts']}
                downloaded.append(r)
                print('OK   %s | %s | %s | %sp %sKB -> %s' % (it['id'], r['title'], r['author'], r['pages'], r['size'] // 1024, r['file']))
            elif st == 'no_image':
                state['seen'][str(it['id'])] = {'status': 'no_image', 'title': r['title'], 'author': r['author'],
                                                'url': r['url'], 'date': today_str(), 'ts': r['ts']}
                no_image.append(r)
                print('NOIMG %s | %s | %s' % (it['id'], r['title'], r['author']))
            elif st == 'img_dead':
                state['seen'][str(it['id'])] = {'status': 'img_dead', 'title': r['title'], 'author': r['author'],
                                                'url': r['url'], 'date': today_str(), 'ts': r['ts'],
                                                'note': r.get('note', '')}
                img_dead.append(r)
                print('DEAD %s | %s | %s | %s' % (it['id'], r['title'], r['author'], r.get('note', '')[:80]))
            elif st == 'dup':
                state['seen'][str(it['id'])] = {'status': 'dup', 'title': r['title'], 'author': r['author'],
                                                'file': r['file'], 'url': r['url'], 'date': today_str(), 'ts': r['ts']}
                dups.append(r)
                print('DUP  %s | %s | %s | %s' % (it['id'], r['title'], r['author'], r['file']))
            save_state(state)

    # 写日志 + 报告
    rec = {'ts': ts, 'dry_run': a.dry_run, 'full_scan': a.full_scan, 'pages_scanned': pages,
           'listed': listed, 'new_found': len(new_items), 'downloaded': downloaded,
           'no_image': no_image, 'img_dead': img_dead, 'dup': dups, 'errors': errors,
           'new_authors': sorted(new_authors)}
    append_log(rec)

    L = []
    L.append('[thex-ukulele-monitor] %s' % ts)
    L.append('=== ukulele.the-x.cn 指弹谱（Solo） ===')
    L.append('扫描指弹谱列表 %d 页 / %d 条；曲谱库已记录 %d 条' % (pages, listed, len(state['seen'])))
    if a.dry_run:
        L.append('（dry-run 模式，未下载）')
        for it in new_items:
            L.append('  NEW %s | %s | %s' % (it['id'], it['title'], it['author']))
    if not new_items:
        L.append('结果：无新增指弹谱。')
    else:
        L.append('发现新条目 %d 个：下载成功 %d，无谱面图 %d，图片失效 %d，已存在跳过 %d，失败待重试 %d'
                 % (len(new_items), len(downloaded), len(no_image), len(img_dead), len(dups), len(errors)))
        for r in downloaded:
            L.append('  [已下载] %s - %s（%s）%d页 %.1fMB -> %s'
                     % (r['title'], '、'.join(r.get('song_author') or []), r['author'], r['pages'],
                        r['size'] / 1e6, r['file']))
        for r in no_image:
            L.append('  [无图跳过] %s（%s）%s - %s' % (r['title'], r['author'], r['url'], r.get('note', '')))
        for r in img_dead:
            L.append('  [图片失效跳过] %s（%s）%s - %s' % (r['title'], r['author'], r['url'], r.get('note', '')))
        for r in dups:
            L.append('  [已存在] %s（%s）%s' % (r['title'], r['author'], r.get('file', '')))
        for r in errors:
            L.append('  [失败待重试] %s（%s）%s - %s' % (r['title'], r['author'], r['id'], r.get('error', '')))
        if new_authors:
            L.append('注意：出现新作者，已新建文件夹：%s' % '、'.join(sorted(new_authors)))
    out = '\n'.join(L)
    print(out)
    with open(LAST_REPORT, 'w', encoding='utf-8') as f:
        f.write(out + '\n')
    return out


# ============================================================================
# ukuleleba.com（尤克里里吧）指弹谱监控
# ============================================================================

def ub_fetch(url, tries=4, timeout=30, delay=0.25):
    """ukuleleba 抓取：轻节流 + 退避（站点为 WordPress，反爬不严）。"""
    last = None
    for i in range(tries):
        if delay:
            time.sleep(delay)
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': UKB_BASE + '/'})
            with OP.open(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:  # noqa
            last = e
            code = getattr(e, 'code', None)
            if code in (403, 404, 429, 503):
                time.sleep(2.0 * (i + 1))
            else:
                time.sleep(0.8 + i * 1.2)
    raise last


def ub_load_state():
    if os.path.exists(UKB_STATE_FILE):
        with open(UKB_STATE_FILE, encoding='utf-8') as f:
            return json.load(f)
    return {'seen': {}, 'pending': {}, 'created': now_str(), 'baseline_done': False}


def ub_save_state(st):
    os.makedirs(UKB_DIR, exist_ok=True)
    tmp = UKB_STATE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, UKB_STATE_FILE)


def ub_append_log(rec):
    os.makedirs(UKB_DIR, exist_ok=True)
    with open(UKB_LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def ub_plain(s):
    return htmllib.unescape(ZERO_WIDTH_RE.sub('', re.sub(r'<[^>]+>', '', s or ''))).strip()


def ub_sitemap_entries(delay=0.15):
    """读取 sitemap 索引及全部子 sitemap，返回 {帖子ID: lastmod}。"""
    idx = ub_fetch(UKB_BASE + '/sitemap.xml', delay=delay)
    entries = {}
    if '<sitemapindex' in idx:
        subs = [htmllib.unescape(x).strip() for x in re.findall(r'<loc>\s*([^<\s]+)\s*</loc>', idx)]
        for su in subs:
            x = ub_fetch(su, delay=delay)
            for m in re.finditer(r'<url>\s*<loc>([^<]+)</loc>\s*(?:<lastmod>([^<]+)</lastmod>)?', x):
                u = htmllib.unescape(m.group(1)).strip()
                mm = re.search(r'/(\d+)\.html$', u)
                if mm:
                    entries[mm.group(1)] = (m.group(2) or '').strip()
    else:
        for m in re.finditer(r'<url>\s*<loc>([^<]+)</loc>\s*(?:<lastmod>([^<]+)</lastmod>)?', idx):
            u = htmllib.unescape(m.group(1)).strip()
            mm = re.search(r'/(\d+)\.html$', u)
            if mm:
                entries[mm.group(1)] = (m.group(2) or '').strip()
    return entries


def ub_list_all(max_pages=260, delay=0.12):
    """通过首页「上拉加载更多」接口抓全站帖子列表（18 条/页，按发布时间倒序）→ {id: {id,title,date,source}}。
    仅首次建基线时用于按标题初筛；偶尔接口异常未取到的 ID 会走逐篇详情核对，不会漏。"""
    out = {}
    try:
        home = ub_fetch(UKB_BASE + '/', delay=0)
        m = re.search(r'var wp = (\{.*?\});\s*\n', home, re.S)
        if not m:
            return out
        query = json.loads(m.group(1))['query']
    except Exception:
        return out
    for p in range(1, max_pages + 1):
        data = urllib.parse.urlencode({'action': 'loadmore', 'query': query, 'page': p}).encode()
        s = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(UKB_BASE + '/wp-admin/admin-ajax.php', data=data,
                                             headers={'User-Agent': UA, 'X-Requested-With': 'XMLHttpRequest',
                                                      'Referer': UKB_BASE + '/'})
                with OP.open(req, timeout=30) as r:
                    s = r.read().decode('utf-8', 'replace')
                break
            except Exception:
                time.sleep(1.5 * (attempt + 1))
        if not s:
            break                                   # 抓取异常则到此为止，余下 ID 按候选逐篇核对
        rows = []
        for it in re.findall(r'<li class="clear">(.*?)</li>', s, re.S):
            href = re.search(r'href="([^"]+)"', it)
            if not href:
                continue
            mm = re.search(r'/(\d+)\.html', href.group(1))
            if not mm:
                continue
            t = re.search(r'list-posttitle[^>]*>(.*?)</h2>', it, re.S)
            b = re.findall(r'<span>([^<]*)</span>', it)
            rows.append({'id': mm.group(1), 'title': ub_plain(t.group(1)) if t else '',
                         'date': b[0].strip() if b else '', 'source': b[1].strip() if len(b) > 1 else ''})
        if not rows:
            break
        for r in rows:
            out[r['id']] = r
        if delay:
            time.sleep(delay)
    return out


def ub_title_candidate(title, date):
    """基线初筛：标题带指弹/独奏/fingerstyle，或属于新版模板时期（逐篇核对「类型」字段），或日期未知。"""
    if not title or not date:
        return True
    if UKB_SOLO_RE.search(title):
        return True
    return date[:10] >= UKB_RECENT_SINCE


def ub_song_from_title(t):
    """旧版模板无歌名卡片时，从帖子标题里提取歌名。"""
    t = (t or '').strip()
    m = re.search(r'《([^》]+)》', t)
    if m:
        return tabkit.safe_name(m.group(1).strip())
    s = re.sub(r'\s*(尤克里里|ukulele|乌克丽丽|指弹谱|指弹版|指弹|独奏谱|独奏|弹唱谱|弹唱|教学谱|教学|四线谱|曲谱|谱|版).*$',
               '', t, flags=re.I)
    return tabkit.safe_name(s.strip(' _-'))


def _ub_img_attrs(tag):
    a = {}
    for k in ('src', 'data-src', 'class', 'alt'):
        m = re.search(r'\b' + k + r'\s*=\s*"([^"]*)"', tag) or re.search(r"\b" + k + r"\s*=\s*'([^']*)'", tag)
        a[k] = htmllib.unescape(m.group(1)).strip() if m else ''
    return a


def ub_parse_detail(html):
    """解析 ukuleleba 详情页，返回 dict：
    template(new/old), title(帖子标题), song, artist, source(来源/公众号), type(新版类型字段),
    imgs(待下载谱面图，已按规则筛选), mixed(弹唱+指弹混合帖), manual(混合帖图片无指弹标记，无法自动分页)。"""
    h = html or ''
    d = {'template': 'new' if 'right-puinfo' in h else 'old', 'title': '', 'song': '', 'artist': '',
         'source': '', 'type': '', 'imgs': [], 'mixed': False, 'manual': False, 'raw_count': 0}
    # 帖子标题：旧版 h1.atitle；没有则用 <title>（去掉「 - 尤克里里吧」）
    m = re.search(r'<h1[^>]*class="[^"]*atitle[^"]*"[^>]*>(.*?)</h1>', h, re.S)
    if m:
        d['title'] = clean_title(ub_plain(m.group(1)))
    if not d['title']:
        m = re.search(r'<title>(.*?)</title>', h, re.S)
        if m:
            d['title'] = clean_title(re.sub(r'\s*-\s*尤克里里吧\s*$', '', ub_plain(m.group(1))))
    # 歌名/歌手：新版 h2.song-title / p.song-artist；旧版侧栏 h3.asong-title / p.asong-artist
    m = re.search(r'class="song-title"[^>]*>(.*?)</h2>', h, re.S) or re.search(r'class="asong-title"[^>]*>(.*?)</h3>', h, re.S)
    if m:
        d['song'] = clean_title(ub_plain(m.group(1)))
    m = re.search(r'class="song-artist"[^>]*>(.*?)</p>', h, re.S) or re.search(r'class="asong-artist"[^>]*>(.*?)</p>', h, re.S)
    if m:
        d['artist'] = clean_title(ub_plain(m.group(1)))
    # 右侧信息卡（新版模板）
    m = re.search(r'来源：\s*</label>\s*<span>([^<]*)</span>', h)
    if m:
        d['source'] = ub_plain(m.group(1))
    m = re.search(r'类型：\s*</label>\s*<span>([^<]*)</span>', h)
    if m:
        d['type'] = ub_plain(m.group(1))
    if not d['source']:
        # 旧版模板：<span class="column-wrap">来源：白熊音乐</span>
        m = re.search(r'来源[：:]\s*([^<]+?)</span>', h)
        if m:
            d['source'] = ub_plain(m.group(1))
    if not d['song']:
        d['song'] = ub_song_from_title(d['title'])
    if not d['artist']:
        m = re.match(r'\s*([^《》]{1,30})\s*《', d['title'] or '')
        if m:
            d['artist'] = tabkit.safe_name(m.group(1).strip())
    # 谱面图片
    imgs = []
    if d['template'] == 'new':
        for mm in re.finditer(r'<img\b[^>]*>', h):
            a = _ub_img_attrs(mm.group(0))
            if 'post-img' not in a['class'].split():
                continue
            src = a['src'] or a['data-src']
            if not src or src.startswith('data:'):
                continue
            if src.startswith('//'):
                src = 'https:' + src
            elif src.startswith('/'):
                src = UKB_BASE + src
            imgs.append(src)
        d['raw_count'] = len(imgs)
    else:
        i = h.find('entry-content')
        if i >= 0:
            j = h.find('<aside', i)
            if j < 0:
                j = h.find('</main>', i)
            seg = h[i: j if j > i else len(h)]
            raw = []
            for mm in re.finditer(r'<img\b[^>]*>', seg):
                a = _ub_img_attrs(mm.group(0))
                cls = a['class'] or ''
                if 'single-video-pic' in cls or 'single-video-player' in cls or 'avatar' in cls:
                    continue
                src = a['src'] or a['data-src']
                if not src or src.startswith('data:'):
                    continue
                if src.startswith('//'):
                    src = 'https:' + src
                elif src.startswith('/'):
                    src = UKB_BASE + src
                if 'wp-content/uploads' not in src:
                    continue
                alt = a['alt']
                if '吉他' in alt:                       # 同帖附带的吉他谱图不要
                    continue
                raw.append({'src': src, 'alt': alt, 'wp': 'wp-image-' in cls})
            d['raw_count'] = len(raw)
            wp_imgs = [x for x in raw if x['wp']]
            base_imgs = wp_imgs if wp_imgs else raw
            mixed = bool(UKB_MIXED_RE.search(d['title']))
            d['mixed'] = mixed
            if mixed:
                tagged = [x for x in base_imgs if ('指弹' in x['alt'] or '独奏' in x['alt'])]
                if tagged:
                    imgs = [x['src'] for x in tagged]
                elif base_imgs:
                    d['manual'] = True              # 混合帖且图片无指弹标记，无法自动分页
                else:
                    imgs = []
            else:
                imgs = [x['src'] for x in base_imgs]
    d['imgs'] = imgs
    return d


def ub_is_solo(d):
    """判定是否指弹谱：新版模板以「类型」字段为准；旧版模板看标题关键词。"""
    if d.get('template') == 'new' and d.get('type'):
        return ('指弹' in d['type']) or ('独奏' in d['type'])
    t = d.get('title') or ''
    if '吉他谱' in t and '尤克里里' not in t and 'ukulele' not in t.lower():
        return False
    if re.search(r'\[下载\]|教程PDF|PDF版', t):       # 教程/电子书下载帖不是曲谱
        return False
    return bool(UKB_SOLO_RE.search(t))


def ub_author_folder(source):
    s = (source or '').strip()
    if not s:
        return '其他来源'
    v = UKB_AUTHOR_MAP_L.get(s.lower())
    if v:
        return v
    return tabkit.safe_name(s) or '其他来源'


def ub_choose_target(afolder, song, post_title, rid, state, new_authors):
    """ukuleleba 命名与去重，返回 (abs_pdf_path 或 None, rel_path)。
    - 作者目录树内已有同名（norm_key 相同，忽略 (id) 后缀）且不是本监控下载的文件 → 视为曲谱库已有（多半来自 the-x.cn 同作者同曲），跳过；
    - 同名文件都是本监控之前下载的 → 同名不同版本，用「歌名 (曲谱ID).pdf」保留；
    - 无同名 → 「歌名.pdf」。"""
    adir = resolve_author_dir(afolder, state, new_authors)
    sub = route_subfolder(afolder, post_title or song)
    target_dir = os.path.join(adir, sub) if sub else adir
    base = tabkit.safe_name(clean_title(song))
    if not base:
        base = '未命名_%s' % rid
    id_tag = ' (%s)' % rid
    tkey = tabkit.norm_key(base)
    made = set()
    for v in (state.get('seen') or {}).values():
        if v.get('status') == 'downloaded' and v.get('file'):
            made.add(os.path.normcase(v['file']))
    matches = []
    for p in all_pdfs_under(adir):
        stem = os.path.basename(p)[:-4]
        relp = os.path.normcase(os.path.relpath(p, OUT_ROOT))
        # 「 (曲谱ID)」后缀撞号检查只对本监控自己下载的文件生效（the-x 的 (id) 命名与本站在 ID 上会撞号）
        if stem.endswith(id_tag) and relp in made:
            return None, os.path.relpath(p, OUT_ROOT)
        stem0 = re.sub(r'\s*[\(（]\d{2,}[\)）]$', '', stem)
        if tabkit.norm_key(stem0) == tkey:
            matches.append(p)
    if matches:
        rels = [os.path.normcase(os.path.relpath(p, OUT_ROOT)) for p in matches]
        if any(r not in made for r in rels):
            return None, os.path.relpath(matches[0], OUT_ROOT)
        name = base + id_tag + '.pdf'
    else:
        name = base + '.pdf'
    out = os.path.join(target_dir, name)
    if os.path.exists(out):
        return None, os.path.relpath(out, OUT_ROOT)
    return out, os.path.relpath(out, OUT_ROOT)


def ub_detail_cached(rid, url):
    """详情页 HTML 落盘缓存（state/ukuleleba/cache/html/<id>.html），基线与重试可复用。"""
    d = os.path.join(UKB_CACHE_DIR, 'html')
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, '%s.html' % rid)
    if os.path.exists(fp) and os.path.getsize(fp) > 1000:
        with open(fp, encoding='utf-8', errors='replace') as f:
            return f.read()
    h = ub_fetch(url)
    with open(fp, 'w', encoding='utf-8') as f:
        f.write(h)
    return h


def ub_dl_cache_dir(rid):
    d = os.path.join(UKB_CACHE_DIR, 'dl', str(rid))
    os.makedirs(d, exist_ok=True)
    return d


def ub_fetch_images(rid, imgs):
    d = ub_dl_cache_dir(rid)
    blobs = []
    for i, u in enumerate(imgs):
        path = urllib.parse.urlsplit(u).path
        ext = os.path.splitext(path)[1].lower()
        if ext not in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp'):
            ext = '.jpg'
        fp = os.path.join(d, '%02d%s' % (i + 1, ext))
        if not (os.path.exists(fp) and os.path.getsize(fp) > 3000 and os.path.exists(fp + '.ok')):
            try:
                b = tabkit.http_get(u, referer=UKB_BASE + '/', timeout=40)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise ImageGone('img 404: %s' % u)
                raise
            if len(b) < 3000:
                raise RuntimeError('image too small (%d bytes): %s' % (len(b), u))
            with open(fp, 'wb') as f:
                f.write(b)
            with open(fp + '.ok', 'w') as f:
                f.write(str(len(b)))
        with open(fp, 'rb') as f:
            blobs.append(f.read())
    return blobs


def ub_process_item(it, state, new_authors, dry=False):
    """处理单个 ukuleleba 新条目。
    返回 status: downloaded / no_image / img_dead / manual / dup / not_solo / would_download(dry-run)。"""
    rid = str(it['id'])
    url = it.get('url') or (UKB_BASE + '/%s.html' % rid)
    h = ub_detail_cached(rid, url)
    d = ub_parse_detail(h)
    title = d['title'] or it.get('title', '')
    song = d['song'] or ub_song_from_title(title)
    afolder = ub_author_folder(d['source'] or it.get('source', ''))
    base = {'id': rid, 'title': title, 'song': song, 'artist': d.get('artist', ''), 'author': afolder,
            'source': d.get('source') or it.get('source', ''), 'url': url, 'type': d.get('type', '')}
    if not ub_is_solo(d):
        base['status'] = 'not_solo'
        return base
    target, rel = ub_choose_target(afolder, song, title, rid, state, new_authors)
    if target is None:
        base['status'] = 'dup'
        base['file'] = rel
        return base
    imgs = d['imgs']
    if not imgs:
        if d.get('manual'):
            base['status'] = 'manual'
            base['note'] = '弹唱+指弹混合帖，谱面图未标注指弹页，无法自动区分'
        else:
            base['status'] = 'no_image'
            base['note'] = '详情页无谱面图片（站方未上传谱图）'
        return base
    if dry:
        base['status'] = 'would_download'
        base['pages'] = len(imgs)
        base['file'] = rel
        return base
    try:
        blobs = ub_fetch_images(rid, imgs)
    except ImageGone as e:
        base['status'] = 'img_dead'
        base['note'] = '谱面图片返回 404（站点图片已失效）：%s' % str(e)[:160]
        return base
    datas = [tabkit.img_to_jpeg_bytes(b) for b in blobs]
    pdf = img2pdf.convert(datas, title=(song or title))
    if len(pdf) < 5000:
        raise RuntimeError('pdf too small (%d bytes)' % len(pdf))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(pdf)
    os.replace(tmp, target)
    base.update({'status': 'downloaded', 'file': rel, 'pages': len(datas), 'size': len(pdf)})
    return base


def run_ukuleleba(a):
    """ukuleleba.com 扫描主流程，返回报告文本。"""
    os.makedirs(UKB_DIR, exist_ok=True)
    state = ub_load_state()
    state.setdefault('seen', {})
    state.setdefault('pending', {})
    seen = state['seen']
    ts = now_str()
    baseline = not state.get('baseline_done')

    entries = ub_sitemap_entries()
    new_items = []
    pend_ids = set()
    for pid, pitem in list(state['pending'].items()):
        if pid not in seen:
            pend_ids.add(pid)
            new_items.append({'id': pid, 'title': pitem.get('title', ''), 'source': pitem.get('source', ''),
                              'url': pitem.get('url') or (UKB_BASE + '/%s.html' % pid), 'pending': True})
        else:
            state['pending'].pop(pid, None)
    unseen = [pid for pid in entries if pid not in seen and pid not in pend_ids]

    skipped_by_title = 0
    if baseline:
        tmap = ub_list_all()
        for pid in unseen:
            t = tmap.get(pid)
            if t and not ub_title_candidate(t.get('title', ''), t.get('date', '')):
                seen[pid] = {'status': 'not_solo', 'title': t.get('title', ''), 'source': t.get('source', ''),
                             'note': '基线按标题初筛（非指弹/独奏）', 'baseline': True, 'ts': now_str()}
                skipped_by_title += 1
            else:
                new_items.append({'id': pid, 'title': (t or {}).get('title', ''),
                                  'source': (t or {}).get('source', ''), 'url': UKB_BASE + '/%s.html' % pid})
        if not a.dry_run:
            ub_save_state(state)        # 先落盘基线初筛结果，长任务中断可续跑
    else:
        for pid in unseen:
            new_items.append({'id': pid, 'title': '', 'source': '', 'url': UKB_BASE + '/%s.html' % pid})
    new_items.sort(key=lambda x: (not x.get('pending'), int(x['id']) if str(x['id']).isdigit() else 0))

    downloaded, no_image, img_dead, dups, errors, manuals, ignored = [], [], [], [], [], [], []
    would = []
    new_authors = set()

    if a.dry_run:
        for it in new_items:
            try:
                r = ub_process_item(it, state, new_authors, dry=True)
            except Exception as e:  # noqa
                errors.append({'id': it['id'], 'title': it['title'], 'source': it.get('source', ''), 'error': str(e)[:300]})
                continue
            st = r.get('status')
            if st == 'would_download':
                would.append(r)
            elif st == 'dup':
                dups.append(r)
            elif st == 'not_solo':
                ignored.append(r)
            elif st == 'no_image':
                no_image.append(r)
            elif st == 'img_dead':
                img_dead.append(r)
            elif st == 'manual':
                manuals.append(r)
    else:
        for it in new_items:
            try:
                r = ub_process_item(it, state, new_authors)
            except Exception as e:  # noqa
                errors.append({'id': it['id'], 'title': it['title'], 'source': it.get('source', ''), 'error': str(e)[:300]})
                state['pending'][str(it['id'])] = {'title': it['title'], 'source': it.get('source', ''),
                                                   'url': it['url'], 'ts': now_str(), 'error': str(e)[:200]}
                ub_save_state(state)
                print('UB ERR  %s | %s | %s' % (it['id'], it['title'], str(e)[:120]))
                continue
            st = r.pop('status')
            r['ts'] = now_str()
            state['pending'].pop(str(it['id']), None)
            if st == 'downloaded':
                seen[str(it['id'])] = {'status': 'downloaded', 'title': r['title'], 'song': r['song'],
                                       'artist': r.get('artist', ''), 'author': r['author'], 'source': r.get('source', ''),
                                       'file': r['file'], 'pages': r['pages'], 'size': r['size'],
                                       'url': r['url'], 'date': today_str(), 'ts': r['ts']}
                downloaded.append(r)
                print('UB OK   %s | %s - %s | %s | %sp %sKB -> %s'
                      % (it['id'], r['song'], r.get('artist', ''), r['author'], r['pages'], r['size'] // 1024, r['file']))
            elif st == 'no_image':
                seen[str(it['id'])] = {'status': 'no_image', 'title': r['title'], 'song': r['song'],
                                       'author': r['author'], 'url': r['url'], 'note': r.get('note', ''),
                                       'date': today_str(), 'ts': r['ts']}
                no_image.append(r)
                print('UB NOIMG %s | %s | %s' % (it['id'], r['song'], r['author']))
            elif st == 'img_dead':
                seen[str(it['id'])] = {'status': 'img_dead', 'title': r['title'], 'song': r['song'],
                                       'author': r['author'], 'url': r['url'], 'note': r.get('note', ''),
                                       'date': today_str(), 'ts': r['ts']}
                img_dead.append(r)
                print('UB DEAD %s | %s | %s | %s' % (it['id'], r['song'], r['author'], r.get('note', '')[:80]))
            elif st == 'manual':
                seen[str(it['id'])] = {'status': 'manual', 'title': r['title'], 'song': r['song'],
                                       'author': r['author'], 'url': r['url'], 'note': r.get('note', ''),
                                       'date': today_str(), 'ts': r['ts']}
                manuals.append(r)
                print('UB MANUAL %s | %s | %s' % (it['id'], r['song'], r['author']))
            elif st == 'dup':
                seen[str(it['id'])] = {'status': 'in_library', 'title': r['title'], 'song': r['song'],
                                       'author': r['author'], 'file': r['file'], 'url': r['url'],
                                       'date': today_str(), 'ts': r['ts']}
                dups.append(r)
            elif st == 'not_solo':
                seen[str(it['id'])] = {'status': 'not_solo', 'title': r['title'], 'ts': r['ts']}
                ignored.append(r)
            ub_save_state(state)
        if baseline:
            state['baseline_done'] = True
            state['baseline_ts'] = now_str()
            state['sitemap_total'] = len(entries)
            ub_save_state(state)

    # 日志 + 报告
    rec = {'ts': ts, 'site': 'ukuleleba', 'dry_run': a.dry_run, 'baseline': baseline,
           'sitemap_total': len(entries), 'skipped_by_title': skipped_by_title,
           'new_checked': len(new_items), 'downloaded': downloaded, 'would_download': would,
           'no_image': no_image, 'img_dead': img_dead, 'manual': manuals, 'dup_count': len(dups),
           'dup': dups[:200], 'errors': errors, 'not_solo': ignored, 'new_authors': sorted(new_authors)}
    ub_append_log(rec)

    L = []
    L.append('=== ukuleleba.com（尤克里里吧） ===')
    if baseline:
        L.append('首次建立基线：sitemap 共 %d 条，其中按标题初筛非指弹 %d 条，逐篇核对候选 %d 条；曲谱库已记录 %d 条'
                 % (len(entries), skipped_by_title, len(new_items), len(seen)))
    else:
        L.append('扫描 sitemap %d 条（不在记录中的新条目 %d 条）；曲谱库已记录 %d 条'
                 % (len(entries), len(unseen), len(seen)))
    if a.dry_run:
        L.append('（dry-run 模式，未下载）')
        for r in would:
            L.append('  [将下载] %s - %s（%s）%d页 -> %s'
                     % (r['song'], r.get('artist') or '—', r['author'], r['pages'], r['file']))
        for r in no_image:
            L.append('  [无图跳过] %s（%s）%s - %s' % (r['song'], r['author'], r['url'], r.get('note', '')))
        for r in img_dead:
            L.append('  [图片失效跳过] %s（%s）%s - %s' % (r['song'], r['author'], r['url'], r.get('note', '')))
        for r in manuals:
            L.append('  [混合帖待人工] %s（%s）%s - %s' % (r['song'], r['author'], r['url'], r.get('note', '')))
        for r in errors:
            L.append('  [核对失败] %s（%s）%s - %s' % (r.get('title', ''), r.get('source', ''), r['id'], r.get('error', '')))
        L.append('小计：将下载 %d，已存在跳过 %d，非指弹 %d，无谱面图 %d，图片失效 %d，混合帖待人工 %d，失败 %d'
                 % (len(would), len(dups), len(ignored), len(no_image), len(img_dead), len(manuals), len(errors)))
        if not would and not errors:
            L.append('结果：ukuleleba.com 没有需要新增的尤克里里指弹谱。')
    else:
        if not new_items:
            L.append('结果：ukuleleba.com 无新增指弹谱。')
        elif not (downloaded or no_image or img_dead or manuals or dups or errors) and ignored:
            L.append('结果：ukuleleba.com 无新增指弹谱（新增 %d 条均为弹唱谱等非指弹内容，已忽略）。' % len(ignored))
        else:
            L.append('核对条目 %d 个：下载成功 %d，无谱面图 %d，图片失效 %d，混合帖待人工 %d，已存在跳过 %d，非指弹忽略 %d，失败待重试 %d'
                     % (len(new_items), len(downloaded), len(no_image), len(img_dead), len(manuals),
                        len(dups), len(ignored), len(errors)))
            for r in downloaded:
                L.append('  [已下载] %s - %s（%s）%d页 %.1fMB -> %s'
                         % (r['song'], r.get('artist') or '—', r['author'], r['pages'], r['size'] / 1e6, r['file']))
            for r in no_image:
                L.append('  [无图跳过] %s（%s）%s - %s' % (r['song'], r['author'], r['url'], r.get('note', '')))
            for r in img_dead:
                L.append('  [图片失效跳过] %s（%s）%s - %s' % (r['song'], r['author'], r['url'], r.get('note', '')))
            for r in manuals:
                L.append('  [混合帖待人工] %s（%s）%s - %s' % (r['song'], r['author'], r['url'], r.get('note', '')))
            for r in dups[:30]:
                L.append('  [已存在] %s（%s）%s' % (r['song'], r['author'], r.get('file', '')))
            if len(dups) > 30:
                L.append('  … 其余 %d 条已在曲谱库，省略（详见 run.log）' % (len(dups) - 30))
            for r in errors:
                L.append('  [失败待重试] %s（%s）%s - %s' % (r.get('title', ''), r.get('source', ''), r['id'], r.get('error', '')))
            if new_authors:
                L.append('注意：出现新作者，已新建文件夹：%s' % '、'.join(sorted(new_authors)))
            if not (downloaded or no_image or img_dead or manuals or errors):
                L.append('结果：ukuleleba.com 无新增指弹谱。')
    out = '\n'.join(L)
    print(out)
    with open(UKB_LAST_REPORT, 'w', encoding='utf-8') as f:
        f.write(out + '\n')
    return out


def main():
    ap = argparse.ArgumentParser(description='尤克里里指弹谱每日增量监控下载（ukulele.the-x.cn + ukuleleba.com）')
    ap.add_argument('--full-scan', action='store_true', help='扫描全部列表页（首次/补漏）')
    ap.add_argument('--max-pages', type=int, default=0, help='最多扫描列表页数（默认：增量 30 / 全量 200；仅 the-x）')
    ap.add_argument('--dry-run', action='store_true', help='只扫描不下载')
    ap.add_argument('--site', choices=['all', 'thex', 'ukuleleba'], default='all',
                    help='只运行指定站点（默认 all：两个站点都运行）')
    a = ap.parse_args()
    rc = 0
    if a.site in ('all', 'thex'):
        try:
            run_thex(a)
        except Exception as e:  # noqa
            rc = 1
            msg = '[thex-ukulele-monitor] %s\n=== ukulele.the-x.cn 指弹谱（Solo） ===\n[运行出错] %s: %s' % (now_str(), type(e).__name__, e)
            print(msg)
            try:
                with open(LAST_REPORT, 'w', encoding='utf-8') as f:
                    f.write(msg + '\n')
            except Exception:
                pass
    if a.site in ('all', 'ukuleleba'):
        try:
            run_ukuleleba(a)
        except Exception as e:  # noqa
            rc = 1
            msg = '=== ukuleleba.com（尤克里里吧） ===\n[运行出错] %s: %s' % (type(e).__name__, e)
            print(msg)
            try:
                with open(UKB_LAST_REPORT, 'w', encoding='utf-8') as f:
                    f.write(msg + '\n')
            except Exception:
                pass
    return rc


if __name__ == '__main__':
    sys.exit(main())
