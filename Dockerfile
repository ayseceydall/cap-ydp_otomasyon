# ÇAP/YDP Öğrenci Takip Sistemi - Docker imajı
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Önce bağımlılıklar: kod değişse de bu katman önbellekten gelir.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Statik dosyaları imaj içinde hazırla (gizli anahtar yalnızca bu adım
# için geçicidir; çalışırken gerçek anahtar ortam değişkeninden gelir).
RUN DJANGO_SECRET_KEY=build-only-not-secret python manage.py collectstatic --noinput \
    && sed -i "s/\r$//" docker-entrypoint.sh \
    && chmod +x docker-entrypoint.sh \
    && useradd --create-home --uid 1000 uygulama \
    && mkdir -p /app/data/media \
    && chown -R uygulama:uygulama /app/data

# Uygulama root olmayan kullanıcıyla çalışır.
USER uygulama

ENV SQLITE_PATH=/app/data/db.sqlite3 \
    MEDIA_ROOT=/app/data/media

EXPOSE 8000

ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]
