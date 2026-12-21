#!/bin/sh
set -eu

if [ -n "${DATABASE_SSL_ROOT_CERT_PEM:-}" ]; then
    DATABASE_SSL_ROOT_CERT=$(mktemp)
    printf '%s\n' "$DATABASE_SSL_ROOT_CERT_PEM" > "$DATABASE_SSL_ROOT_CERT"
    export DATABASE_SSL_ROOT_CERT
    unset DATABASE_SSL_ROOT_CERT_PEM
fi

# Let /health come up while independently recovering model and DB dependencies.
# Forwarded identity remains disabled until the platform proxy boundary is verified.
exec uvicorn asteroid_classifier.api.main:app \
    --host 0.0.0.0 --port 7860 --no-proxy-headers --no-access-log
