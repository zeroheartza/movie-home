"""ข้อมูลหนัง: เดาชื่อ/ปีจากชื่อไฟล์ -> ค้น TMDB (โปสเตอร์ เรื่องย่อ แนว คะแนน) -> ไม่เจอก็ตัดเฟรมจากวิดีโอด้วย ffmpeg

TMDB ค้นด้วย include_adult=false และข้ามผลที่ติดธง adult เสมอ
"""
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse

from django.conf import settings
from django.core.files.base import ContentFile

from .models import Movie
from .net import get as _get
from .paths import to_local

VIDEO_EXTS = {'.mp4', '.mkv', '.avi', '.wmv', '.mov', '.ts', '.m4v', '.webm', '.mpg', '.mpeg', '.m2ts'}
TMDB_API = 'https://api.themoviedb.org/3'
TMDB_IMG = 'https://image.tmdb.org/t/p'

# ---------- เดาชื่อ/ปีจากชื่อไฟล์ ----------
# คำที่เจอแล้วตัดทิ้งตั้งแต่ตรงนั้น (คุณภาพไฟล์/ที่มา/codec)
JUNK_RE = re.compile(
    r'\b(2160p|1080p|1080i|720p|576p|480p|4k|uhd|hdr10?|dv|bluray|blu-ray|bdrip|brrip|bdremux|remux|'
    r'web-?dl|webrip|web|hdrip|dvdrip|dvdscr|dvd|hdtv|hdcam|cam|ts|tc|x264|x265|h\.?264|h\.?265|hevc|avc|'
    r'xvid|divx|10bit|8bit|aac\d?(\.\d)?|ac3|dts(-hd)?|truehd|atmos|ddp?\d?(\.\d)?|eac3|flac|mp3|'
    r'extended|unrated|remastered|directors\.?cut|proper|repack|limited|internal|multi|dual(-audio)?|'
    r'subbed|dubbed|thai|eng|sub|subs|nf|amzn|dsnp|hmax|atvp)\b', re.I)
YEAR_RE = re.compile(r'(?<![0-9])(19[2-9]\d|20[0-4]\d)(?![0-9])')
BRACKET_PREFIX_RE = re.compile(r'^\s*[\[(【][^\])】]*[\])】]\s*')  # [YTS.MX] / (สำรอง) ข้างหน้า
SITE_PREFIX_RE = re.compile(r'^\s*(www\.)?[a-z0-9-]+\.(com|net|org|to|mx|lol|ag|in|cc)\s*[-@_ ]\s*', re.I)
PART_RE = re.compile(r'[\s._-]*(cd|disc|disk|part|pt)[\s._-]*\d+\s*$', re.I)


def parse_name(name):
    """'The.Matrix.1999.1080p.BluRay.x264-GRP.mkv' -> ('The Matrix', 1999)"""
    stem, ext = os.path.splitext(name)
    if ext.lower() in VIDEO_EXTS or ext.lower() in ('.srt', '.torrent'):
        name = stem
    name = SITE_PREFIX_RE.sub('', BRACKET_PREFIX_RE.sub('', name))
    text = re.sub(r'[._]+', ' ', name)
    text = re.sub(r'\s+', ' ', text).strip()

    year, cut = None, len(text)
    # ใช้ปีตัวสุดท้ายที่ไม่ได้อยู่ต้นชื่อ (กันหนังชื่อ "1917" / "2012")
    for m in YEAR_RE.finditer(text):
        if m.start() > 0:
            year, cut = int(m.group(1)), m.start()
    junk = JUNK_RE.search(text)
    if junk and junk.start() > 0:
        cut = min(cut, junk.start())
    title = text[:cut]
    title = re.sub(r'[\[\](){}]', ' ', title)
    title = PART_RE.sub('', title)
    title = re.sub(r'\s+', ' ', title).strip(' -–—:')
    return (title or text or name), year


def title_key(name):
    """ใช้เทียบว่าไฟล์ 2 ไฟล์เป็นเรื่องเดียวกันไหม (ไม่สน cd1/cd2/part)"""
    title, year = parse_name(name)
    return re.sub(r'[^a-z0-9ก-๙]', '', title.lower()), year


# ---------- ไฟล์วิดีโอ ----------
def list_videos(path):
    """ไฟล์วิดีโอทั้งหมดใน path (ไฟล์หรือโฟลเดอร์) เรียงจากใหญ่ไปเล็ก — คืนเป็น path ที่เปิดได้บนเครื่องนี้"""
    if not path:
        return []
    path = to_local(path)
    if os.path.isfile(path):
        return [path] if os.path.splitext(path)[1].lower() in VIDEO_EXTS else []
    found = []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith('.')]
        for f in files:
            if os.path.splitext(f)[1].lower() in VIDEO_EXTS:
                found.append(os.path.join(root, f))
    return sorted(found, key=_size, reverse=True)


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def find_video(path):
    videos = list_videos(path)
    return videos[0] if videos else None


