# GANTAV

Nepal-first AI-powered employment and talent marketplace.

## Monorepo Structure

- `backend/` — Django 5 + Django REST Framework + PostgreSQL + Celery + Redis + DRF Spectacular
- `frontend/` — Next.js App Router + React + TypeScript + Tailwind CSS
- `.agents/skills/` — Reusable GANTAV engineering skills
- `AGENTS.md` — Project-level engineering standards and approval-gate workflow
- `.github/workflows/ci.yml` — Automated CI checks for backend, frontend, and secret hygiene

## Local Development Setup

### 1. Start PostgreSQL and Redis

Using Docker:
```bash
docker compose up -d
```

Or using local Homebrew services on macOS:
```bash
brew services start postgresql@18
brew services start redis
```

### 2. Backend (Django)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
```

Start Celery worker (in a separate terminal):
```bash
cd backend
source .venv/bin/activate
celery -A config worker --loglevel=info
```

Key endpoints:
- Health (liveness): `http://localhost:8000/api/v1/health/live/`
- Health (readiness): `http://localhost:8000/api/v1/health/ready/`
- OpenAPI Schema: `http://localhost:8000/api/v1/schema/`
- Swagger UI: `http://localhost:8000/api/v1/docs/`

### 3. Frontend (Next.js)

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Frontend runs at `http://localhost:3000`.

