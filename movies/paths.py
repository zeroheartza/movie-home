"""แปลง path ที่ BitTorrent/DB เก็บ (แบบ Windows เช่น D:\\Movies\\x.mkv) เป็น path ที่เปิดได้จริงบนเครื่องที่รันอยู่

บน Windows ไม่ต้องตั้งอะไร (PATH_MAP ว่าง = ใช้ path เดิม)
ใน Docker ตั้ง PATH_MAP เช่น 'D:\\Movies=/data/movies' -> 'D:\\Movies\\x.mkv' กลายเป็น '/data/movies/x.mkv'
"""
import os

from django.conf import settings


def _maps():
    return getattr(settings, 'PATH_MAP', [])


def to_local(path):
    if not path:
        return path
    win = path.replace('/', '\\')
    for src, dst in _maps():
        src = src.replace('/', '\\').rstrip('\\')
        if win.lower() == src.lower() or win.lower().startswith(src.lower() + '\\'):
            rest = win[len(src):].replace('\\', '/').lstrip('/')
            return dst.rstrip('/') + ('/' + rest if rest else '')
    return path


def library_roots():
    """โฟลเดอร์หนังทั้งหมด (MOVIE_DIRS + DOWNLOAD_DIR) เป็น path ที่เปิดได้บนเครื่องนี้"""
    roots = []
    for p in settings.LIBRARY_ROOTS:
        p = os.path.normpath(to_local(str(p)))
        if p not in roots:
            roots.append(p)
    return roots


def _norm(p):
    return os.path.normcase(os.path.normpath(to_local(p)))


def root_of(path):
    """โฟลเดอร์หนังที่ path นี้อยู่ข้างใน (ไม่นับตัวโฟลเดอร์หนังเอง) — None ถ้าอยู่นอกคลัง"""
    if not path:
        return None
    p = _norm(path)
    for r in library_roots():
        if p.startswith(_norm(r).rstrip(os.sep) + os.sep):
            return r
    return None


def inside_library(path):
    return root_of(path) is not None
