"""Django settings ของเว็บดูหนัง (movie_web)

ค่าที่ต่างกันแต่ละเครื่องตั้งในไฟล์ .env (ดูตัวอย่างใน .env.example) หรือ environment variable
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path):
    """อ่าน .env แบบง่าย (KEY=VALUE) — environment variable ที่ตั้งไว้แล้วมีสิทธิ์ก่อน"""
    try:
        lines = path.read_text(encoding='utf-8-sig').splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / '.env')

# DB / โปสเตอร์ / ไฟล์ resume ของตัวโหลด — ใน Docker ชี้ไปที่ volume
DATA_DIR = Path(os.environ.get('DATA_DIR', BASE_DIR))

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY') or 'django-insecure-movie-web-change-me'
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'


def _local_ipv4s():
    # ให้มือถือในวง LAN เข้าผ่าน IP ของเครื่องนี้ได้ แม้ DHCP จะเปลี่ยน IP ไป
    import socket
    try:
        return socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []


ALLOWED_HOSTS = (os.environ['ALLOWED_HOSTS'].split(',') if os.environ.get('ALLOWED_HOSTS')
                 else ['127.0.0.1', 'localhost', *_local_ipv4s()])

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'movies',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'btsite.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'movies.context_processors.downloads',
            ],
        },
    },
]

WSGI_APPLICATION = 'btsite.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DATA_DIR / 'db.sqlite3',
        # เว็บ / ตัวโหลด / thread หาข้อมูลหนัง เขียน DB พร้อมกัน: WAL + รอ lock แทนการ error ทันที
        'OPTIONS': {'timeout': 20, 'transaction_mode': 'IMMEDIATE',
                    'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;'},
    }
}

LANGUAGE_CODE = 'th'
TIME_ZONE = 'Asia/Bangkok'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
X_FRAME_OPTIONS = 'SAMEORIGIN'

# โปสเตอร์/ภาพพื้นหลังที่ดาวน์โหลด / ตัดจากวิดีโอ / อัปโหลด
MEDIA_URL = 'media/'
MEDIA_ROOT = DATA_DIR / 'media'
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# ---------- คลังหนัง ----------
# โฟลเดอร์หนัง คั่นหลายที่ด้วย ; — เว็บแสดง "เฉพาะ" หนังในโฟลเดอร์เหล่านี้เท่านั้น
MOVIE_DIRS = [p.strip() for p in os.environ.get('MOVIE_DIRS', '').split(';') if p.strip()]
# ที่เก็บหนังที่โหลดผ่านเว็บ (ไม่ตั้ง = โฟลเดอร์แรกของ MOVIE_DIRS)
DOWNLOAD_DIR = (os.environ.get('DOWNLOAD_DIR')
                or (MOVIE_DIRS[0] if MOVIE_DIRS else str(BASE_DIR / 'downloads')))
LIBRARY_ROOTS = list(dict.fromkeys(MOVIE_DIRS + [DOWNLOAD_DIR]))

# TMDB (themoviedb.org) — ใช้หาโปสเตอร์/เรื่องย่อ/แนวหนัง ใส่ได้ทั้ง API key (v3) หรือ Read Access Token (v4)
TMDB_API_KEY = os.environ.get('TMDB_API_KEY', '').strip()
TMDB_LANGUAGE = os.environ.get('TMDB_LANGUAGE', 'th-TH')

# อ่านรายการจาก BitTorrent/uTorrent ด้วยไหม (เฉพาะ torrent ที่บันทึกอยู่ใน MOVIE_DIRS)
BT_SYNC = os.environ.get('BT_SYNC', '0') == '1'
BT_DIR = os.environ.get('BT_DIR') or None  # None = หาเองจาก %APPDATA%\BitTorrent หรือ uTorrent

# ใช้ตัดเฟรมเป็นโปสเตอร์สำรอง เมื่อหาโปสเตอร์จาก TMDB ไม่เจอ
FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
# path ใน resume.dat ของ BitTorrent เป็นแบบ Windows — ใน Docker แปลงเป็น path ใน container
# รูปแบบ 'D:\Movies=/data/movies;E:\Films=/data/films' (บน Windows เว้นว่าง)
PATH_MAP = [tuple(p.split('=', 1)) for p in os.environ.get('PATH_MAP', '').split(';') if '=' in p]

# ---------- ตัวโหลดในเว็บ (libtorrent) ----------
DOWNLOADER_STATE_DIR = DATA_DIR / 'downloader'
DOWNLOADER_PORT = int(os.environ.get('DOWNLOADER_PORT', 6882))
SEED_RATIO_LIMIT = float(os.environ.get('SEED_RATIO_LIMIT', 0))  # 0 = โหลดเสร็จแล้วหยุดแชร์ทันที

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
