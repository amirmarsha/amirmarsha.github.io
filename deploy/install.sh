#!/usr/bin/env bash
# One-time installer for a fresh Ubuntu 22.04/24.04 server.
#   sudo bash deploy/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== AI PHOTO STUDIO - התקנה =="
if ! command -v docker >/dev/null; then
  echo "-> מתקין Docker..."
  curl -fsSL https://get.docker.com | sh
fi

if [ ! -f .env ]; then
  read -rp "הדומיין של האתר (למשל aiphotostudio.co.il): " DOMAIN
  read -rp "שרת SMTP [smtp-relay.brevo.com]: " SMTP_HOST; SMTP_HOST=${SMTP_HOST:-smtp-relay.brevo.com}
  read -rp "משתמש SMTP (Login מ־Brevo): " SMTP_USER
  read -rsp "סיסמת SMTP (SMTP key מ־Brevo): " SMTP_PASSWORD; echo
  read -rp "כתובת השולח (למשל hello@${DOMAIN}): " SMTP_FROM_ADDR
  read -rp "נתיב לדיסק נוסף לתמונות, אם חיברתם (למשל /mnt/HC_Volume_123/aps). Enter = הדיסק הראשי: " DATA_PATH
  if [ -n "${DATA_PATH}" ]; then mkdir -p "${DATA_PATH}" && chown -R 1000:1000 "${DATA_PATH}"; fi
  KEY=$(openssl rand -hex 32)
  cat > .env <<ENV
DOMAIN=${DOMAIN}
APS_BASE_URL=https://${DOMAIN}
APS_MASTER_KEY=${KEY}
APS_SECURE_COOKIES=1
APS_TRUST_PROXY=1
APS_PAID_PLANS=0
APS_PAYMENTS_MODE=dev
APS_LAUNCH_SEATS=10
APS_TRIAL_DAYS=90
APS_DATA_PATH=${DATA_PATH}
APS_WORKERS=$(( $(nproc) > 2 ? $(nproc) - 1 : 1 ))
APS_SMTP_HOST=${SMTP_HOST}
APS_SMTP_PORT=587
APS_SMTP_SECURITY=starttls
APS_SMTP_USER=${SMTP_USER}
APS_SMTP_PASSWORD=${SMTP_PASSWORD}
APS_SMTP_FROM=AI PHOTO STUDIO <${SMTP_FROM_ADDR}>
ENV
  chmod 600 .env
  echo
  echo "!! מפתח ההצפנה נשמר בקובץ .env. העתיקו אותו עכשיו למקום בטוח (מנהל סיסמאות):"
  echo "   ${KEY}"
  echo "   בלי המפתח אי אפשר לפתוח את התמונות השמורות."
  echo
fi

echo "-> בונה ומפעיל..."
docker compose up -d --build

echo "-> גיבוי יומי בשעה 03:15..."
( crontab -l 2>/dev/null | grep -v 'manage.py backup' ; echo "15 3 * * * cd $(pwd) && docker compose exec -T web python manage.py backup >> /var/log/aps-backup.log 2>&1" ) | crontab -

sleep 5
docker compose exec -T web python manage.py check || true
echo
echo "== השלב האחרון: יצירת חשבון המנהל =="
echo "   docker compose exec web python manage.py create-admin YOUR@EMAIL.com \"השם שלך\""
