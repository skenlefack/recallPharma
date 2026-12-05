#!/usr/bin/env bash
# Déploiement de RecallPharma (démonstration) sur le serveur partagé avec RecallVet et RecallFarm (Infomaniak).
# Les images sont construites sur le poste (le serveur n'a qu'un processeur) puis transférées par SSH.
#
#   SSH_KEY=/c/dev/recallvet/key/recallVETServerKey ops/deploy/infomaniak/deploy.sh
#
# Variables : SERVER (ubuntu@179.237.97.57), SSH_KEY (obligatoire), REMOTE_DIR (/home/ubuntu/recallpharma),
#             DOMAIN (recallpharma.com), TAG (sha git court), EMAIL (contact Let's Encrypt).
# Le site entre dans le nginx de RecallVet (ssl/sites/recallpharma.conf) : HTTP seul tant que le domaine ne pointe pas
# sur le serveur, puis HTTPS dès que le certificat est obtenu (relancer le script). « nginx -t » avant chaque
# rechargement : une erreur remet l'ancienne configuration, les deux autres sites ne sont jamais coupés.
set -euo pipefail

SERVER="${SERVER:-ubuntu@179.237.97.57}"
SSH_KEY="${SSH_KEY:?SSH_KEY : chemin de la clé privée du serveur}"
REMOTE_DIR="${REMOTE_DIR:-/home/ubuntu/recallpharma}"
DOMAIN="${DOMAIN:-recallpharma.com}"
EMAIL="${EMAIL:-admin@$DOMAIN}"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
ROOT="$(git rev-parse --show-toplevel)"
HERE="ops/deploy/infomaniak"
SSH=(ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=20 "$SERVER")
SITES=/home/ubuntu/recallvet/docker/nginx/ssl/sites

cd "$ROOT"
if [ -n "$(git status --porcelain)" ]; then
  echo "Le dépôt contient des modifications non enregistrées : commit avant de déployer." >&2
  exit 1
fi

echo "==> 1/6 Construction des images (tag $TAG)"
docker build -q -t "recallpharma/api:$TAG" backend
docker build -q -t "recallpharma/web:$TAG" web

echo "==> 2/6 Transfert des images vers $SERVER"
docker save "recallpharma/api:$TAG" "recallpharma/web:$TAG" | gzip -1 | "${SSH[@]}" 'gunzip | docker load'

echo "==> 3/6 Envoi des fichiers de déploiement"
tar czf - -C "$HERE" docker-compose.yml postgres-init.sql recallpharma.http-only.nginx.conf recallpharma.nginx.conf \
  | "${SSH[@]}" "mkdir -p '$REMOTE_DIR' && tar xzf - -C '$REMOTE_DIR'"
"${SSH[@]}" "cat > '$REMOTE_DIR/realm-base.json'" < keycloak/realm-recallpharma.json

echo "==> 4/6 Secrets du serveur (.env créé une seule fois) et royaume Keycloak"
"${SSH[@]}" "DOMAIN='$DOMAIN' REMOTE_DIR='$REMOTE_DIR' TAG='$TAG' bash -s" <<'REMOTE'
set -euo pipefail
cd "$REMOTE_DIR"
if [ ! -f .env ]; then
  {
    for k in POSTGRES_PASSWORD KEYCLOAK_ADMIN_PASSWORD KEYCLOAK_ADMIN_CLIENT_SECRET KEYCLOAK_WEB_CLIENT_SECRET \
             MFA_ENCRYPTION_KEY COPILOT_TOKEN_SECRET SESSION_SECRET; do
      echo "$k=$(openssl rand -hex 24)"
    done
    echo "DOMAIN=$DOMAIN"
  } > .env
  chmod 600 .env
  echo ".env créé"
else
  echo ".env existant conservé"
