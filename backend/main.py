import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field as PydanticField
from sqlmodel import Session, select

_BACKEND_DIR = str(Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_analyst,
    verify_password,
)
from database import get_session
from models import AgentAuditLog, Order, ReturnRequest, User

app = FastAPI(title="ReturnGuard API")


class UserCreate(BaseModel):
    email: str
    password: str
    role: Literal["customer", "analyst"] = "customer"


class UserResponse(BaseModel):
    id: int
    email: str
    role: str


class Token(BaseModel):
    access_token: str
    token_type: str


class OrderCreate(BaseModel):
    item_name: str
    amount_inr: Decimal = PydanticField(gt=0)
    delivered_at: datetime | None = None
    return_window_days: int = PydanticField(default=14, ge=0)


class OrderResponse(BaseModel):
    id: int
    user_id: int
    item_name: str
    amount_inr: Decimal
    delivered_at: datetime
    return_window_days: int


class ReturnCreate(BaseModel):
    order_id: int
    reason_text: str


class ReturnResponse(BaseModel):
    id: int
    order_id: int
    user_id: int
    reason_text: str
    risk_score: int
    status: str
    langgraph_thread_id: str | None = None


class AnalystDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str | None = None


class AuditLogResponse(BaseModel):
    id: int
    return_request_id: int
    reviewed_by: int | None
    node_name: str
    model_version: str | None
    policy_version: str
    decision: str
    rationale: str
    token_cost_usd: Decimal
    created_at: datetime | None


@app.post("/auth/register", status_code=201, response_model=UserResponse)
def register_user(payload: UserCreate, session: Session = Depends(get_session)):
    existing = session.exec(select(User).where(User.email == payload.email)).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    new_user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    session.add(new_user)
    session.commit()
    session.refresh(new_user)
    return new_user


@app.post("/auth/login", response_model=Token)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: Session = Depends(get_session),
):
    user = session.exec(select(User).where(User.email == form_data.username)).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(data={"sub": str(user.id), "role": user.role})
    return {"access_token": access_token, "token_type": "bearer"}


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "returnguard"}


@app.get("/orders", response_model=list[OrderResponse])
def list_orders(
    limit: int = 20,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    statement = select(Order)
    if current_user.role != "analyst":
        statement = statement.where(Order.user_id == current_user.id)
    statement = statement.limit(limit)
    return session.exec(statement).all()


@app.post("/orders", status_code=201, response_model=OrderResponse)
def create_order(
    payload: OrderCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    new_order = Order(
        user_id=current_user.id,
        item_name=payload.item_name,
        amount_inr=payload.amount_inr,
        delivered_at=payload.delivered_at or datetime.now(timezone.utc),
        return_window_days=payload.return_window_days,
    )
    session.add(new_order)
    session.commit()
    session.refresh(new_order)
    return new_order


@app.get("/returns", response_model=list[ReturnResponse])
def list_returns(
    status: str | None = None,
    limit: int = 10,
    session: Session = Depends(get_session),
):
    statement = select(ReturnRequest)
    if status is not None:
        statement = statement.where(ReturnRequest.status == status)
    statement = statement.limit(limit)
    return session.exec(statement).all()


@app.get("/returns/{return_id}", response_model=ReturnResponse)
def get_return(return_id: int, session: Session = Depends(get_session)):
    item = session.get(ReturnRequest, return_id)
    if not item:
        raise HTTPException(status_code=404, detail="Return request not found")
    return item


@app.post("/returns", status_code=201, response_model=ReturnResponse)
def create_return(
    payload: ReturnCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    order = session.get(Order, payload.order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if current_user.role != "analyst" and order.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot create return for another user's order",
        )

    new_return = ReturnRequest(
        order_id=payload.order_id,
        user_id=current_user.id,
        reason_text=payload.reason_text,
        risk_score=0,
        status="pending",
    )
    session.add(new_return)
    session.commit()
    session.refresh(new_return)
    return new_return


@app.patch("/returns/{return_id}/decision", response_model=ReturnResponse)
def decide_return(
    return_id: int,
    payload: AnalystDecision,
    current_user: User = Depends(require_analyst),
    session: Session = Depends(get_session),
):
    item = session.get(ReturnRequest, return_id)
    if not item:
        raise HTTPException(status_code=404, detail="Return request not found")

    if item.status in ("approved", "rejected", "auto_approved"):
        raise HTTPException(
            status_code=400,
            detail=f"Claim is already finalized with status '{item.status}'",
        )

    item.status = payload.decision
    audit_entry = AgentAuditLog(
        return_request_id=item.id,
        reviewed_by=current_user.id,
        node_name="human_approval_node",
        model_version=None,
        policy_version="v1.0",
        decision=payload.decision,
        rationale=payload.notes or f"Manually {payload.decision} by {current_user.email}",
    )
    session.add(item)
    session.add(audit_entry)
    session.commit()
    session.refresh(item)
    return item


@app.get("/returns/{return_id}/audit-logs", response_model=list[AuditLogResponse])
def list_return_audit_logs(
    return_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    item = session.get(ReturnRequest, return_id)
    if not item:
        raise HTTPException(status_code=404, detail="Return request not found")

    if current_user.role != "analyst" and item.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view audit logs for this return request",
        )

    statement = (
        select(AgentAuditLog)
        .where(AgentAuditLog.return_request_id == return_id)
        .order_by(AgentAuditLog.id)
    )
    return session.exec(statement).all()
