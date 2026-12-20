import pytest
import os
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_auth_login_success(monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "testreviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "secretPassword999")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "testreviewer@stroban.app",
            "password": "secretPassword999"
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["email"] == "testreviewer@stroban.app"
    assert data["role"] == "reviewer"
    assert "token" in data
    assert isinstance(data["token"], str)
    assert len(data["token"]) > 10


def test_auth_login_unauthorized_wrong_password(monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "testreviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "secretPassword999")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "testreviewer@stroban.app",
            "password": "wrongPassword"
        }
    )
    assert response.status_code == 401
    data = response.json()
    assert "detail" in data


def test_auth_login_unauthorized_wrong_email(monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "testreviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "secretPassword999")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "other@stroban.app",
            "password": "secretPassword999"
        }
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_auth_login_default_env(monkeypatch):
    # Jika env tidak disetel, pastikan default fallback ("reviewer@stroban.app" / "reviewer123") bekerja
    monkeypatch.delenv("DEMO_LOGIN_EMAIL", raising=False)
    monkeypatch.delenv("DEMO_LOGIN_PASSWORD", raising=False)

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "reviewer@stroban.app",
            "password": "reviewer123"
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["role"] == "reviewer"
