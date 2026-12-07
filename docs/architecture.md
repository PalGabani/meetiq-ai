# MeetIQ Architecture

MeetIQ uses a modular monorepo: a Next.js dashboard, a FastAPI API, SQLAlchemy persistence, Celery workers, Redis, PostgreSQL with pgvector, and S3-compatible object storage. The browser communicates only with the API. Uploads require explicit consent, are type-checked from their file signatures, inspected by `ffprobe`, size/duration bounded, and stored in a private bucket. Playback URLs are short-lived and issued only after workspace authorization.

Processing is checkpointed as `DRAFT -> UPLOADED -> QUEUED -> TRANSCRIBING -> EXTRACTING -> READY`. Jobs are durable, idempotent per recording checksum, and retryable up to three attempts; a retry from extraction preserves the transcript checkpoint. The default mock providers return explicitly labeled demo output that does not represent recording contents.

Alembic owns the database schema. Provider adapters isolate transcription and structured extraction. Real providers are not implemented yet; configuring a non-mock provider fails the job explicitly rather than returning demo output as a real result. Transcript revisions, human review, complete deletion cleanup, and retry recovery after worker lease expiry remain future work.
