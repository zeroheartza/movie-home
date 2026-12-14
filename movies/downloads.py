"""ฝั่งเว็บของตัวโหลด: สั่งเพิ่ม/หยุด/ลบ (เขียนลง DB ให้ตัวโหลดอ่าน) และเช็กว่าตัวโหลดทำงานอยู่ไหม"""
import base64
import os
import re
import time
import urllib.parse

from django.conf import settings

from .models import Download

ALIVE_WITHIN = 10  # วินาที


def downloader_alive():
    try:
        return time.time() - os.path.getmtime(os.path.join(settings.DOWNLOADER_STATE_DIR, 'heartbeat')) < ALIVE_WITHIN
    except OSError:
        return False


BTIH_RE = re.compile(r'^urn:btih:([0-9a-fA-F]{40}|[A-Za-z2-7]{32})$')


def info_hash_of(magnet):
    """info hash (hex ตัวเล็ก 40 ตัว) จาก magnet — ไม่ต้องใช้ libtorrent ฝั่งเว็บ"""
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(magnet).query)
    for xt in params.get('xt', []):
        m = BTIH_RE.match(xt.strip())
        if m:
            h = m.group(1)
            return (base64.b32decode(h.upper()).hex() if len(h) == 32 else h).lower()
    raise ValueError('ไม่พบ urn:btih ใน magnet')


def add_download(magnet, code=''):
    """คืน (Download, created) — ถ้าเคยสั่งแล้วจะไม่เพิ่มซ้ำ (แต่ถ้าหยุดไว้จะสั่งให้โหลดต่อ)"""
    info_hash = info_hash_of(magnet)
    d, created = Download.objects.get_or_create(
        info_hash=info_hash,
        defaults={'magnet': magnet, 'code': code, 'save_path': settings.DOWNLOAD_DIR},
    )
    if not created and (d.paused or d.remove):
        d.paused, d.remove = False, ''
        d.save(update_fields=['paused', 'remove'])
    return d, created


def stop_and_forget(d, timeout=8):
    """สั่งตัวโหลดเลิกโหลด (เก็บไฟล์) แล้วรอจนมันปล่อยไฟล์ — คืน True ถ้าตัวโหลดรับทราบแล้ว"""
    Download.objects.filter(pk=d.pk).update(remove='torrent')
    if not downloader_alive():
        Download.objects.filter(pk=d.pk).delete()
        return True
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not Download.objects.filter(pk=d.pk).exists():
            return True
        time.sleep(0.3)
    return False
