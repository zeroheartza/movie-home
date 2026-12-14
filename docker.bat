@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem เปิดเว็บ + ตัวโหลดใน Docker (อย่าเปิด web.bat พร้อมกัน — ใช้พอร์ตเดียวกัน)
if not exist ".env" (
    echo ยังไม่มีไฟล์ .env — คัดลอกจาก .env.example แล้วแก้ MOVIE_DIRS ก่อน
    pause
    exit /b 1
)
docker compose up -d --build
if errorlevel 1 (
    echo.
    echo เปิดไม่สำเร็จ — เช็กว่า Docker Desktop เปิดอยู่
    pause
    exit /b 1
)
start "" http://127.0.0.1:8001/
echo เปิดแล้ว: http://127.0.0.1:8001/
echo ดู log:   docker compose logs -f
echo ปิด:      docker compose down
timeout /t 5 >nul
