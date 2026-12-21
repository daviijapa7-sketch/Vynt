#!/usr/bin/env bash
# Deliberately collects all feasible evidence even if SCA fails. Does NOT deploy.
set -uo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
[[ ${VYNT_CERT_DISPOSABLE:-} == YES ]] || { echo 'Requires isolated disposable Linux runner and VYNT_CERT_DISPOSABLE=YES'; exit 2; }
out=$(realpath -m "${1:?output directory required}"); mkdir -p "$out"; [[ ! -e "$out/stages.tsv" ]] || { echo 'Use new evidence directory'; exit 2; }
work=$(mktemp -d);trap 'rm -rf -- "$work"' EXIT
# Copy only code and configuration, never .env, secrets, db, backups, histories or prior checkpoints.
cp "$root"/*.py "$root"/*.js "$root"/*.css "$root"/*.html "$root"/requirements*.txt "$root"/compose.yaml "$root"/Caddyfile "$root"/Dockerfile "$root"/.dockerignore "$work/" || exit 2
mkdir "$work/ops" "$work/certification";cp "$root"/ops/*.sh "$work/ops/";cp "$root"/certification/*.py "$root"/certification/*.yaml "$root"/certification/Caddyfile.certification "$work/certification/"
cd "$work" || exit 2
fail=0
stage(){ local name=$1;shift; local rc=0; "$@" > "$out/$name.txt" 2>&1 || rc=$?; printf '%s\t%s\n' "$name" "$rc" >> "$out/stages.tsv"; [[ $rc == 0 ]] || fail=1; return "$rc"; }
blocked(){ printf '%s\tBLOCKED\n' "$1" >> "$out/stages.tsv"; printf '%s\n' "$2" > "$out/$1.txt";fail=1; }
python -V > "$out/python.txt" 2>&1
if stage venv python -m venv "$work/venv" && stage install "$work/venv/bin/python" -m pip --isolated install --timeout 5 --retries 0 --index-url https://pypi.org/simple -r requirements-homologation.txt; then
 export PATH="$work/venv/bin:$PATH"
 stage pip-check python -m pip check || true
 stage runtime-freeze python -m pip freeze || true
 stage release-floor python -c 'from hardening import require_release_dependencies;require_release_dependencies()' || true
 if stage sca-venv python -m venv "$work/sca" && stage sca-install "$work/sca/bin/python" -m pip --isolated install --timeout 5 --retries 0 --index-url https://pypi.org/simple pip-audit; then
  site=$(python -c 'import sysconfig;print(sysconfig.get_paths()["purelib"])');stage sca "$work/sca/bin/pip-audit" --path "$site" --format json --output "$out/dependency-sca.json" || true
 else blocked sca 'Scanner indisponível';fi
 if stage browser-install python -m playwright install --with-deps chromium; then
  CHROMIUM=$(python -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path);p.stop()');export CHROMIUM
  for t in test_alpha.py test_a2.py test_a3.py test_a4.py test_a5.py test_a6.py test_a7.py test_a8.py test_a9.py test_b1.py test_b1_gate.py test_b2.py test_b2_media_load.py; do stage "${t%.py}" python "$t" || true;done
  for f in load-results.json b2-load-results.json b2-media-load-results.json; do [[ ! -f "$f" ]] || cp "$f" "$out/";done
  stage performance-gate python certification/performance_gate.py "$out" || true
 else blocked regression 'Chromium não instalado; suíte integral não homologada';fi
 stage mail-worker python certification/test_mail_worker.py || true
 stage compose bash ops/certify-compose.sh "$out/compose" || true
else
 blocked regression 'Dependências candidatas não instaladas';blocked compose 'Dependências candidatas não instaladas';blocked sca 'Dependências candidatas não instaladas'
fi
printf '%s\n' 'No automated public GO: independent audit, host, external SMTP, offsite backup and human/legal checks remain mandatory.' > "$out/decision.txt"
exit "$fail"
