#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== shared code lives once =="
# security.py and observability.py are in libs/ai_core_common; no app keeps its own copy.
if ls apps/*/app/core/security.py apps/*/app/core/observability.py 2>/dev/null; then
  echo "import these from ai_core_common (libs/) instead of copying them into an app"; exit 1
fi

echo "== upstream port bindings =="
# Only the BFF should call gateway/face/vision/registry. Every compose mapping of their ports
# must go through UPSTREAM_BIND so production can keep them on loopback.
if grep -nE '^\s*-\s*"?[^#]*\b(8088|8089|8090|8091):(8088|8089|8090|8091)' deploy/docker-compose*.yml \
    | grep -v 'UPSTREAM_BIND'; then
  echo "publish upstream ports as \"\${UPSTREAM_BIND:-0.0.0.0}:PORT:PORT\""; exit 1
fi

echo "== gateway tests =="
PYTHONPATH=apps/gateway:libs python3 -m pytest apps/gateway/tests -q -o pythonpath="apps/gateway libs"

echo "== face tests =="
FACE_ENGINE=mock CORE_API_KEYS=test-face-key PYTHONPATH=apps/face:libs \
  python3 -m pytest apps/face/tests -q -o pythonpath="apps/face libs"

echo "== vision tests =="
VISION_ENGINE=mock CORE_API_KEYS=test-vision-key PYTHONPATH=apps/vision:libs \
  python3 -m pytest apps/vision/tests -q -o pythonpath="apps/vision libs"

echo "== registry tests =="
REGISTRY_BACKEND=mock TRAIN_BACKEND=stub CORE_API_KEYS=test-registry-key TRAIN_STUB_DURATION_MS=50 \
  PYTHONPATH=apps/registry:libs \
  python3 -m pytest apps/registry/tests -q -o pythonpath="apps/registry libs"

echo "== mgmt tests =="
CORE_API_KEYS=test-mgmt-key PYTHONPATH=apps/mgmt:libs \
  python3 -m pytest apps/mgmt/tests -q -o pythonpath="apps/mgmt libs"

echo "== vision benchmark tests =="
python3 -m pytest scripts/vision_bench -q -o pythonpath="scripts/vision_bench"

if [[ -f apps/console/package.json ]]; then
  echo "== console unit tests =="
  (
    cd apps/console
    if [[ ! -d node_modules ]]; then npm install --no-fund --no-audit; fi
    npm test
  )
fi

echo "All tests passed."
