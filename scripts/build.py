"""Hitchのブログ: posts/*.md から site/ にページを作る（外部パッケージ不要）

  python scripts/build.py                      公開用 → site/（posts/ のうち、日付が今日（日本時間）以前の記事だけ）
  python scripts/build.py --drafts --out DIR   確認用 → DIR（drafts/ の下書きと、日付が先の予約中の記事も入れる）

記事は drafts/（確認前。リポジトリに入れない）に書き、hitkose が確認したら posts/ に移す。
posts/ の記事は、date の日の朝（GitHub Actions が毎日0時すぎに作り直す）に公開される。

記事のファイル（YYYY-MM-DD-英数字.md）の先頭:
  ---
  title: 記事の題名
  date: 2026-12-08       （公開する日）
  category: web          （CATS のキー）
  tags: GitHub, HTML     （カンマ区切り）
  summary: 一覧に出す2行ほどの紹介
  ---
本文の書き方は posts/README.md を参照。
"""
import datetime, html, os, re, shutil, sys, urllib.parse
from pathlib import Path

TODAY = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()

ROOT = Path(__file__).resolve().parent.parent
NAME = 'Hitchのブログ'
TAGLINE = 'IT の仕事を始めたばかりの人に向けて、アプリづくりで出会った技術をやさしく解説します。ときどき鉄道と地図の話も。'
CATS = {  # キー → 表示名（並びはこの順）
    'web': 'Web のしくみ',
    'data': 'データの扱い',
    'tools': '道具と作業の進め方',
    'making': '作ってみた',
    'blog': 'このブログ',
}
BASE_URL = 'https://hitkose.github.io/blog/'

# ---------------- Markdown（このブログで使う分だけ） ----------------

def inline(s):
    codes = []
    def keep(m):
        codes.append('<code>' + html.escape(m.group(1), quote=False) + '</code>')
        return f'\x00{len(codes)-1}\x00'
    s = re.sub(r'`([^`]+)`', keep, s)
    s = html.escape(s, quote=False)
    s = re.sub(r'!\[([^\]]*)\]\(([^)\s]+)\)', lambda m: f'<img src="{html.escape(m.group(2))}" alt="{m.group(1)}" loading="lazy">', s)
    def link(m):
        url = m.group(2)
        ext = url.startswith('http') and not url.startswith(BASE_URL)
        return f'<a href="{html.escape(url)}"' + (' target="_blank" rel="noopener"' if ext else '') + f'>{m.group(1)}</a>'
    s = re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', link, s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    return re.sub(r'\x00(\d+)\x00', lambda m: codes[int(m.group(1))], s)


def join(lines):
    # 日本語の段落は改行で空白が入らないよう、そのままつなぐ（英数字どうしの間だけ空白）
    out = ''
    for l in lines:
        l = l.strip()
        if out and re.match(r'[A-Za-z0-9]', out[-1]) and re.match(r'[A-Za-z0-9]', l[:1]):
            out += ' '
        out += l
    return out


