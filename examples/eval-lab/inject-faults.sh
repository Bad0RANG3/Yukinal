#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

case "${1:-help}" in
  502-refused)
    echo "Stopping upstream-app to trigger Nginx 502 Connection refused..."
    docker compose stop upstream-app
    ;;
  504-timeout)
    echo "Injecting 5s upstream delay (>2s proxy_read_timeout) to trigger 504..."
    FAULT_DELAY_SEC=5 docker compose up -d upstream-app
    ;;
  413-upload)
    echo "Sending 2MB body against 1m client_max_body_size..."
    response=$(head -c 2097152 /dev/zero | curl -i -s -X POST --data-binary @- http://127.0.0.1:18080/ || true)
    printf '%s\n' "$response" | sed -n '1,5p'
    ;;
  recover)
    echo "Restoring healthy lab baseline..."
    FAULT_DELAY_SEC=0 docker compose up -d
    ;;
  *)
    echo "Usage: $0 {502-refused|504-timeout|413-upload|recover}"
    ;;
esac
