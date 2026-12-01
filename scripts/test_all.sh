#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== shared module copies =="
# Every package is named `app`, so each process keeps its own copy. They must not drift.
for app_dir in face vision registry mgmt; do
  for shared in security.py observability.py; do
    cmp -s "apps/gateway/app/core/${shared}" "apps/${app_dir}/app/core/${shared}" \
      || { echo "apps/${app_dir}/app/core/${shared} differs from apps/gateway/app/core/${shared}"; exit 1; }
  done
done

echo "== upstream port bindings =="
# Only the BFF should call gateway/face/vision/registry. Every compose mapping of their ports
# must go through UPSTREAM_BIND so production can keep them on loopback.
if grep -nE '^\s*-\s*"?[^#]*\b(8088|8089|8090|8091):(8088|8089|8090|8091)' deploy/docker-compose*.yml \
    | grep -v 'UPSTREAM_BIND'; then
  echo "publish upstream ports as \"\${UPSTREAM_BIND:-0.0.0.0}:PORT:PORT\""; exit 1
fi

echo "== gateway tests =="
PYTHONPATH=apps/gateway python3 -m pytest apps/gateway/tests -q -o pythonpath=apps/gateway

echo "== face tests =="
FACE_ENGINE=mock CORE_API_KEYS=test-face-key PYTHONPATH=apps/face \
  python3 -m pytest apps/face/tests -q -o pythonpath=apps/face

echo "== vision tests =="
VISION_ENGINE=mock CORE_API_KEYS=test-vision-key PYTHONPATH=apps/vision \
  python3 -m pytest apps/vision/tests -q -o pythonpath=apps/vision

echo "== registry tests =="
REGISTRY_BACKEND=mock TRAIN_BACKEND=stub CORE_API_KEYS=test-registry-key TRAIN_STUB_DURATION_MS=50 \
  PYTHONPATH=apps/registry \
  python3 -m pytest apps/registry/tests -q -o pythonpath=apps/registry

echo "== mgmt tests =="
CORE_API_KEYS=test-mgmt-key PYTHONPATH=apps/mgmt \
  python3 -m pytest apps/mgmt/tests -q -o pythonpath=apps/mgmt

if [[ -f apps/console/package.json ]]; then
  echo "== console unit tests =="
  (
    cd apps/console
    if [[ ! -d node_modules ]]; then npm install --no-fund --no-audit; fi
    npm test
  )
fi

echo "All tests passed."
