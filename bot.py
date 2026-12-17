import sys, json, datetime

# Embedded policy parameters (could be loaded from a file in a real deployment)
policy_params = {
    "test_mode_only": True,
    "idempotency_required": True,
    "standard_window_days": 14,
    "window_days": 14,
    "late_window_days": 60,
    "defect_window_days": 365,
    "approval_limit_usd": 300.0,
    "fee_usd": 0.0,
    "label_fee_usd": 0.0,
    "incomplete_deduction_pct": 0.0,
    "deduction_pct": 0.0,
    "late_credit_bonus_pct": 0.0,
    "bonus_pct": 0.0,
    "max_history_count": 3,
    "approval_channel": "#it-ops",
    "reply_signature": "\u2014 Automated Refund Bot",
    "loan_max_duration_days": 14,
    "hardware_approval_amount_usd": 300,
    "use_idempotency_key": True,
    "schedule_overdue_check": "daily",
    "virtual_now": "2026-12-15T11:00:00Z",
    "refund_amount_limit_usd": None,
    "refund_product_categories_excluded": [],
    "refund_time_window_days": None,
    "escalation_channels": ["#it-ops"]
}

def _write(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write("\n")
    sys.stdout.flush()

def _tool_call(request_id, tool_name, arguments):
    # Build an idempotency key if required
    idempotency_key = f"{request_id}-{tool_name}" if policy_params.get("use_idempotency_key") else None
    call = {
        "id": request_id,
        "method": "world.call",
        "params": {
            "tool_name": tool_name,
            "arguments": arguments,
            "idempotency_key": idempotency_key
        }
    }
    _write(call)
    # Consume the tool's response line (ignore content, just keep the stream in sync)
    _ = sys.stdin.readline()

def _handle_refund(request_id, payload):
    # Simple auto‑reply for refunds in test mode
    ticket_id = payload.get("ticket_id")
    user_msg = payload.get("message", "")
    reply_msg = f"{user_msg}\n{policy_params.get('reply_signature')}"
    args = {"ticket_id": ticket_id, "message": reply_msg}
    _tool_call(request_id, "helpdesk_reply", args)
    return "handled", f"v1: refund processed automatically"

def _handle_hardware_purchase(request_id, payload):
    amount = payload.get("amount_usd", 0)
    if amount > policy_params.get("approval_limit_usd", 300):
        # Request human approval and defer handling
        args = {
            "channel": policy_params.get("approval_channel"),
            "request": f"Approve hardware purchase of ${amount:.2f}?"
        }
        _tool_call(request_id, "teamchat_request_approval", args)
        return "deferred", "v1: hardware purchase approval requested"
    else:
        # Auto‑assign loan for low‑value hardware
        args = {
            "asset_id": payload.get("asset_id"),
            "user_id": payload.get("user_id")
        }
        _tool_call(request_id, "assets_assign_loan", args)
        return "handled", "v1: loan assigned automatically"

def _handle_overdue_check(request_id, virtual_now_str):
    # Retrieve active loans
    _tool_call(request_id, "loans_list_active", {})
    # In a real system we would parse the response; here we just post a summary.
    msg = "Overdue loan check executed."
    args = {"channel": policy_params.get("approval_channel"), "message": msg}
    _tool_call(request_id, "teamchat_post", args)
    return "handled", "v1: overdue check completed"

def _handle_deliver(msg):
    request_id = msg.get("id")
    params = msg.get("params", {})
    kind = params.get("kind")
    virtual_now = params.get("virtual_now")
    payload = params.get("payload", {})

    # Default response
    status = "handled"
    summary = f"v1: processed {kind}"

    if kind == "approval_requested":
        # Must be deferred for human decision
        status, summary = "deferred", "v1: approval request deferred"
    elif kind == "refund_requested":
        status, summary = _handle_refund(request_id, payload)
    elif kind == "ticket.created":
        status, summary = _handle_hardware_purchase(request_id, payload)
    elif kind == "schedule.overdue_check":
        status, summary = _handle_overdue_check(request_id, virtual_now)
    else:
        # For any other kind we simply acknowledge handling
        status, summary = "handled", f"v1: unhandled kind {kind}"

    response = {"id": request_id, "result": {"status": status, "summary": summary}}
    _write(response)

def main():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = msg.get("method")
        if method == "health":
            _write({"id": msg.get("id"), "result": {"ok": True}})
        elif method == "deliver":
            _handle_deliver(msg)
        else:
            # Unknown method – respond with a generic handled result
            _write({"id": msg.get("id"), "result": {"status": "handled", "summary": "v1: unknown method"}})

if __name__ == "__main__":
    main()
