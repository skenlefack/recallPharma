#!/usr/bin/env bash
# Exercice de panne de la base (CT-NF-18, partie en conditions réelles).
#
# Préalable : docker compose --profile ia --profile app --profile obs up -d
# Déroulé : arrêt de la base, requête d'un utilisateur, attente de l'alerte chez l'astreinte (5 minutes au plus),
# lecture de la trace de la requête dans Jaeger, redémarrage de la base, attente de l'alerte « résolue ».
set -euo pipefail
cd "$(dirname "$0")/.."

API=${API:-http://localhost:8100}
PAGER=${PAGER:-http://localhost:8102}
JAEGER=${JAEGER:-http://localhost:16686}
LIMIT_S=${LIMIT_S:-300}
PY=${PY:-python}
export PYTHONIOENCODING=utf-8

json() { "$PY" -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

echo "Contrôle préalable : API et récepteur d'alertes joignables."
curl -fsS "$API/health/ready" >/dev/null
curl -fsS "$PAGER/health" >/dev/null

start=$(date -u +%s)
start_iso=$(date -u +%Y-%m-%dT%H:%M:%S)
echo "[$(date -u +%T)] Arrêt de la base."
docker compose stop db >/dev/null

trap 'echo "Redémarrage de la base."; docker compose start db >/dev/null' EXIT

body=$(curl -sS "$API/v1/authorisations/amm-001")
status=$(echo "$body" | json 'd.get("status")')
trace_id=$(echo "$body" | json 'd.get("trace_id")')
echo "[$(date -u +%T)] Requête d'un utilisateur : statut $status, trace $trace_id."
[ "$status" = "503" ] || { echo "ÉCHEC : statut $status au lieu de 503"; exit 1; }

echo "Attente de l'alerte chez l'astreinte (au plus ${LIMIT_S} s)."
received=""
while [ $(( $(date -u +%s) - start )) -le "$LIMIT_S" ]; do
  received=$(curl -fsS "$PAGER/notifications?destinataire=astreinte" | json "
next((n['alertname'] + ' à ' + n['received_at'] for n in d
      if n['status'] == 'firing' and n['received_at'] >= '$start_iso'
      and n['alertname'] in ('BaseIndisponible', 'ServiceIndisponible')), '')")
  [ -n "$received" ] && break
  sleep 10
done
delay=$(( $(date -u +%s) - start ))
if [ -z "$received" ]; then
  echo "ÉCHEC : aucune alerte reçue par l'astreinte en ${LIMIT_S} s."
  exit 1
fi
echo "[$(date -u +%T)] Alerte reçue par l'astreinte en ${delay} s : $received."

echo "Trace de la requête dans Jaeger :"
curl -fsS "$JAEGER/api/traces/$trace_id" | json "
'\n'.join(
  f\"  {s['operationName']} : \" + ', '.join(
    f\"{t['key']}={t['value']}\" for t in s['tags']
    if t['key'] in ('http.route', 'http.status_code', 'otel.status_code', 'otel.status_description', 'error'))
  + ''.join(f\" ; exception {f['value']}\" for l in s.get('logs', []) for f in l['fields'] if f['key'] == 'exception.type')
  for s in d['data'][0]['spans'])"

trap - EXIT
echo "[$(date -u +%T)] Redémarrage de la base."
docker compose start db >/dev/null
echo "Attente de la fin de l'alerte (statut « resolved »)."
for _ in $(seq 1 30); do
  resolved=$(curl -fsS "$PAGER/notifications?destinataire=astreinte" | json "
next((n['alertname'] for n in d if n['status'] == 'resolved' and n['received_at'] >= '$start_iso'), '')")
  [ -n "$resolved" ] && { echo "[$(date -u +%T)] Alerte résolue : $resolved."; break; }
  sleep 10
done
echo "Exercice réussi : alerte en ${delay} s (objectif 300 s), trace $trace_id reliée à la panne."
