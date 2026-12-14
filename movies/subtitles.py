"""หาไฟล์ซับข้างไฟล์หนัง และแปลง SRT -> WebVTT ให้ <track> ของเบราว์เซอร์ใช้ได้"""
import os
import re

from .paths import to_local

SUB_EXTS = ('.srt', '.vtt')
# BOM ก่อน แล้วค่อยลอง encoding ที่ซับไทย/จีน/ญี่ปุ่นมักใช้
ENCODINGS = ('utf-8-sig', 'cp874', 'gb18030', 'shift_jis')
SRT_TIME_RE = re.compile(r'(\d+:\d{2}:\d{2}),(\d{3})')
ASS_TAG_RE = re.compile(r'\{\\[^}]*\}')  # เช่น {\an8} ที่บางไฟล์ SRT ติดมา
LANGS = [
    (re.compile(r'(^|[\W_])(th|tha|thai|ไทย)([\W_]|$)', re.I), 'th', 'ไทย'),
    (re.compile(r'(^|[\W_])(en|eng|english)([\W_]|$)', re.I), 'en', 'English'),
    (re.compile(r'(^|[\W_])(zh|chs|cht|chi|chinese|sc|tc)([\W_]|$)', re.I), 'zh', '中文'),
    (re.compile(r'(^|[\W_])(ja|jp|jpn|japanese)([\W_]|$)', re.I), 'ja', '日本語'),
]


def _norm(name):
    return re.sub(r'[^a-z0-9]', '', os.path.splitext(name)[0].split('@')[-1].lower())


def find_subtitles(movie_path, video_path):
    """ซับของวิดีโอนี้ (ตัวที่ชื่อตรงกับวิดีโอมาก่อน)

    - torrent แบบโฟลเดอร์: ซับทุกไฟล์ในโฟลเดอร์นั้น
    - torrent ไฟล์เดียว (อยู่ในโฟลเดอร์รวมกับเรื่องอื่น): เอาเฉพาะซับที่ชื่อขึ้นต้นเหมือนวิดีโอ
    """
    if not video_path:
        return []
    movie_path = to_local(movie_path)
    vnorm = _norm(os.path.basename(video_path))
    if os.path.isdir(movie_path):
        subs = []
        for root, _, files in os.walk(movie_path):
            subs += [os.path.join(root, f) for f in files if f.lower().endswith(SUB_EXTS)]
    else:
        folder = os.path.dirname(video_path)
        subs = [os.path.join(folder, f) for f in os.listdir(folder)
                if f.lower().endswith(SUB_EXTS) and _norm(f).startswith(vnorm)]
    matched = [s for s in subs if _norm(os.path.basename(s)).startswith(vnorm)]
    return sorted(matched) + sorted(s for s in subs if s not in matched)


SCRIPTS = [  # (ช่วงตัวอักษร, srclang, ชื่อ) ใช้เดาภาษาจากเนื้อหาเมื่อชื่อไฟล์ไม่บอก
    (re.compile('[฀-๿]'), 'th', 'ไทย'),
    (re.compile('[぀-ヿ]'), 'ja', '日本語'),
    (re.compile('[一-鿿]'), 'zh', '中文'),
]


def describe(path):
    """(srclang, label) จากชื่อไฟล์ ถ้าไม่บอกก็ดูจากตัวอักษรในไฟล์"""
    name = os.path.splitext(os.path.basename(path))[0]
    m = re.search(r'\.th\.subtitlecat-(\d+)$', name)
    if m:  # ซับที่ติดตั้งจากปุ่ม "เพิ่ม subtitle"
        return 'th', f'ไทย (subtitlecat #{m.group(1)})'
    m = re.search(r'\.upload-(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})\d{2}(?:-\d+)?$', name)
    if m:  # ซับที่อัปโหลดเอง — ภาษาดูจากเนื้อหา
        lang, label = _sniff_language(path)
        y, mo, d, hh, mm = m.groups()
        return lang, f'{label} (อัปโหลด {d}/{mo} {hh}:{mm})'
    for pattern, lang, label in LANGS:
        if pattern.search(name):
            return lang, f'{label} ({name})'
    lang, label = _sniff_language(path)
    return lang, f'{label} ({name})'


def _sniff_language(path):
    """เดาภาษาจากตัวอักษรในไฟล์ คืน (srclang, ชื่อภาษา)"""
    try:
        with open(path, 'rb') as f:
            sample = _decode(f.read(8192))
    except OSError:
        return '', 'ไม่ทราบภาษา'
    for pattern, lang, label in SCRIPTS:
        if len(pattern.findall(sample)) > 20:
            return lang, label
    return 'en', 'English'


def decode_subtitle(raw):
    """bytes ของไฟล์ซับ -> str (เดา encoding: BOM / UTF-8 / ไทย TIS-620 / จีน / ญี่ปุ่น)"""
    return _decode(raw)


def _decode(raw):
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16')
    for enc in ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace')


def to_vtt(path):
    with open(path, 'rb') as f:
        text = _decode(f.read()).replace('\r\n', '\n').replace('\r', '\n')
    if path.lower().endswith('.vtt'):
        return text if text.lstrip().startswith('WEBVTT') else 'WEBVTT\n\n' + text
    text = SRT_TIME_RE.sub(r'\1.\2', text)
    text = ASS_TAG_RE.sub('', text)
    return 'WEBVTT\n\n' + text.strip() + '\n'
