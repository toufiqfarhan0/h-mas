#!/usr/bin/env bash
# Deploy the two-Sprite Promise Ledger topology on Fly.io Sprites:
#   1) promise-sandbox  — zero connector grants, egress deny-all, checkpointed
#   2) promise-ctrl     — holds Deepgram, Pinecone, and Box gateway grants
set -euo pipefail

SANDBOX_NAME="${SANDBOX_NAME:-promise-sandbox}"
CTRL_NAME="${CTRL_NAME:-promise-ctrl}"

if ! command -v sprite >/dev/null 2>&1; then
  echo "ERROR: sprite CLI not found on PATH. Install from https://fly.io/sprites" >&2
  exit 1
fi

echo "==> Creating Sprites (${CTRL_NAME}, ${SANDBOX_NAME})"
sprite create "${CTRL_NAME}" || true
sprite create "${SANDBOX_NAME}" || true

echo "==> Uploading sandbox worker files"
sprite file push -s "${SANDBOX_NAME}" sandbox/worker.py /opt/promise-sandbox/worker.py
sprite file push -s "${SANDBOX_NAME}" sandbox/extract_doc.py /opt/promise-sandbox/extract_doc.py
sprite file push -s "${SANDBOX_NAME}" sandbox/slice_audio.py /opt/promise-sandbox/slice_audio.py
sprite file push -s "${SANDBOX_NAME}" sandbox/setup_sprite.sh /tmp/setup_sprite.sh

echo "==> Preparing baseline inside sandbox Sprite"
sprite exec -s "${SANDBOX_NAME}" --no-stdin "bash /tmp/setup_sprite.sh"

echo "==> Locking sandbox egress policy to deny all outbound traffic"
sprite api -s "${SANDBOX_NAME}" -X PUT "/policy/network" -d '{"rules":[{"domain":"*","action":"deny"}]}'

echo "==> Checkpointing clean sandbox baseline"
sprite checkpoint create -s "${SANDBOX_NAME}" --label "clean-baseline"

echo "==> Next steps:"
echo "  1. In Fly.io Dashboard -> Sprites -> Connectors, attach Deepgram, Pinecone, and Box ONLY to '${CTRL_NAME}'."
echo "  2. Copy gateway base URLs + sandbox URL/key/baseline into .env on '${CTRL_NAME}'."
echo "  3. Start orchestrator service on '${CTRL_NAME}': python3 -m orchestrator.cli serve --host 0.0.0.0 --port 8090"
