#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tabkit.py - 吉他谱图片采集 / 合成 PDF / 去重 / 目录生成 工具箱

依赖: pillow, img2pdf
子命令:
  add    添加一首曲谱（下载图片 -> 合成 PDF -> 写入 manifest）
  batch  从 JSON 批量添加: [{"song","artist","type","source","id","url","title","imgs":[...]}, ...]
  check  校验 manifest 与输出目录一致性
  docs   生成 来源说明.txt 与 曲谱目录.csv
"""
import argparse
import csv
import datetime
import io
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PIL import Image
import img2pdf

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

# 来源代码 -> 中文显示名；新增站点时在此补充
SRC_NAMES = {
    'jitashe': '吉他社（jitashe.org）',
    'jitabang': '吉他帮（jitabang.com）',
    'jitatab': '吉他堂（jitatab.cn）',
    'jita5': '吉他屋乐谱网（jita5.cc）',
    'jita5cn': '吉他屋新站（jita5.cn）',
    'jitapai': '吉他派（jitapai.com）',
    'jitahome': '吉他园地（jitahome.com）',
    'jitacang': '吉他仓库（jitacang.com）',
    'em357': 'E小调吉他（em357.com）',
    'iloveguitar': '我爱吉他网（iloveguitar.cn）',
    'jtp100': '谱大师（jtp100.com）',
    'jita66': '吉他66（jita66.com）',
    '91jtp': '91吉他谱（91jtp.com）',
    'ukuleleba': '尤克里里吧（ukuleleba.com）',
    'other': '其他来源',
}

# 图片下载时按域名带 Referer（很多站有防盗链）
REFERERS = {
    'jita5.cc': 'https://www.jita5.cc/',
    'jita5.cn': 'https://www.jita5.cn/',
    'jitapai.com': 'https://www.jitapai.com/',
    'jitahome.com': 'https://www.jitahome.com/',
    'jitashe.org': 'https://www.jitashe.org/',
    'iloveguitar.cn': 'http://www.iloveguitar.cn/',
    'em357.com': 'https://www.em357.com/',
    '91jtp.com': 'https://www.91jtp.com/',
}

_OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_get(url, referer='', timeout=30, retries=3, binary=True):
    """直连抓取（忽略系统代理），失败重试。"""
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            hdr = {'User-Agent': UA}
            if referer:
                hdr['Referer'] = referer
            req = urllib.request.Request(url, headers=hdr)
            with _OP.open(req, timeout=timeout) as r:
                b = r.read()
            return b if binary else b.decode('utf-8', 'replace')
        except Exception as e:  # noqa
            last = e
            time.sleep(0.8 * (i + 1))
    raise last


def referer_for(url):
    for host, ref in REFERERS.items():
        if host in url:
            return ref
    return ''


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', ' ', s or '').strip()
    s = re.sub(r'\s+', ' ', s)
    return s.strip(' .')


def norm_key(s):
    """用于去重的归一化：去空格、括号、部分标点，转小写。"""
    s = (s or '').lower()
    s = re.sub(r'[\s\(\)（）\[］【】\-_·・,，.。!！?？\'"“”‘’]', '', s)
    return s


def clean_song(title):
    """从标题中提取歌名（不依赖站点时可直接使用，必要时手工修正）。"""
    t = title or ''
    t = t.replace('《', '').replace('》', '')
    t = re.sub(r'(指弹吉他谱|指弹谱|指弹吉他教学视频|指弹吉他教学|吉他独奏谱|独奏六线谱| guitar tab|吉他谱).*$', '', t, flags=re.I)
    return safe_name(t.strip('_ -'))


def load_manifest(path):
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    return []


def save_manifest(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def img_to_jpeg_bytes(path_or_bytes):
    """非 RGB JPEG 统一转白底高质量 JPEG，保证 img2pdf 兼容。"""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        buf = io.BytesIO(path_or_bytes)
    else:
        raw = open(path_or_bytes, 'rb').read()
        if path_or_bytes.lower().endswith(('.jpg', '.jpeg')) and raw[:2] == b'\xff\xd8':
            try:
                if Image.open(io.BytesIO(raw)).mode == 'RGB':
                    return raw
            except Exception:
                pass
        buf = io.BytesIO(raw)
    im = Image.open(buf)
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGB', im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert('RGB')
    out = io.BytesIO()
    im.save(out, 'JPEG', quality=95, subsampling=0, optimize=True)
    return out.getvalue()


def build_pdf(song, artist, imgs, out_dir, work_dir, rec_extra, dlid, typ='指弹谱'):
    """下载 imgs 原图并按顺序合成一个 PDF，返回 manifest 记录（不写 manifest，不去重）。"""
    dl = os.path.join(work_dir, 'dl', safe_name(dlid))
    os.makedirs(dl, exist_ok=True)

    def fetch(iu):
        i, u = iu
        ref = referer_for(u)
        ext = os.path.splitext(u.split('?')[0])[1].lower()
        if ext not in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp'):
            ext = '.jpg'
        fp = os.path.join(dl, '%02d%s' % (i + 1, ext))
        if not (os.path.exists(fp) and os.path.getsize(fp) > 3000):
            b = http_get(u, referer=ref, timeout=40)
            if len(b) < 3000:
                raise RuntimeError('image too small (%d bytes): %s' % (len(b), u))
            with open(fp, 'wb') as f:
                f.write(b)
        return fp

    with ThreadPoolExecutor(6) as ex:
        fps = list(ex.map(fetch, enumerate(imgs)))

    datas = [img_to_jpeg_bytes(fp) for fp in fps]
    outdir = os.path.join(out_dir, typ)
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, safe_name(song) + '.pdf')
    pdf = img2pdf.convert(datas, title=song)
    with open(out, 'wb') as f:
        f.write(pdf)

    rec = {'song': safe_name(song), 'artist': artist or '', 'type': typ,
           'pages': len(datas), 'pdf': out, 'size': len(pdf)}
    rec.update(rec_extra or {})
    return rec


def add_record(manifest_path, out_dir, work_dir, song, artist, typ, imgs,
               source='', rid='', url='', title='', force=False):
    """去重后添加一首：同一 (类型, 归一化歌名) 只保留一份。返回 (rec, status)。"""
    man = load_manifest(manifest_path)
    key = (typ, norm_key(song))
    for m in man:
        if (m.get('type'), norm_key(m.get('song'))) == key:
            return m, 'dup'
    rec = build_pdf(song, artist, imgs, out_dir, work_dir,
                    {'source': source, 'id': rid, 'url': url, 'title': title},
                    ('%s_%s' % (source or 'tab', rid or safe_name(song))), typ)
    man.append(rec)
    save_manifest(manifest_path, man)
    return rec, 'ok'


# ---------------------------------------------------------------- CLI ----

def cmd_add(a):
    rec, st = add_record(a.manifest, a.out, a.work, a.song, a.artist, a.type, a.imgs,
                         a.source, a.id, a.url, a.title, a.force)
    print(json.dumps({'status': st, 'song': rec.get('song'), 'type': rec.get('type'),
                      'pages': rec.get('pages'), 'size': rec.get('size'),
                      'pdf': rec.get('pdf')}, ensure_ascii=False))


def cmd_batch(a):
    items = json.load(open(a.file, encoding='utf-8'))
    ok = dup = err = 0
    for it in items:
        try:
            rec, st = add_record(a.manifest, a.out, a.work, it['song'], it.get('artist', ''),
                                 it.get('type', a.type), it['imgs'], it.get('source', ''),
                                 str(it.get('id', '')), it.get('url', ''), it.get('title', ''))
            if st == 'ok':
                ok += 1
                print('OK  %s | %s | %sp %sB' % (rec['song'], rec['type'], rec['pages'], rec['size']))
            else:
                dup += 1
                print('DUP %s | %s' % (it['song'], rec.get('type')))
        except Exception as e:  # noqa
            err += 1
            print('ERR %s | %s' % (it.get('song'), str(e)[:120]))
    print('done ok=%d dup=%d err=%d' % (ok, dup, err))


def cmd_check(a):
    man = load_manifest(a.manifest)
    from collections import Counter
    types = Counter(x.get('type') for x in man)
    keys = [(x.get('type'), norm_key(x.get('song'))) for x in man]
    dups = [k for k, c in Counter(keys).items() if c > 1]
    missing = [x.get('song') for x in man if not os.path.exists(x.get('pdf', ''))]
    mism = [x.get('song') for x in man if os.path.exists(x.get('pdf', '')) and abs(os.path.getsize(x['pdf']) - x.get('size', 0)) > 10]
    print('total %d %s' % (len(man), dict(types)))
    print('dups %d %s' % (len(dups), dups[:10]))
    print('missing pdf %d %s' % (len(missing), missing[:10]))
    print('size mismatch %d %s' % (len(mism), mism[:10]))
    for typ in types:
        d = os.path.join(a.out, typ)
        if os.path.isdir(d):
            n = len([x for x in os.listdir(d) if x.lower().endswith('.pdf')])
            print('folder %s: %d pdf (manifest %d)' % (typ, n, types[typ]))
    pages = sum(x.get('pages', 0) for x in man)
    mb = sum(x.get('size', 0) for x in man) / 1e6
    print('pages %d, size %.1f MB' % (pages, mb))
    return 1 if (dups or missing) else 0


def cmd_docs(a):
    man = load_manifest(a.manifest)
    man_tc = sorted([x for x in man if x.get('type') == '弹唱谱'], key=lambda x: x['song'].lower())
    man_zt = sorted([x for x in man if x.get('type') == '指弹谱'], key=lambda x: x['song'].lower())
    others = sorted([x for x in man if x.get('type') not in ('弹唱谱', '指弹谱')], key=lambda x: x['song'].lower())
    pages = sum(x.get('pages', 0) for x in man)
    mb = sum(x.get('size', 0) for x in man) / 1e6
    from collections import Counter
    cs = Counter(x.get('source', 'other') for x in man)
    L = []
    L.append('%s · 来源说明' % a.title)
    L.append('=' * 40)
    L.append('')
    L.append('整理日期：%s' % datetime.date.today().isoformat())
    parts = []
    if man_tc:
        parts.append('弹唱谱 %d 首' % len(man_tc))
    if man_zt:
        parts.append('指弹谱 %d 首' % len(man_zt))
    if others:
        parts.append('其他 %d 首' % len(others))
    L.append('数量：%d 首（%s），共 %d 页，约 %.0f MB' % (len(man), '，'.join(parts), pages, mb))
    L.append('')
    L.append('一、来源')
    for i, (src, n) in enumerate(cs.most_common(), 1):
        L.append('  %d. %s：%d 首。' % (i, SRC_NAMES.get(src, src), n))
    L.append('')
    L.append('二、整理规则')
    L.append('  · 每首谱的多张图片按原顺序合成一个 PDF，文件名即歌名。')
    L.append('  · 同一首歌同一类型只保留一份；同名不同歌手/版本用括号区分，如：唯一 (王力宏)、指纹 (杜宣达)。')
    L.append('  · 同名歌曲的弹唱谱与指弹谱各自保留，分别放入「弹唱谱」「指弹谱」两个文件夹。')
    if a.notes and os.path.exists(a.notes):
        L.append('')
        L.append('三、说明')
        for line in open(a.notes, encoding='utf-8-sig').read().splitlines():
            L.append('  ' + line if line and not line.startswith(' ') else line)
    L.append('')
    for typname, rows in (('弹唱谱', man_tc), ('指弹谱', man_zt), ('其他', others)):
        if not rows:
            continue
        L.append('=' * 40)
        L.append('%s（%d 首）' % (typname, len(rows)))
        L.append('=' * 40)
        for x in rows:
            L.append('■ %s    %s 页    [%s] %s' % (os.path.basename(x['pdf']), x.get('pages', ''), SRC_NAMES.get(x.get('source'), x.get('source', '')), x.get('url', '')))
            L.append('    原标题：%s' % x.get('title', ''))
        L.append('')
    with open(os.path.join(a.out, '来源说明.txt'), 'w', encoding='utf-8-sig') as f:
        f.write('\n'.join(L) + '\n')
    with open(os.path.join(a.out, '曲谱目录.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['歌名', '歌手/艺人', '类型', '页数', '来源', '来源页面', 'PDF文件'])
        for x in man_tc + man_zt + others:
            w.writerow([x['song'], x.get('artist', ''), x['type'], x.get('pages', ''),
                        SRC_NAMES.get(x.get('source'), x.get('source', '')), x.get('url', ''),
                        os.path.basename(x['pdf'])])
    print('docs written: %d songs (%d 弹唱 / %d 指弹 / %d 其他), %d pages, %.0f MB'
          % (len(man), len(man_tc), len(man_zt), len(others), pages, mb))


def main():
    p = argparse.ArgumentParser(description='吉他谱图片采集 / 合成 PDF / 去重 / 文档生成')
    sub = p.add_subparsers(dest='cmd', required=True)

    def common(sp):
        sp.add_argument('--manifest', required=True, help='manifest.json 路径')
        sp.add_argument('--out', required=True, help='输出根目录（下有 弹唱谱/ 指弹谱/ 子目录）')
        sp.add_argument('--work', default='.', help='下载缓存目录（默认当前目录）')

    sp = sub.add_parser('add', help='添加一首曲谱')
    common(sp)
    sp.add_argument('--type', default='指弹谱', choices=['指弹谱', '弹唱谱'])
    sp.add_argument('--song', required=True)
    sp.add_argument('--artist', default='')
    sp.add_argument('--source', default='other')
    sp.add_argument('--id', default='')
    sp.add_argument('--url', default='')
    sp.add_argument('--title', default='')
    sp.add_argument('--force', action='store_true')
    sp.add_argument('imgs', nargs='+', help='按页序排列的图片 URL')
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser('batch', help='批量添加 (JSON 数组)')
    common(sp)
    sp.add_argument('--file', required=True)
    sp.add_argument('--type', default='指弹谱')
    sp.set_defaults(func=cmd_batch)

    sp = sub.add_parser('check', help='校验清单与目录')
    sp.add_argument('--manifest', required=True)
    sp.add_argument('--out', required=True)
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser('docs', help='生成来源说明与目录 CSV')
    sp.add_argument('--manifest', required=True)
    sp.add_argument('--out', required=True)
    sp.add_argument('--title', required=True, help='合集标题，如「大树音乐屋 吉他谱合集」')
    sp.add_argument('--notes', default='', help='附加说明文本文件（可选，写入「三、说明」）')
    sp.set_defaults(func=cmd_docs)

    a = p.parse_args()
    sys.exit(a.func(a) or 0)


if __name__ == '__main__':
    main()
