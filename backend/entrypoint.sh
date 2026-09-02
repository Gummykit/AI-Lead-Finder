#!/bin/sh
set -e

echo "Waiting for database..."
python - <<'PY'
import time
import sys

from sqlalchemy import create_engine, text
from app.config import settings

for attempt in range(30):
    try:
        engine = create_engine(settings.sync_database_url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        break
    except Exception as exc:
        print(f"DB not ready (attempt {attempt + 1}/30): {exc}")
        time.sleep(2)
else:
    print("Database never became ready", file=sys.stderr)
    sys.exit(1)
PY

echo "Running migrations..."
alembic upgrade head

# Render (and similar PaaS hosts) assign a dynamic port via $PORT and expect
# the service to bind to it; default to 8000 for local/Docker Compose use
# where $PORT isn't set.
if [ "$1" = "uvicorn" ]; then
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
fi

exec "$@"
