# MeetIQ

MeetIQ is an AI meeting intelligence MVP that turns consented recordings into timestamped transcripts, evidence-linked summaries, decisions, risks, open questions, and reviewable actions.

The dashboard is connected to the API for registration/sign-in, workspace data, meeting creation, consented upload with progress/cancellation, job polling/retry, transcript playback/search/editing with revision history, actions, and keyword search. Transcript edits are version checked and mark prior insights stale. Processing defaults to a clearly labeled mock provider and does not analyze uploaded audio. See [IMPLEMENTATION.md](./IMPLEMENTATION.md) for what remains.

## Run locally

```powershell
Copy-Item .env.example .env
docker compose -f infra/compose.yaml up --build
```

- Dashboard: http://localhost:3000
- API docs: http://localhost:8000/docs
- MinIO: http://localhost:9001

The Compose stack uses mock provider mode by default. Mock output is clearly marked and does not represent the uploaded audio. Copy `.env.example` to `.env`; a non-mock provider selection currently fails jobs explicitly because hosted adapters are not implemented.

For direct host development, edit `.env` so PostgreSQL, Redis, and MinIO endpoints use `localhost` rather than the Compose service names (`postgres`, `redis`, `minio`).

## Development

```powershell
cd apps/web
npm install
npm run dev

cd ../../backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload --port 8000
```

API tests:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```
