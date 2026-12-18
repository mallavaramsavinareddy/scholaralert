# ScholarAlert

> **Don't search for scholarships. Let scholarships find you.**

A proactive, modular, security-first scholarship opportunity intelligence system built with **FastAPI**, **PostgreSQL (Docker Compose)**, **APScheduler**, **Brevo**, and **React + Vite + Tailwind CSS**.

## Key Principles

- **Honest Source Integration:** No fabricated APIs, no simulated live government data. See [docs/source-investigation.md](docs/source-investigation.md).
- **Provenance Labeling:** Every scholarship record clearly displays `retrieval_method` and `verification_status` (`LIVE_OFFICIAL`, `VERIFIED_IMPORT`, `PENDING_REVIEW`, `TEST_FIXTURE`, `REJECTED`).
- **Honest Email Delivery:** Uses **Brevo** REST API when `BREVO_API_KEY` is configured (`status=SENT`). Otherwise logs in `DRY_RUN` mode (`status=DRY_RUN`) and never pretends an email was delivered.
- **Security by Design:** Argon2id password hashing, JWT authentication, RBAC, Fernet encryption for annual family income, email verification required before alerts, consent tracking, one-click unsubscribe, account deletion, and zero collection of Aadhaar/bank/portal credentials.

## Quick Start (Local Development with Docker Compose)

1. Copy environment template:
   ```powershell
   Copy-Item .env.example .env
   ```
   Set strong values for `SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, and `POSTGRES_PASSWORD`. Optionally add `BREVO_API_KEY` and `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`.

2. Start PostgreSQL + Backend + Background Worker:
   ```powershell
   docker compose up --build
   ```
   - Backend API & Swagger Docs: `http://localhost:8000/docs`
   - Optional local dev inbox (Mailpit): `docker compose --profile dev-mail up` (`http://localhost:8025`)

3. Start Frontend:
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```
   - Web App: `http://localhost:5173`

## Running Backend Tests

Unit & integration tests run against an isolated in-memory SQLite database so you can verify everything without modifying PostgreSQL:

```powershell
cd backend
python -m pip install -r requirements.txt
pytest -v
```

## Documentation

- [Official Scholarship Source Investigation](docs/source-investigation.md)
- [Deployment Guide](docs/deployment.md)
