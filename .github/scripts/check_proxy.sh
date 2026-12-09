#!/bin/sh
# Runs inside a network-isolated Caddy container. No certificates or backend calls.
set -eu
log_file=/tmp/caddy-check.log
: >"$log_file"
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile >"$log_file" 2>&1 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true' EXIT
attempt=0
until grep -q 'server running' "$log_file"; do
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 20 ]; then
        echo 'Proxy did not start' >&2
        exit 1
    fi
    sleep 0.2
done
wget -q -O /dev/null 'http://127.0.0.1:8080/api/v1/auth/github/callback?code=private-test-code&state=private-test-state' 2>/dev/null || true
if ! grep -q '"status":502' "$log_file"; then
    echo 'Expected a local upstream failure' >&2
    exit 1
fi
if grep -q 'private-test-' "$log_file"; then
    echo 'OAuth query values appeared in proxy logs' >&2
    exit 1
fi
echo 'Proxy error logging passed: OAuth query values were removed'
