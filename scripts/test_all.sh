#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== gateway tests =="
PYTHONPATH=apps/gateway python3 -m pytest apps/gateway/tests -q -o pythonpath=apps/gateway

echo "== face tests =="
FACE_ENGINE=mock CORE_API_KEYS=test-face-key PYTHONPATH=apps/face \
  python3 -m pytest apps/face/tests -q -o pythonpath=apps/face

echo "== vision tests =="
VISION_ENGINE=mock CORE_API_KEYS=test-vision-key PYTHONPATH=apps/vision \
  python3 -m pytest apps/vision/tests -q -o pythonpath=apps/vision

echo "== registry tests =="
REGISTRY_BACKEND=mock CORE_API_KEYS=test-registry-key TRAIN_STUB_DURATION_MS=50 \
  PYTHONPATH=apps/registry \
  python3 -m pytest apps/registry/tests -q -o pythonpath=apps/registry

echo "All tests passed."
