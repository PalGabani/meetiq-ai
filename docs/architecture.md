# MeetIQ Architecture

MeetIQ uses a modular monorepo: a Next.js dashboard, a FastAPI API, SQLAlchemy persistence, Celery workers, Redis, PostgreSQL with pgvector, and S3-compatible object storage. The browser communicates only with the API. Uploads go to private object storage after server-side metadata validation.

Processing is checkpointed as `DRAFT -> UPLOADED -> QUEUED -> TRANSCRIBING -> EXTRACTING -> READY`. Failed stages retain completed work and can retry through the same job. Transcript revisions are immutable; editing creates a new revision and marks insights stale.

Provider adapters isolate transcription and structured extraction. Mock adapters make local demos deterministic. Real providers are enabled through environment variables and must implement evidence validation and retry rules before publishing insights.
