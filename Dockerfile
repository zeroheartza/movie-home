FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ffmpeg: ตัดเฟรมจากวิดีโอเป็นโปสเตอร์สำรอง
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

EXPOSE 8000 6882/tcp 6882/udp
ENTRYPOINT ["sh", "/app/docker/entrypoint.sh"]
CMD ["gunicorn", "btsite.wsgi:application", "--bind", "0.0.0.0:8000", \
     "--workers", "1", "--worker-class", "gthread", "--threads", "16", "--timeout", "120", \
     "--access-logfile", "-"]