def grab_video_frame(path):
    """ตัดเฟรมนาทีที่ 10 (หรือเร็วกว่านั้นถ้าไฟล์สั้น) คืน bytes jpg"""
    video = find_video(path) if path else None
    if not video:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, 'frame.jpg')
        for seek in ('600', '120', '10', '0'):
            cmd = [settings.FFMPEG, '-y', '-loglevel', 'error', '-ss', seek, '-i', video,
                   '-frames:v', '1', '-vf', 'scale=720:-2', '-q:v', '3', out]
            try:
                subprocess.run(cmd, timeout=60, check=False,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except (OSError, subprocess.TimeoutExpired):
                return None
            if os.path.isfile(out) and os.path.getsize(out) > 0:
                with open(out, 'rb') as f:
                    return f.read()
    return None


# ---------- TMDB ----------
class TmdbError(Exception):
    pass


def tmdb_enabled():
    return bool(settings.TMDB_API_KEY)


def _tmdb(path, **params):
    key = settings.TMDB_API_KEY
    headers = {'Accept': 'application/json'}
    if len(key) > 40:  # Read Access Token (v4) ยาวมาก ส่งเป็น Bearer
        headers['Authorization'] = f'Bearer {key}'
    else:
        params['api_key'] = key
    url = f'{TMDB_API}{path}?{urllib.parse.urlencode(params)}'
    try:
        return json.loads(_get(url, headers=headers)[0])
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise TmdbError('TMDB_API_KEY ไม่ถูกต้อง')
        if e.code == 404:
            return None
        raise TmdbError(f'TMDB ตอบ {e.code}')
    except (OSError, ValueError) as e:
        raise TmdbError(f'ต่อ TMDB ไม่ได้ ({e})')


def tmdb_search(query, year=None, limit=10):
    """ผลค้นหนัง (ไม่รวมหนังผู้ใหญ่) — ถ้าระบุปีแล้วไม่เจอ ลองแบบไม่ระบุปี"""
    if not query:
        return []
    base = {'query': query, 'include_adult': 'false', 'language': settings.TMDB_LANGUAGE}
    data = _tmdb('/search/movie', **base, **({'year': year} if year else {}))
    results = (data or {}).get('results') or []
    if not results and year:
        results = (_tmdb('/search/movie', **base) or {}).get('results') or []
    out = []
    for r in results:
        if r.get('adult'):
            continue
        date = r.get('release_date') or ''
        out.append({
            'id': r['id'],
            'title': r.get('title') or r.get('original_title') or '',
            'original_title': r.get('original_title') or '',
            'year': int(date[:4]) if date[:4].isdigit() else None,
            'overview': r.get('overview') or '',
            'poster': f'{TMDB_IMG}/w185{r["poster_path"]}' if r.get('poster_path') else None,
            'rating': r.get('vote_average'),
        })
    return out[:limit]


def tmdb_details(tmdb_id):
    data = _tmdb(f'/movie/{int(tmdb_id)}', language=settings.TMDB_LANGUAGE)
    if not data or data.get('adult'):
        return None
    # ไม่มีเรื่องย่อภาษาที่ตั้งไว้ ใช้ภาษาอังกฤษแทน
    if not data.get('overview') and not settings.TMDB_LANGUAGE.startswith('en'):
        en = _tmdb(f'/movie/{int(tmdb_id)}', language='en-US') or {}
        data['overview'] = en.get('overview') or ''
        if not data.get('poster_path'):
            data['poster_path'] = en.get('poster_path')
    return data


def _download_image(path, size):
    try:
        data, _ = _get(f'{TMDB_IMG}/{size}{path}')
    except Exception:
        return None
    return data if len(data) > 2000 else None


def apply_tmdb(movie, tmdb_id):
    """เติมข้อมูลจาก TMDB id นี้ให้ movie — คืน True ถ้าสำเร็จ"""
    d = tmdb_details(tmdb_id)
    if not d:
        return False
    date = d.get('release_date') or ''
    movie.tmdb_id = d['id']
    movie.title = d.get('title') or d.get('original_title') or movie.title
    movie.original_title = d.get('original_title') or ''
    movie.year = int(date[:4]) if date[:4].isdigit() else movie.year
    movie.overview = d.get('overview') or ''
    movie.genres = '|'.join(g['name'] for g in d.get('genres') or [])
    movie.rating = d.get('vote_average') or None
    movie.runtime = d.get('runtime') or None
    movie.meta_tried = True

    if movie.poster_source != Movie.POSTER_UPLOAD and d.get('poster_path'):
        data = _download_image(d['poster_path'], 'w500')
        if data:
            if movie.poster:
                movie.poster.delete(save=False)
            movie.poster.save(f'tmdb-{d["id"]}-{movie.pk}.jpg', ContentFile(data), save=False)
            movie.poster_source = Movie.POSTER_WEB
    if d.get('backdrop_path'):
        data = _download_image(d['backdrop_path'], 'w1280')
        if data:
            if movie.backdrop:
                movie.backdrop.delete(save=False)
            movie.backdrop.save(f'tmdb-{d["id"]}-{movie.pk}.jpg', ContentFile(data), save=False)
    movie.save()
    return True


def update_metadata(movie):
    """ค้น TMDB ด้วยชื่อที่เดาจากไฟล์ แล้วเอาผลแรก — โยน TmdbError ถ้าต่อ TMDB ไม่ได้"""
    title, year = parse_name(movie.name)
    results = tmdb_search(title, year, limit=1)
    if results and apply_tmdb(movie, results[0]['id']):
        return True
    movie.meta_tried = True
    movie.save(update_fields=['meta_tried', 'updated_at'])
    return False


def update_poster_from_video(movie, force=False):
    """โปสเตอร์สำรองจากเฟรมในวิดีโอ (ใช้เมื่อไม่มีโปสเตอร์)"""
    if movie.poster and not force:
        return False
    data = grab_video_frame(movie.path)
    if movie.finished:
        movie.poster_tried = True
    if data:
        if movie.poster:
            movie.poster.delete(save=False)
        movie.poster.save(f'frame-{movie.pk}.jpg', ContentFile(data), save=False)
        movie.poster_source = Movie.POSTER_VIDEO
    movie.save()
    return bool(data)
