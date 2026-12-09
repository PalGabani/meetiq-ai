import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.main as api_main
import app.workers.processing as processing
from app.api.main import app
from app.core.database import Base, get_db
from app.workers.processing import run_processing


@pytest.fixture
def test_session_factory():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    test_session = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    yield test_session
    Base.metadata.drop_all(test_engine)
    test_engine.dispose()


@pytest.fixture
def client(test_session_factory):
    def override_get_db():
        db = test_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def register(client: TestClient, email: str):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "a-very-safe-password",
            "name": "Test User",
            "workspace_name": "Test Workspace",
        },
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def test_health_and_authentication_required(client: TestClient):
    assert client.get("/api/v1/health/live").json() == {"status": "ok"}
    response = client.get("/api/v1/workspaces")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"
    assert response.headers["x-request-id"]


def test_register_login_and_tenant_isolation(client: TestClient):
    token_a = register(client, "alice@example.org")
    token_b = register(client, "bob@example.org")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    workspace_a = client.get("/api/v1/workspaces", headers=headers_a).json()["items"][0]
    meeting = client.post(
        f"/api/v1/workspaces/{workspace_a['id']}/meetings",
        headers=headers_a,
        json={"title": "Private meeting"},
    )
    assert meeting.status_code == 201
    assert client.get(f"/api/v1/meetings/{meeting.json()['id']}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/workspaces/{workspace_a['id']}/meetings", headers=headers_b).status_code == 404
    cross_tenant_upload = client.post(
        f"/api/v1/meetings/{meeting.json()['id']}/upload",
        headers=headers_b,
        data={"consent_confirmed": "true"},
        files={"file": ("meeting.wav", b"RIFF\x00\x00\x00\x00WAVE", "audio/wav")},
    )
    assert cross_tenant_upload.status_code == 404

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.org", "password": "a-very-safe-password"},
    )
    assert login.status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers_a).json()["email"] == "alice@example.org"


def test_duplicate_registration_and_invalid_password(client: TestClient):
    register(client, "alice@example.org")
    duplicate = client.post(
        "/api/v1/auth/register",
        json={
            "email": "alice@example.org",
            "password": "a-very-safe-password",
            "name": "Another",
            "workspace_name": "Workspace",
        },
    )
    assert duplicate.status_code == 409
    denied = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.org", "password": "incorrect-password"},
    )
    assert denied.status_code == 401


def create_meeting(client: TestClient, token: str):
    headers = {"Authorization": f"Bearer {token}"}
    workspace = client.get("/api/v1/workspaces", headers=headers).json()["items"][0]
    meeting = client.post(
        f"/api/v1/workspaces/{workspace['id']}/meetings",
        headers=headers,
        json={"title": "Upload test"},
    )
    assert meeting.status_code == 201
    return meeting.json()


def test_upload_requires_consent_and_real_audio_signature(client: TestClient, monkeypatch):
    token = register(client, "alice@example.org")
    meeting = create_meeting(client, token)
    headers = {"Authorization": f"Bearer {token}"}
    wav_header = b"RIFF\x00\x00\x00\x00WAVE"
    monkeypatch.setattr(api_main, "probe_audio", lambda _: 10_000)
    monkeypatch.setattr(api_main, "store_audio", lambda *args: None)

    no_consent = client.post(
        f"/api/v1/meetings/{meeting['id']}/upload",
        headers=headers,
        data={"consent_confirmed": "false"},
        files={"file": ("meeting.wav", wav_header, "audio/wav")},
    )
    assert no_consent.status_code == 400

    spoofed = client.post(
        f"/api/v1/meetings/{meeting['id']}/upload",
        headers=headers,
        data={"consent_confirmed": "true"},
        files={"file": ("meeting.wav", b"not actually audio", "audio/wav")},
    )
    assert spoofed.status_code == 422

    accepted = client.post(
        f"/api/v1/meetings/{meeting['id']}/upload",
        headers=headers,
        data={"consent_confirmed": "true"},
        files={"file": ("wrong-extension.bin", wav_header, "application/octet-stream")},
    )
    assert accepted.status_code == 201
    assert accepted.json()["mime_type"] == "audio/wav"
    assert accepted.json()["duration_ms"] == 10_000


def test_upload_enforces_configured_file_size(client: TestClient, monkeypatch):
    token = register(client, "large@example.org")
    meeting = create_meeting(client, token)
    monkeypatch.setattr(api_main.settings, "max_upload_mb", 1)
    monkeypatch.setattr(api_main, "probe_audio", lambda _: pytest.fail("oversized file must not be probed"))
    response = client.post(
        f"/api/v1/meetings/{meeting['id']}/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={"consent_confirmed": "true"},
        files={"file": ("large.wav", b"x" * (1024 * 1024 + 1), "audio/wav")},
    )
    assert response.status_code == 413


