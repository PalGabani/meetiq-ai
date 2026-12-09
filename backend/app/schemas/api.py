from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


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


class TranscriptSegmentEdit(BaseModel):
    id: str
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    speaker_label: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def require_edit(self):
        if "text" not in self.model_fields_set and "speaker_label" not in self.model_fields_set:
            raise ValueError("Each segment edit must change text or speaker_label")
        if "text" in self.model_fields_set and (self.text is None or not self.text.strip()):
            raise ValueError("Transcript text cannot be blank")
        return self


class TranscriptUpdate(BaseModel):
    base_revision: int = Field(ge=1)
    edits: list[TranscriptSegmentEdit] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique_segment_ids(self):
        ids = [edit.id for edit in self.edits]
        if len(ids) != len(set(ids)):
            raise ValueError("A segment may only be edited once per request")
        return self
