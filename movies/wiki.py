"""รายชื่อหนังไทยพร้อมโปสเตอร์จากวิกิพีเดียภาษาไทย (ไม่ต้องใช้ API key)

ใช้หมวดหมู่ "ภาพยนตร์ไทยที่ออกฉายในปี พ.ศ. XXXX" — ดึงทีละปี แล้วเก็บ cache ไว้ 1 วัน
(วิกิพีเดียจำกัดความถี่การเรียก ถ้าเรียกถี่ ๆ จะตอบ 429)
"""
import json
import re
import time
import urllib.error
import urllib.parse
from datetime import date

from django.core.cache import cache

from .net import get as _get

WIKI = 'https://th.wikipedia.org'
# วิกิมีเดียขอให้ระบุชื่อโปรแกรมใน User-Agent
HEADERS = {'User-Agent': 'MovieHome/1.0 (personal home media library)', 'Accept': 'application/json'}
CATEGORY = 'หมวดหมู่:ภาพยนตร์ไทยที่ออกฉายในปี พ.ศ. {}'
EN_NAME_RE = re.compile(r'\(อังกฤษ:\s*([^)]+?)\s*\)')


class WikiError(Exception):
    pass


def current_be_year():
    return date.today().year + 543


def _api(**params):
    params.update(format='json', formatversion=2)
    url = f'{WIKI}/w/api.php?{urllib.parse.urlencode(params)}'
    try:
        return json.loads(_get(url, headers=HEADERS)[0])
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise WikiError('วิกิพีเดียขอให้รอสักครู่ (เรียกถี่เกินไป) ลองใหม่ในอีกไม่กี่นาที')
        raise WikiError(f'วิกิพีเดียตอบ {e.code}')
    except (OSError, ValueError) as e:
        raise WikiError(f'ต่อวิกิพีเดียไม่ได้ ({e})')


def thai_films(be_year):
    """หนังไทยที่ออกฉายในปี พ.ศ. นี้ — list ของ dict เรียงตามชื่อ"""
    be_year = int(be_year)
    key = f'wiki-thai-films-{be_year}'
    hit = cache.get(key)
    if hit is not None:
        return hit

    params = {
        'action': 'query', 'generator': 'categorymembers', 'gcmtitle': CATEGORY.format(be_year),
        'gcmtype': 'page', 'gcmlimit': 50,
        'prop': 'pageimages|extracts|info', 'inprop': 'url',
        'piprop': 'thumbnail', 'pithumbsize': 400, 'pilicense': 'any', 'pilimit': 50,
        'exintro': 1, 'explaintext': 1, 'exlimit': 20, 'exchars': 600,
    }
    pages = {}
    cont = {}
    for _ in range(8):  # เรื่องย่อได้ทีละ 20 เรื่อง ต้องเรียกต่อ (continue) จนครบ
        data = _api(**params, **cont)
        for p in (data.get('query') or {}).get('pages') or []:
            cur = pages.setdefault(p['pageid'], {})
            for k, v in p.items():
                if v not in (None, '') and k not in cur:
                    cur[k] = v
        if 'continue' not in data:
            break
        cont = data['continue']
        time.sleep(0.3)

    films = []
    for p in pages.values():
        title = p.get('title') or ''
        if title.startswith('รายชื่อ'):  # หน้ารวมรายชื่อ ไม่ใช่หนัง
            continue
        overview = re.sub(r'\s+', ' ', p.get('extract') or '').strip()
        en = EN_NAME_RE.search(overview)
        films.append({
            'id': p['pageid'],
            'title': re.sub(r'\s*\(ภาพยนตร์[^)]*\)$', '', title),  # "ชื่อ (ภาพยนตร์ พ.ศ. 2567)" -> "ชื่อ"
            'en_title': en.group(1) if en else '',
            'year': be_year - 543,
            'be_year': be_year,
            'overview': overview,
            'poster': (p.get('thumbnail') or {}).get('source'),
            'url': p.get('fullurl') or f'{WIKI}/wiki/{urllib.parse.quote(title)}',
        })
    films.sort(key=lambda f: f['title'])
    cache.set(key, films, 24 * 3600)
    return films
