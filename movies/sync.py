"""รวมหนังจาก 3 แหล่งเข้าคลัง (ตาราง Movie)

1. ตัวโหลดในเว็บ (ตาราง Download)            key = 'lt:<info_hash>'
2. BitTorrent/uTorrent resume.dat (BT_SYNC=1) key = 'bt:<ชื่อ .torrent>' — เฉพาะที่บันทึกอยู่ในโฟลเดอร์หนัง
3. ไฟล์/โฟลเดอร์ในโฟลเดอร์หนัง (MOVIE_DIRS)   key = 'dir:<path>' — ข้ามอันที่เป็นของ torrent อยู่แล้ว

ข้อมูลหนัง (TMDB) และโปสเตอร์สำรองหาใน thread เบื้องหลัง ไม่ให้หน้าเว็บค้าง
"""
import datetime as dt
import os
import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

import bt_status

from .metadata import (TmdbError, VIDEO_EXTS, parse_name, title_key, tmdb_enabled, update_metadata,
                       update_poster_from_video)
from .models import Download, Movie
from .paths import inside_library, library_roots, to_local

WEB_PREFIX = 'lt:'
BT_PREFIX = 'bt:'
DIR_PREFIX = 'dir:'
SCAN_EVERY = 30  # วินาที — สแกนโฟลเดอร์หนังอัตโนมัติไม่บ่อยกว่านี้
MIN_VIDEO_SIZE = 50 * 1024 * 1024  # ไฟล์เล็กกว่านี้ที่ชื่อมี sample/trailer ไม่นับเป็นหนัง
SKIP_DIRS = {'$recycle.bin', 'system volume information', '.trash'}

_sync_lock = threading.RLock()
_last_bt_mtime = None
_last_scan = 0.0


def _when(t):
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc) if t else None


def _new_movie_fields(name):
    title, year = parse_name(name)
    return {'name': name, 'title': title[:500], 'year': year}


def _same_or_inside(a, b):
    a, b = (os.path.normcase(os.path.normpath(to_local(p))) for p in (a, b))
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep) or b.startswith(a.rstrip(os.sep) + os.sep)


def _forget(movie):
    for f in (movie.poster, movie.backdrop):
        if f:
            f.delete(save=False)
    movie.delete()


# ---------- รวมทุกแหล่ง ----------
def sync_if_changed():
    """เรียกได้ทุก request: ตัวโหลดในเว็บทุกครั้ง / BitTorrent เมื่อ resume.dat เปลี่ยน / สแกนโฟลเดอร์ทุก 30 วิ"""
    global _last_bt_mtime, _last_scan
    with _sync_lock:
        _sync_downloads()
        if settings.BT_SYNC:
            mtime = _resume_mtime()
            if mtime is not None and mtime != _last_bt_mtime:
                sync_bittorrent()
                _last_bt_mtime = mtime
        if time.monotonic() - _last_scan > SCAN_EVERY:
            scan_folders()
            _last_scan = time.monotonic()
    kick_metadata()


def sync_all():
    """ปุ่ม "อัปเดตคลัง" — ทำทุกอย่างทันที คืน dict สรุปผล"""
    global _last_scan
    with _sync_lock:
        _sync_downloads()
        bt = sync_bittorrent() if settings.BT_SYNC else 0
        found = scan_folders()
        _last_scan = time.monotonic()
    kick_metadata()
    total = Movie.objects.filter(hidden=False, in_client=True, files_missing=False).count()
    return {'total': total, 'bt': bt, 'folders': found}


# ---------- 1. ตัวโหลดในเว็บ ----------
def sync_downloads():
    with _sync_lock:
        _sync_downloads()


def _sync_downloads():
    downloads = {f'{WEB_PREFIX}{d.info_hash}': d for d in Download.objects.filter(remove='')}
    existing = {m.key: m for m in Movie.objects.filter(key__startswith=WEB_PREFIX)}

    for key, d in downloads.items():
        if not d.name:  # ยังไม่ได้ข้อมูล torrent — ยังไม่รู้ชื่อเรื่อง
            continue
        finished = d.finished_at is not None
        files = d.file_list
        fields = {
            'name': d.name,
            'path': d.content_path,
            'percent': 100.0 if finished else d.progress,
            'downloaded': d.downloaded,
            'added_on': d.added_at,
            'completed_on': d.finished_at,
            'finished': finished,
            'files_missing': bool(finished and files and not any(os.path.exists(to_local(f)) for f in files)),
            'in_client': True,
        }
        movie = existing.get(key)
        if movie is None:
            Movie.objects.create(key=key, **{**fields, **_new_movie_fields(d.name)})
            continue
        changed = {k: v for k, v in fields.items() if getattr(movie, k) != v}
        if changed:
            Movie.objects.filter(pk=movie.pk).update(**changed)

    for key, movie in existing.items():  # เลิกโหลด/ลบไปแล้ว -> เอาออกจากคลัง
        if key not in downloads:
            _forget(movie)


