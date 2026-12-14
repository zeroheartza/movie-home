@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".env" copy ".env.example" ".env" >nul
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
set PORT=8001
for /f "tokens=1,* delims==" %%a in (findstr /b "WEB_PORT=" .env) do if not "%%b"=="" set PORT=%%b
".venv\Scripts\python.exe" manage.py migrate --noinput >nul
rem ตัวโหลด torrent ของเว็บ (หน้าต่างแยก ย่อไว้) — ถ้าเปิดอยู่แล้วจะปิดตัวเองไม่ซ้อนกัน
start "movie_web downloader" /min ".venv\Scripts\python.exe" manage.py downloader
start "" http://127.0.0.1:%PORT%/
rem 0.0.0.0 = ให้มือถือในวง Wi-Fi เดียวกันเข้าผ่าน http://<IP เครื่องนี้>:%PORT%/ ได้
".venv\Scripts\python.exe" manage.py runserver 0.0.0.0:%PORT%
