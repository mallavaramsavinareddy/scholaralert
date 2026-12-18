# JWT Storage Security Review & Cookie Migration Plan

## Current Implementation

- **Backend:** Issues HS256 JWT access tokens via `POST /api/v1/auth/login` and `POST /api/v1/auth/register`. Validates them via `Authorization: Bearer <token>` in [deps.py](../backend/app/api/deps.py).
- **Frontend:** Stores the token in `localStorage` (`scholaralert_token`) and attaches it via Axios interceptor in [client.js](../frontend/src/api/client.js).

## Risk Assessment

- `localStorage` is readable by any JavaScript running in the same origin, so a successful **XSS** attack can exfiltrate the JWT until it expires (`JWT_ACCESS_TOKEN_EXPIRE_MINUTES`, default 60 min).
- Current mitigations already in place:
  - Strict React JSX auto-escaping (no `dangerouslySetInnerHTML`).
  - `safeExternalUrl()` blocks `javascript:` / `data:` links.
  - API responses set `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` and `X-Content-Type-Options: nosniff`.
  - Short token TTL (60 min) and server-side active-user lookup on every request.

## Why Migration Was Documented (Not Partially Patched)

In the planned deployment architecture (Frontend on Vercel, Backend on Render), the frontend and API live on **different origins**. Switching to `HttpOnly; Secure; SameSite` cookies cleanly requires coordinated changes to:
1. Auth endpoints (`Set-Cookie`, `POST /api/v1/auth/logout`, optional refresh token rotation).
2. CSRF protection (double-submit cookie token + `X-CSRF-Token` header + strict `Origin` check on mutating requests).
3. Cross-origin cookie attributes (`SameSite=None; Secure` for cross-site, or placing frontend and API behind a single domain reverse proxy to allow `SameSite=Lax`).
4. Frontend `withCredentials: true`, removing `localStorage` token checks in `AuthContext.jsx`, and updating all API test fixtures.

Introducing a partial cookie flow without full CSRF + single-origin TLS setup would break authentication in either local HTTP dev or cross-origin production.

## Recommended Future Migration Plan

1. **Prefer same-site hosting** (e.g., `app.domain.com` + `api.domain.com` or proxy `/api` through the frontend host) so `SameSite=Lax; HttpOnly; Secure` works reliably in all browsers without third-party cookie blocking.
2. Add `POST /api/v1/auth/logout` that clears the auth cookie and optionally records a token revocation jti.
3. On login/register, set:
   - `access_token` cookie: `HttpOnly=True`, `Secure=is_production`, `SameSite="lax"`, `path="/"`
   - `csrf_token` cookie: `HttpOnly=False`, `Secure=is_production`, `SameSite="lax"`
4. Add CSRF middleware verifying `X-CSRF-Token` header matches `csrf_token` cookie (constant-time compare) on `POST`/`PUT`/`PATCH`/`DELETE` when authenticated via cookie.
5. Update `frontend/src/api/client.js` to set `withCredentials: true`, attach `X-CSRF-Token`, and stop reading/writing `localStorage`.
6. Update `frontend/src/context/AuthContext.jsx` to always probe `GET /api/v1/auth/me` on boot instead of checking `localStorage`.
7. Add integration tests verifying cookie flags, missing-CSRF rejection (`403`), and logout clearing cookies.
