# Create .\secrets\* for docker compose. Idempotent — existing files are
# never overwritten, so JWT/pepper/password stay stable across re-runs.
#
#   Windows PowerShell:  docker\gen-secrets.ps1
#   POSIX:               sh docker/gen-secrets.sh
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$sec = Join-Path $root 'secrets'
New-Item -ItemType Directory -Force -Path $sec | Out-Null

function New-Rand([int]$Length = 48) {
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $bytes = New-Object byte[] $Length
    $rng.GetBytes($bytes)
    $b64 = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
    if ($b64.Length -gt $Length) { $b64 = $b64.Substring(0, $Length) }
    return $b64
}

# No trailing newline: POSTGRES_PASSWORD_FILE and the *_FILE loaders treat the
# whole file as the value.
function Write-IfMissing([string]$Name, [string]$Value) {
    $path = Join-Path $sec $Name
    if (-not (Test-Path -LiteralPath $path)) {
        [System.IO.File]::WriteAllText($path, $Value)
    }
}

# --- dev defaults (override for production) -------------------------------
# PostgreSQL dev password. Keep secrets/database_url in sync if you change it:
#   database_url = postgresql+psycopg://resume:<password>@postgres:5432/resume_matcher
Write-IfMissing 'postgres_password' 'resume'
Write-IfMissing 'database_url' 'postgresql+psycopg://resume:resume@postgres:5432/resume_matcher'
# --- per-installation secrets ---------------------------------------------
# Reuse apps/backend/.env's AUTH_* when present: password hashes verify
# against AUTH_PEPPER (app/auth/hashing.py), so a database migrated from the
# dev stack stops authenticating if the pepper changes; sharing
# AUTH_JWT_SECRET keeps access tokens valid across both stacks.
$devEnv = @{}
$devEnvPath = Join-Path $root 'apps\backend\.env'
if (Test-Path -LiteralPath $devEnvPath) {
    Get-Content -LiteralPath $devEnvPath | ForEach-Object {
        if ($_ -match '^(AUTH_JWT_SECRET|AUTH_PEPPER|GOOGLE_CLIENT_ID|GOOGLE_CLIENT_SECRET|GITHUB_CLIENT_ID|GITHUB_CLIENT_SECRET|LINKEDIN_CLIENT_ID|LINKEDIN_CLIENT_SECRET)=(.+)$') {
            $devEnv[$Matches[1]] = $Matches[2].Trim()
        }
    }
}
Write-IfMissing 'auth_jwt_secret' $(if ($devEnv['AUTH_JWT_SECRET']) { $devEnv['AUTH_JWT_SECRET'] } else { New-Rand })
Write-IfMissing 'auth_pepper' $(if ($devEnv['AUTH_PEPPER']) { $devEnv['AUTH_PEPPER'] } else { New-Rand })
Write-IfMissing 'owner_initial_password' (New-Rand)
Write-IfMissing 'llm_api_key' ''
# OAuth providers (empty file = disabled in container).
Write-IfMissing 'google_client_id' $(if ($devEnv['GOOGLE_CLIENT_ID']) { $devEnv['GOOGLE_CLIENT_ID'] } else { '' })
Write-IfMissing 'google_client_secret' $(if ($devEnv['GOOGLE_CLIENT_SECRET']) { $devEnv['GOOGLE_CLIENT_SECRET'] } else { '' })
Write-IfMissing 'github_client_id' $(if ($devEnv['GITHUB_CLIENT_ID']) { $devEnv['GITHUB_CLIENT_ID'] } else { '' })
Write-IfMissing 'github_client_secret' $(if ($devEnv['GITHUB_CLIENT_SECRET']) { $devEnv['GITHUB_CLIENT_SECRET'] } else { '' })
Write-IfMissing 'linkedin_client_id' $(if ($devEnv['LINKEDIN_CLIENT_ID']) { $devEnv['LINKEDIN_CLIENT_ID'] } else { '' })
Write-IfMissing 'linkedin_client_secret' $(if ($devEnv['LINKEDIN_CLIENT_SECRET']) { $devEnv['LINKEDIN_CLIENT_SECRET'] } else { '' })
# Admin token for the linkedin-mcp supervisor (docker/linkedin-mcp): both the
# backend and the supervisor read it; it never leaves the compose network.
Write-IfMissing 'linkedin_mcp_admin_token' (New-Rand)

Write-Host "Secrets ready in .\secrets (existing files were left untouched)."
