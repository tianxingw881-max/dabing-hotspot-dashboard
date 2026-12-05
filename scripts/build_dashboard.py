"""Build the local four-section dashboard from the existing daily archives."""
import hashlib
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / '综合日报归档'
TEMPLATE = ROOT / 'templates' / 'dashboard.html'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf8', delete=False) as f:
        f.write(content)
    os.replace(f.name, path)


def website(url):
    return url if isinstance(url, str) and urlsplit(url).scheme in ('https', 'http') else ''


def category(board):
    if board['group'] in ('热门音乐', '热点音乐'):
        return '音乐'
    if board['group'] in ('热门视频', '热点视频'):
        return '视频'
    if '挑战榜' in board['name'] or board['group'] in ('热梗', '热点梗', '热门梗'):
        return '热梗'
    return '话题'


def build_data(report):
    music_path = ROOT / '音乐热点' / '日报归档' / (report['date'] + '.json')
    music = read(music_path)['music'] if music_path.exists() else {}
    charts = {(c['name'], t['rank']): t for c in music.get('charts', []) for t in c['tracks']}
    songs = {(p['title'], p['artist']): p for p in music.get('pitches', [])}
    reviews = {(s['title'], s['artist']): s.get('work_review', {}) for v in music.get('groups', {}).values() for s in v}
    videos = {v['url'].rstrip('/'): v for v in report.get('verified_videos', [])}
    cards, all_boards = {}, []
    for b in report['boards']:
        cat = category(b)
        all_boards.append(dict(name=b['name'], cat=cat, source=b['source'], time=b['source_time'],
                               note=b.get('note',''), count=len(b['rows'])))
        for n, r in enumerate(b['rows']):
            title = r['title']
            artist = r.get('detail', '') if cat == '音乐' else ''
            url = website(r.get('url'))
            # Group only identical song versions with a matching artist. Distinct posts keep their own URLs.
            identity = url.rstrip('/') if cat == '视频' and url else title + '|' + artist
            key = cat + '|' + identity
            if key not in cards:
                cards[key] = dict(title=title, cat=cat, artist=artist, time=b['source_time'], refs=[],
                                  body='', note='', extra=[], feature=False, time_label='榜单', tag=cat)
            card = cards[key]
            track = charts.get((b['name'], r['rank']), {})
            prev = track.get('prev_rank')
            delta = ''
            if track.get('is_new'):
                delta = '新进榜'
            elif isinstance(prev, int) and isinstance(r['rank'], int) and prev != r['rank']:
                delta = ('↑' if prev > r['rank'] else '↓') + str(abs(prev - r['rank']))
            elif '新上榜' in str(r.get('detail','')) or '对比上期新进' in str(r.get('detail','')):
                delta = '新进榜'
            review = reviews.get((title, artist), {})
            if review.get('original') == 'unavailable' and url == review.get('original_url'):
                url = ''
            ref = dict(name=b['name'], title=title, rank=r['rank'], url=url or website(b['source']), board=website(b['source']),
                       time=b['source_time'], detail=r.get('detail',''), delta=delta)
            card['refs'].append(ref)
            if cat == '热梗':
                card['tag'] = '挑战玩法'
            if cat == '音乐' and (title,artist) in songs:
                pitch = songs[(title,artist)]
                card.update(body=pitch['angle'], note=pitch['reason'], tag=pitch['format'], feature=True)
                card['extra'] = [{'label':'已核同曲作品','url':pitch['work_url']}]
            if cat == '视频' and url.rstrip('/') in videos:
                v = videos[url.rstrip('/')]
                stats = r.get('stats', {})
                metrics = ' · '.join(f'{stats[k]:,} {text}' for k,text in [('view','播放'),('like','赞'),('favorite','收藏'),('share','分享')] if isinstance(stats.get(k),int))
                card.update(body=metrics, note='已打开原帖，核对标题、作者和发布时间。', artist=v.get('author',''),
                            tag='已核原帖', feature=True, time=r.get('published_at') or v.get('date') or b['source_time'], time_label='发布')
            if n == 0:
                card['feature'] = True
    for m in report.get('memes', []):
        if not website(m.get('url')):
            continue
        cards['释义|'+m['url']] = dict(cat='热梗', title=m['title'], tag='梗释义', artist='', body=m['summary'],
            note='', extra=[], time=m['published_at'], time_label='发布', feature=True,
            refs=[dict(name=m['source'],rank=None,url=m['url'],board=m['url'],time=m['published_at'],detail='',delta='')])
    for event in report.get('highlights', []):
        related = [c for c in cards.values() if c['cat']=='话题' and c['title'] in event['titles']]
        if not related:
            continue
        ref_list = [r for c in related for r in c['refs']]
        for k in list(cards):
            if cards[k] in related:
                del cards[k]
        cards['专题|'+event['title']] = dict(cat='话题', title=event['title'],tag='事件追踪',artist='',body=event['summary'],
            note='',time=report['published_at'],time_label='汇总', refs=ref_list, feature=True,
            extra=[dict(label='原始报道',url=event['url'])])
    for k,c in cards.items():
        c['id'] = hashlib.sha256(k.encode()).hexdigest()[:16]
    return dict(day=report['date'],published=report['published_at'],boards=all_boards,
                items=list(cards.values()), verified=len(videos))


def main():
    template = TEMPLATE.read_text()
    files = sorted(p for p in ARCHIVE.glob('????-??-??.json') if re.fullmatch(r'\d{4}-\d\d-\d\d', p.stem))
    if not files:
        raise SystemExit('综合日报归档中没有快照')
    days = [p.stem for p in reversed(files)]
    for path in files:
        report = read(path)
        if report['date'] != path.stem or date.fromisoformat(path.stem).isoformat() != path.stem:
            raise ValueError(f'归档日期不匹配 {path.name}')
        data = dict(build_data(report), days=days)
        targets = [(path.with_suffix('.html'), '../')]
        if path == files[-1]:
            targets.append((ROOT / '每日综合热点.html',''))
        for target,prefix in targets:
            payload = json.dumps(dict(data,prefix=prefix),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
            write(target, template.replace('__DASHBOARD_DATA__',payload))
    print(f'已生成 {len(days)} 期，首页日期 {days[0]}')


if __name__ == '__main__':
    main()
