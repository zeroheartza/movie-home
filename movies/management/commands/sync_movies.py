from django.core.management.base import BaseCommand

from movies.metadata import TmdbError, tmdb_enabled, update_metadata, update_poster_from_video
from movies.models import Movie
from movies.sync import scan_folders, sync_bittorrent, sync_downloads
from django.conf import settings


class Command(BaseCommand):
    help = 'สแกนโฟลเดอร์หนัง / ตัวโหลด / BitTorrent แล้วหาข้อมูลหนังจาก TMDB'

    def add_arguments(self, parser):
        parser.add_argument('--refetch', action='store_true', help='หาข้อมูลจาก TMDB ใหม่ทุกเรื่อง')

    def handle(self, *args, **opts):
        sync_downloads()
        if settings.BT_SYNC:
            self.stdout.write(f'BitTorrent: {sync_bittorrent()} เรื่อง')
        self.stdout.write(f'โฟลเดอร์หนัง: {scan_folders()} เรื่อง')

        if opts['refetch']:
            Movie.objects.update(meta_tried=False, poster_tried=False)
        if tmdb_enabled():
            todo = list(Movie.objects.filter(hidden=False, meta_tried=False))
            for i, movie in enumerate(todo, 1):
                try:
                    ok = update_metadata(movie)
                except TmdbError as e:
                    self.stderr.write(str(e))
                    break
                self.stdout.write(f'[{i}/{len(todo)}] {movie.name} -> {movie.display_title if ok else "ไม่พบใน TMDB"}')
        else:
            self.stdout.write('ไม่ได้ตั้ง TMDB_API_KEY — ข้ามการหาข้อมูลหนัง')

        for movie in Movie.objects.filter(hidden=False, poster='', finished=True, poster_tried=False):
            ok = update_poster_from_video(movie)
            self.stdout.write(f'ตัดเฟรม {movie.display_title}: {"ได้" if ok else "ไม่ได้"}')
        self.stdout.write(self.style.SUCCESS('เสร็จแล้ว'))