def test_processing_is_idempotent_and_returns_explicit_mock_transcript(
    client: TestClient, test_session_factory, monkeypatch
):
    token = register(client, "process@example.org")
    meeting = create_meeting(client, token)
    headers = {"Authorization": f"Bearer {token}"}
    wav_header = b"RIFF\x00\x00\x00\x00WAVE"
    monkeypatch.setattr(api_main, "probe_audio", lambda _: 12_000)
    monkeypatch.setattr(api_main, "store_audio", lambda *args: None)
    queued_ids = []
    monkeypatch.setattr(api_main.process_meeting_job, "delay", lambda job_id: queued_ids.append(job_id))

    upload = client.post(
        f"/api/v1/meetings/{meeting['id']}/upload",
        headers=headers,
        data={"consent_confirmed": "true"},
        files={"file": ("meeting.wav", wav_header, "audio/wav")},
    )
    assert upload.status_code == 201
    response = client.post(f"/api/v1/meetings/{meeting['id']}/process", headers=headers)
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    repeated = client.post(f"/api/v1/meetings/{meeting['id']}/process", headers=headers)
    assert repeated.json()["job_id"] == job_id
    assert queued_ids == [job_id]

    monkeypatch.setattr(api_main.settings, "llm_provider", "unconfigured")
    run_processing(job_id, test_session_factory)
    failed = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
    assert failed["status"] == "FAILED"
    assert failed["stage"] == "EXTRACTING"

    monkeypatch.setattr(api_main.settings, "llm_provider", "mock")
    retried = client.post(f"/api/v1/jobs/{job_id}/retry", headers=headers)
    assert retried.status_code == 202
    run_processing(job_id, test_session_factory)
    job = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert job.json()["status"] == "SUCCEEDED"
    assert job.json()["attempts"] == 2
    assert queued_ids == [job_id, job_id]
    other_token = register(client, "other@example.org")
    assert client.get(f"/api/v1/jobs/{job_id}", headers={"Authorization": f"Bearer {other_token}"}).status_code == 404
    transcript = client.get(f"/api/v1/meetings/{meeting['id']}/transcript", headers=headers).json()
    assert len(transcript["segments"]) == 1
    assert "not derived from the uploaded audio" in transcript["segments"][0]["text"]
    segment = transcript["segments"][0]
    edited = client.patch(
        f"/api/v1/meetings/{meeting['id']}/transcript",
        headers=headers,
        json={
            "base_revision": transcript["revision"],
            "edits": [{"id": segment["id"], "text": "Corrected transcript", "speaker_label": "Priya"}],
        },
    )
    assert edited.status_code == 200
    assert edited.json()["revision"] == 2
    stale_edit = client.patch(
        f"/api/v1/meetings/{meeting['id']}/transcript",
        headers=headers,
        json={"base_revision": 1, "edits": [{"id": segment["id"], "text": "Conflicting edit"}]},
    )
    assert stale_edit.status_code == 409
    current_transcript = client.get(f"/api/v1/meetings/{meeting['id']}/transcript", headers=headers).json()
    assert current_transcript["revision"] == 2
    assert current_transcript["segments"][0]["text"] == "Corrected transcript"
    assert current_transcript["segments"][0]["speaker_label"] == "Priya"
    revisions = client.get(f"/api/v1/meetings/{meeting['id']}/transcript/revisions", headers=headers).json()
    assert [revision["version"] for revision in revisions["items"]] == [2, 1]
    assert revisions["items"][1]["segments"][0]["text"] == segment["text"]
    insights = client.get(f"/api/v1/meetings/{meeting['id']}/insights", headers=headers).json()
    assert insights["actions"] == []
    assert insights["decisions"] == []
    assert insights["insights_stale"] is True
    other_headers = {"Authorization": f"Bearer {other_token}"}
    assert client.patch(
        f"/api/v1/meetings/{meeting['id']}/transcript",
        headers=other_headers,
        json={"base_revision": 2, "edits": [{"id": segment["id"], "text": "Unauthorized"}]},
    ).status_code == 404
    assert client.get(
        f"/api/v1/meetings/{meeting['id']}/transcript/revisions", headers=other_headers
    ).status_code == 404


def test_processing_rejects_evidence_ids_outside_the_meeting(
    client: TestClient, test_session_factory, monkeypatch
):
    token = register(client, "evidence@example.org")
    meeting = create_meeting(client, token)
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setattr(api_main, "probe_audio", lambda _: 10_000)
    monkeypatch.setattr(api_main, "store_audio", lambda *args: None)
    monkeypatch.setattr(api_main.process_meeting_job, "delay", lambda _: None)
    monkeypatch.setattr(
        processing,
        "extract_mock",
        lambda: {
            "summary": "Unsupported claim",
            "topics": [],
            "decisions": [{"text": "Claim", "evidence_segment_ids": ["another-meeting-segment"]}],
            "actions": [],
            "risks": [],
            "open_questions": [],
        },
    )
    client.post(
        f"/api/v1/meetings/{meeting['id']}/upload",
        headers=headers,
        data={"consent_confirmed": "true"},
        files={"file": ("meeting.wav", b"RIFF\x00\x00\x00\x00WAVE", "audio/wav")},
    )
    job = client.post(f"/api/v1/meetings/{meeting['id']}/process", headers=headers).json()

    run_processing(job["job_id"], test_session_factory)

    result = client.get(f"/api/v1/jobs/{job['job_id']}", headers=headers).json()
    assert result["status"] == "FAILED"
    assert result["error_code"] == "INVALID_EVIDENCE"
