import sqlite3

import psycopg
from fastapi.testclient import TestClient

import app.main as main


def request_payload():
    return {
        "claim_id": "API-1", "employee_id": "EMP-1", "employee_grade": "standard",
        "trip_purpose": "Business meeting", "travel_start": "2026-01-10",
        "travel_end": "2026-01-10", "vendor": "Cafe", "bill_date": "2026-01-10",
        "invoice_number": "INV-1", "amount": 100, "category": "meal",
        "bill_text": "VENDOR: Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\nAMOUNT: 100\nCATEGORY: meal",
    }


def test_postgres_database_error_returns_sanitized_503(monkeypatch):
    secret_message = "connection failed for postgresql://private-user:private-pass@host/db"

    def fail(_payload):
        raise psycopg.OperationalError(secret_message)

    monkeypatch.setattr(main, "evaluate_claim", fail)
    response = TestClient(main.app).post("/claims/check", json=request_payload())

    assert response.status_code == 503
    assert response.json() == {"detail": "PostgreSQL query failed"}
    assert "private-user" not in response.text and "private-pass" not in response.text
    assert "postgresql://" not in response.text


def test_sqlite_error_response_remains_unchanged(monkeypatch):
    def fail(_payload):
        raise sqlite3.OperationalError("no such table: claims")

    monkeypatch.setattr(main, "evaluate_claim", fail)
    response = TestClient(main.app).post("/claims/check", json=request_payload())

    assert response.status_code == 503
    assert response.json() == {"detail": "Dataset query failed: no such table: claims"}
