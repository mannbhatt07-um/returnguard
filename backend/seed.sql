-- Optional: uncomment the line below if you need to reset and re-run seed.sql cleanly
-- TRUNCATE TABLE agent_audit_logs, return_requests, orders, users RESTART IDENTITY CASCADE;

-- 1. Users (3 customers: IDs 1-3, 2 fraud analysts: IDs 4-5)
INSERT INTO users (email, password_hash, role) VALUES
    ('aarav.sharma@example.com', 'dummy_hash_1', 'customer'),
    ('priya.patel@example.com', 'dummy_hash_2', 'customer'),
    ('rohan.verma@example.com', 'dummy_hash_3', 'customer'),
    ('analyst.meera@returnguard.dev', 'dummy_hash_4', 'fraud_analyst'),
    ('analyst.kabir@returnguard.dev', 'dummy_hash_5', 'fraud_analyst');

-- 2. Orders (mix of routine and high-risk purchases)
INSERT INTO orders (user_id, item_name, amount_inr, delivered_at, return_window_days) VALUES
    (1, 'Cotton Polo T-Shirt', 1299.00, NOW() - INTERVAL '3 days', 14),
    (1, 'Wireless Earbuds Pro', 8499.00, NOW() - INTERVAL '5 days', 14),
    (1, 'Mechanical Keyboard', 6200.00, NOW() - INTERVAL '19 days', 14),
    (2, 'Running Shoes', 3499.00, NOW() - INTERVAL '4 days', 14),
    (2, '4K Gaming Monitor', 24999.00, NOW() - INTERVAL '2 days', 7),
    (3, 'USB-C Hub Adapter', 1499.00, NOW() - INTERVAL '6 days', 14),
    (3, 'Noise Cancelling Headphones', 14999.00, NOW() - INTERVAL '21 days', 14),
    (3, 'Laptop Backpack', 2199.00, NOW() - INTERVAL '1 day', 14);

-- 3. Return Requests (covering auto_approved, needs_human_review, and rejected)
INSERT INTO return_requests (order_id, user_id, reason_text, risk_score, status, langgraph_thread_id) VALUES
    (1, 1, 'Size is slightly tight, requesting standard exchange/refund.', 12, 'auto_approved', NULL),
    (2, 1, 'Left earbud stopped charging after 2 days.', 68, 'needs_human_review', 'thread_ret_002'),
    (5, 2, 'Screen has dead pixels in the top corner.', 75, 'needs_human_review', 'thread_ret_005'),
    (7, 3, 'Changed my mind, want full refund even though box is opened.', 91, 'rejected', 'thread_ret_007');

-- 4. Agent Audit Logs (NULL reviewed_by = automated AI step; user ID 4/5 = human analyst)
INSERT INTO agent_audit_logs (
    return_request_id, reviewed_by, node_name, model_version, policy_version, decision, rationale, token_cost_usd
) VALUES
    (1, NULL, 'policy_eval_node', 'gemini-2.5-flash', 'v1.0', 'auto_approved',
     'Order under ₹5,000 cap and within 14-day return window.', 0.000180),
    (2, NULL, 'policy_eval_node', 'gemini-2.5-flash', 'v1.0', 'needs_human_review',
     'Item price (₹8,499) exceeds ₹5,000 auto-approval threshold; routed to HITL.', 0.000210),
    (3, NULL, 'policy_eval_node', 'gemini-2.5-flash', 'v1.0', 'needs_human_review',
     'High-value electronics claim (₹24,999); requires manual fraud analyst verification.', 0.000245),
    (4, NULL, 'policy_eval_node', 'gemini-2.5-flash', 'v1.0', 'needs_human_review',
     'Delivered 21 days ago (past 14-day window) and exceeds ₹5,000 cap.', 0.000230),
    (4, 4, 'human_approval_node', NULL, 'v1.0', 'rejected',
     'Analyst confirmed claim is 7 days past return window with opened packaging.', 0.000000);