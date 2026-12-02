#!/bin/bash
# =====================================================================
#  AI PHOTO STUDIO - התקנה אוטומטית מלאה בשרת Oracle Cloud (Always Free)
#  ערכו רק את שתי השורות הבאות, והדביקו את כל הקובץ בשדה
#  "Initialization script" בזמן יצירת השרת. השאר קורה לבד.
# =====================================================================
ADMIN_EMAIL="your@email.com"
ADMIN_PASSWORD="CHANGE-ME-at-least-12-characters"
# =====================================================================
REPO="https://github.com/amirmarsha/amirmarsha.github.io.git"
BRANCH="ai-photo-studio"
set -euxo pipefail
exec > /var/log/aps-install.log 2>&1
export DEBIAN_FRONTEND=noninteractive

# 1. open web ports in the OS firewall (Oracle Ubuntu images block them by default)
apt-get update
apt-get install -y git curl iptables-persistent
iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
netfilter-persistent save

# make sure the OS uses the whole 200GB boot volume
growpart /dev/sda 1 || true
resize2fs /dev/sda1 || true

# 2. Docker
curl -fsSL https://get.docker.com | sh

# 3. code
git clone --depth 1 -b "$BRANCH" "$REPO" /opt/aps
cd /opt/aps

# 4. free public address with HTTPS: <ip-with-dashes>.sslip.io (no domain purchase needed)
IP=$(curl -fsS https://api.ipify.org)
DOMAIN="${IP//./-}.sslip.io"
mkdir -p /opt/aps-data && chown -R 1000:1000 /opt/aps-data
KEY=$(openssl rand -hex 32)
umask 077
cat > .env <<ENV
DOMAIN=${DOMAIN}
APS_BASE_URL=https://${DOMAIN}
APS_MASTER_KEY=${KEY}
APS_DATA_PATH=/opt/aps-data
APS_SECURE_COOKIES=1
APS_TRUST_PROXY=1
APS_PAID_PLANS=0
APS_PAYMENTS_MODE=dev
APS_LAUNCH_SEATS=10
APS_TRIAL_DAYS=90
APS_WORKERS=3
APS_BETA_STORAGE_GB=16
APS_ADMIN_EMAIL=${ADMIN_EMAIL}
APS_ADMIN_PASSWORD=${ADMIN_PASSWORD}
APS_ADMIN_NAME=Admin
ENV
cp .env /root/aps-env-backup && chmod 600 /root/aps-env-backup   # keeps the encryption key safe on the server

# 5. start: web + worker + Caddy (automatic Let's Encrypt certificate)
docker compose up -d --build
sleep 20
docker compose exec -T web python manage.py ensure-admin
# the admin password is no longer needed in the config - remove it
sed -i '/^APS_ADMIN_PASSWORD=/d' .env /root/aps-env-backup
docker compose up -d

# 6. nightly database backup (keeps 14), and restart everything after a reboot
( crontab -l 2>/dev/null; echo "15 3 * * * cd /opt/aps && docker compose exec -T web python manage.py backup >> /var/log/aps-backup.log 2>&1" ) | crontab -
echo "https://${DOMAIN}" > /root/aps-url.txt
echo "AI PHOTO STUDIO is live at https://${DOMAIN}"
