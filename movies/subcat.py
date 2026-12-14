"""ซับจาก subtitlecat.com: ค้นตามชื่อหนัง -> ดูว่ามีภาษาอะไร -> เอาภาษาไทย (มีไฟล์ไทยก็โหลดเลย ไม่มีก็แปลเอง)

การแปลใช้ Google Translate แบบเดียวกับปุ่ม Translate ของ subtitlecat (translate.googleapis.com, client=gtx)
"""
import html
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .net import UA, _opener, get

BASE = 'https://www.subtitlecat.com'
ROW_RE = re.compile(
    r'<td><a href="(subs/\d+/[^"]+\.html)">([^<]+)</a>\s*([^<]*)</td>.*?'
    r'Size</span><span class="sub-table__metric-value">([^<]*)</span>.*?'
    r'Downloads</span><span class="sub-table__metric-value">(\d+).*?'
    r'Languages</span><span class="sub-table__metric-value">(\d+)', re.S)
# รหัสภาษาอยู่ท้ายสุด: ...-th.srt / ...-zh-TW.srt (ชื่อซับเองก็มี - ได้)
SRT_LINK_RE = re.compile(r'href="(/subs/\d+/[^"]+-([a-z]{2,3}(?:-[A-Z]{2})?)\.srt)"')
ORIG_RE = re.compile(r"translate_from_server_folder\('[^']+', '([^']+-orig\.srt)', '(/subs/\d+/)'\)")
FROM_RE = re.compile(r'translated from ([^)<]+)')
SRT_TIME_LINE = re.compile(r'^\d+:\d{2}:\d{2}[,.]\d{3}\s*-->')

TRANSLATE_URL = 'https://translate.googleapis.com/translate_a/single'
CHUNK_CHARS = 3500


def _text(url):
    return get(url)[0].decode('utf-8-sig', 'replace')


def details(page_url):
    """ภาษาที่มีไฟล์พร้อมโหลด {lang: url} และ url ของซับต้นฉบับ"""
    page = _text(page_url)
    langs = {lang: BASE + href for href, lang in SRT_LINK_RE.findall(page)}
    m = ORIG_RE.search(page)
    orig = BASE + m.group(2) + m.group(1) if m else None
    return langs, orig


def _words(text):
    return re.findall(r'[a-z0-9]+', text.lower())


def _title_matches(query, title, year=None):
    """ชื่อซับต้องมีทุกคำของชื่อหนัง (และปี ถ้ามีปีอยู่ในชื่อซับ)"""
    words = set(_words(title))
    if not set(_words(query)) <= words:
        return False
    years = {w for w in words if re.fullmatch(r'(19|20)\d\d', w)}
    return not (year and years and str(year) not in years)


def search(query, year=None):
    """ผลค้นหาที่ชื่อตรงกับหนังเรื่องนี้ พร้อมบอกว่ามีภาษาไทยแล้วหรือต้องแปล"""
    q = f'{query} {year}' if year else query
    page = _text(f'{BASE}/index.php?search={urllib.parse.quote(q)}')
    if year and not ROW_RE.search(page):  # ใส่ปีแล้วไม่เจอ ลองแค่ชื่อ
        page = _text(f'{BASE}/index.php?search={urllib.parse.quote(query)}')
    results = []
    for href, title, note, size, downloads, langs in ROW_RE.findall(page):
        title = html.unescape(title).strip()
        if not _title_matches(query, title, year):
            continue
        frm = FROM_RE.search(note)
        results.append({
            'url': f'{BASE}/{href}',
            'title': title,
            'from_lang': frm.group(1).strip() if frm else '',
            'size': size.strip(),
            'downloads': int(downloads),
            'languages': int(langs),
        })

    # ดูรายละเอียดทุกตัวพร้อมกัน ว่ามีไทยสำเร็จรูปไหม
    def enrich(r):
        try:
            langs, orig = details(r['url'])
        except Exception:
            langs, orig = {}, None
        r['has_thai'] = 'th' in langs
        r['has_english'] = 'en' in langs
        r['can_translate'] = bool(langs or orig)
        return r

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(enrich, results))
    results.sort(key=lambda r: (not r['has_thai'], -r['downloads']))
    return results


# ---------- แปล SRT ----------
def _translate_chunk(text, src):
    data = urllib.parse.urlencode({'client': 'gtx', 'sl': src, 'tl': 'th', 'dt': 't', 'q': text}).encode()
    req = urllib.request.Request(TRANSLATE_URL, data=data, headers={
        'User-Agent': UA, 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'})
    with _opener.open(req, timeout=30) as r:
        body = json.load(r)
    return ''.join(part[0] for part in body[0] if part and part[0])


def _translate_lines(lines, src):
    """แปลหลายบรรทัดทีเดียว (คั่นด้วย \\n) — ถ้าจำนวนบรรทัดที่ได้คืนไม่ตรง แปลทีละบรรทัดแทน"""
    out = _translate_chunk('\n'.join(lines), src).split('\n')
    if len(out) == len(lines):
        return [o.strip() for o in out]
    return [_translate_chunk(line, src).strip() for line in lines]


def translate_srt(srt, src='auto'):
    lines = srt.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    # บรรทัดที่ต้องแปล = ไม่ใช่เลขลำดับ ไม่ใช่เวลา ไม่ใช่บรรทัดว่าง
    idx = [i for i, line in enumerate(lines)
           if line.strip() and not line.strip().isdigit() and not SRT_TIME_LINE.match(line.strip())]
    chunks, cur, size = [], [], 0
    for i in idx:
        if cur and size + len(lines[i]) > CHUNK_CHARS:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(lines[i]) + 1

    if cur:
        chunks.append(cur)

    def run(chunk):
        return chunk, _translate_lines([lines[i] for i in chunk], src)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for chunk, translated in pool.map(run, chunks):
            for i, t in zip(chunk, translated):
                lines[i] = t
    return '\n'.join(lines)


def thai_srt(page_url):
    """คืน (ข้อความ srt ภาษาไทย, วิธีที่ได้มา: 'subtitlecat' หรือ 'translated-from-<lang>')"""
    langs, orig = details(page_url)
    if 'th' in langs:
        return _text(langs['th']), 'subtitlecat'
    if 'en' in langs:
        return translate_srt(_text(langs['en']), 'en'), 'translated-from-en'
    source = orig or next(iter(langs.values()), None)
    if not source:
        raise ValueError('ซับนี้ไม่มีไฟล์ให้โหลด')
    return translate_srt(_text(source), 'auto'), 'translated'
