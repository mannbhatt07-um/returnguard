from fastapi import Depends,FastAPI,HTTPException
from pydantic import BaseModel
from typing import Literal
from sqlmodel import Session,select

from database import get_session
from models import ReturnRequest

app = FastAPI(title="ReturnGuard API")



class returncreate(BaseModel):
    user_id:int
    order_id:int
    reason_text:str

class returnresponse(BaseModel):
    id:int
    order_id:int
    user_id:int
    reason_text:str
    risk_score:int
    status:str


class AnalystDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None=None

@app.get("/health")
def health_check():
    return {"status":"ok","service":"ReturnGuard"}

@app.get("/returns")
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


@app.get("/returns/{return_id}")
def get_return(return_id: int, session: Session = Depends(get_session)):
    item = session.get(ReturnRequest, return_id)
    if not item:
        raise HTTPException(status_code=404, detail="Return request not found")
    return item

@app.post("/returns",status_code=201,response_model=returnresponse)
def create_return(payload:returncreate,session:Session=Depends(get_session)):
    new_return=ReturnRequest(
        user_id=payload.user_id,
        order_id=payload.order_id,
        reason_text=payload.reason_text,
        risk_score=0,
        status="pending"
    )
    session.add(new_return)
    session.commit()
    session.refresh(new_return)
    return new_return
    
@app.patch("/returns/{return_id}/decision", response_model=returnresponse)
def decide_return(
    return_id: int,
    payload: AnalystDecision,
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
    