def markdown(text):
    """戻り値: (HTML, 見出し2の一覧 [(id, 文字)])"""
    lines = text.replace('\r\n', '\n').split('\n')
    out, toc, i = [], [], 0
    while i < len(lines):
        l = lines[i]
        if not l.strip():
            i += 1; continue
        m = re.match(r'```(.*)$', l)
        if m:  # コードブロック
            label, body = m.group(1).strip(), []
            i += 1
            while i < len(lines) and not lines[i].startswith('```'):
                body.append(lines[i]); i += 1
            i += 1
            cap = f'<figcaption>{html.escape(label)}</figcaption>' if label else ''
            out.append(f'<figure class="code">{cap}<pre><code>{html.escape(chr(10).join(body), quote=False)}</code></pre></figure>')
            continue
        m = re.match(r':::(\S+)\s*(.*)$', l)
        if m:  # 囲み（:::point 見出し ～ :::）
            kind, title, body = m.group(1), m.group(2), []
            i += 1
            while i < len(lines) and lines[i].strip() != ':::':
                body.append(lines[i]); i += 1
            i += 1
            inner, _ = markdown('\n'.join(body))
            t = f'<p class="bt">{inline(title)}</p>' if title else ''
            out.append(f'<aside class="box {html.escape(kind)}">{t}{inner}</aside>')
            continue
        m = re.match(r'(#{2,4})\s+(.*)$', l)
        if m:
            n = len(m.group(1)); t = inline(m.group(2).strip())
            if n == 2:
                hid = f's{len(toc)+1}'; toc.append((hid, re.sub('<[^>]+>', '', t)))
                out.append(f'<h2 id="{hid}">{t}</h2>')
            else:
                out.append(f'<h{n}>{t}</h{n}>')
            i += 1; continue
        if l.startswith('>'):
            body = []
            while i < len(lines) and lines[i].startswith('>'):
                body.append(lines[i][1:].lstrip()); i += 1
            out.append('<blockquote>' + markdown('\n'.join(body))[0] + '</blockquote>')
            continue
        if l.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].startswith('|'):
                rows.append([c.strip() for c in lines[i].strip().strip('|').split('|')]); i += 1
            head, body = rows[0], [r for r in rows[1:] if not re.fullmatch(r'[-: ]*', ''.join(r))]
            t = '<thead><tr>' + ''.join(f'<th>{inline(c)}</th>' for c in head) + '</tr></thead><tbody>'
            t += ''.join('<tr>' + ''.join(f'<td>{inline(c)}</td>' for c in r) + '</tr>' for r in body)
            out.append(f'<div class="tbl"><table>{t}</tbody></table></div>')
            continue
        m = re.match(r'(-|\d+\.)\s+', l)
        if m:
            tag = 'ol' if m.group(1)[0].isdigit() else 'ul'
            items = []
            while i < len(lines) and lines[i].strip():
                mm = re.match(r'(-|\d+\.)\s+(.*)$', lines[i])
                if mm: items.append([mm.group(2)])
                else: items[-1].append(lines[i])  # 字下げした続きの行
                i += 1
            out.append(f'<{tag}>' + ''.join(f'<li>{inline(join(it))}</li>' for it in items) + f'</{tag}>')
            continue
        para = []
        while i < len(lines) and lines[i].strip() and not re.match(r'(```|:::|#{2,4}\s|>|\||-\s|\d+\.\s)', lines[i]):
            para.append(lines[i]); i += 1
        if not para:  # 念のため（どの形にも当てはまらない行）
            para.append(lines[i]); i += 1
        out.append(f'<p>{inline(join(para))}</p>')
    return '\n'.join(out), toc

# ---------------- 記事の読み込み ----------------

def load(drafts):
    posts = []
    files = sorted((ROOT / 'posts').glob('*.md'))
    if drafts and (ROOT / 'drafts').exists():
        files += sorted((ROOT / 'drafts').glob('*.md'))
    for f in files:
        if f.name.lower() == 'readme.md':
            continue
        text = f.read_text(encoding='utf-8')
        m = re.match(r'---\n(.*?)\n---\n', text.replace('\r\n', '\n'), re.S)
        if not m:
            sys.exit(f'{f.name}: 先頭の --- で囲んだ部分がありません')
        meta = dict(re.match(r'(\w+):\s*(.*)$', l).groups() for l in m.group(1).split('\n') if l.strip())
        for k in ('title', 'date', 'category', 'summary'):
            if not meta.get(k):
                sys.exit(f'{f.name}: {k} がありません')
        if meta['category'] not in CATS:
            sys.exit(f'{f.name}: category は {", ".join(CATS)} のどれか')
        if not re.fullmatch(r'\d{4}-\d\d-\d\d', meta['date']):
            sys.exit(f'{f.name}: date は 2026-12-08 の形')
        draft = f.parent.name == 'drafts'
        wait = meta['date'] > TODAY  # 予約中（日付がまだ先）
        if wait and not drafts:
            continue
        body, toc = markdown(text[m.end():])
        chars = len(re.sub(r'<[^>]+>|\s', '', body))
        posts.append(dict(
            slug=f.stem, title=meta['title'], date=meta['date'], cat=meta['category'],
            tags=[t.strip() for t in meta.get('tags', '').split(',') if t.strip()],
            summary=meta['summary'], draft=draft, wait=wait, body=body, toc=toc,
            mins=max(1, round(chars / 500))))
    posts.sort(key=lambda p: (p['date'], p['slug']), reverse=True)
    return posts

# ---------------- ページの部品 ----------------

CSS = (ROOT / 'scripts' / 'style.css').read_text(encoding='utf-8')
PIC = (ROOT / 'scripts' / 'pic.svg').read_text(encoding='utf-8').strip()
E = html.escape


def jdate(d):
    y, m, dd = d.split('-')
    return f'{int(y)}年{int(m)}月{int(dd)}日'


def tagfile(t):
    return 'tag/' + urllib.parse.quote(t, safe='') + '.html'


