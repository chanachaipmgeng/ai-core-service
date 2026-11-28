#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== gateway tests =="
PYTHONPATH=apps/gateway python3 -m pytest apps/gateway/tests -q -o pythonpath=apps/gateway

echo "== face tests =="
FACE_ENGINE=mock CORE_API_KEYS=test-face-key PYTHONPATH=apps/face \
  python3 -m pytest apps/face/tests -q -o pythonpath=apps/face

echo "All tests passed."
