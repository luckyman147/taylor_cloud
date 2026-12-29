#!/usr/bin/env sh
# Create ./secrets/* for docker compose. Idempotent — existing files are never
# overwritten, so JWT/pepper/password stay stable across re-runs.
#
#   POSIX:  sh docker/gen-secrets.sh
#   Windows PowerShell:  docker\gen-secrets.ps1
set -e
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
sec="$root/secrets"
mkdir -p "$sec"

rand() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -base64 48 | tr -d '\n=' | tr '+/' '-_'
    else
        head -c 64 /dev/urandom | base64 | tr -d '\n=' | tr '+/' '-_'
    fi
}

# write <file> <content> — no trailing newline (POSTGRES_PASSWORD_FILE and
# the *_FILE loaders treat the whole file as the value).
write() {
    [ -f "$sec/$1" ] || printf '%s' "$2" > "$sec/$1"
}

# --- dev defaults (override for production) -------------------------------
# PostgreSQL dev password. Keep secrets/database_url in sync if you change it:
#   database_url = postgresql+psycopg://resume:<password>@postgres:5432/resume_matcher
write postgres_password "resume"
write database_url "postgresql+psycopg://resume:resume@postgres:5432/resume_matcher"
# --- per-installation secrets ---------------------------------------------
# Reuse apps/backend/.env's AUTH_* when present: password hashes verify
# against AUTH_PEPPER (app/auth/hashing.py), so a database migrated from the
# dev stack stops authenticating if the pepper changes; sharing
# AUTH_JWT_SECRET keeps access tokens valid across both stacks.
dev_env="$root/apps/backend/.env"
env_val() {
    if [ -f "$dev_env" ]; then
        sed -n "s/^$1=//p" "$dev_env" | head -n 1 | tr -d '\r'
    fi
}
jwt="$(env_val AUTH_JWT_SECRET)"
[ -n "$jwt" ] || jwt="$(rand)"
write auth_jwt_secret "$jwt"
pepper="$(env_val AUTH_PEPPER)"
[ -n "$pepper" ] || pepper="$(rand)"
write auth_pepper "$pepper"
write owner_initial_password "$(rand)"
# Optional LLM key (also settable later through the in-app Settings UI,
# stored in data/config.json on the backend-data volume).
write llm_api_key ""
# OAuth providers — reuse apps/backend/.env when present (empty file = disabled).
write google_client_id "$(env_val GOOGLE_CLIENT_ID)"
write google_client_secret "$(env_val GOOGLE_CLIENT_SECRET)"
write github_client_id "$(env_val GITHUB_CLIENT_ID)"
write github_client_secret "$(env_val GITHUB_CLIENT_SECRET)"
write linkedin_client_id "$(env_val LINKEDIN_CLIENT_ID)"
write linkedin_client_secret "$(env_val LINKEDIN_CLIENT_SECRET)"
# Admin token for the linkedin-mcp supervisor (docker/linkedin-mcp): both the
# backend and the supervisor read it; it never leaves the compose network.
write linkedin_mcp_admin_token "$(rand)"

chmod 600 "$sec"/* 2>/dev/null || true
echo "Secrets ready in ./secrets (existing files were left untouched)."
