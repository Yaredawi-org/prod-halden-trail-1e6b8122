import sys, json, uuid, datetime

# Policy parameters (could be loaded from a file in a real deployment)
POLICY = {
    "amount_threshold": 300,
    "time_window_days": 30,
    "prohibited_items": ["gift_card", "custom_service"],
    "channels": ["helpdesk_reply", "helpdesk_note", "teamchat_post"],
    "approval_limit_usd": 300.0,
    "standard_window_days": 14,
    "reply_signature": "Policy-Version",
    "idempotency_required": True
}

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

def read_response():
    line = sys.stdin.readline()
    if not line:
        return None
    try:
        return json.loads(line.strip())
    except Exception:
        return None

def handle_health(req_id):
    send({"id": req_id, "result": {"ok": True}})

def handle_deliver(req_id, params):
    kind = params.get("kind")
    virtual_now = params.get("virtual_now")
    payload = params.get("payload", {})
    if kind == "refund_requested":
        status, summary = handle_refund(req_id, virtual_now, payload)
    elif kind == "schedule.overdue_check":
        status, summary = handle_overdue_check(req_id, virtual_now)
    else:
        status, summary = "handled", f"No action defined for kind '{kind}'"
    send({"id": req_id, "result": {"status": status, "summary": summary}})

def parse_iso(date_str):
    try:
        return datetime.datetime.fromisoformat(date_str)
    except Exception:
        # Fallback for Z suffix
        return datetime.datetime.strptime(date_str.rstrip('Z'), "%Y-%m-%dT%H:%M:%S")

def days_between(start_iso, end_iso):
    start = parse_iso(start_iso)
    end = parse_iso(end_iso)
    return (end - start).days

def emit_world_call(tool_name, arguments, idempotency_key):
    call_id = str(uuid.uuid4())
    send({"id": call_id, "method": "world.call", "params": {"tool_name": tool_name, "arguments": arguments, "idempotency_key": idempotency_key}})
    # Wait for the response line (the external harness will provide it)
    _ = read_response()
    return call_id

def handle_refund(req_id, virtual_now, payload):
    amount = payload.get("amount", 0)
    item_type = payload.get("item_type", "")
    transaction_date = payload.get("transaction_date")
    ticket_id = payload.get("ticket_id", "unknown")

    # Rule R1: amount threshold
    if amount > POLICY["amount_threshold"]:
        return "deferred", f"Amount ${amount} exceeds threshold; requires human approval."
    # Rule R3: prohibited items
    if item_type in POLICY["prohibited_items"]:
        return "deferred", f"Item type '{item_type}' is prohibited; requires manual review."
    # Rule R2: time window
    if transaction_date:
        days = days_between(transaction_date, virtual_now)
        if days > POLICY["time_window_days"]:
            return "deferred", f"Transaction is {days} days old, beyond allowed window."
    # Passed all checks – auto‑process
    message = f"Refund of ${amount} for ticket {ticket_id} approved automatically. [{POLICY['reply_signature']}]"
    for channel in POLICY["channels"]:
        args = {"ticket_id": ticket_id, "message": message}
        emit_world_call(channel, args, f"refund-{ticket_id}-{req_id}")
    return "handled", "Refund auto‑processed and notifications sent."

def handle_overdue_check(req_id, virtual_now):
    # Retrieve active loans
    call_id = emit_world_call("loans_list_active", {}, f"overdue-check-{req_id}")
    response = read_response()
    loans = []
    if response and isinstance(response.get("result"), dict):
        loans = response["result"].get("loans", [])
    alerts = []
    for loan in loans:
        start = loan.get("start_date")
        loan_id = loan.get("loan_id", "unknown")
        if not start:
            continue
        days = days_between(start, virtual_now)
        if days > POLICY["standard_window_days"]:
            alerts.append(f"Loan {loan_id} is overdue by {days - POLICY['standard_window_days']} days.")
    if alerts:
        alert_msg = "\n".join(alerts)
        emit_world_call("teamchat_post", {"channel": "#it-ops", "message": alert_msg}, f"overdue-alert-{req_id}")
        return "handled", f"{len(alerts)} overdue loans flagged and alert posted."
    return "handled", "No overdue loans detected."

def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params", {})
        if method == "health":
            handle_health(req_id)
        elif method == "deliver":
            handle_deliver(req_id, params)
        else:
            send({"id": req_id, "error": {"code": -32601, "message": "Method not found"}})

if __name__ == "__main__":
    main()
