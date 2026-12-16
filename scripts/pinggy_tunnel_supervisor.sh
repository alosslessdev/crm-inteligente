#!/bin/bash
# Mantiene un túnel HTTPS (Pinggy por el puerto 443) hacia el CRM local y actualiza
# el endpoint Push de la suscripción de Gmail cuando cambia la URL (Pinggy gratuito
# renueva la URL al reconectar cada 60 minutos).
set -u

LOG=/tmp/crm-tunnel-supervisor.log
URLFILE=/tmp/tunnel-current-url
COMPAT_URLFILE=/tmp/lhr-current-url
GCLOUD=/home/asdf/google-cloud-sdk/bin/gcloud
PROJECT=crm-inteligente-2026
SUB=gmail-push-sub
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"

publish_url() {
  local url="$1"
  [ -z "$url" ] && return 1
  echo "$url" > "$URLFILE"
  echo "$url" > "$COMPAT_URLFILE"
  echo "[supervisor] PUBLIC_URL=$url"
  if "$GCLOUD" pubsub subscriptions modify-push-config "$SUB" \
       --push-endpoint="$url/api/channels/email/webhook" \
       --project="$PROJECT" >> "$LOG" 2>&1; then
    echo "[supervisor] PUSH_CONFIG_UPDATED=$url/api/channels/email/webhook"
    return 0
  fi
  echo "[supervisor] PUSH_CONFIG_UPDATE_FAILED"
  return 1
}

child=""
cleanup() {
  if [ -n "$child" ] && kill -0 "$child" 2>/dev/null; then
    kill "$child" 2>/dev/null
  fi
}
trap cleanup EXIT
trap 'cleanup; exit 0' INT TERM

while true; do
  : > "$LOG"
  echo "[supervisor] starting pinggy tunnel $(date -Is)" | tee -a "$LOG"
  ssh -T -p 443 \
    -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -o ExitOnForwardFailure=yes -o ConnectTimeout=15 \
    -R 0:127.0.0.1:8000 a.pinggy.io >> "$LOG" 2>&1 &
  child=$!
  published=""
  attempted=""
  while kill -0 "$child" 2>/dev/null; do
    raw=$(grep -oE 'https://[a-z0-9-]+\.(free\.pinggy\.net|run\.pinggy-free\.link)' "$LOG" 2>/dev/null || true)
    candidate=$(printf '%s\n' "$raw" | grep -m1 'free\.pinggy\.net' || true)
    if [ -z "$candidate" ]; then
      candidate=$(printf '%s\n' "$raw" | head -1 || true)
    fi
    if [ -n "$candidate" ] && [ "$candidate" != "$published" ] && [ "$candidate" != "$attempted" ]; then
      attempted="$candidate"
      ok=0
      for _ in $(seq 1 15); do
        code=$(curl -sS -m 8 -o /dev/null -w '%{http_code}' "$candidate/api/health" 2>/dev/null || true)
        if [ "$code" = "200" ]; then
          ok=1
          break
        fi
        sleep 2
      done
      if [ "$ok" = "1" ]; then
        if publish_url "$candidate"; then
          published="$candidate"
        fi
      else
        echo "[supervisor] candidate health failed: $candidate" | tee -a "$LOG"
      fi
    fi
    sleep 2
  done
  echo "[supervisor] ssh exited at $(date -Is); reconnecting in 5s" | tee -a "$LOG"
  sleep 5
done
