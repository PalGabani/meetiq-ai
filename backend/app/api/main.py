from datetime import date, datetime, timezone
from pathlib import Path
import hashlib
import tempfile
from uuid import uuid4

import jwt
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from kombu.exceptions import OperationalError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.models.entities import (
    ActionItem,
    Meeting,
    Membership,
    ProcessingJob,
    Recording,
    TranscriptRevision,
    TranscriptSegment,
    User,
    Workspace,
)
from app.schemas.api import (
    ActionUpdate,
    LoginRequest,
    MeetingCreate,
    MeetingResponse,
    RegisterRequest,
    TokenResponse,
    TranscriptUpdate,
    UserResponse,
    WorkspaceCreate,
)
from app.services.media import MediaToolUnavailable, MediaValidationError, detect_audio_mime, probe_audio
from app.services.storage import StorageUnavailable, delete_audio, playback_url, store_audio
from app.workers.processing import process_meeting_job

app = FastAPI(title="MeetIQ API", version="1.0.0", openapi_url="/api/v1/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
bearer = HTTPBearer(auto_error=False)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request.state.request_id = request.headers.get("X-Request-ID", str(uuid4()))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {}
    code = detail.get(
        "code",
        {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT"}.get(
            exc.status_code, "REQUEST_ERROR"
        ),
    )
    message = detail.get("message", str(exc.detail))
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": code,
            "message": message,
            "request_id": getattr(request.state, "request_id", str(uuid4())),
        },
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, _: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "code": "VALIDATION_ERROR",
            "message": "Request validation failed",
            "request_id": getattr(request.state, "request_id", str(uuid4())),
        },
    )


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        user_id = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"}) from exc
    user = db.get(User, user_id)
    if user is None or user.disabled_at is not None:
        raise HTTPException(401, "Invalid or disabled account", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_workspace(db: Session, workspace_id: str, user_id: str) -> tuple[Workspace, Membership]:
    result = db.execute(
        select(Workspace, Membership)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Workspace.id == workspace_id, Membership.user_id == user_id)
    ).first()
    if result is None:
        raise HTTPException(404, "Workspace not found")
    return result


@app.get("/api/v1/health/live")
def live():
    return {"status": "ok"}


