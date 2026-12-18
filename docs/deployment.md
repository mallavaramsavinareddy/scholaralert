# ScholarAlert Deployment Guide

## Architecture Overview

Deploy ScholarAlert with four decoupled components so scheduled monitoring continues independently of student browser sessions and sleeping web dynos:

1. **Frontend (Vercel)** — React + Vite static SPA (`frontend/`).
2. **Backend API (Render Web Service / Railway / Fly.io)** — FastAPI REST server (`uvicorn app.main:app`).
3. **Database (Managed PostgreSQL)** — Supabase / Neon / Render PostgreSQL / RDS.
4. **Background Monitoring Worker (Persistent Worker Service)** — Separate container running `python -m app.worker` (APScheduler). Do **not** host this inside a serverless function or auto-sleeping dyno.
5. **Email Delivery (Brevo)** — Transactional REST API (`https://api.brevo.com/v3/smtp/email`) with a verified sender domain.

## Environment Variables Checklist

Set on **both** Backend API and Worker:
- `APP_ENV=production`
- `SECRET_KEY` (64+ random characters)
- `FIELD_ENCRYPTION_KEY` (valid Fernet key generated via `Fernet.generate_key()`)
- `DATABASE_URL` (`postgresql+psycopg://user:password@host:5432/dbname?sslmode=require`)
- `FRONTEND_URL` (e.g., `https://scholaralert.vercel.app`)
- `BACKEND_CORS_ORIGINS` (`https://scholaralert.vercel.app`)
- `BREVO_API_KEY` (from Brevo dashboard)
- `BREVO_SENDER_EMAIL` (must be verified in Brevo)
- `BREVO_SENDER_NAME=ScholarAlert`
- `MONITOR_INTERVAL_MINUTES=30`
- Optional: `DATA_GOV_IN_API_KEY` & `DATA_GOV_IN_SCHOLARSHIP_RESOURCE_ID`
- Initial admin seed: `SEED_ADMIN_EMAIL` & `SEED_ADMIN_PASSWORD` (remove password after initial creation if desired)

Set on **Frontend (Vercel)**:
- `VITE_API_BASE_URL=https://your-backend-host/api/v1` (never put API keys or secrets in `VITE_*` variables!)

## Database Migrations

Run on release before starting the server:
```bash
cd backend
alembic upgrade head
```

## Security Verification Before Launch

- Enforce HTTPS at edge (Vercel + Render TLS).
- Confirm `BREVO_API_KEY` is set and test a real verification email; verify `email_notifications.status = 'SENT'`.
- Confirm `robots.txt` policies for all enabled web-monitor sources.
- Confirm `.env` is excluded from Git and Docker images.