# ---------- 2. BitTorrent ----------
def _resume_mtime():
    bt_dir = bt_status.find_bt_dir(settings.BT_DIR)
    try:
        return os.path.getmtime(os.path.join(bt_dir, 'resume.dat')) if bt_dir else None
    except OSError:
        return None


def sync_bittorrent():
    """คืนจำนวน torrent ที่อยู่ในโฟลเดอร์หนัง — torrent ที่อยู่นอกโฟลเดอร์หนังไม่เอาเข้าคลังเลย"""
    rows = [r for r in bt_status.get_torrents(settings.BT_DIR) if inside_library(r['path'])]
    seen = set()
    for r in rows:
        key = BT_PREFIX + r['key']
        seen.add(key)
        fields = {
            'name': r['name'],
            'path': r['path'],
            'percent': 100.0 if r['finished'] else r['pct'],
            'downloaded': r['down'] or 0,
            'added_on': _when(r['added']),
            'completed_on': _when(r['completed']),
            'finished': r['finished'],
            'files_missing': bool(r['finished'] and r['files']
                                  and not any(os.path.exists(to_local(f)) for f in r['files'])),
            'in_client': True,
        }
        movie = Movie.objects.filter(key=key).first()
        if movie is None:
            Movie.objects.create(key=key, **{**fields, **_new_movie_fields(r['name'])})
        else:
            Movie.objects.filter(pk=movie.pk).update(**fields)
    # Remove ใน BitTorrent แล้ว (หรือย้ายออกนอกโฟลเดอร์หนัง) -> เอาออก (ไฟล์ที่ยังอยู่จะกลับมาจากการสแกนโฟลเดอร์)
    for movie in Movie.objects.filter(key__startswith=BT_PREFIX).exclude(key__in=seen):
        _forget(movie)
    return len(rows)


# ---------- 3. สแกนโฟลเดอร์หนัง ----------
def _is_video(name):
    return os.path.splitext(name)[1].lower() in VIDEO_EXTS


def _is_extra(path):
    """ไฟล์ตัวอย่าง/trailer เล็กๆ ที่ติดมากับหนัง"""
    low = os.path.basename(path).lower()
    return any(w in low for w in ('sample', 'trailer')) and _size(path) < MIN_VIDEO_SIZE


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def _videos_in(folder):
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d.lower() not in SKIP_DIRS]
        out += [os.path.join(root, f) for f in files if _is_video(f) and not _is_extra(os.path.join(root, f))]
    return out


def _entries(folder, depth=0):
    """หนังในโฟลเดอร์นี้: [(path, name)] — โฟลเดอร์ที่มีหนังหลายเรื่องปนกันจะแยกเป็นทีละไฟล์"""
    try:
        items = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError:
        return []
    out = []
    for e in items:
        if e.name.startswith('.') or e.name.lower() in SKIP_DIRS:
            continue
        if e.is_file():
            if _is_video(e.name) and not _is_extra(e.path):
                out.append((e.path, e.name))
            continue
        if not e.is_dir() or not _readable(e.path):
            continue
        direct = [os.path.join(e.path, f) for f in os.listdir(e.path)
                  if _is_video(f) and os.path.isfile(os.path.join(e.path, f))
                  and not _is_extra(os.path.join(e.path, f))]
        if not direct:
            # ไม่มีวิดีโอตรงนี้: ถ้าวิดีโออยู่ในโฟลเดอร์ย่อยชั้นเดียว (เช่น Movie/Video/x.mkv) นับเป็นเรื่องเดียว
            # ไม่งั้นเป็นโฟลเดอร์รวม (เช่น Marvel/<เรื่อง>/...) -> ลงไปหาข้างใน
            subdirs = [d for d in os.scandir(e.path) if d.is_dir() and not d.name.startswith('.')]
            if depth < 3 and len(subdirs) > 1:
                out += _entries(e.path, depth + 1)
            elif _videos_in(e.path):
                out.append((e.path, e.name))
        elif len({title_key(os.path.basename(v)) for v in direct}) > 1 and len(direct) > 1:
            out += [(v, os.path.basename(v)) for v in sorted(direct)]  # หนังหลายเรื่องวางรวมกัน
        else:
            out.append((e.path, e.name))  # เรื่องเดียว (อาจมี cd1/cd2)
    return out


