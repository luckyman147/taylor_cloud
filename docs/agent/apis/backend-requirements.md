# Backend API Requirements

> API contract specifications for Resume Matcher.

## Base URL

```
http://localhost:8000/api/v1
```

## Authentication

Cookie-based sessions with a signed access JWT (`rm_at`, HS256, 15 min) + opaque refresh family (`rm_rt`), issued only as `HttpOnly; SameSite=Lax` cookies — never in a JSON body. All `/api/v1` routes sit behind `require_user`; public routes are `/auth/*` and `GET /health`. `AUTH_ENABLED=false` (the default) ⇒ synthetic `local` user, zero auth queries. When auth is on: every non-GET request must send a same-origin `Origin` (checked by the `_OriginCheck` middleware), and if SMTP is configured, registration is hard-gated by email verification (`login` returns 403 `{"detail": {"code": "requires_verification"}}` until verified).

### Auth

```
POST /auth/register         ← {email, username, password(min 12)}  → {user, requires_verification}
POST /auth/login            ← {identifier, password, code?}  → user (+ cookies)
                              403 {code: "requires_verification"} if unverified + SMTP on
POST /auth/verify-email     ← {token}                   → {ok}   (link from email, 24 h TTL)
POST /auth/resend-verification ← {email}                → {sent: true} (always uniform)
POST /auth/refresh          (rotate rm_rt, mint access) → Set-Cookie only
POST /auth/rotate           (access-token swap w/ grace) → Set-Cookie only
POST /auth/logout           → {ok} + cookie clear
GET  /auth/me               → user (401 if anonymous)
POST /auth/password         ← {current_password, new_password}  (revokes other sessions)
GET  /auth/sessions         → list of sessions
DELETE /auth/sessions/{id}  → revoke one
POST /auth/2fa/enroll       → {secret, uri}
POST /auth/2fa/activate     ← {code}
POST /auth/2fa/verify       ← {code}   (login-time second factor)
POST /auth/2fa/disable      ← {code}
GET  /auth/2fa/recovery-codes; POST /auth/2fa/recovery-codes/regenerate
GET  /auth/google/start | /auth/google/callback   (OIDC, one-time auth_state)
GET  /github/auth-url | POST /github/callback     (per-user token in users.github_token_enc)
GET  /github/status | /github/repos; POST /github/disconnect
```

Rate limits: login/verify by IP+account (lockout counters), resend 6/IP and 3/account per 15 min, verify 20/IP per hour. Success/failure is audited in `auth_events` (see backend CLAUDE.md event catalog).

## Endpoints

### Health & Status

```
GET /health           → {healthy, provider, model, error?}
GET /status           → {status, llm_configured, llm_healthy, database_stats, llm_usage}
```

### Configuration

```
GET /config/llm-api-key    → {provider, model, api_key(masked), api_base?}
PUT /config/llm-api-key    ← {provider, model, api_key, api_base?}
POST /config/llm-test      → {healthy, provider, model}
GET /config/features       → {enable_cover_letter, enable_outreach_message, enable_interview_prep}
PUT /config/features       ← {enable_cover_letter?, enable_outreach_message?, enable_interview_prep?}
```

### Resumes

```
POST /resumes/upload       ← multipart/form-data {file}
                           → {resume_id}
GET /resumes?resume_id=    → Resume object
GET /resumes/list          → [{resume_id, filename, is_master, created_at}]
PATCH /resumes/{id}        ← ResumeData
PATCH /resumes/{id}/template-settings
                           ← {template_settings} (per-resume design, stored in resume metadata)
                           → {resume_id, template_settings}
DELETE /resumes/{id}       → {message}
POST /resumes/{id}/save-as-master
                           → {resume_id, is_master: true}   (promote-only; multi-master)
GET /resumes/{id}/pdf      → application/pdf
POST /resumes/improve      ← {resume_id, job_id}
                           → {data, cover_letter?, outreach_message?, interview_prep?}
POST /resumes/{id}/generate-cover-letter
                           ← {instruction?}   → {content, message}
POST /resumes/{id}/generate-outreach
                           ← {instruction?}   → {content, message}
POST /resumes/{id}/generate-interview-prep
                           ← {instruction?}   → {interview_prep, message}
```

### Jobs

```
POST /jobs/upload          ← {job_descriptions: [], resume_id?}
                           → {job_id: []}
GET /jobs/{id}             → {job_id, content, created_at}
```

## Request/Response Formats

### Resume Object
```json
{
  "resume_id": "uuid",
  "content": "markdown or json",
  "processed_data": {
    "personalInfo": {...},
    "summary": "...",
    "workExperience": [...],
    "education": [...],
    "additional": {...}
  },
  "is_master": true,
  "processing_status": "ready|processing|failed",
  "cover_letter": "text or null",
  "outreach_message": "text or null",
  "interview_prep": "structured object or null"
}
```

### ResumeData
`PATCH /resumes/{id}` accepts the structured resume payload stored in
`processed_data`, for example:

```json
{
  "personalInfo": {...},
  "summary": "...",
  "workExperience": [...],
  "education": [...],
  "personalProjects": [...],
  "additional": {...},
  "customSections": {...},
  "sectionMeta": [...]
}
```

### Error Response
```json
{
  "detail": "Error message"
}
```

## Status Codes

| Code | Meaning |
|------|---------|
| 400 | Bad request |
| 401 | Unauthenticated (uniform body) |
| 403 | Forbidden (wrong Origin, or `requires_verification`) |
| 404 | Not found |
| 413 | File too large (>4MB) |
| 422 | Parsing failed |
| 500 | Server error |
| 503 | PDF rendering failed |
