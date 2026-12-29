# Quickstart Guide

> Essential commands to build, run, and test Resume Matcher.

## Prerequisites

- Node.js 22+
- Python 3.13+
- [uv](https://docs.astral.sh/uv/) (Python package manager)

## Installation

```bash
# Backend (from repo root)
cd apps/backend
uv sync

# Frontend (from repo root)
cd apps/frontend
npm install
```

## Development

```bash
# Backend (Terminal 1, from repo root)
cd apps/backend
uv run uvicorn app.main:app --reload --port 8000

# Frontend (Terminal 2, from repo root)
cd apps/frontend
npm run dev
```

## Quality Checks

```bash
# From apps/frontend
npm run lint     # Lint frontend
npm run format   # Prettier
```

## Backend Commands

```bash
cd apps/backend
uv run uvicorn app.main:app --reload --port 8000
uv run pytest
```

## Environment Setup

```bash
# Backend
cp apps/backend/.env.example apps/backend/.env

# Frontend
cp apps/frontend/.env.sample apps/frontend/.env.local
```

Key auth vars (backend `.env` + frontend `.env.local` must agree on the JWT secret):

```bash
AUTH_ENABLED=true        # false (default) = single-user mode, no login
AUTH_JWT_SECRET=...      # >= 32 chars; byte-identical in apps/frontend/.env.local
OWNER_INITIAL_PASSWORD=  # optional; otherwise generated + printed ONCE at first boot
GOOGLE_CLIENT_ID/SECRET  # optional Google login; GITHUB_CLIENT_ID/SECRET for GitHub App
```

Email verification activates automatically when the owner configures SMTP under
Settings (no env vars) — until then accounts are verified at registration.

## First-Time Setup

1. First boot creates the owner account (`owner` + password from
   `OWNER_INITIAL_PASSWORD`, or a generated one printed **once** in the backend log).
2. Open http://localhost:5173/login and sign in.
3. Select AI provider + enter API key in Settings.
4. Click "Test Connection"
5. Upload your first resume!
