# Halden Trail Refund & Asset Bot

This repository implements a JSON‑RPC 1.0‑style bot that runs over **STDIO**.  It understands two RPC methods:

* `health` – returns `{ok:true}`.
* `deliver` – processes an event (`kind`) with a payload and a virtual timestamp.

The bot enforces the client‑specified policies:

* **Refunds** are auto‑replied (test mode).
* **Hardware purchases** over $300 trigger a human approval request and are **deferred**.
* A daily **overdue‑loan check** lists active loans and posts a summary to the configured approval channel.
* All mutating service calls (`helpdesk_*`, `assets_assign_loan`, `teamchat_*`) include an `idempotency_key` for exactly‑once semantics.

The implementation is deliberately lightweight – policy data is embedded in `bot.py` for the kata, but in production it would be loaded from a config file or database.

## Running
```bash
python -u bot.py
```
The process expects newline‑delimited JSON on **stdin** and writes JSON responses to **stdout**.
