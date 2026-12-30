"""Print the limits each Attempt ran under, from a coding-agent Run Ledger.

Runs inside the Worker's container (piped to `python3 -`) or on the host
against a copied ledger (mode `rw`: SQLite must create the side files of a
copy that came without them). The operator contract does not carry the limits of a
finished Attempt, so this is the one private-state read of the report. It
opens a live database read-only and prints only the fields below: the effective
configuration also names credentials' variables and gateway addresses, which
have no place in a report.
"""

import json
import sqlite3
import sys

PIN_FIELDS = (
    "pickup_used", "pickup_limit", "resume_used", "resume_limit",
    "relay_source_attempt", "pickup_source_attempt", "relay_rounds",
)


def model_of(pin, name=None):
    if not isinstance(pin, dict):
        return None
    return {
        "pin": name,
        "model": pin.get("model"),
        "effort": pin.get("effort"),
        "threshold_tokens": pin.get("context_threshold_tokens"),
        "max_rounds": pin.get("max_rounds"),
    }


def step_of(step):
    agent = step.get("agent") or {}
    return {
        "kind": "agent" if step.get("agent") else "operation",
        "operation": step.get("operation"),
        "limits": step.get("limits") or {},
        "max_executions": step.get("max_executions"),
        "context_thresholds": step.get("context_thresholds"),
        "reserved": bool(step.get("reserved")),
        "advisor": bool(agent.get("advisor")),
    }


def main(path, mode="ro"):
    db = sqlite3.connect("file:{}?mode={}".format(path, mode), uri=True)
    db.row_factory = sqlite3.Row
    pins = {}
    try:
        for row in db.execute("select * from attempt_pins"):
            pins[row["attempt_id"]] = dict(row)
    except sqlite3.Error:
        pass
    out = []
    for row in db.execute(
        "select attempt_id, effective_configuration, created_at from attempts"
    ):
        config = json.loads(row["effective_configuration"])
        workflow = config.get("workflow") or {}
        pin = pins.get(row["attempt_id"], {})
        out.append({
            "attempt_id": row["attempt_id"],
            "created_at": row["created_at"],
            "title": pin.get("title"),
            "pin": {k: pin.get(k) for k in PIN_FIELDS if pin.get(k) is not None},
            "model": model_of(config.get("pinned_model"), workflow.get("model")),
            "advisor_models": [
                model_of(pin, name)
                for name, pin in (config.get("advisor_pins") or {}).items()
            ],
            "input_type": (workflow.get("input") or {}).get("type"),
            "ceiling": workflow.get("ceiling") or {},
            "steps": {
                name: step_of(step)
                for name, step in (workflow.get("steps") or {}).items()
            },
        })
    json.dump({"attempts": out}, sys.stdout)


main(*sys.argv[1:])
