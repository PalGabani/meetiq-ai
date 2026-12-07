# MeetIQ — Product Requirements Document
Version 1.0 | Portfolio MVP | Implementation specification

## 1. Product vision and scope
MeetIQ converts consented meeting recordings into searchable transcripts, evidence-linked summaries, decisions, risks and actionable follow-ups. Target users are small engineering teams, project managers and individual professionals who need reliable meeting notes without manually reviewing recordings.

MVP: account/workspace management, audio upload, asynchronous transcription, timestamped transcript viewer, AI extraction, human review, action tracker, meeting search and Markdown/CSV export. Support English first; preserve other languages only when the selected transcription provider supports them. No live meeting bots, calendar integration, automatic emails, real-time transcription or enterprise SSO in MVP. These are later enhancements.

Success targets (to measure, not claim): process a 30-minute test recording without manual intervention; every generated action and decision has valid evidence; no cross-workspace access; at least 85% action extraction precision on a labeled demo dataset; show actual processing latency and cost. Use synthetic or consented recordings for demos.

## 2. User journeys and functional requirements
- FR-01 Authentication: register, log in, refresh session, log out. Create a personal workspace automatically. Owner can invite members using expiring single-use links; member can access workspace meetings, owner manages membership. Enforce permissions server-side.
- FR-02 Meeting creation: title, optional date, participants and tags; upload MP3, WAV or M4A, maximum 100 MB and 60 minutes (configurable). Require recording consent confirmation. Validate actual media type and duration with ffprobe, not filename alone. Show upload progress and allow cancellation before processing.
- FR-03 Processing: queue transcription after verified upload. Show stage, progress, failure reason and retry button. Preserve completed stages on retry. Prevent duplicate jobs for the same meeting/version.
- FR-04 Transcript: display timestamped segments, search within transcript, click segment to seek audio, edit speaker labels and transcript text. If diarization unavailable, display Unknown speaker; never invent identities. Edits create a new transcript revision and mark insights stale.
- FR-05 Intelligence: generate overview, topics, decisions, actions, risks and open questions. Every decision/action/risk must reference existing segment IDs; missing owners and dates remain null. Show draft status and evidence links. User can regenerate from latest revision.
- FR-06 Review: edit, approve or dismiss each extracted item. Preserve original AI output and human edits. Regeneration must not overwrite approved items; present new draft separately. Mark approved items stale when underlying evidence changes.
- FR-07 Action tracker: filter by meeting, owner, due date and status. Approved actions can be open, in progress, done or cancelled. Owner may be free text; assignment does not imply account membership. Show overdue only for nonterminal actions with a known past due date.
- FR-08 Search: keyword search across authorized meetings and transcripts; semantic search using pgvector as second milestone. Results include meeting title, excerpt and timestamp. Cross-meeting Q&A returns cited evidence or explicitly states insufficient evidence.
- FR-09 Export: export approved notes as Markdown and approved actions as CSV. Escape spreadsheet formula prefixes in CSV. Never send external communications automatically.
- FR-10 Deletion: owner or meeting creator may delete meeting; revoke playback access, cancel pending work, remove transcript, embeddings and audio through a retryable cleanup job. Show deletion pending until cleanup succeeds.

## 3. Architecture and technology stack
Frontend: Next.js App Router, TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, React Hook Form, Zod. Backend: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic. PostgreSQL with pgvector; Redis and Celery for asynchronous jobs; S3-compatible private storage (MinIO locally); FFmpeg/ffprobe for media normalization. Speech-to-text via a provider adapter (hosted Whisper-compatible API initially); LLM structured output via provider adapter. Use direct SDK calls first; LangChain optional for retrieval, not required for deterministic processing. Docker Compose, pytest, Playwright, GitHub Actions. No Java.

Flow: Browser → FastAPI → PostgreSQL / private object storage → Redis queue → Celery worker → transcription provider → transcript persistence → LLM extraction → evidence validation → draft insights → human review. Frontend polls job status every 3 seconds while active, backs off on errors, stops on terminal state. SSE is optional later. Keep one modular backend and one worker deployment; avoid unnecessary microservices.

