#!/bin/sh
# Kapsayıcı her başladığında veritabanını günceller; istenirse sunum
# için örnek (sentetik) veriyi yükler, sonra uygulamayı başlatır.
set -e

if [ -n "$DATABASE_URL" ]; then
    echo "Veritabanı bekleniyor..."
    python - <<'PY'
import os, time
import dj_database_url, psycopg
cfg = dj_database_url.parse(os.environ["DATABASE_URL"])
for i in range(30):
    try:
        psycopg.connect(
            host=cfg["HOST"], port=cfg["PORT"] or 5432, dbname=cfg["NAME"],
            user=cfg["USER"], password=cfg["PASSWORD"], connect_timeout=3,
        ).close()
        break
    except Exception:
        time.sleep(2)
else:
    raise SystemExit("Veritabanına bağlanılamadı.")
PY
fi

python manage.py migrate --noinput

if [ "${SUNUM_VERISI:-0}" = "1" ]; then
    python manage.py sunum_verisi
fi

exec "$@"
