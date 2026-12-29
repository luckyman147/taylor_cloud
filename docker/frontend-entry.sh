#!/bin/sh
# Frontend entrypoint: map Docker secrets (FOO_FILE) onto FOO env vars, then
# start the Next standalone server. Mirrors the backend's Python-side loader
# (app/config.py::_load_file_secrets): a directly-set env var always wins.
set -eu

resolve_file_env() {
    _name="$1"
    eval "_direct=\${${_name}:-}"
    eval "_file=\${${_name}_FILE:-}"
    if [ -z "$_direct" ] && [ -n "$_file" ] && [ -r "$_file" ]; then
        # Trailing whitespace/newline is an artifact of some secret tooling.
        _value=$(tr -d '\r' < "$_file" | sed -e 's/[[:space:]]*$//')
        export "${_name}=${_value}"
    fi
}

resolve_file_env AUTH_JWT_SECRET
resolve_file_env AUTH_ENABLED
resolve_file_env AUTH_COOKIE_SECURE

exec node server.js
