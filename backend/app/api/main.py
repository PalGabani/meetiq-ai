from contextlib import asynccontextmanager
from uuid import uuid4
from datetime import date

import jwt
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import Base, engine, get_db
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.models.entities import ActionItem, Meeting, Membership, TranscriptSegment, User, Workspace
from app.schemas.api import (
    ActionUpdate,
    LoginRequest,
    MeetingCreate,
    MeetingResponse,
    RegisterRequest,
    TokenResponse,
    UserResponse,
    WorkspaceCreate,
)

@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="MeetIQ API", version="1.0.0", openapi_url="/api/v1/openapi.json", lifespan=lifespan)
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
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT"}.get(
                exc.status_code, "REQUEST_ERROR"
            ),
            "message": str(exc.detail),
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


@app.delete("/api/v1/meetings/{meeting_id}", status_code=202)
def delete_meeting(meeting_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "Meeting not found")
    _, membership = require_workspace(db, meeting.workspace_id, user.id)
    if membership.role != "owner" and meeting.created_by != user.id:
        raise HTTPException(403, "Only the meeting creator or workspace owner can delete it")
    db.delete(meeting)
    db.commit()
    return {"status": "deleted"}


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
