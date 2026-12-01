CREATE TABLE users (
    id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role VARCHAR(20) NOT NULL CHECK(role IN ('customer','fraud_analyst')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE orders(
    id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    item_name VARCHAR(255) NOT NULL,
    amount_inr NUMERIC(10,2) NOT NULL CHECK(amount_inr>0),
    delivered_at TIMESTAMPTZ NOT NULL,
    return_window_days INT NOT NULL DEFAULT 14 CHECK (return_window_days >=0)
);

CREATE TABLE return_requests(
    id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id INT NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
    user_id INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    reason_text TEXT NOT NULL,
    risk_score INT NOT NULL DEFAULT 0 CHECK (risk_score BETWEEN 0 AND 100),
    status VARCHAR(30) NOT NULL DEFAULT 'pending' CHECK(
        status IN ('pending','auto_approved','needs_human_review','approved','rejected')
    ),
    langgraph_thread_id VARCHAR(100) UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE agent_audit_logs(
    id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    return_request_id INT NOT NULL REFERENCES return_requests(id) ON DELETE RESTRICT,
    reviewed_by INT REFERENCES users(id) ON DELETE SET NULL,
    node_name VARCHAR(100) NOT NULL,
    model_version VARCHAR(100),
    policy_version VARCHAR(50) NOT NULL,
    decision VARCHAR(50) NOT NULL,
    rationale TExT NOT NULL,
    token_cost_usd NUMERIC(10,6) NOT NULL DEFAULT 0.000000 CHECK (token_cost_usD>=0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);