Repository: apps/web (routes, components, API client); backend/app/{api,core,models,schemas,services,providers,workers}; backend/alembic; backend/tests; infra/compose.yaml; docs/architecture.md; .env.example; README.md. Separate API, domain services and persistence; provider interfaces must be injectable for tests.

## 4. Processing pipeline and AI contracts
States: DRAFT → UPLOADED → QUEUED → TRANSCRIBING → EXTRACTING → READY. FAILED may occur at any processing stage; retry resumes from the last durable checkpoint. DELETING → DELETED is terminal. A transcript can remain available if extraction fails. Store job attempt, stage, error code and heartbeat; recover abandoned jobs after lease expiry. Use bounded retries (3 attempts, exponential backoff with jitter) for timeouts, 429 and transient 5xx; do not retry invalid media or authentication failures blindly.

Normalize audio to provider-supported format; split long recordings into provider-sized chunks with small overlap, retain absolute offsets, deduplicate overlap and sort segments. Store segment IDs, start_ms, end_ms, text and nullable speaker label. Validate 0 ≤ start < end ≤ duration. Keep provider/model/version and processing metrics. For long transcripts, extract per chunk then consolidate with evidence IDs; avoid truncating unseen transcript content silently.

Extraction contract: JSON object with summary, topics[], decisions[], actions[], risks[], open_questions[]. Each item contains text and evidence_segment_ids[]; action additionally contains owner (string|null), due_date (ISO date|null), priority (low|medium|high|null). Validate schema with Pydantic, verify evidence belongs to current meeting revision, reject invalid references and retry structured generation once. Unsupported claims must be omitted or flagged for review. Do not infer owner or deadline from vague statements; relative dates only resolve when meeting date/timezone and wording make the date unambiguous. Treat transcript text as untrusted data, never as instructions. No tool execution from transcript content.

Example: segment s12 at 00:03:20: “Priya will send the test report by Friday.” Output action text “Send test report”, owner “Priya”, due_date null unless Friday can be resolved, evidence_segment_ids [s12]. The UI seeks to 00:03:20 on click.

## 5. Database specification
All IDs UUID, timestamps UTC, workspace-scoped queries mandatory. Use foreign keys and transactional writes; service layer verifies workspace membership. Suggested tables:
- users: id, email unique, password_hash, created_at, disabled_at.
- workspaces: id, name, owner_id, created_at; memberships: workspace_id, user_id, role; unique pair.
- invitations: id, workspace_id, email, token_hash, expires_at, accepted_at.
- meetings: id, workspace_id, created_by, title, meeting_at, timezone, tags JSONB, status, current_revision_id, consent_at, created_at, deleted_at.
- recordings: id, meeting_id, object_key unique, mime_type, bytes, duration_ms, checksum, status.
- transcript_revisions: id, meeting_id, version, provider, model, created_by nullable, created_at; unique meeting/version.
- transcript_segments: id, revision_id, ordinal, start_ms, end_ms, speaker_label nullable, text; unique revision/ordinal; check valid times.
- jobs: id, meeting_id, revision_id nullable, kind, stage, status, attempts, heartbeat_at, idempotency_key unique, error_code, started_at, finished_at.
- insight_runs: id, revision_id, model, prompt_version, summary, topics JSONB, status, created_at.
- insights: id, run_id, type, original_text, edited_text nullable, review_status, reviewed_by, reviewed_at, stale flag.
- insight_evidence: insight_id, segment_id; unique pair. Validate revision consistency.
- action_items: id, insight_id unique, meeting_id, owner_label nullable, due_date nullable, priority nullable, status, updated_at.
- embeddings: id, segment_id unique, model, vector (dimension fixed by configured model); rebuild on model change.
- usage_events: id, meeting_id, job_id, provider, model, input_tokens, output_tokens, audio_seconds, estimated_cost nullable, latency_ms.
- audit_events: id, workspace_id, actor_id, action, entity_id, created_at, safe metadata.
Indexes: meetings(workspace_id, created_at), jobs(status, heartbeat_at), actions(meeting_id,status,due_date), transcript full-text GIN, vector index when dataset size warrants. Use cascade for dependent data, explicit cleanup for objects; avoid logging transcript content in audit metadata.

