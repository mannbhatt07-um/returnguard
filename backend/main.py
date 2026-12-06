from fastapi import FastAPI,HTTPException
from pydantic import BaseModel
from typing import Literal

app = FastAPI(title="ReturnGuard API")

mock_returns=[
    {
    "id":1,
    "user_id":1,
    "order_id":1,
    "reason_text":"Size is too fit,expecting standard refund",
    "risk_score":12,
    "status":"auto_approved",
    },
    {
        "id":2,
        "user_id":2,
        "order_id":1,
        "reason_text":"Left earbud stopped charging",
        "risk_score":68,
        "status":"needs_human_review",
    },
    {
        "id":3,
        "user_id":5,
        "order_id":2,
        "reason_text":"Screen has dead pixels in top left corner",
        "risk_score":95,
        "status":"needs_human_review",
    },
]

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
def list_returns(status:str | None=None , limit:int=10):
    results=mock_returns
    if status is not None:
        results={r for r in results if r["status"]==status}
        return results[:limit]

@app.get("/returns/{return_id}")
def get_return(return_id:int):
    for item in mock_returns:
        if item["id"]==return_id:
            return item
    raise HTTPException(status_code=404,detail="Return not found")

@app.post("/returns",status_code=201)
def create_return(payload:returncreate):
    new_return={
        "id":len(mock_returns)+1,
        "user_id":payload.user.id,
        "order_id":payload.order_id,
        "reason_text":payload.reason.text,
        "risk_score":0,
        "status":"pending"
    }
    mock_returns.append(new_return)
    return new_return

@app.patch("/returns/{return_id}/decision", response_model=returnresponse)
def decide_return(return_id: int, payload: AnalystDecision):
    for item in mock_returns:
        if item["id"] == return_id:
            # Guardrail: prevent overwriting an already finalized claim
            if item["status"] in ("approved", "rejected", "auto_approved"):
                raise HTTPException(
                    status_code=400,
                    detail=f"Claim is already finalized with status '{item['status']}'",
                )

            item["status"] = payload.decision
            return item

    raise HTTPException(status_code=404, detail="Return request not found")
