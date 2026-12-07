# MeetIQ

MeetIQ is an AI meeting intelligence MVP that turns consented recordings into timestamped transcripts, evidence-linked summaries, decisions, risks, open questions, and reviewable actions.

## Run locally

```powershell
docker compose -f infra/compose.yaml up --build
```

- Dashboard: http://localhost:3000
- API docs: http://localhost:8000/docs
- MinIO: http://localhost:9001

The Compose stack uses mock provider mode by default. Copy `.env.example` to `.env` and replace placeholders before enabling hosted transcription or LLM providers.

## Development

```powershell
cd apps/web
npm install
npm run dev

cd ../../backend
py -m pip install -r requirements.txt
py -m uvicorn app.api.main:app --reload --port 8000
```

API tests:

```powershell
cd backend
py -m pytest
```
