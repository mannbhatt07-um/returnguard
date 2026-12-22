from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from auth import hash_password
from database import get_session
from main import app
from models import Order, User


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


def get_token_headers(client: TestClient, email: str, password: str = "pass123") -> dict:
    res = client.post("/auth/login", data={"username": email, "password": password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_register_and_duplicate_email_blocked(client: TestClient):
    payload = {"email": "newbuyer@test.com", "password": "pass123", "role": "customer"}
    first = client.post("/auth/register", json=payload)
    assert first.status_code == 201
    assert first.json()["email"] == "newbuyer@test.com"

    duplicate = client.post("/auth/register", json=payload)
    assert duplicate.status_code == 400
    assert duplicate.json()["detail"] == "Email already registered"


def test_login_invalid_password_returns_401(client: TestClient):
    client.post(
        "/auth/register",
        json={"email": "user@test.com", "password": "correctpassword", "role": "customer"},
    )
    res = client.post(
        "/auth/login",
        data={"username": "user@test.com", "password": "wrongpassword"},
    )
    assert res.status_code == 401


def test_customer_cannot_file_return_for_another_users_order(
    client: TestClient, session: Session
):
    owner = User(email="owner@test.com", password_hash=hash_password("pass123"), role="customer")
    attacker = User(email="attacker@test.com", password_hash=hash_password("pass123"), role="customer")
    session.add(owner)
    session.add(attacker)
    session.commit()
    session.refresh(owner)

    order = Order(
        user_id=owner.id,
        item_name="Mechanical Keyboard",
        amount_inr=Decimal("4500.00"),
        delivered_at=datetime.now(timezone.utc),
        return_window_days=14,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    attacker_headers = get_token_headers(client, "attacker@test.com")
    res = client.post(
        "/returns",
        headers=attacker_headers,
        json={"order_id": order.id, "reason_text": "Claiming someone else's order"},
    )
    assert res.status_code == 403
    assert "own orders" in res.json()["detail"]


def test_duplicate_return_blocked_and_analyst_can_view_audit_log(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("RETURNGUARD_ENABLE_LLM", "0")
    buyer = User(email="buyer@test.com", password_hash=hash_password("pass123"), role="customer")
    analyst = User(email="analyst@test.com", password_hash=hash_password("pass123"), role="analyst")
    session.add(buyer)
    session.add(analyst)
    session.commit()
    session.refresh(buyer)
    session.refresh(analyst)

    # Above INR 2500.00 so Day 10 triage keeps it "pending" for analyst review
    order = Order(
        user_id=buyer.id,
        item_name="USB-C Hub",
        amount_inr=Decimal("3500.00"),
        delivered_at=datetime.now(timezone.utc),
        return_window_days=14,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    buyer_headers = get_token_headers(client, "buyer@test.com")
    first_claim = client.post(
        "/returns",
        headers=buyer_headers,
        json={"order_id": order.id, "reason_text": "Port not working"},
    )
    assert first_claim.status_code == 201
    return_id = first_claim.json()["id"]

    duplicate_claim = client.post(
        "/returns",
        headers=buyer_headers,
        json={"order_id": order.id, "reason_text": "Submitting twice"},
    )
    assert duplicate_claim.status_code == 400

    analyst_headers = get_token_headers(client, "analyst@test.com")
    decision_res = client.patch(
        f"/returns/{return_id}/decision",
        headers=analyst_headers,
        json={"decision": "approved", "notes": "Confirmed defective batch"},
    )
    assert decision_res.status_code == 200

    audit_res = client.get(f"/returns/{return_id}/audit-logs", headers=analyst_headers)
    assert audit_res.status_code == 200
    logs = audit_res.json()
    analyst_logs = [log for log in logs if log["node_name"] == "human_approval_node"]
    assert len(analyst_logs) == 1
    assert analyst_logs[0]["reviewed_by"] == analyst.id
    assert analyst_logs[0]["decision"] == "approved"
    assert analyst_logs[0]["rationale"] == "Confirmed defective batch"