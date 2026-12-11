from datetime import datetime, timezone
from decimal import Decimal
from sqlmodel import Field, SQLModel

class User(SQLModel,table=True):
    __tablename__="users"
    id:int | None=Field(default=None,primary_key=True)
    email:str=Field(unique=True,index=True)
    password_hash:str
    role:str=Field(default="customer")

class Order(SQLModel,table=True):
    __tablename__="orders"
    id:int | None=Field(default=None,primary_key=True)
    user_id:int=Field(foreign_key="users.id")
    item_name:str
    amount_inr:Decimal
    delivered_at:datetime
    return_window_days:int=Field(default=14)

class ReturnRequest(SQLModel,table=True):
    __tablename__="return_requests"
    id:int | None=Field(default=None,primary_key=True)
    order_id:int=Field(foreign_key="orders.id")
    user_id:int=Field(foreign_key="users.id")
    reason_text:str
    risk_score:int=Field(default=0)
    status:str=Field(default="pending")
    langgraph_thread_id:str | None=Field(default=None)

class AgentAuditLog(SQLModel,table=True):
    __tablename__="agent_audit_logs"
    id:int | None=Field(default=None,primary_key=True)
    return_request_id:int=Field(foreign_key="return_requests.id")
    reviewed_by:int | None=Field(default=None,foreign_key="users.id")
    node_name:str
    model_version:str | None=Field(default=None)
    policy_version:str
    decision:str
    rationale:str
    token_cost_usd:Decimal=Field(default=Decimal("0.00000"))
    created_at:datetime=Field(default_factory=lambda: datetime.now(timezone.utc))

