#!/bin/sh
# Offline package is not a deployment authorization. Run on isolated test host with verified index.
set -eu
cd "$(dirname "$0")/.."
python -m venv .venv-production-test
. .venv-production-test/bin/activate
python -m pip install -r requirements-homologation.txt
python -m pip check
python -m pip freeze > production-runtime-freeze.txt
python -c 'from hardening import require_release_dependencies; require_release_dependencies()'
# Install scanner separately to avoid changing the app dependency closure.
python -m venv .venv-sca
.venv-sca/bin/python -m pip install pip-audit
site=$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
.venv-sca/bin/pip-audit --path "$site" --format json --output production-sca.json
sh ops/run-tests.sh
