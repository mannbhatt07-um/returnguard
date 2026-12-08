from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlmodel import Session, select

from auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_analyst,
    verify_password,
)
from database import get_session
from models import Order, ReturnRequest, User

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


class AnalystDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str | None = None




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
    session.add(item)
    session.commit()
    session.refresh(item)
    return item