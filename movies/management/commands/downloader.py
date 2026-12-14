"""ตัวโหลด torrent ของเว็บ (libtorrent) — รันค้างไว้: python manage.py downloader

- อ่านคำสั่งจากตาราง Download (เพิ่ม / หยุด / ลบ) ทุก 1 วินาที แล้วเขียนสถานะกลับ
- บันทึก resume data ของทุก torrent ทุก 60 วิ, ตอนโหลดเสร็จ, ตอนหยุด และตอนปิดโปรแกรม
  เปิดใหม่ก็โหลดต่อจากเดิมได้เลย (ไฟล์ resume อยู่ใน settings.DOWNLOADER_STATE_DIR)
"""
import os
import signal
import time

import libtorrent as lt
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from movies.models import Download
from movies.paths import to_local

STATES = lt.torrent_status.states
SAVE_EVERY = 60
DHT_ROUTERS = 'router.bittorrent.com:6881,router.utorrent.com:6881,dht.transmissionbt.com:6881,dht.libtorrent.org:25401'


def _raise_interrupt(*_):
    """docker stop ส่ง SIGTERM — ให้ปิดแบบเดียวกับ Ctrl+C (บันทึก resume ก่อน)"""
    raise KeyboardInterrupt


class Command(BaseCommand):
    help = 'ตัวโหลด torrent ของเว็บ (รันค้างไว้คู่กับเว็บ)'

    def handle(self, *args, **opts):
        self.state_dir = settings.DOWNLOADER_STATE_DIR
        os.makedirs(self.state_dir, exist_ok=True)
        self._lock()
        signal.signal(signal.SIGTERM, _raise_interrupt)

        port = settings.DOWNLOADER_PORT
        self.ses = lt.session({
            'listen_interfaces': f'0.0.0.0:{port},[::]:{port}',
            'enable_dht': True, 'enable_lsd': True, 'enable_upnp': True, 'enable_natpmp': True,
            'dht_bootstrap_nodes': DHT_ROUTERS,
            'alert_mask': lt.alert_category.error | lt.alert_category.status | lt.alert_category.storage,
            'user_agent': 'movie_web/1.0 libtorrent/' + lt.__version__,
        })
        self.handles = {}  # info_hash -> torrent_handle
        self.pending_saves = 0
        self.stdout.write(f'ตัวโหลดเริ่มทำงาน (libtorrent {lt.__version__}, port {port}) — กด Ctrl+C เพื่อปิด')

        last_save = time.monotonic()
        try:
            while True:
                close_old_connections()
                self._apply_commands()
                self._handle_alerts()
                self._update_status()
                if time.monotonic() - last_save > SAVE_EVERY:
                    self._save_all()
                    last_save = time.monotonic()
                self._heartbeat()
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self.stdout.write('กำลังบันทึก resume data ก่อนปิด...')
            self._save_all()
            deadline = time.monotonic() + 15
            while self.pending_saves > 0 and time.monotonic() < deadline:
                self._handle_alerts()
                time.sleep(0.2)
            self.stdout.write('ปิดตัวโหลดแล้ว')

    # ---------- ภายใน ----------
    def _lock(self):
        """กันเปิดตัวโหลดซ้อน 2 ตัว (จะแย่งไฟล์กัน)"""
        self._lock_file = open(os.path.join(self.state_dir, 'downloader.lock'), 'a+')
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit('มีตัวโหลดเปิดอยู่แล้ว')

    def _heartbeat(self):
        with open(os.path.join(self.state_dir, 'heartbeat'), 'w') as f:
            f.write(str(time.time()))

    def _resume_path(self, info_hash):
        return os.path.join(self.state_dir, f'{info_hash}.fastresume')

    def _add(self, d):
        path = self._resume_path(d.info_hash)
        atp = None
        if os.path.exists(path):
            try:
                with open(path, 'rb') as f:
                    atp = lt.read_resume_data(f.read())
            except Exception as e:
                self.stderr.write(f'ไฟล์ resume ของ {d} เสีย ({e}) — เริ่มจาก magnet ใหม่ (ไฟล์ที่โหลดไว้จะถูกตรวจแล้วใช้ต่อ)')
        if atp is None:
            atp = lt.parse_magnet_uri(d.magnet)
        atp.save_path = to_local(d.save_path)
        h = self.ses.add_torrent(atp)
        self.handles[d.info_hash] = h
        self.stdout.write(f'+ {d}')

    def _apply_commands(self):
        rows = {d.info_hash: d for d in Download.objects.all()}
        for info_hash, d in rows.items():
            if d.remove:
                h = self.handles.pop(info_hash, None)
                if h is not None:
                    flags = lt.session.delete_files if d.remove == 'data' else 0
                    self.ses.remove_torrent(h, flags)
                try:
                    os.remove(self._resume_path(info_hash))
                except OSError:
                    pass
                self.stdout.write(f'- {d} ({"ลบไฟล์ด้วย" if d.remove == "data" else "เก็บไฟล์ไว้"})')
                d.delete()
                continue
            if info_hash not in self.handles:
                self._add(d)
            h = self.handles[info_hash]
            is_paused = bool(h.status().flags & lt.torrent_flags.paused)
            if d.paused and not is_paused:
                h.unset_flags(lt.torrent_flags.auto_managed)
                h.pause()
                h.save_resume_data(lt.torrent_handle.save_info_dict)
                self.pending_saves += 1
            elif not d.paused and is_paused:
                h.resume()
        # แถวถูกลบออกจาก DB ตรงๆ (ไม่ผ่านปุ่มลบ) — เลิกโหลด แต่เก็บไฟล์
        for info_hash in list(self.handles):
            if info_hash not in rows:
                self.ses.remove_torrent(self.handles.pop(info_hash))

    def _update_status(self):
        now = timezone.now()
        for info_hash, h in list(self.handles.items()):
            s = h.status()
            paused = bool(s.flags & lt.torrent_flags.paused)
            done = s.has_metadata and s.total_wanted > 0 and s.total_wanted_done >= s.total_wanted
            if s.errc.value():
                state = Download.STATE_ERROR
            elif paused:
                state = Download.STATE_FINISHED if done else Download.STATE_PAUSED
            elif s.state == STATES.downloading_metadata:
                state = Download.STATE_METADATA
            elif s.state in (STATES.checking_files, STATES.checking_resume_data):
                state = Download.STATE_CHECKING
            elif done:
                state = Download.STATE_SEEDING
            else:
                state = Download.STATE_DOWNLOADING

            fields = {
                'state': state,
                'progress': round(s.progress * 100, 2),
                'total_size': s.total_wanted,
                'downloaded': s.total_wanted_done,
                'uploaded': s.all_time_upload,
                'dl_rate': 0 if paused else s.download_rate,
                'ul_rate': 0 if paused else s.upload_rate,
                'peers': s.num_peers,
                'seeds': s.num_seeds,
                'error': s.errc.message() if s.errc.value() else '',
            }
            if s.has_metadata:
                ti = h.torrent_file()
                fs = ti.files()
                fields['name'] = ti.name()
                fields['files'] = '\n'.join(os.path.join(s.save_path, fs.file_path(i)) for i in range(fs.num_files()))

            d = Download.objects.filter(info_hash=info_hash).first()
            if d is None:
                continue
            if done and not d.finished_at:
                fields['finished_at'] = now
                h.save_resume_data(lt.torrent_handle.save_info_dict)
                self.pending_saves += 1
                self.stdout.write(f'✓ โหลดเสร็จ: {fields.get("name") or d}')
            # แชร์ครบตามที่ตั้งไว้แล้ว -> หยุด
            ratio = settings.SEED_RATIO_LIMIT
            if done and not paused and s.total_wanted and s.all_time_upload >= ratio * s.total_wanted:
                fields['paused'] = True
            Download.objects.filter(pk=d.pk).update(**fields, updated_at=now)

    def _save_all(self):
        for h in self.handles.values():
            if h.is_valid() and h.status().has_metadata:
                h.save_resume_data(lt.torrent_handle.save_info_dict)
                self.pending_saves += 1

    def _handle_alerts(self):
        for a in self.ses.pop_alerts():
            if isinstance(a, lt.save_resume_data_alert):
                info_hash = str(a.params.info_hashes.v1)
                tmp = self._resume_path(info_hash) + '.tmp'
                with open(tmp, 'wb') as f:
                    f.write(lt.write_resume_data_buf(a.params))
                os.replace(tmp, self._resume_path(info_hash))
                self.pending_saves -= 1
            elif isinstance(a, lt.save_resume_data_failed_alert):
                self.pending_saves -= 1
            elif isinstance(a, (lt.torrent_error_alert, lt.file_error_alert)):
                self.stderr.write(f'! {a.message()}')
