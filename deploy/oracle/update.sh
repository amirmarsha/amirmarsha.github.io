#!/bin/bash
# Pulls new versions from GitHub and rebuilds - runs every 10 minutes from cron.
set -e
cd /opt/aps
exec 9>/var/lock/aps-update.lock; flock -n 9 || exit 0
git fetch -q origin ai-photo-studio
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/ai-photo-studio)" ]; then
  echo "$(date -Is) updating to $(git rev-parse --short origin/ai-photo-studio)"
  git reset -q --hard origin/ai-photo-studio
  docker compose up -d --build
  docker image prune -f >/dev/null
fi