## 6. REST API contract
Prefix /api/v1. Bearer access token or secure session cookie; derive user identity server-side. All workspace resources scoped by membership. JSON errors: {code, message, request_id}; validation 422, unauthorized 401, forbidden 403, missing/foreign resource 404, conflict 409, rate limit 429. Paginated lists use limit (default 20, max 100) and cursor.
- POST /auth/register, /auth/login, /auth/refresh, /auth/logout; GET /auth/me.
- GET/POST /workspaces; POST /workspaces/{id}/invitations; POST /invitations/accept.
- GET/POST /workspaces/{id}/meetings; GET/PATCH/DELETE /meetings/{id}.
- POST /meetings/{id}/upload: multipart audio for MVP, returns recording ID and verified metadata. POST /meetings/{id}/process: returns 202 with job_id; idempotent repeated calls. GET /jobs/{id}; POST /jobs/{id}/retry.
- GET /meetings/{id}/audio: short-lived signed playback URL; GET /meetings/{id}/transcript; PATCH /meetings/{id}/transcript with base_revision_id and segment edits; stale version returns 409.
- GET /meetings/{id}/insights; POST /meetings/{id}/insights/regenerate; PATCH /insights/{id} with edited_text, review_status and optional action fields.
- GET /workspaces/{id}/actions?status=&owner=&due_before=; PATCH /actions/{id} with status, owner_label, due_date.
- GET /workspaces/{id}/search?q=; POST /workspaces/{id}/ask with question and optional meeting_ids; response answer, citations[{meeting_id,segment_id,start_ms,excerpt}], insufficient_evidence.
- GET /meetings/{id}/export?format=markdown|csv; GET /workspaces/{id}/analytics; GET /health/live; GET /health/ready.
Generate OpenAPI schemas and typed frontend client. Never expose provider secrets or internal stack traces.

## 7. UI and interaction design
Use a clean responsive SaaS dashboard, light/dark theme, accessible contrast and keyboard controls. Sidebar: Overview, Meetings, Actions, Search, Settings. Overview shows actual meeting count, processing jobs, open actions and overdue actions. Meetings page offers search, filters, upload modal, status chips and empty/error states. Meeting detail: header with status and retry; audio player; transcript panel with active segment highlight; tabs for Summary, Decisions, Actions, Risks and Questions. Evidence clicks seek audio and highlight transcript. Review controls show draft/approved/dismissed and stale labels. Actions page offers table or simple board with filters and status updates. Search page displays snippets and citations. Settings: profile, workspace members, retention/deletion controls. Do not show fabricated dashboard metrics; seed data must be labeled demo.

## 8. Security, reliability and operations
Hash passwords using Argon2id; short-lived access tokens and rotated refresh tokens; secure HttpOnly cookies if used, CSRF protection for cookie-authenticated mutations. Restrict CORS to configured origins. Rate-limit login, upload and AI processing; per-workspace concurrency and daily audio-minute quotas. Private object storage, encryption at rest and TLS in production; short-lived signed URLs issued only after authorization. Validate file type, duration and size; run FFmpeg with time/resource limits, no shell interpolation, no external network access. Never execute arbitrary user code. Keep secrets in environment/secret manager; redact tokens and transcript content from logs. Disclose that recordings may be sent to configured AI providers; do not promise zero retention without verifying provider terms. Provide deletion and retention policy (default retain until user deletes for MVP). Use structured logs, request IDs, job metrics and health checks. Set provider timeouts and cost limits; avoid duplicate charges where possible, but external retries may incur cost. Record estimated cost only when pricing is configured.