def _readable(p):
    try:
        os.listdir(p)
        return True
    except OSError:
        return False


def scan_folders():
    """คืนจำนวนหนังที่เจอในโฟลเดอร์หนัง"""
    torrent_paths = [m.path for m in Movie.objects.filter(Q(key__startswith=WEB_PREFIX) | Q(key__startswith=BT_PREFIX))
                     .exclude(path='')]
    found = {}
    for root in library_roots():
        if not os.path.isdir(root):
            continue
        for path, name in _entries(root):
            if any(_same_or_inside(path, tp) for tp in torrent_paths):
                continue  # เป็นของ torrent ที่อยู่ในคลังแล้ว
            found[DIR_PREFIX + os.path.normcase(os.path.normpath(path))] = (path, name)

    existing = {m.key: m for m in Movie.objects.filter(key__startswith=DIR_PREFIX)}
    for key, (path, name) in found.items():
        if key in existing:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        size = st.st_size if os.path.isfile(path) else sum(_size(v) for v in _videos_in(path))
        when = dt.datetime.fromtimestamp(st.st_mtime, tz=dt.timezone.utc)
        Movie.objects.create(key=key, path=path, percent=100.0, downloaded=size, added_on=when,
                             completed_on=when, finished=True, **_new_movie_fields(name))
    for key, movie in existing.items():  # ไฟล์หาย/ถูกย้าย -> เอาออก
        if key not in found:
            _forget(movie)
    return len(found)


# ---------- หาข้อมูลหนังเบื้องหลัง ----------
_worker = None
_worker_lock = threading.Lock()
_tmdb_error = None
_tmdb_error_at = 0.0
TMDB_RETRY_AFTER = 120  # ต่อ TMDB ไม่ได้ พักก่อนลองใหม่ (วินาที)


def metadata_status():
    """(กำลังหาอยู่ไหม, ข้อความ error ล่าสุดของ TMDB)"""
    return bool(_worker and _worker.is_alive()), _tmdb_error


def _has_metadata_work():
    """มีหนังที่ต้องหาข้อมูล/โปสเตอร์อยู่ไหม (เงื่อนไขเดียวกับ _metadata_loop)"""
    if (tmdb_enabled() and time.monotonic() - _tmdb_error_at > TMDB_RETRY_AFTER
            and Movie.objects.filter(hidden=False, meta_tried=False).exists()):
        return True
    todo = Movie.objects.filter(hidden=False, poster='', finished=True, poster_tried=False)
    if tmdb_enabled():
        todo = todo.filter(meta_tried=True)
    return todo.exists()


def kick_metadata():
    global _worker
    with _worker_lock:
        if _worker and _worker.is_alive():
            return
        # ไม่มีงานก็ไม่ต้องเปิด thread — ไม่งั้นหน้าเว็บจะขึ้น "กำลังหาโปสเตอร์..." ทุกครั้งที่โหลด
        if not _has_metadata_work():
            return
        _worker = threading.Thread(target=_metadata_loop, name='movie-metadata', daemon=True)
        _worker.start()


def _metadata_loop():
    global _tmdb_error, _tmdb_error_at
    try:
        if tmdb_enabled() and time.monotonic() - _tmdb_error_at > TMDB_RETRY_AFTER:
            while True:
                movie = Movie.objects.filter(hidden=False, meta_tried=False).order_by('-added_on').first()
                if movie is None:
                    break
                try:
                    update_metadata(movie)
                    _tmdb_error = None
                except TmdbError as e:
                    _tmdb_error, _tmdb_error_at = str(e), time.monotonic()
                    break
                except Exception as e:  # ข้อมูลแปลกๆ เรื่องเดียว อย่าให้ค้างทั้งคิว
                    Movie.objects.filter(pk=movie.pk).update(meta_tried=True)
                    _tmdb_error = f'{movie.name}: {e}'

        # ไม่มีโปสเตอร์ (TMDB ไม่เจอ/ไม่ได้ตั้ง key) -> ตัดเฟรมจากไฟล์ที่โหลดเสร็จแล้ว
        todo = Movie.objects.filter(hidden=False, poster='', finished=True, poster_tried=False)
        if tmdb_enabled():
            todo = todo.filter(meta_tried=True)
        for movie in todo:
            update_poster_from_video(movie)
    finally:
        close_old_connections()


def reset_metadata(movie):
    """ให้ thread เบื้องหลังหาข้อมูลเรื่องนี้ใหม่"""
    Movie.objects.filter(pk=movie.pk).update(meta_tried=False, poster_tried=False, updated_at=timezone.now())
    kick_metadata()
