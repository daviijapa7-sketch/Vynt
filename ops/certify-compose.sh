#!/usr/bin/env bash
# ONLY disposable runner, synthetic data. No public DNS/ACME, SMTP external or deployment.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
[[ ${VYNT_CERT_DISPOSABLE:-} == YES ]] || { echo 'Requires VYNT_CERT_DISPOSABLE=YES; isolated disposable Linux runner.'; exit 2; }
out=$(realpath -m "${1:?output directory required}"); mkdir -p "$out"
command -v docker >/dev/null; docker info >/dev/null; docker compose version
work=$(mktemp -d); project=vyntcert$(python -c 'import secrets;print(secrets.token_hex(6))')
cleanup() { if [[ -f "$work/.env" ]]; then dc down -v --remove-orphans > "$out/compose-cleanup.txt" 2>&1 || echo 'WARNING: cleanup failed; inspect disposable runner' >&2; fi; if [[ -d "$work/secrets" ]]; then sudo -n rm -rf -- "$work/secrets" 2>/dev/null || rm -rf -- "$work/secrets" || true; fi; rm -rf -- "$work"; }
dc() { docker compose --project-directory "$work" --env-file "$work/.env" -p "$project" -f "$work/compose.yaml" -f "$work/compose.certification.yaml" "$@"; }
trap cleanup EXIT
cp "$root"/*.py "$root"/index.html "$root"/Dockerfile "$root"/.dockerignore "$root"/requirements-production.txt "$root"/compose.yaml "$root"/Caddyfile "$work/"
cp "$root/certification/compose.certification.yaml" "$root/certification/Caddyfile.certification" "$work/"
mkdir -m 700 "$work/secrets"
python - "$work/secrets" <<'PY'
import sys,secrets
from pathlib import Path
from cryptography.fernet import Fernet
p=Path(sys.argv[1])
for f,v in [('mail-key',Fernet.generate_key().decode()),('mfa-key',Fernet.generate_key().decode()),('metrics-key',secrets.token_urlsafe(48))]:
 (p/f).write_text(v+'\n'); (p/f).chmod(0o600)
PY
if [[ $(id -u) == 0 ]]; then chown -R 10001:10001 "$work/secrets"; else sudo -n chown -R 10001:10001 "$work/secrets"; fi
# Synthetic credentials; do not save stdout, process env or .env in artifacts.
export VYNT_CERT_PILOT_PASSWORD=$(python -c 'import secrets;print(secrets.token_urlsafe(32))')
hash=$(docker run --rm caddy:2-alpine caddy hash-password --plaintext "$VYNT_CERT_PILOT_PASSWORD")
[[ $hash == '$2'* ]] || { echo 'Expected bcrypt hash'; exit 1; }
cat > "$work/.env" <<EOF
VYNT_DOMAIN=vynt.test
VYNT_ORIGIN=https://vynt.test
VYNT_DB=/data/alpha.sqlite3
VYNT_PILOT_HASH='$hash'
VYNT_SMTP_HOST=
VYNT_MAIL_KEY_FILE=/run/vynt-secrets/mail-key
VYNT_MFA_KEY_FILE=/run/vynt-secrets/mfa-key
VYNT_METRICS_KEY_FILE=/run/vynt-secrets/metrics-key
EOF
# Verify the effective Compose config before creating any service; do not retain secrets.
dc config --format json > "$work/effective.json"
python - "$work/effective.json" <<'PY'
import json,sys
c=json.load(open(sys.argv[1]));s=c['services'];p=s['caddy']['ports'];assert len(p)==1 and str(p[0]['published'])=='443' and p[0]['host_ip']=='127.0.0.1' and p[0]['target']==443
assert not s['app'].get('ports') and not s['worker'].get('ports');assert s['app']['read_only'] is True and 'ALL' in s['app']['cap_drop'];assert not any(v.get('external') for v in c['volumes'].values())
print('Effective Compose: loopback only; no external volumes; app read-only and no published ports.')
PY
# Both original gateway config and internal-only test config. No ACME request or service start in validate.
docker compose --project-directory "$work" --env-file "$work/.env" -p "$project" -f "$work/compose.yaml" run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile > "$out/caddy-production-validate.txt" 2>&1
dc run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile > "$out/caddy-certification-validate.txt" 2>&1
dc build --pull > "$out/docker-build.txt" 2>&1
dc up -d --wait --wait-timeout 120 app caddy > "$out/compose-up.txt" 2>&1
[[ $(dc exec -T app id -u) == 10001 ]]
app_id=$(dc ps -q app); caddy_id=$(dc ps -q caddy)
docker inspect --format '{{.Image}} {{.HostConfig.ReadonlyRootfs}} {{json .HostConfig.CapDrop}}' "$app_id" > "$out/app-image.txt"
docker inspect --format '{{.Image}}' "$caddy_id" > "$out/caddy-image.txt"
dc exec -T app python -m pip freeze > "$out/container-runtime-freeze.txt"
dc exec -T app python -m pip check > "$out/container-pip-check.txt"
dc exec -T app python infrastructure.py status > "$out/container-status.json"
dc exec -T app python - < "$root/certification/compose_seed.py" > "$out/compose-fixture.txt"
for i in $(seq 1 30); do if dc cp caddy:/data/caddy/pki/authorities/local/root.crt "$work/root.crt" >/dev/null 2>&1; then break; fi; sleep 1; done
[[ -s "$work/root.crt" ]]
# Wait for gateway readiness via certificate validation (no -k; hostname resolved to loopback only).
for i in $(seq 1 30); do if curl -fsS --noproxy '*' --resolve vynt.test:443:127.0.0.1 --cacert "$work/root.crt" -u "pilot:$VYNT_CERT_PILOT_PASSWORD" https://vynt.test/widget-api/v1/snapshot -o /dev/null; then break; fi; sleep 1; done
python "$root/certification/compose_smoke.py" "$work/root.crt" "$out" > "$out/compose-smoke.txt" 2>&1
# Restore to new path without replacing live DB. Record invariant-only result, never export database.
dc exec -T app python - <<'PY' > "$out/compose-recovery.txt"
import os,time,sqlite3
from pathlib import Path
from infrastructure import snapshot,restore,checksum
from hardening import domain_issues
from server import Store
p=os.environ['VYNT_DB'];t=time.monotonic();snap=snapshot(p,'/backups');dst=restore(snap,'/data/cert-restored.db',checksum(snap));
with Store(dst).conn() as c:
 assert c.execute('SELECT count(*) FROM favorites').fetchone()[0]==120
 assert c.execute('SELECT count(*) FROM photos').fetchone()[0]==488
 assert c.execute('SELECT sum(reserved) FROM trade_stock').fetchone()[0]==1
 assert c.execute('SELECT count(*) FROM sessions').fetchone()[0]==0 and c.execute('SELECT count(*) FROM admin_mfa').fetchone()[0]==0
 assert not domain_issues(c) and not c.execute('PRAGMA foreign_key_check').fetchone()
print('PASS snapshot and restore',round(time.monotonic()-t,3),'s')
PY
dc restart app > "$out/compose-restart.txt" 2>&1
for i in $(seq 1 45); do if dc exec -T app python infrastructure.py health >/dev/null 2>&1; then break; fi; sleep 1; done
python "$root/certification/compose_smoke.py" "$work/root.crt" "$out" restart > "$out/compose-restart-smoke.txt" 2>&1
# Image scanning requires a verified, operator-approved Trivy CLI. No socket passed to third-party scanner.
# Fail closed if missing. Scanner reads local exported images, not user data/volume.
command -v trivy >/dev/null || { echo 'Trivy unavailable; image gate remains blocked' > "$out/image-sca-blocked.txt"; exit 3; }
trivy --version > "$out/trivy-version.txt"
scan_rc=0
for service in app caddy; do
 cid=$(dc ps -q "$service"); img=$(docker inspect --format '{{.Image}}' "$cid"); docker save "$img" -o "$work/$service-image.tar"
 trivy image --input "$work/$service-image.tar" --scanners vuln --severity HIGH,CRITICAL --exit-code 1 --format json --output "$out/$service-image-sca.json" || scan_rc=1
 rm -f "$work/$service-image.tar"
done
exit "$scan_rc"