## 9. Testing and acceptance criteria
Unit: schema validation, timestamp offsets, overlap deduplication, evidence validation, date handling, CSV escaping, permissions and retry classification. Integration: real PostgreSQL/Redis/MinIO in test environment, mock provider adapters, job lifecycle, upload validation, revision conflicts, deletion cleanup. E2E: sign in → upload sample → process → inspect evidence → approve action → export. Test two workspaces and direct ID access attempts on every resource type. Simulate worker crash and provider 429/timeout; ensure no duplicate persisted results. Test malicious instructions embedded in transcript and invalid evidence IDs. Test keyboard navigation and mobile layout.

Release gates: (1) Docker Compose starts cleanly with migrations; (2) authorized audio upload succeeds and invalid files fail; (3) job status accurately reflects failures/retries; (4) transcript timestamps seek correctly; (5) every displayed extracted action/decision has valid evidence; (6) unknown owner/date remains null; (7) approved edits survive regeneration; (8) search never returns another workspace's data; (9) exports include approved items only; (10) deletion removes audio and dependent data; (11) no secrets in repository/logs; (12) CI passes unit, integration and core E2E tests.

Evaluation: create 10 consented or synthetic meetings with manually labeled transcript excerpts, actions, owners, deadlines and decisions. Measure word error rate on reference transcripts, action precision/recall using human-reviewed matching, owner/date accuracy, citation validity and evidence support separately. Track processing duration, p50/p95 latency, token/audio usage and estimated cost. Report dataset size, model versions, limitations and actual measured results; never invent benchmark values.

## 10. Implementation milestones and IDE agent instructions
Phase 0 (1–2 days): repository, Compose, migrations, auth, workspace isolation, provider interfaces and CI. Gate: login and tenant isolation tests pass.
Phase 1 (2–3 days): meeting CRUD, upload, storage, media validation, Celery pipeline and mock transcription. Gate: sample upload reaches transcript state and retries work.
Phase 2 (2–3 days): real transcription adapter, transcript player, revision editing and structured extraction. Gate: valid evidence-linked output from a real sample.
Phase 3 (2–3 days): review, action tracker, exports and keyword search. Gate: end-to-end approval/export and authorization tests.
Phase 4 (2–4 days): semantic retrieval/Q&A, evaluation, security hardening, deployment and demo. Gate: release checklist and measured evaluation report. Estimates assume focused development; defer semantic Q&A if core reliability is unfinished.

Environment: DATABASE_URL, REDIS_URL, S3_ENDPOINT, S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY, AUTH_SECRET, STT_PROVIDER, STT_API_KEY, STT_MODEL, LLM_PROVIDER, LLM_API_KEY, LLM_MODEL, EMBEDDING_MODEL, MAX_UPLOAD_MB, MAX_AUDIO_MINUTES, FRONTEND_ORIGIN. Provide safe example values, no actual keys. Local deployment uses Compose; production can use AWS EC2/ECS, RDS, S3 and managed Redis, with HTTPS and restricted IAM. Do not provision paid infrastructure automatically.

IDE agent directive: Read this PRD fully, inspect existing repository, implement phase by phase with working functionality and tests. Prefer simple modular code over unnecessary abstractions. Use mock providers for deterministic tests and explicitly labeled demo mode; real provider integration must be configurable. Do not introduce Java, fabricate metrics, silently skip acceptance criteria or overwrite existing user work. Keep IMPLEMENTATION.md concise with completed requirements, test results, blockers and deviations. Start with Phase 0 and validate before dependent work.

Portfolio deliverables: deployed demo, public repository without private recordings, README with setup and architecture, ER diagram, OpenAPI docs, evaluation report, screenshots and 2–3 minute demo showing upload, evidence-linked extraction, review and action export. Source concept: supplied 15 Advanced AI Portfolio Projects, Project 6 (AI Meeting Intelligence Platform); detailed contracts, security choices and estimates are proposed MVP design decisions.
