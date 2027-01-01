#!/usr/bin/env bash
# Перший запуск: створює .env із випадковими секретами. Далі: збирає, мігрує базу й запускає все.
set -euo pipefail
cd "$(dirname "$0")"

command -v docker >/dev/null || { echo "Встановіть Docker Desktop: https://www.docker.com/products/docker-desktop/"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Потрібен Docker Compose v2.24 або новіший"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker не запущено. Відкрийте Docker Desktop і повторіть"; exit 1; }

if [ ! -f .env ]; then
  umask 077
  awk -v pg="$(openssl rand -hex 24)" -v mk="$(openssl rand -hex 32)" -v st="$(openssl rand -hex 16)" '
    /^POSTGRES_PASSWORD=$/ {$0 = $0 pg} /^MASTER_KEY=$/ {$0 = $0 mk} /^SETUP_TOKEN=$/ {$0 = $0 st} {print}' .env.example > .env
  echo "Створено .env. Збережіть копію MASTER_KEY у надійному місці: без нього докази не розшифрувати."
fi
get() { sed -n "s/^$1=//p" .env | tail -1; }
inbox="$(get EVIDENCE_INBOX)"; mkdir -p "${inbox:-./evidence-inbox}"

docker compose up -d --build --wait "$@"

url="http://localhost:$(get PORT)"
echo
echo "Готово: $url"
if curl -fsS "$url/api/v1/auth/state" | grep -q '"needs_setup":true'; then
  echo "Код запуску для першого адміністратора: $(get SETUP_TOKEN)"
fi