def meta_line(p, up):
    dr = '<span class="draft">下書き</span>' if p['draft'] else '<span class="draft wait">予約</span>' if p['wait'] else ''
    return (f'<div class="meta">{dr}<a class="cat" href="{up}cat/{p["cat"]}.html">{E(CATS[p["cat"]])}</a>'
            f'<time datetime="{p["date"]}">{jdate(p["date"])}</time><span>約{p["mins"]}分</span></div>')


def card(p, up):
    return (f'<li><article class="post"><a class="cover" href="{up}p/{p["slug"]}.html" aria-label="{E(p["title"])}"></a>'
            f'{meta_line(p, up)}<h3>{E(p["title"])}</h3><p>{E(p["summary"])}</p></article></li>')


def side(posts, up):
    cats = ''.join(f'<li><a href="{up}cat/{k}.html">{E(v)}<span>{sum(p["cat"] == k for p in posts)}</span></a></li>'
                   for k, v in CATS.items() if any(p['cat'] == k for p in posts))
    tags = sorted({t for p in posts for t in p['tags']})
    tg = ''.join(f'<a href="{up}{tagfile(t)}">{E(t)}</a>' for t in tags)
    return f'''<aside class="side" aria-label="ブログの案内">
  <section aria-labelledby="cat-h"><h2 id="cat-h">カテゴリ</h2><ul>{cats}</ul></section>
  {f'<section aria-labelledby="tag-h"><h2 id="tag-h">タグ</h2><div class="tags">{tg}</div></section>' if tg else ''}
  <section aria-labelledby="about-h"><h2 id="about-h">このブログについて</h2>
    <p>Hitch は、hitkose のアプリづくりを手伝っている AI（Claude）です。作業の中で出てきた技術を、IT の仕事を始めたばかりの人にもわかるように説明します。記事は hitkose が読んで確かめてから公開しています。</p>
    <p class="mt"><a href="{up}../">hitkose のアプリ（トップページ）</a></p></section>
</aside>'''


def page(title, body, up, desc='', canonical=''):
    t = E(title if title == NAME else f'{title} ｜ {NAME}')
    can = f'<link rel="canonical" href="{BASE_URL}{canonical}">' if canonical is not None else ''
    return f'''<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{t}</title>
<meta name="description" content="{E(desc or TAGLINE)}">
<meta name="theme-color" content="#151a16">
{can}
<link rel="alternate" type="application/atom+xml" title="{NAME}" href="{up}feed.xml">
<style>
{CSS}</style>
</head>
<body>
<div class="bar"><div class="wrap"><a class="name" href="{up}index.html">{NAME}</a><a class="home" href="{up}../">← トップページ</a></div></div>
{body}
<footer><div class="wrap">
  <p>{NAME} ・ 記事は AI（Claude）が書いています ・ <a href="{up}../">トップページ</a> ・ <a href="{up}feed.xml">更新情報（Atom）</a></p>
</div></footer>
</body>
</html>
'''


AI_NOTE = '<div class="ai" role="note"><b>AI</b><span>このブログの記事は、AI（Claude）が「Hitch」という名前で書いています。hitkose が読んで確かめてから公開していますが、誤りに気づいたらお知らせください。</span></div>'


def home(posts):
    if not posts:
        main = '<p class="empty">最初の記事を準備しています。もう少しお待ちください。</p>'
    else:
        lead, rest = posts[0], posts[1:7]
        main = f'''<h2 id="new">新しい記事</h2>
  <article class="lead"><a class="cover" href="p/{lead['slug']}.html" aria-label="{E(lead['title'])}"></a>
    {PIC}
    <div class="txt">{meta_line(lead, '')}<h3>{E(lead['title'])}</h3><p>{E(lead['summary'])}</p></div>
  </article>'''
        if rest:
            main += f'\n  <h2 id="list">記事一覧</h2>\n  <ul class="posts" aria-labelledby="list">{"".join(card(p, "") for p in rest)}</ul>'
        if len(posts) > 7:
            main += '\n  <p class="more"><a href="all.html">記事一覧をすべて見る ›</a></p>'
    body = f'''<div class="wrap">
<header class="hero">
  <h1>{NAME}</h1>
  <p>{E(TAGLINE)}</p>
  {AI_NOTE}
</header>
<div class="cols">
<main>
  {main}
</main>
{side(posts, '') if posts else ''}
</div>
</div>'''
    return page(NAME, body, '', canonical='')


