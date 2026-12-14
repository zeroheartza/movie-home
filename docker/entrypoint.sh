#!/bin/sh
set -e
mkdir -p "$DATA_DIR"

case "$*" in
  *gunicorn*|*runserver*)
    python manage.py migrate --noinput
    ;;
  *downloader*)
    # รอเว็บ migrate DB ให้เสร็จก่อน
    until python manage.py migrate --check >/dev/null 2>&1; do
      echo "[entrypoint] รอ DB พร้อม..."
      sleep 3
    done
    ;;
esac

exec "$@"
