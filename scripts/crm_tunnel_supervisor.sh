#!/bin/bash
# Mantiene un túnel HTTPS con ngrok hacia el CRM local y actualiza el endpoint Push de
# la suscripción de Gmail cuando cambia la URL pública (ngrok gratuito la asigna al iniciar).
set -u

LOG=/tmp/crm-tunnel-supervisor.log
NGROK_LOG=/tmp/ngrok-agent.log
URLFILE=/tmp/tunnel-current-url
COMPAT_URLFILE=/tmp/lhr-current-url
GCLOUD=/home/asdf/google-cloud-sdk/bin/gcloud
NGROK=/home/asdf/.local/bin/ngrok
API=http://127.0.0.1:4040/api/tunnels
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
    wait "$child" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'cleanup; exit 0' INT TERM

while true; do
  : > "$LOG"
  : > "$NGROK_LOG"
  echo "[supervisor] starting ngrok tunnel $(date -Is)" | tee -a "$LOG"
  "$NGROK" http 8000 --log stdout --log-format logfmt --log-level info > "$NGROK_LOG" 2>&1 &
  child=$!
  published=""
  attempted=""
  while kill -0 "$child" 2>/dev/null; do
    url=$(curl -sS -m 3 "$API" 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); print(next((t.get('public_url','') for t in d.get('tunnels',[]) if str(t.get('public_url','')).startswith('https://')), ''))" 2>/dev/null || true)
    case "$url" in
      https://*) ;;
      *) url="" ;;
    esac
    if [ -n "$url" ] && [ "$url" != "$published" ] && [ "$url" != "$attempted" ]; then
      attempted="$url"
      ok=0
      for _ in $(seq 1 10); do
        code=$(curl -sS -m 8 -o /dev/null -w '%{http_code}' "$url/api/health" 2>/dev/null || true)
        if [ "$code" = "200" ]; then
          ok=1
          break
        fi
        sleep 2
      done
      if [ "$ok" = "1" ]; then
        if publish_url "$url"; then
          published="$url"
        fi
      else
        echo "[supervisor] candidate health failed: $url" | tee -a "$LOG"
      fi
    fi
    sleep 2
  done
  echo "[supervisor] ngrok exited at $(date -Is); reconnecting in 5s" | tee -a "$LOG"
  wait "$child" 2>/dev/null || true
  sleep 5
done