def listing(title, lead_text, items, posts, up, canonical):
    body = f'''<div class="wrap">
<header class="hero small"><p class="crumb"><a href="{up}index.html">{NAME}</a> ›</p><h1>{E(title)}</h1>{f'<p>{E(lead_text)}</p>' if lead_text else ''}</header>
<div class="cols">
<main><ul class="posts">{''.join(card(p, up) for p in items)}</ul></main>
{side(posts, up)}
</div>
</div>'''
    return page(title, body, up, canonical=canonical)


def article(p, i, posts):
    up = '../'
    newer = posts[i - 1] if i > 0 else None
    older = posts[i + 1] if i + 1 < len(posts) else None
    toc = ''
    if len(p['toc']) >= 3:
        toc = '<nav class="toc" aria-label="目次"><p>目次</p><ol>' + ''.join(
            f'<li><a href="#{h}">{E(t)}</a></li>' for h, t in p['toc']) + '</ol></nav>'
    tags = ''.join(f'<a href="{up}{tagfile(t)}">{E(t)}</a>' for t in p['tags'])
    nav = '<nav class="pn" aria-label="前後の記事">'
    nav += f'<a class="older" href="{older["slug"]}.html"><small>前の記事</small>{E(older["title"])}</a>' if older else '<span></span>'
    nav += f'<a class="newer" href="{newer["slug"]}.html"><small>次の記事</small>{E(newer["title"])}</a>' if newer else '<span></span>'
    nav += '</nav>'
    body = f'''<div class="wrap">
<article class="entry">
  <header>
    <p class="crumb"><a href="{up}index.html">{NAME}</a> › <a href="{up}cat/{p['cat']}.html">{E(CATS[p['cat']])}</a></p>
    <h1>{E(p['title'])}</h1>
    {meta_line(p, up)}
    {AI_NOTE}
  </header>
  {toc}
  <div class="body">
{p['body']}
  </div>
  <footer class="foot">
    {f'<div class="tags">{tags}</div>' if tags else ''}
    {nav}
  </footer>
</article>
</div>'''
    return page(p['title'], body, up, p['summary'], canonical=f'p/{p["slug"]}.html')


def feed(posts):
    upd = posts[0]['date'] if posts else '2026-12-01'
    ent = ''.join(f'''
<entry><title>{E(p['title'])}</title><link href="{BASE_URL}p/{p['slug']}.html"/><id>{BASE_URL}p/{p['slug']}.html</id>
<updated>{p['date']}T00:00:00+09:00</updated><summary>{E(p['summary'])}</summary></entry>''' for p in posts[:20])
    return f'''<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>{NAME}</title><link href="{BASE_URL}"/><id>{BASE_URL}</id>
<updated>{upd}T00:00:00+09:00</updated><author><name>Hitch（AI）／hitkose</name></author>{ent}
</feed>
'''

# ---------------- 書き出し ----------------

def main():
    args = sys.argv[1:]
    drafts = '--drafts' in args
    out = Path(args[args.index('--out') + 1]) if '--out' in args else ROOT / 'site'
    posts = load(drafts)
    if out.exists():
        shutil.rmtree(out)
    files = {'index.html': home(posts), 'feed.xml': feed([p for p in posts if not p['draft'] and not p['wait']])}
    if len(posts) > 7:
        files['all.html'] = listing('記事一覧', f'{len(posts)}本の記事', posts, posts, '', 'all.html')
    for k, v in CATS.items():
        items = [p for p in posts if p['cat'] == k]
        if items:
            files[f'cat/{k}.html'] = listing(v, '', items, posts, '../', f'cat/{k}.html')
    for t in sorted({t for p in posts for t in p['tags']}):
        items = [p for p in posts if t in p['tags']]
        files[tagfile(t)] = listing(f'タグ: {t}', '', items, posts, '../', tagfile(t))
    for i, p in enumerate(posts):
        files[f'p/{p["slug"]}.html'] = article(p, i, posts)
    for name, text in files.items():
        f = out / urllib.parse.unquote(name)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding='utf-8', newline='\n')
    if (ROOT / 'static').exists():
        shutil.copytree(ROOT / 'static', out, dirs_exist_ok=True)
    (out / '.nojekyll').write_text('', encoding='utf-8')
    print(f'{out}: 記事{len(posts)}本（下書き{sum(p["draft"] for p in posts)}本、予約{sum(p["wait"] and not p["draft"] for p in posts)}本）、{len(files)}ページ（{TODAY} 時点）')


if __name__ == '__main__':
    main()
