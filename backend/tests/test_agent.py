from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from auth import hash_password
from database import get_session
from main import app
from models import AgentAuditLog, Order, User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def get_session_override():
        return session

    app.dependency_overrides[get_session] = get_session_override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def get_auth_headers(client: TestClient, email: str, password: str = "pass123") -> dict:
    resp = client.post("/auth/login", data={"username": email, "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _seed_users(session: Session) -> tuple[User, User]:
    customer = User(
        email="buyer@test.com",
        password_hash=hash_password("pass123"),
        role="customer",
    )
    analyst = User(
        email="analyst@test.com",
        password_hash=hash_password("pass123"),
        role="analyst",
    )
    session.add(customer)
    session.add(analyst)
    session.commit()
    session.refresh(customer)
    session.refresh(analyst)
    return customer, analyst


def test_low_value_in_window_return_is_auto_approved_and_logged(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("RETURNGUARD_ENABLE_LLM", "0")
    customer, _ = _seed_users(session)

    order = Order(
        user_id=customer.id,
        item_name="Cotton T-Shirt",
        amount_inr=Decimal("999.00"),
        delivered_at=datetime.now(timezone.utc) - timedelta(days=2),
        return_window_days=14,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    headers = get_auth_headers(client, "buyer@test.com")
    resp = client.post(
        "/returns",
        headers=headers,
        json={"order_id": order.id, "reason_text": "Wrong size delivered"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "auto_approved"
    assert body["risk_score"] == 10

    logs = session.exec(
        select(AgentAuditLog).where(AgentAuditLog.return_request_id == body["id"])
    ).all()
    assert len(logs) == 1
    assert logs[0].reviewed_by is None
    assert logs[0].node_name == "policy_eval_node"
    assert logs[0].policy_version == "v1.0"
    assert logs[0].decision == "auto_approved"


def test_expired_window_return_is_rejected_by_deterministic_gate(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("RETURNGUARD_ENABLE_LLM", "0")
    customer, _ = _seed_users(session)

    order = Order(
        user_id=customer.id,
        item_name="Desk Lamp",
        amount_inr=Decimal("1200.00"),
        delivered_at=datetime.now(timezone.utc) - timedelta(days=20),
        return_window_days=14,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    headers = get_auth_headers(client, "buyer@test.com")
    resp = client.post(
        "/returns",
        headers=headers,
        json={"order_id": order.id, "reason_text": "Changed my mind"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "rejected"
    assert body["risk_score"] == 90

    logs = session.exec(
        select(AgentAuditLog).where(AgentAuditLog.return_request_id == body["id"])
    ).all()
    assert len(logs) == 1
    assert logs[0].reviewed_by is None
    assert logs[0].decision == "rejected"
    assert "exceeding" in logs[0].rationale


def test_flagged_claim_escalates_then_records_analyst_followup(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("RETURNGUARD_ENABLE_LLM", "0")
    customer, analyst = _seed_users(session)

    order = Order(
        user_id=customer.id,
        item_name="Bluetooth Speaker",
        amount_inr=Decimal("1499.00"),
        delivered_at=datetime.now(timezone.utc) - timedelta(days=1),
        return_window_days=14,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    buyer_headers = get_auth_headers(client, "buyer@test.com")
    create_resp = client.post(
        "/returns",
        headers=buyer_headers,
        json={"order_id": order.id, "reason_text": "Received an empty box"},
    )
    assert create_resp.status_code == 201
    return_request_id = create_resp.json()["id"]
    assert create_resp.json()["status"] == "pending"
    assert create_resp.json()["risk_score"] == 55

    analyst_headers = get_auth_headers(client, "analyst@test.com")
    decide_resp = client.patch(
        f"/returns/{return_request_id}/decision",
        headers=analyst_headers,
        json={"decision": "approved", "notes": "Weight scan confirmed missing unit"},
    )
    assert decide_resp.status_code == 200

    audit_resp = client.get(
        f"/returns/{return_request_id}/audit-logs",
        headers=analyst_headers,
    )
    assert audit_resp.status_code == 200
    trail = audit_resp.json()
    assert len(trail) == 2
    assert trail[0]["reviewed_by"] is None
    assert trail[0]["node_name"] == "policy_eval_node"
    assert trail[1]["reviewed_by"] == analyst.id
    assert trail[1]["node_name"] == "human_approval_node"