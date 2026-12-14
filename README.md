# Movie Home: เว็บดูหนังในบ้าน

![Python](https://img.shields.io/badge/Python_3.12-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django_6.1-092E20?logo=django&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![libtorrent](https://img.shields.io/badge/libtorrent_2-2B6CB0)
![JavaScript](https://img.shields.io/badge/Vanilla_JS-F7DF1E?logo=javascript&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![FFmpeg](https://img.shields.io/badge/FFmpeg-007808?logo=ffmpeg&logoColor=white)

เว็บแอปสำหรับดูหนังในบ้าน สแกนไฟล์หนังในเครื่องแล้วจัดเป็นคลังพร้อมโปสเตอร์ เรื่องย่อ แนวหนัง และคะแนน
เปิดดูได้จากเบราว์เซอร์ทั้งบนคอมและมือถือในวง Wi-Fi เดียวกัน มีระบบซับไทย ตัวโหลด torrent จาก magnet
และหน้ารวมหนังไทยแต่ละปีจากวิกิพีเดีย

```
 เบราว์เซอร์ / มือถือ  ──HTTP (Range)──▶  Django 6.1  ──────▶  SQLite (คลังหนัง, คิวดาวน์โหลด)
                                          │   │                        ▲
                       สแกนทุก 30 วิ  ◀────┘   │                        │ อ่านคำสั่ง / เขียนสถานะ
                 โฟลเดอร์หนัง (MOVIE_DIRS)      │                        │
                                              │              ตัวโหลด torrent (libtorrent)
           thread เบื้องหลัง: TMDB / ffmpeg ◀──┘              python manage.py downloader
           ซับ: subtitlecat + Google Translate
           หน้าหนังไทย: Wikipedia API (cache 1 วัน)
```

## ภาพหน้าจอ

![คลังหนัง](docs/screenshots/home.png)

| หน้าหนังแต่ละเรื่อง | หนังไทยจากวิกิพีเดีย |
|---|---|
| ![หน้าหนัง](docs/screenshots/detail.png) | ![หนังไทย](docs/screenshots/thai.png) |
| **ดาวน์โหลดจาก magnet** | **บนมือถือ** |
| ![ดาวน์โหลด](docs/screenshots/downloads.png) | ![มือถือ](docs/screenshots/mobile.png) |

<sub>คลังหนังในภาพเป็นข้อมูลตัวอย่าง: หนังคลาสสิกที่เป็นสาธารณสมบัติ โปสเตอร์จาก Wikimedia Commons (ไลเซนส์เสรี) ·
โปสเตอร์ในหน้าหนังไทยแสดงจากวิกิพีเดียโดยตรง ลิขสิทธิ์เป็นของเจ้าของภาพยนตร์</sub>

## ฟีเจอร์

**คลังหนัง**
- สแกนโฟลเดอร์หนังอัตโนมัติทุก 30 วินาที (หรือกด "อัปเดตคลัง") หนึ่งไฟล์/หนึ่งโฟลเดอร์ = หนึ่งเรื่อง
  โฟลเดอร์รวม (เช่น `Marvel\<เรื่อง>\...`) และไฟล์หลายเรื่องที่วางรวมกันจะถูกแยกเป็นทีละเรื่อง
- เดาชื่อเรื่องและปีจากชื่อไฟล์ (`The.Matrix.1999.1080p.BluRay.x264.mkv` → The Matrix, 1999) แล้วค้น TMDB
  ได้โปสเตอร์ ภาพพื้นหลัง เรื่องย่อภาษาไทย แนว คะแนน และความยาว
- ไม่มี TMDB key หรือหาไม่เจอ ใช้เฟรมจากวิดีโอเป็นโปสเตอร์แทน (ffmpeg) หรืออัปโหลดเอง
- กรองตามสถานะ (พร้อมดู / กำลังโหลด) แนวหนัง ค้นหา และเรียงตามวันที่เพิ่ม ชื่อ ปี หรือคะแนน
- จับคู่ผิดก็เลือกเรื่องที่ถูกจากผลค้นหา TMDB ได้เอง ค้นแบบไม่รวมหนังผู้ใหญ่เสมอ

**ดูหนัง**
- เล่นในเบราว์เซอร์ได้ทันที เลื่อนกรอได้ (HTTP Range) ไฟล์ที่เบราว์เซอร์เล่นไม่ได้ (เช่น mkv, HEVC) มีปุ่มเปิดด้วยโปรแกรมในเครื่อง
- ซับ: อ่าน `.srt` / `.vtt` ข้างไฟล์หนัง แปลงเป็น WebVTT ให้เอง (รองรับ encoding ไทย `cp874`)
  ไม่มีซับไทย กด "หาซับไทย" ค้นจาก subtitlecat ถ้ามีแค่ภาษาอื่นจะแปลเป็นไทยให้ หรืออัปโหลด `.srt` เอง
- ลบหนังได้จากหน้าเว็บ ไฟล์ไปอยู่ใน Recycle Bin (กู้คืนได้) และลบได้เฉพาะของที่อยู่ในโฟลเดอร์หนังเท่านั้น

**ดาวน์โหลด (`/downloads/`)**
- วางลิงก์ magnet แล้วตัวโหลดที่รันแยกอีก process โหลดลงโฟลเดอร์หนังให้ โหลดเสร็จหนังขึ้นในคลังเอง
- แสดงความคืบหน้า ความเร็ว เพียร์ และเวลาที่เหลือแบบสด สั่งหยุด / โหลดต่อ / ลบได้
- ปิดโปรแกรมแล้วเปิดใหม่ โหลดต่อจากเดิมได้ (บันทึก resume data ทุก 60 วิ)
- อ่านรายการจาก BitTorrent / uTorrent ได้ด้วย (`BT_SYNC=1`)

**หนังไทย (`/thai/`)**
- รายชื่อหนังไทยที่ออกฉายแต่ละปี (พ.ศ.) พร้อมโปสเตอร์ ชื่ออังกฤษ และเรื่องย่อ จากวิกิพีเดียภาษาไทย ไม่ต้องใช้ API key
- เรื่องที่มีในคลังแล้วขึ้นป้าย "มีในคลัง" กดแล้วดูได้เลย

## โครงสร้างโปรเจกต์

```
btsite/                    Django project (settings อ่านค่าจาก .env)
movies/
  models.py                Movie (คลังหนัง) + Download (คิว torrent)
  views.py                 ทุกหน้า + stream วิดีโอแบบ Range + API สถานะดาวน์โหลด
  sync.py                  รวมหนังจาก 3 แหล่ง: โฟลเดอร์ / ตัวโหลดในเว็บ / BitTorrent + thread หาข้อมูลเบื้องหลัง
  metadata.py              เดาชื่อ/ปีจากชื่อไฟล์, TMDB, ตัดเฟรมด้วย ffmpeg
  wiki.py                  รายชื่อหนังไทยจาก Wikipedia API
  subtitles.py             หาซับข้างไฟล์, เดา encoding, SRT → WebVTT
  subcat.py                ค้นซับจาก subtitlecat + แปลเป็นไทย
  downloads.py             ฝั่งเว็บของตัวโหลด (สั่งงานผ่าน DB, เช็ก heartbeat)
  trash.py                 ลบลง Recycle Bin (Windows) / โฟลเดอร์ .trash (Linux)
  paths.py                 แปลง path Windows ↔ path ใน Docker (PATH_MAP)
  net.py                   HTTP client บังคับ IPv4
  management/commands/
    downloader.py          ตัวโหลด torrent (libtorrent) รันค้างไว้
    sync_movies.py         สแกน + หาข้อมูลทั้งหมดจาก command line
  templates/movies/        HTML + CSS + JavaScript ล้วน ไม่มี build step
bt_status.py               สคริปต์ดูสถานะ BitTorrent/uTorrent จาก resume.dat (ไม่ต้องลง library)
Dockerfile, docker-compose.yml, docker/entrypoint.sh
web.bat, docker.bat        ดับเบิลคลิกเพื่อรันบน Windows
```

## วิธีรัน

### Windows (ดับเบิลคลิกจบ)
1. ดับเบิลคลิก `web.bat` ครั้งแรกจะสร้าง `.venv` ติดตั้งแพ็กเกจ และสร้าง `.env` จาก `.env.example`
2. แก้ `.env`
   - `MOVIE_DIRS=D:\Movies` โฟลเดอร์หนัง (หลายที่คั่นด้วย `;`) **เว็บแสดงเฉพาะหนังในโฟลเดอร์เหล่านี้**
   - `TMDB_API_KEY=` สมัครฟรีที่ themoviedb.org → Settings → API (ไม่ใส่ก็ใช้ได้ แต่โปสเตอร์จะเป็นเฟรมจากวิดีโอ ต้องมี ffmpeg)
3. เปิด `web.bat` อีกครั้ง → http://127.0.0.1:8001/
   มือถือในวง Wi-Fi เดียวกันเข้าทาง `http://<IP เครื่องนี้>:8001/`

`web.bat` เปิดตัวโหลด torrent ให้ในหน้าต่างแยกด้วย

> **เครื่องที่เปิด Smart App Control (Windows 11)** อาจบล็อก DLL ของ libtorrent ทำให้ตัวโหลด torrent เปิดไม่ขึ้น
> ส่วนอื่นของเว็บใช้ได้ปกติ ถ้าต้องการหน้าดาวน์โหลดให้รันด้วย Docker แทน

### ติดตั้งเอง (macOS / Linux / Windows)
```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                   # แล้วแก้ MOVIE_DIRS / TMDB_API_KEY
python manage.py migrate
python manage.py runserver 0.0.0.0:8001
python manage.py downloader            # อีกหน้าต่าง: ตัวโหลด torrent (ไม่บังคับ)
```

### Docker
ใส่ `MOVIE_DIRS` (โฟลเดอร์เดียว) และ `TMDB_API_KEY` ใน `.env` แล้วรัน
```bash
docker compose up -d --build           # Windows: ดับเบิลคลิก docker.bat
```
ได้ 2 container คือ `web` (gunicorn) และ `downloader` (libtorrent) ใช้ image เดียวกันและแชร์ DB ผ่าน volume
image มี ffmpeg ติดมาให้แล้ว

### คำสั่งที่ใช้บ่อย
```bash
python manage.py sync_movies             # สแกน + หาข้อมูลทั้งหมดทันที
python manage.py sync_movies --refetch   # หาข้อมูล TMDB ใหม่ทุกเรื่อง
python manage.py downloader              # ตัวโหลด torrent
python bt_status.py                      # ดูว่า BitTorrent/uTorrent กำลังโหลดอะไร
```

ใช้พอร์ต 8001 (เว็บ) และ 6882 (torrent) จึงเปิดพร้อมกับ BitTorrent/uTorrent (6881) ได้

## หน้าเว็บและ endpoint

| Method | Path | ทำอะไร |
|---|---|---|
| GET | `/?tab=&q=&genre=&sort=` | คลังหนัง: กรอง ค้นหา เรียงลำดับ |
| GET | `/thai/?year=` | หนังไทยที่ออกฉายในปี พ.ศ. นั้น |
| GET | `/movie/{id}/` | หน้าหนัง + เครื่องเล่น + ซับ |
| GET | `/movie/{id}/video/{n}/` | stream วิดีโอ รองรับ `Range` (206 / 416) |
| GET | `/movie/{id}/video/{n}/sub/{s}.vtt` | ซับที่แปลงเป็น WebVTT แล้ว |
| GET · POST | `/movie/{id}/subcat/` · `/subcat/install/` | ค้นซับไทย · ติดตั้งซับ (แปลให้ถ้าไม่มีภาษาไทย) |
| GET · POST | `/movie/{id}/tmdb/` · `/tmdb/set/` | ค้น TMDB · เลือกเรื่องที่ถูก |
| POST | `/movie/{id}/refetch/` · `/upload-poster/` · `/subtitle/upload/` | หาข้อมูลใหม่ · อัปโหลดโปสเตอร์ · อัปโหลดซับ |
| POST | `/movie/{id}/delete/` | ย้ายไฟล์ลงถังขยะแล้วเอาออกจากคลัง |
| POST | `/movie/{id}/video/{n}/open/` · `/open-folder/` | เปิดด้วยโปรแกรมในเครื่อง (เฉพาะจาก `127.0.0.1`) |
| POST | `/sync/` | อัปเดตคลังทันที |
| GET | `/downloads/` · `/downloads/status.json` | หน้าดาวน์โหลด · สถานะสด (JSON) |
| POST | `/downloads/add/` · `/downloads/{id}/{action}/` | เพิ่ม magnet · หยุด / โหลดต่อ / ลบ |

ทุก POST ใช้ CSRF token ของ Django

## ไฮไลต์ทางเทคนิค

| หัวข้อ | อยู่ที่ไหนในโปรเจกต์ |
|---|---|
| Video streaming แบบ HTTP Range (206 Partial Content, 416, suffix range) | `stream_video` ใน `views.py` |
| แยก process ตัวโหลด สื่อสารผ่านตาราง DB + ไฟล์ heartbeat (ไม่ต้องมี message queue) | `downloads.py`, `commands/downloader.py` |
| Resume torrent หลังปิดโปรแกรม / ปิด container อย่างนุ่มนวล (`stop_grace_period`) | `commands/downloader.py`, `docker-compose.yml` |
| งานช้า (TMDB, ffmpeg) ทำใน background thread หน้าเว็บไม่ค้าง | `kick_metadata`, `_metadata_loop` ใน `sync.py` |
| แยกชื่อ/ปีจากชื่อไฟล์ release ด้วย regex (ตัด 1080p, x264, YTS ฯลฯ) | `parse_name` ใน `metadata.py` |
| รวมหนังจาก 3 แหล่ง ไม่ซ้ำกัน ด้วย key `dir:` / `lt:` / `bt:` | `sync.py`, `models.py` |
| เขียนตัวอ่าน bencode เอง เพื่ออ่าน `resume.dat` ของ BitTorrent/uTorrent | `bdecode` ใน `bt_status.py` (ใช้ใน `sync.py`) |
| เดา encoding ซับ (UTF-8 BOM, cp874, gb18030, Shift-JIS) แล้วแปลง SRT → WebVTT | `subtitles.py` |
| ลบไฟล์ลง Recycle Bin ผ่าน Win32 `SHFileOperationW` (ctypes) + กันลบนอกโฟลเดอร์หนัง | `trash.py` |
| คำสั่งที่เปิดไฟล์บนเครื่องเซิร์ฟเวอร์ ยอมเฉพาะ request จาก localhost | `_local_only` ใน `views.py` |
| เรียก API ภายนอกแบบมี cache และรับมือ rate limit (429) | `wiki.py` |
| บังคับ IPv4 กันเครือข่ายที่ IPv6 ค้าง | `net.py` |
| ใช้ path เดียวกันได้ทั้ง Windows และใน Docker (`PATH_MAP`) | `paths.py` |
| Responsive ด้วย CSS Grid ไม่มี framework / build step | `templates/movies/` |
