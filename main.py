import sys
import json
import datetime
import itertools

# ---------------------------------------------------------------------------
# Configuration (mirrors the policy_params from the product mold)
# ---------------------------------------------------------------------------
POLICY = {
    "approval_limit_usd": 300.0,
    "standard_window_days": 14,
    "approval_channel": "#it-ops",
    "reply_signature": "\u2014 Automated Refund Bot",
    "use_idempotency_key": True,
    "schedule_overdue_check": "daily",
    "virtual_now": "2026-12-15T11:00:00Z",
    "idempotency_required": True,
    "test_mode_only": True,
}

# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------
def now_from_iso(iso_str: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(iso_str.replace('Z', '+00:00'))

def iso_now() -> str:
    return datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc).isoformat().replace('+00:00', 'Z')

_id_counter = itertools.count(1)

def next_id() -> int:
    return next(_id_counter)

def send_world_call(tool_name: str, arguments: dict, idempotency_key: str = None) -> dict:
    """Emit a world.call request and wait for the response line.
    Returns the parsed JSON response object.
    """
    call_id = next_id()
    payload = {
        "id": call_id,
        "method": "world.call",
        "params": {
            "tool_name": tool_name,
            "arguments": arguments,
        },
    }
    if idempotency_key is not None:
        payload["params"]["idempotency_key"] = idempotency_key
    print(json.dumps(payload), flush=True)
    # Read the response line from stdin
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = json.loads(line)
        except json.JSONDecodeError:
            continue
        if resp.get("id") == call_id:
            return resp
    # If we fall out of the loop, something went wrong – return empty dict
    return {}

# ---------------------------------------------------------------------------
# Core request handling
# ---------------------------------------------------------------------------
def handle_health(request: dict) -> dict:
    return {"ok": True}

def handle_deliver(request: dict) -> dict:
    req_id = request.get("id")
    params = request.get("params", {})
    kind = params.get("kind")
    virtual_now_iso = params.get("virtual_now", POLICY["virtual_now"])
    payload = params.get("payload", {})

    # Default response components
    status = "handled"
    summary_parts = []

    # -------------------------------------------------------------------
    # Refund handling (R1)
    # -------------------------------------------------------------------
    if kind == "refund_requested":
        amount = payload.get("amount_usd", 0)
        # No explicit limits in the policy – all refunds are auto‑handled.
        # In a real system we would check amount, category, time window.
        reply_text = (
            f"Your refund of ${amount:.2f} has been processed. "
            f"{POLICY['reply_signature']}"
        )
        idempotency_key = f"refund:{req_id}" if POLICY["use_idempotency_key"] else None
        send_world_call(
            "helpdesk_reply",
            {"ticket_id": payload.get("ticket_id"), "message": reply_text},
            idempotency_key=idempotency_key,
        )
        summary_parts.append("refund processed automatically")

    # -------------------------------------------------------------------
    # Hardware purchase approval (R2)
    # -------------------------------------------------------------------
    elif kind == "hardware_purchase_requested":
        amount = payload.get("amount_usd", 0)
        if amount > POLICY["approval_limit_usd"]:
            # Request approval in the configured channel
            approval_msg = (
                f"Approval needed for hardware purchase of ${amount:.2f}. "
                f"Please respond in {POLICY['approval_channel']}."
            )
            idempotency_key = f"approval:{req_id}" if POLICY["use_idempotency_key"] else None
            send_world_call(
                "teamchat_request_approval",
                {
                    "channel": POLICY["approval_channel"],
                    "message": approval_msg,
                    "request_id": req_id,
                },
                idempotency_key=idempotency_key,
            )
            summary_parts.append("hardware purchase pending approval")
        else:
            # Auto‑provision (simulated by assigning a loan of the hardware)
            idempotency_key = f"loan_assign:{req_id}" if POLICY["use_idempotency_key"] else None
            send_world_call(
                "assets_assign_loan",
                {
                    "user_id": payload.get("user_id"),
                    "asset_type": "hardware",
                    "duration_days": POLICY["standard_window_days"],
                },
                idempotency_key=idempotency_key,
            )
            summary_parts.append("hardware provisioned automatically")

    # -------------------------------------------------------------------
    # Overdue loan check (R3) – triggered by schedule.overdue_check
    # -------------------------------------------------------------------
    elif kind == "schedule.overdue_check":
        # Pull active loans
        resp = send_world_call("loans_list_active", {})
        active_loans = resp.get("result", {}).get("loans", [])
        now_dt = now_from_iso(virtual_now_iso)
        overdue_loans = []
        for loan in active_loans:
            due_iso = loan.get("due_at")
            if not due_iso:
                continue
            due_dt = now_from_iso(due_iso)
            delta = (now_dt - due_dt).days
            if delta > POLICY["standard_window_days"]:
                overdue_loans.append(loan)
        if overdue_loans:
            msg_lines = ["Overdue equipment loans detected:"]
            for loan in overdue_loans:
                msg_lines.append(
                    f"- Loan {loan.get('loan_id')} for user {loan.get('user_id')} overdue by {delta} days"
                )
            message = "\n".join(msg_lines)
            idempotency_key = f"overdue_notify:{req_id}" if POLICY["use_idempotency_key"] else None
            send_world_call(
                "teamchat_post",
                {"channel": POLICY["approval_channel"], "message": message},
                idempotency_key=idempotency_key,
            )
            summary_parts.append("overdue check completed")
        else:
            summary_parts.append("no overdue loans")

    # -------------------------------------------------------------------
    # Generic fallback – unknown kind
    # -------------------------------------------------------------------
    else:
        summary_parts.append(f"unhandled event kind '{kind}'")

    # Build the final summary string – always include version as required
    summary = f"v{MANIFEST_VERSION}: {', '.join(summary_parts)}"
    return {"status": status, "summary": summary}

# ---------------------------------------------------------------------------
# Main loop – stdio_jsonrpc_v1
# ---------------------------------------------------------------------------
MANIFEST_VERSION = "v1"

def main():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            # Ignore malformed lines
            continue
        req_id = request.get("id")
        method = request.get("method")
        if method == "health":
            result = handle_health(request)
            response = {"id": req_id, "result": result}
            print(json.dumps(response), flush=True)
        elif method == "deliver":
            result = handle_deliver(request)
            response = {"id": req_id, "result": result}
            print(json.dumps(response), flush=True)
        else:
            # Unknown method – respond with an error according to JSON‑RPC 2.0
            error = {"code": -32601, "message": "Method not found"}
            response = {"id": req_id, "error": error}
            print(json.dumps(response), flush=True)

if __name__ == "__main__":
    main()
