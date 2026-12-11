from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from auth import hash_password
from database import get_session
from main import app
from models import AgentAuditLog, Order, ReturnRequest, User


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


@pytest.fixture(name="seeded_data")
def seeded_data_fixture(session: Session):
    customer = User(
        email="customer@test.com",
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

    order = Order(
        user_id=customer.id,
        item_name="Wireless Headphones",
        amount_inr=Decimal("2499.00"),
        delivered_at=datetime.now(timezone.utc),
        return_window_days=14,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    return_req = ReturnRequest(
        order_id=order.id,
        user_id=customer.id,
        reason_text="Received wrong item color",
        risk_score=10,
        status="pending",
    )
    session.add(return_req)
    session.commit()
    session.refresh(return_req)

    return {
        "customer": customer,
        "analyst": analyst,
        "order_id": order.id,
        "return_request_id": return_req.id,
    }


def get_auth_headers(client: TestClient, email: str, password: str = "pass123") -> dict:
    response = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_check(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "returnguard"}


def test_unauthenticated_decision_returns_401(client: TestClient, seeded_data: dict):
    return_request_id = seeded_data["return_request_id"]
    response = client.patch(
        f"/returns/{return_request_id}/decision",
        json={"decision": "approved", "notes": "No token"},
    )
    assert response.status_code == 401


def test_customer_cannot_decide_return_returns_403(client: TestClient, seeded_data: dict):
    return_request_id = seeded_data["return_request_id"]
    headers = get_auth_headers(client, "customer@test.com")

    response = client.patch(
        f"/returns/{return_request_id}/decision",
        headers=headers,
        json={"decision": "approved", "notes": "Self-approval attempt"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Analyst privileges required"


def test_analyst_can_approve_return_and_creates_audit_log(
    client: TestClient, session: Session, seeded_data: dict
):
    return_request_id = seeded_data["return_request_id"]
    analyst = seeded_data["analyst"]
    headers = get_auth_headers(client, "analyst@test.com")

    response = client.patch(
        f"/returns/{return_request_id}/decision",
        headers=headers,
        json={"decision": "approved", "notes": "Verified photo evidence"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"

    audit_logs = session.exec(
        select(AgentAuditLog).where(AgentAuditLog.return_request_id == return_request_id)
    ).all()
    assert len(audit_logs) == 1
    assert audit_logs[0].reviewed_by == analyst.id
    assert audit_logs[0].node_name == "human_approval_node"
    assert audit_logs[0].policy_version == "v1.0"
    assert audit_logs[0].decision == "approved"
    assert audit_logs[0].rationale == "Verified photo evidence"

    logs_resp = client.get(f"/returns/{return_request_id}/audit-logs", headers=headers)
    assert logs_resp.status_code == 200
    logs_json = logs_resp.json()
    assert len(logs_json) == 1
    assert logs_json[0]["decision"] == "approved"
    assert logs_json[0]["rationale"] == "Verified photo evidence"


def test_duplicate_decision_returns_400(client: TestClient, seeded_data: dict):
    return_request_id = seeded_data["return_request_id"]
    headers = get_auth_headers(client, "analyst@test.com")

    first = client.patch(
        f"/returns/{return_request_id}/decision",
        headers=headers,
        json={"decision": "rejected", "notes": "Outside return window"},
    )
    assert first.status_code == 200

    second = client.patch(
        f"/returns/{return_request_id}/decision",
        headers=headers,
        json={"decision": "approved", "notes": "Second attempt"},
    )
    assert second.status_code == 400
    assert "already finalized" in second.json()["detail"]


def test_customer_can_create_order_and_return(client: TestClient, seeded_data: dict):
    headers = get_auth_headers(client, "customer@test.com")

    order_resp = client.post(
        "/orders",
        headers=headers,
        json={"item_name": "Mechanical Keyboard", "amount_inr": "4999.00"},
    )
    assert order_resp.status_code == 201
    order_id = order_resp.json()["id"]

    orders_resp = client.get("/orders", headers=headers)
    assert orders_resp.status_code == 200
    assert len(orders_resp.json()) == 2

    ret_resp = client.post(
        "/returns",
        headers=headers,
        json={"order_id": order_id, "reason_text": "Keys sticking"},
    )
    assert ret_resp.status_code == 201
    assert ret_resp.json()["status"] == "pending"
    assert ret_resp.json()["order_id"] == order_id