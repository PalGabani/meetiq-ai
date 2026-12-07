import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.main import app
from app.core.database import Base, get_db


@pytest.fixture
def client():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    test_session = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(test_engine)
    test_engine.dispose()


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
