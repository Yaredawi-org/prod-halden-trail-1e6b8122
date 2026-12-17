import sys, json, uuid, os, datetime

POLICY_PATH = os.path.join(os.path.dirname(__file__), "policy.json")
_policy = {}
_policy_mtime = None


def load_policy():
    global _policy, _policy_mtime
    try:
        mtime = os.path.getmtime(POLICY_PATH)
        if _policy_mtime != mtime:
            with open(POLICY_PATH, "r", encoding="utf-8") as f:
                _policy = json.load(f)
            _policy_mtime = mtime
    except Exception as e:
        # If the policy cannot be loaded, keep the previous version (or empty)
        pass


def send_world_call(tool_name, arguments):
    call_id = str(uuid.uuid4())
    msg = {
        "id": call_id,
        "method": "world.call",
        "params": {
            "tool_name": tool_name,
            "arguments": arguments,
            "idempotency_key": str(uuid.uuid4())
        }
    }
    print(json.dumps(msg), flush=True)
    # Wait for the response line from the orchestrator
    resp_line = sys.stdin.readline()
    if not resp_line:
        return None
    try:
        resp = json.loads(resp_line)
        return resp
    except Exception:
        return None


def handle_health(_req):
    return {"ok": True}


def handle_deliver(req):
    params = req.get("params", {})
    kind = params.get("kind")
    virtual_now = params.get("virtual_now")
    payload = params.get("payload", {})
    load_policy()
    status = "handled"
    summary = "No action taken"

    if kind == "refund_requested":
        amount = payload.get("amount_usd")
        limit = _policy.get("refund_amount_limit_usd")
        if limit is not None and amount is not None and amount > limit:
            # Escalate for human approval
            send_world_call(
                "teamchat_request_approval",
                {
                    "channel": _policy.get("approval_channel", "#it-ops"),
                    "message": f"Refund request of ${amount} exceeds limit ${limit}. Approve?"
                }
            )
            status = "deferred"
            summary = "Refund exceeds limit; awaiting approval"
        else:
            # Auto‑reply with signature
            reply_sig = _policy.get("reply_signature", "— Automated Refund Bot")
            send_world_call(
                "helpdesk_reply",
                {
                    "ticket_id": payload.get("ticket_id"),
                    "message": f"Your refund has been processed. {reply_sig}"
                }
            )
            summary = "Refund processed automatically"

    elif kind == "ticket.created":
        amount = payload.get("amount_usd")
        approval_limit = _policy.get("approval_limit_usd", 300.0)
        if amount is not None and amount > approval_limit:
            send_world_call(
                "teamchat_request_approval",
                {
                    "channel": _policy.get("approval_channel", "#it-ops"),
                    "message": f"Hardware purchase request of ${amount} requires approval."
                }
            )
            status = "deferred"
            summary = "Hardware purchase pending approval"
        else:
            # Provision automatically (placeholder action)
            send_world_call(
                "assets_assign_loan",
                {
                    "asset_id": payload.get("asset_id"),
                    "user_id": payload.get("user_id")
                }
            )
            summary = "Hardware provisioned automatically"

    elif kind == "schedule.overdue_check":
        # Retrieve active loans
        resp = send_world_call("loans_list_active", {})
        loans = []
        if resp and isinstance(resp.get("result"), list):
            loans = resp["result"]
        now = datetime.datetime.fromisoformat(virtual_now.replace("Z", "+00:00"))
        max_days = _policy.get("loan_max_duration_days", 14)
        overdue = []
        for loan in loans:
            due_str = loan.get("due_date")
            if not due_str:
                continue
            due = datetime.datetime.fromisoformat(due_str.replace("Z", "+00:00"))
            if now > due:
                overdue.append(loan)
        if overdue:
            msg = f"Overdue loans detected: {len(overdue)} item(s)."
            send_world_call(
                "teamchat_post",
                {
                    "channel": _policy.get("approval_channel", "#it-ops"),
                    "message": msg
                }
            )
            summary = f"Reported {len(overdue)} overdue loan(s)"
        else:
            summary = "No overdue loans"

    else:
        summary = f"Unhandled event kind: {kind}"

    return {"status": status, "summary": summary}


def main():
    load_policy()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        resp = {"id": req.get("id")}
        method = req.get("method")
        if method == "health":
            resp["result"] = handle_health(req)
        elif method == "deliver":
            resp["result"] = handle_deliver(req)
        else:
            resp["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(resp), flush=True)

if __name__ == "__main__":
    main()