fi
sed -i "s|^TAG=.*||" .env && echo "TAG=$TAG" >> .env && sed -i '/^$/d' .env
set -a; . ./.env; set +a
# Royaume importé au premier démarrage seulement : les secrets des clients viennent du .env, stable d'un déploiement à l'autre.
sed -e "s|dev-only-web-secret|$KEYCLOAK_WEB_CLIENT_SECRET|" -e "s|dev-only-admin-secret|$KEYCLOAK_ADMIN_CLIENT_SECRET|" \
  realm-base.json > realm-recallpharma.json
chmod 644 realm-recallpharma.json
REMOTE

echo "==> 5/6 Démarrage"
"${SSH[@]}" "cd '$REMOTE_DIR' && docker compose pull -q db keycloak && docker compose up -d --no-build --remove-orphans"
for i in $(seq 1 60); do
  if "${SSH[@]}" "curl -fsS -o /dev/null http://127.0.0.1:8091/ && cd '$REMOTE_DIR' && docker compose exec -T web wget -qO- http://api:8000/health/ready" 2>/dev/null; then
    break
  fi
  [ "$i" = 60 ] && { echo "Le site ne répond pas après 10 minutes : ssh $SERVER 'cd $REMOTE_DIR && docker compose logs --tail=80'" >&2; exit 1; }
  sleep 10
done
"${SSH[@]}" "cd '$REMOTE_DIR' && docker compose ps --format '{{.Name}} {{.Status}}'"
# Anciennes versions retirées : le disque du serveur est partagé.
"${SSH[@]}" "docker images --format '{{.Repository}}:{{.Tag}}' 'recallpharma/*' | grep -v ':$TAG\$' | xargs -r docker rmi >/dev/null || true"

echo "==> 6/6 Site dans le nginx de RecallVet"
"${SSH[@]}" "DOMAIN='$DOMAIN' EMAIL='$EMAIL' REMOTE_DIR='$REMOTE_DIR' SITES='$SITES' IP='${SERVER#*@}' bash -s" <<'REMOTE'
set -euo pipefail
cert() { sudo test -f "$SITES/../live/$DOMAIN/fullchain.pem"; }
install() {  # $1 : fichier de configuration ; garde l'ancienne si nginx la refuse
  sudo cp -a "$SITES/recallpharma.conf" /tmp/recallpharma.conf.prev 2>/dev/null || sudo rm -f /tmp/recallpharma.conf.prev
  sudo cp "$REMOTE_DIR/$1" "$SITES/recallpharma.conf"
  if docker exec recallvet-nginx nginx -t 2>/tmp/nginx-t.log; then
    docker exec recallvet-nginx nginx -s reload && echo "nginx rechargé ($1)"
  else
    cat /tmp/nginx-t.log
    if sudo test -f /tmp/recallpharma.conf.prev; then sudo cp /tmp/recallpharma.conf.prev "$SITES/recallpharma.conf"
    else sudo rm -f "$SITES/recallpharma.conf"; fi
    echo "Configuration refusée par nginx : ancienne configuration remise." >&2
    exit 1
  fi
}
if ! cert; then
  install recallpharma.http-only.nginx.conf
  names=(-d "$DOMAIN")
  [ "$(dig +short "www.$DOMAIN" A @8.8.8.8 | tail -1)" = "$IP" ] && names+=(-d "www.$DOMAIN")
  if [ "$(dig +short "$DOMAIN" A @8.8.8.8 | tail -1)" = "$IP" ]; then
    docker exec recallvet-certbot certbot certonly --webroot -w /var/www/certbot "${names[@]}" \
      --non-interactive --agree-tos -m "$EMAIL" --cert-name "$DOMAIN" || true
  else
    echo "Le domaine $DOMAIN ne pointe pas encore sur $IP : site en HTTP seul, relancer le script une fois le DNS en place."
  fi
fi
if cert; then install recallpharma.nginx.conf; fi
REMOTE
echo "RecallPharma $TAG déployé : http(s)://$DOMAIN"
