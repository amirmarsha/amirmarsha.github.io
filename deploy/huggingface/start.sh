#!/usr/bin/env bash
set -e
mkdir -p "$APS_DATA_DIR"
python manage.py ensure-admin
python -m server.worker &
exec python -m uvicorn --interface wsgi --workers 2 --host 0.0.0.0 --port "${PORT:-7860}" --proxy-headers --forwarded-allow-ips="*" wsgi:app