@app.get("/api/v1/health/ready")
def ready(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ready", "database": "ok"}


@app.post("/api/v1/auth/register", response_model=TokenResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, name=payload.name, password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    workspace = Workspace(name=payload.workspace_name, owner_id=user.id)
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    db.commit()
    return TokenResponse(access_token=create_access_token(user.id))


@app.post("/api/v1/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or user.disabled_at is not None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    return TokenResponse(access_token=create_access_token(user.id))


@app.get("/api/v1/auth/me", response_model=UserResponse)
def me(user: User = Depends(current_user)):
    return user


@app.get("/api/v1/workspaces")
def list_workspaces(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id)
        .order_by(Workspace.created_at.desc())
    ).all()
    return {
        "items": [{"id": workspace.id, "name": workspace.name, "role": role} for workspace, role in rows],
        "next_cursor": None,
    }


@app.post("/api/v1/workspaces", status_code=201)
def create_workspace(
    payload: WorkspaceCreate, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    workspace = Workspace(name=payload.name, owner_id=user.id)
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    db.commit()
    return {"id": workspace.id, "name": workspace.name, "role": "owner"}


@app.get("/api/v1/workspaces/{workspace_id}/meetings")
def list_meetings(
    workspace_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_workspace(db, workspace_id, user.id)
    items = db.scalars(
        select(Meeting)
        .where(Meeting.workspace_id == workspace_id)
        .order_by(Meeting.created_at.desc())
        .limit(limit)
    ).all()
    return {"items": [MeetingResponse.model_validate(item).model_dump(mode="json") for item in items], "next_cursor": None}


@app.post("/api/v1/workspaces/{workspace_id}/meetings", response_model=MeetingResponse, status_code=201)
def create_meeting(
    workspace_id: str,
    payload: MeetingCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_workspace(db, workspace_id, user.id)
    meeting = Meeting(workspace_id=workspace_id, created_by=user.id, title=payload.title, meeting_at=payload.meeting_at)
    db.add(meeting)
    db.commit()
    db.refresh(meeting)
    return meeting


@app.get("/api/v1/meetings/{meeting_id}", response_model=MeetingResponse)
def meeting_detail(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    return meeting


@app.post("/api/v1/meetings/{meeting_id}/upload", status_code=201)
def upload_recording(
    meeting_id: str,
    file: UploadFile = File(...),
    consent_confirmed: bool = Form(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    if not consent_confirmed:
        raise HTTPException(400, "Confirm that you have consent to process this recording")
    if db.scalar(select(Recording).where(Recording.meeting_id == meeting.id)):
        raise HTTPException(409, "This meeting already has a recording")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    object_id = str(uuid4())
    digest = hashlib.sha256()
    size = 0
    with tempfile.TemporaryDirectory() as temp_dir:
        file_path = Path(temp_dir) / "recording"
        header = b""
        with file_path.open("wb") as target:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                if not header:
                    header = chunk[:32]
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(413, f"Recording exceeds the {settings.max_upload_mb} MB limit")
                digest.update(chunk)
                target.write(chunk)
        if size == 0:
            raise HTTPException(422, "Recording file is empty")
        try:
            mime_type = detect_audio_mime(header)
            duration_ms = probe_audio(file_path)
        except MediaValidationError as exc:
            raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
        except MediaToolUnavailable as exc:
            raise HTTPException(503, "Media verification is unavailable on this server") from exc

        extension = {"audio/mpeg": "mp3", "audio/wav": "wav", "audio/mp4": "m4a"}[mime_type]
        object_key = f"workspaces/{meeting.workspace_id}/meetings/{meeting.id}/{object_id}.{extension}"
        try:
            store_audio(object_key, file_path, mime_type)
        except StorageUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc

    recording = Recording(
        meeting_id=meeting.id,
        object_key=object_key,
        mime_type=mime_type,
        bytes=size,
        duration_ms=duration_ms,
        checksum=digest.hexdigest(),
    )
    db.add(recording)
    meeting.status = "UPLOADED"
    meeting.consent_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        try:
            delete_audio(object_key)
        except StorageUnavailable as cleanup_exc:
            raise HTTPException(503, "Upload conflicted and stored audio cleanup failed") from cleanup_exc
        raise HTTPException(409, "This meeting already has a recording") from exc
    except SQLAlchemyError:
        db.rollback()
        try:
            delete_audio(object_key)
        except StorageUnavailable as cleanup_exc:
            raise HTTPException(503, "Upload failed and stored audio cleanup failed") from cleanup_exc
        raise
    db.refresh(recording)
    return {
        "id": recording.id,
        "meeting_id": meeting.id,
        "mime_type": recording.mime_type,
        "bytes": recording.bytes,
        "duration_ms": recording.duration_ms,
        "status": recording.status,
    }


@app.post("/api/v1/meetings/{meeting_id}/process", status_code=202)
def start_processing(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    recording = db.scalar(select(Recording).where(Recording.meeting_id == meeting.id))
    if recording is None or meeting.consent_at is None:
        raise HTTPException(409, "A consented, verified recording is required before processing")

    idempotency_key = f"{meeting.id}:{recording.checksum}"
    existing = db.scalar(select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key))
    if existing is not None:
        if existing.status == "FAILED":
            raise HTTPException(409, "Processing failed; use the job retry endpoint")
        return {"job_id": existing.id, "status": existing.status, "stage": existing.stage}

    job = ProcessingJob(meeting_id=meeting.id, idempotency_key=idempotency_key)
    db.add(job)
    meeting.status = "QUEUED"
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key))
        if existing is None:
            raise
        return {"job_id": existing.id, "status": existing.status, "stage": existing.stage}
    db.refresh(job)
    try:
        process_meeting_job.delay(job.id)
    except OperationalError as exc:
        job.status = "FAILED"
        job.error_code = "QUEUE_UNAVAILABLE"
        job.finished_at = datetime.now(timezone.utc)
        meeting.status = "FAILED"
        db.commit()
        raise HTTPException(503, "Processing queue is unavailable; retry this job") from exc
    return {"job_id": job.id, "status": job.status, "stage": job.stage}


@app.get("/api/v1/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    meeting = db.get(Meeting, job.meeting_id)
    require_workspace(db, meeting.workspace_id, user.id)
    return {
        "id": job.id,
        "meeting_id": job.meeting_id,
        "status": job.status,
        "stage": job.stage,
        "attempts": job.attempts,
        "heartbeat_at": job.heartbeat_at,
        "error_code": job.error_code,
    }


@app.get("/api/v1/meetings/{meeting_id}/job")
def get_latest_meeting_job(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.meeting_id == meeting.id)
        .order_by(ProcessingJob.created_at.desc())
    )
    if job is None:
        raise HTTPException(404, "Processing job not found")
    return {
        "id": job.id,
        "meeting_id": job.meeting_id,
        "status": job.status,
        "stage": job.stage,
        "attempts": job.attempts,
        "heartbeat_at": job.heartbeat_at,
        "error_code": job.error_code,
    }


@app.post("/api/v1/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    meeting = db.get(Meeting, job.meeting_id)
    require_workspace(db, meeting.workspace_id, user.id)
    if job.status != "FAILED":
        raise HTTPException(409, "Only failed jobs can be retried")
    if job.attempts >= 3:
        raise HTTPException(409, "Maximum processing attempts reached")
    job.status = "QUEUED"
    job.error_code = None
    job.finished_at = None
    meeting.status = "QUEUED"
    db.commit()
    try:
        process_meeting_job.delay(job.id)
    except OperationalError as exc:
        job.status = "FAILED"
        job.error_code = "QUEUE_UNAVAILABLE"
        job.finished_at = datetime.now(timezone.utc)
        meeting.status = "FAILED"
        db.commit()
        raise HTTPException(503, "Processing queue is unavailable; retry this job") from exc
    return {"job_id": job.id, "status": job.status, "stage": job.stage}


@app.get("/api/v1/meetings/{meeting_id}/transcript")
def get_transcript(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    segments = db.scalars(
        select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id).order_by(TranscriptSegment.ordinal)
    ).all()
    return {
        "meeting_id": meeting.id,
        "status": meeting.status,
        "revision": meeting.current_transcript_revision or (1 if segments else 0),
        "segments": [
            {"id": s.id, "ordinal": s.ordinal, "start_ms": s.start_ms, "end_ms": s.end_ms, "speaker_label": s.speaker_label, "text": s.text}
            for s in segments
        ],
    }


@app.patch("/api/v1/meetings/{meeting_id}/transcript")
def update_transcript(
    meeting_id: str,
    payload: TranscriptUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    meeting = db.scalar(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    if meeting.status != "READY":
        raise HTTPException(409, "Transcript can only be edited after processing is ready")
    segments = db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting.id)
        .order_by(TranscriptSegment.ordinal)
    ).all()
    if not segments:
        raise HTTPException(409, "Transcript is not available for editing")

    current_revision = meeting.current_transcript_revision or 1
    if payload.base_revision != current_revision:
        raise HTTPException(409, "Transcript changed since it was loaded; reload before saving")
    revision = db.scalar(
        select(TranscriptRevision).where(
            TranscriptRevision.meeting_id == meeting.id,
            TranscriptRevision.version == current_revision,
        )
    )
    current_snapshot = [
        {
            "id": segment.id,
            "ordinal": segment.ordinal,
            "start_ms": segment.start_ms,
            "end_ms": segment.end_ms,
            "speaker_label": segment.speaker_label,
            "text": segment.text,
        }
        for segment in segments
    ]
    if revision is None:
        db.add(
            TranscriptRevision(
                meeting_id=meeting.id,
                version=current_revision,
                segments=current_snapshot,
            )
        )

    segments_by_id = {segment.id: segment for segment in segments}
    if any(edit.id not in segments_by_id for edit in payload.edits):
        raise HTTPException(404, "Transcript segment not found")
    for edit in payload.edits:
        segment = segments_by_id[edit.id]
        if "text" in edit.model_fields_set:
            segment.text = edit.text.strip()
        if "speaker_label" in edit.model_fields_set:
            segment.speaker_label = edit.speaker_label.strip() if edit.speaker_label else None

    next_revision = current_revision + 1
    meeting.current_transcript_revision = next_revision
    db.flush()
    db.add(
        TranscriptRevision(
            meeting_id=meeting.id,
            version=next_revision,
            edited_by=user.id,
            segments=[
                {
                    "id": segment.id,
                    "ordinal": segment.ordinal,
                    "start_ms": segment.start_ms,
                    "end_ms": segment.end_ms,
                    "speaker_label": segment.speaker_label,
                    "text": segment.text,
                }
                for segment in segments
            ],
        )
    )
    latest_job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.meeting_id == meeting.id, ProcessingJob.status == "SUCCEEDED")
        .order_by(ProcessingJob.finished_at.desc())
    )
    if latest_job is not None and latest_job.result_json is not None:
        latest_job.result_json = {**latest_job.result_json, "_stale": True}
    db.commit()
    return {"revision": next_revision}


@app.get("/api/v1/meetings/{meeting_id}/transcript/revisions")
def transcript_revisions(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    revisions = db.scalars(
        select(TranscriptRevision)
        .where(TranscriptRevision.meeting_id == meeting.id)
        .order_by(TranscriptRevision.version.desc())
    ).all()
    return {
        "items": [
            {
                "version": revision.version,
                "edited_by": revision.edited_by,
                "created_at": revision.created_at,
                "segments": revision.segments,
            }
            for revision in revisions
        ]
    }


@app.get("/api/v1/meetings/{meeting_id}/insights")
def get_insights(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.meeting_id == meeting.id, ProcessingJob.status == "SUCCEEDED")
        .order_by(ProcessingJob.finished_at.desc())
    )
    if job is None or job.result_json is None:
        raise HTTPException(409, "Insights are not available until processing succeeds")
    return {
        "status": "draft",
        "insights_stale": bool(job.result_json.get("_stale")),
        "provider": settings.llm_provider,
        **{key: value for key, value in job.result_json.items() if key != "_stale"},
    }


@app.get("/api/v1/meetings/{meeting_id}/audio")
def get_audio_url(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    require_workspace(db, meeting.workspace_id, user.id)
    recording = db.scalar(select(Recording).where(Recording.meeting_id == meeting.id))
    if recording is None or recording.status != "AVAILABLE":
        raise HTTPException(404, "Audio recording not found")
    try:
        url = playback_url(recording.object_key)
    except StorageUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"url": url, "expires_in": 300}


@app.delete("/api/v1/meetings/{meeting_id}")
def delete_meeting(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    _, membership = require_workspace(db, meeting.workspace_id, user.id)
    if membership.role != "owner" and meeting.created_by != user.id:
        raise HTTPException(403, "Only the meeting creator or workspace owner can delete it")
    recording = db.scalar(select(Recording).where(Recording.meeting_id == meeting.id))
    if recording is not None:
        try:
            delete_audio(recording.object_key)
        except StorageUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
    db.delete(meeting)
    db.commit()
    return JSONResponse(status_code=200, content={"status": "deleted"})


@app.get("/api/v1/workspaces/{workspace_id}/actions")
def list_actions(
    workspace_id: str,
    status: str | None = None,
    owner: str | None = None,
    due_before: date | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_workspace(db, workspace_id, user.id)
    query = select(ActionItem).join(Meeting).where(Meeting.workspace_id == workspace_id)
    if status:
        query = query.where(ActionItem.status == status)
    if owner:
        query = query.where(ActionItem.owner_label.ilike(f"%{owner}%"))
    if due_before:
        query = query.where(ActionItem.due_date <= due_before)
    items = db.scalars(query.order_by(ActionItem.due_date.asc())).all()
    return {"items": [{"id": a.id, "meeting_id": a.meeting_id, "text": a.text, "owner": a.owner_label, "due_date": a.due_date, "priority": a.priority, "status": a.status} for a in items], "next_cursor": None}


@app.patch("/api/v1/actions/{action_id}")
def update_action(action_id: str, payload: ActionUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    action = db.get(ActionItem, action_id)
    if action is None:
        raise HTTPException(404, "Action not found")
    meeting = db.get(Meeting, action.meeting_id)
    require_workspace(db, meeting.workspace_id, user.id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(action, key, value)
    db.commit()
    return {"id": action.id, "meeting_id": action.meeting_id, "text": action.text, "owner": action.owner_label, "due_date": action.due_date, "priority": action.priority, "status": action.status}


@app.get("/api/v1/workspaces/{workspace_id}/search")
def search(
    workspace_id: str,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_workspace(db, workspace_id, user.id)
    rows = db.execute(
        select(TranscriptSegment, Meeting)
        .join(Meeting, Meeting.id == TranscriptSegment.meeting_id)
        .where(Meeting.workspace_id == workspace_id, TranscriptSegment.text.ilike(f"%{q}%"))
        .limit(limit)
    ).all()
    return {
        "items": [
            {"meeting_id": meeting.id, "title": meeting.title, "excerpt": segment.text[:300], "segment_id": segment.id, "start_ms": segment.start_ms}
            for segment, meeting in rows
        ],
        "next_cursor": None,
    }
