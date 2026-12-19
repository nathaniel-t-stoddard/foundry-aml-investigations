#!/bin/sh
# Serverless entrypoint (Cloud Run): rebuild the deterministic pipeline datasets into the writable
# in-memory filesystem when they are missing, then start the API. Kubernetes uses an initContainer.
set -eu
ROOT="${DATASET_ROOT:-/app/data/foundry}"
if [ ! -f "$ROOT/_reports/latest.json" ]; then
  aml-pipeline --people "${AML_PEOPLE:-1500}" --businesses "${AML_BUSINESSES:-200}" --seed "${AML_SEED:-7}" --raw /tmp/raw --root "$ROOT" >/dev/null
fi
exec uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
