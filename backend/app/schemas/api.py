from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    workspace_name: str = Field(min_length=1, max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: str
    email: str
    name: str


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class MeetingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    meeting_at: datetime | None = None


class MeetingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workspace_id: str
    title: str
    meeting_at: datetime | None
    status: str
    created_at: datetime


class ActionUpdate(BaseModel):
    status: str | None = Field(default=None, pattern="^(open|in_progress|done|cancelled)$")
    owner_label: str | None = Field(default=None, max_length=120)
    due_date: date | None = None
