"""Print the limits each Attempt ran under, from a coding-agent Run Ledger.

Runs inside the Worker's container (piped to `python3 -`) or on the host
against a copied ledger (mode `rw`: SQLite must create the side files of a
copy that came without them). The operator contract does not carry the limits of a
finished Attempt, so this is the one private-state read of the report. It
opens a live database read-only and prints only the fields below: the effective
configuration also names credentials' variables and gateway addresses, which
have no place in a report.
"""

import ast
import importlib.util
import json
import pathlib
import sqlite3
import sys

PIN_FIELDS = (
    "pickup_used", "pickup_limit", "resume_used", "resume_limit",
    "relay_source_attempt", "pickup_source_attempt", "relay_rounds",
)
WORKER_FIELDS = (
    "command_timeout_seconds", "trusted_comment_max_chars",
    "trusted_comments_max_chars",
)
# Limits that no configuration sets: constants in coding-agent's source.
CODE_LIMITS = {
    "runtime/result_capping.py": ("DEFAULT_RESULT_CAP_LIMIT",),
    "runtime/graph/subagent.py": ("SUBAGENT_INSTRUCTIONS_MAX_CHARS",
                                  "SUBAGENT_REPORT_MAX_CHARS"),
    "runtime/graph/advisor.py": ("ADVISOR_QUESTION_MAX_CHARS",
                                 "ADVISOR_REPORT_MAX_CHARS"),
}


def number(node):
    """`4_000` or `32 * 1024`; None for anything else."""
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left, right = number(node.left), number(node.right)
        return left * right if left is not None and right is not None else None
    return None


def code_limits():
    """Read from the installed source without importing it. Empty where
    coding-agent is not installed (a ledger copied out to the host)."""
    spec = importlib.util.find_spec("coding_agent")
    if not spec or not spec.origin:
        return {}
    found = {}
    for path, names in CODE_LIMITS.items():
        try:
            source = (pathlib.Path(spec.origin).parent / path).read_text(encoding="utf-8")
            body = ast.parse(source).body
        except (OSError, SyntaxError):
            continue
        for node in body:
            targets = node.targets if isinstance(node, ast.Assign) else \
                [node.target] if isinstance(node, ast.AnnAssign) else []
            for target in targets:
                if getattr(target, "id", None) in names and number(node.value) is not None:
                    found[target.id] = number(node.value)
    return found


def model_of(pin, name=None):
    if not isinstance(pin, dict):
        return None
    return {
        "pin": name,
        "model": pin.get("model"),
        "effort": pin.get("effort"),
        "threshold_tokens": pin.get("context_threshold_tokens"),
        "max_rounds": pin.get("max_rounds"),
        "output_cap_tokens": pin.get("output_cap_tokens"),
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
    code = code_limits()
    out = []
    for row in db.execute(
        "select attempt_id, effective_configuration, created_at from attempts"
    ):
        config = json.loads(row["effective_configuration"])
        workflow = config.get("workflow") or {}
        worker = (config.get("file") or {}).get("worker") or {}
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
            "max_parallel_subagents": workflow.get("max_parallel_subagents"),
            "max_automatic_pickups":
                (workflow.get("round_handoff") or {}).get("max_automatic_pickups"),
            "max_resumes": (workflow.get("ci_resume") or {}).get("max_resumes"),
            "worker": {k: worker.get(k) for k in WORKER_FIELDS if worker.get(k) is not None},
            "code": code,
            "steps": {
                name: step_of(step)
                for name, step in (workflow.get("steps") or {}).items()
            },
        })
    json.dump({"attempts": out}, sys.stdout)


main(*sys.argv[1:])
