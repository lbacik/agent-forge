"""Turn one Attempt Archive (plus its limits) into a flat metrics record.

Pure functions over files on disk: no Docker, no network. A value that the
archive does not carry is None, never 0, so the renderer can say "no data".
"""

import collections
import datetime as dt
import json
import pathlib
import re

STEP_ENDED = re.compile(r"step ended (.+)#(\d+): (.+)")
REFUSED = re.compile(r"refused entry to (.+): (.+)")
NO_REPORT = re.compile(r"no-report \(([\w-]+)\)")
RELAY_ROUNDS = re.compile(r"([\w-]+)\.([\w-]+)=(\d+)/(\d+)")
STEP_OPENED = re.compile(r"step opened (.+)#(\d+)")
TOKEN_FIELDS = (
    "input_tokens", "output_tokens", "cache_read_tokens",
    "effective_tokens", "tokens", "cost_usd", "model_calls",
)
DIMENSIONS = ("cost_usd", "effective_tokens", "tool_calls", "wall_clock_minutes")


def parse_time(value):
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def seconds(start, end):
    return (end - start).total_seconds() if start and end else None


def read_jsonl(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def union_seconds(intervals):
    """Length of the union: parallel Sub-agents must not count twice."""
    total, current_end = 0.0, None
    for start, end in sorted(intervals):
        if current_end is None or start > current_end:
            total += (end - start).total_seconds()
            current_end = end
        elif end > current_end:
            total += (end - current_end).total_seconds()
            current_end = end
    return total


def most_at_once(intervals):
    """The largest number of intervals open at one moment."""
    edges = sorted([(start, 1) for start, _end in intervals]
                   + [(end, -1) for _start, end in intervals])
    peak = current = 0
    for _at, change in edges:
        current += change
        peak = max(peak, current)
    return peak


def read_steps(events):
    opened, steps = {}, []
    for event in events:
        text = event.get("text", "")
        match = STEP_OPENED.match(text)
        if event["event"] == "native.step_opened" and match:
            key = (match[1], int(match[2]))
            opened[key] = parse_time(event["at"])
            continue
        match = STEP_ENDED.match(text)
        if event["event"] == "native.step_ended" and match:
            key = (match[1], int(match[2]))
            start, end = opened.pop(key, None), parse_time(event["at"])
            steps.append({
                "step": key[0], "n": key[1], "result": match[3],
                "seconds": seconds(start, end),
            })
    for (name, number), _start in opened.items():
        steps.append({"step": name, "n": number, "result": None, "seconds": None})
    return steps


def read_transcript(records):
    """Model wait, context peaks and tool use, from request/response pairs."""
    pending, intervals = {}, []
    peaks = collections.Counter()
    tools = collections.Counter()
    delegated = {}
    spans, answers = {}, collections.Counter()
    for record in records:
        conversation = record.get("conversation", "")
        at = parse_time(record.get("at"))
        if at and conversation.startswith("subagent:"):
            spans[conversation] = (spans.get(conversation, (at,))[0], at)
        if record.get("kind") == "request":
            pending[conversation] = at
            continue
        if record.get("kind") != "response":
            continue
        start = pending.pop(conversation, None)
        if start and at:
            intervals.append((start, at))
        message = record.get("message") or {}
        usage = message.get("usage") or {}
        pin = "advisor" if conversation.startswith("advisor:") else "main"
        answers[pin] = max(answers[pin], usage.get("output_tokens") or 0)
        if conversation.startswith("step/"):
            step = conversation.split("/")[1]
            peaks[step] = max(peaks[step], usage.get("input_tokens") or 0)
        elif conversation.startswith(("subagent:", "advisor:")):
            # One response is one round: this is what `max-rounds` counts.
            entry = delegated.setdefault(conversation, {"rounds": 0})
            entry["rounds"] += 1
            entry["reported"] = any(
                call.get("name") in ("report_subagent", "report_advice")
                for call in message.get("tool_calls") or [])
        for call in message.get("tool_calls") or []:
            tools[call.get("name", "?")] += 1
    return {
        "model_seconds": union_seconds(intervals) if intervals else None,
        "context_peaks": dict(peaks),
        "tools": dict(tools.most_common()),
        "delegated": delegated,
        "longest_answers": dict(answers),
        "parallel_subagents": most_at_once(spans.values()),
        "subagents": sum(c.startswith("subagent:") for c in delegated),
        "advisors": sum(c.startswith("advisor:") for c in delegated),
    }


def read_facts(root):
    facts = {}
    for path in root.glob("*.facts.json"):
        name, number = path.name[: -len(".facts.json")].rsplit(".", 1)
        with open(path, encoding="utf-8") as handle:
            facts[(name, int(number))] = json.load(handle)
    return facts


def metered_tool_calls(spend):
    # `tool_calls` counts only the calls of the step's own report; the meter
    # is what the limits are enforced on, and older releases lack it.
    value = spend.get("tool_calls_meter")
    return value if value is not None else spend.get("tool_calls")


def sum_usage(facts):
    totals, by_step, delegated = {}, {}, {"cost_usd": 0.0, "effective_tokens": 0}
    split_known = True
    for (name, _number), fact in facts.items():
        spend = fact.get("spend")
        if not isinstance(spend, dict):
            continue
        step = by_step.setdefault(name, {})
        values = {k: spend.get(k) for k in TOKEN_FIELDS}
        values["tool_calls"] = metered_tool_calls(spend)
        for key, value in values.items():
            if value is None:
                continue
            totals[key] = totals.get(key, 0) + value
            step[key] = step.get(key, 0) + value
        cell = (spend.get("by_origin") or {}).get("subagent")
        if cell is None:
            split_known = False
            continue
        delegated["effective_tokens"] += cell.get("effective_tokens") or 0
        delegated["cost_usd"] += sum(
            cell.get(k) or 0 for k in (
                "cost_input_usd", "cost_output_usd",
                "cost_cache_read_usd", "cost_cache_write_usd",
            )
        )
    if not totals:
        return None, {}, None
    return totals, by_step, delegated if split_known else None


def read_validation(facts):
    runs = []
    for (name, number), fact in sorted(facts.items(), key=lambda kv: kv[0][1]):
        commands = fact.get("commands")
        if name not in ("validate", "check") or not isinstance(commands, list):
            continue
        runs.append({
            "step": name, "n": number,
            "passed": all(c.get("exit_code") == 0 for c in commands),
            "tests": sum(c.get("executed") or 0 for c in commands),
            "failed_commands": [c.get("name") for c in commands if c.get("exit_code") != 0],
            "failing_tests": sum(len(c.get("failure_ids") or []) for c in commands),
        })
    return runs


def normalise_step_limits(limits):
    """The ledger spells step limits `cost-usd` and the ceiling `cost_usd`."""
    return {key.replace("-", "_"): value for key, value in (limits or {}).items()}


def limit_use(limits, usage, by_step, steps, duration):
    """Use of every declared limit: the Attempt Ceiling, the Work Pool that
    non-reserved steps share, and each Step Allowance."""
    if not limits or usage is None:
        return []
    rows = []

    def add(scope, dimension, used, limit):
        if used is not None and limit:
            rows.append({
                "scope": scope, "dimension": dimension, "used": used,
                "limit": limit, "ratio": used / limit,
            })

    declared = limits.get("steps") or {}
    reserved = {name for name, step in declared.items() if step["reserved"]}
    step_seconds = collections.Counter()
    for step in steps:
        step_seconds[step["step"]] += step["seconds"] or 0

    def used_by(names, dimension):
        if dimension == "wall_clock_minutes":
            return sum(step_seconds[n] for n in names) / 60
        return sum(by_step.get(n, {}).get(dimension) or 0 for n in names)

    ceiling = limits.get("ceiling") or {}
    for dimension in DIMENSIONS:
        used = usage.get(dimension)
        if dimension == "wall_clock_minutes":
            used = duration / 60 if duration is not None else None
        add("attempt", dimension, used, ceiling.get(dimension))
        carved = sum(
            normalise_step_limits(declared[n]["limits"]).get(dimension) or 0
            for n in reserved
        )
        # Wall clock of the pool is a deadline, not a sum of steps: skip it.
        if carved and ceiling.get(dimension) and dimension != "wall_clock_minutes":
            names = [n for n in by_step if n not in reserved]
            add("work-pool", dimension, used_by(names, dimension),
                ceiling[dimension] - carved)
    for name, step in declared.items():
        if name not in by_step:
            continue
        for dimension, limit in normalise_step_limits(step["limits"]).items():
            add("step:" + name, dimension, used_by([name], dimension), limit)
    return rows


def context_use(limits, peaks, facts):
    """Peak request size per step against its soft (else hard) threshold."""
    crossed = {}
    for (name, _number), fact in facts.items():
        limit = fact.get("limit")
        if isinstance(limit, dict):
            value = (limit.get("conversation_context") or {}).get("value")
            if value:
                crossed[name] = max(crossed.get(name, 0), value)
    rows = []
    for name, peak in peaks.items():
        peak = max(peak, crossed.get(name, 0))
        threshold, kind = None, None
        if limits:
            own = (limits["steps"].get(name) or {}).get("context_thresholds") or {}
            pinned = (limits.get("model") or {}).get("threshold_tokens")
            for candidate, label in (
                (own.get("soft_tokens"), "soft"),
                (own.get("hard_tokens"), "hard"),
                (pinned, "pin"),
            ):
                if candidate:
                    threshold, kind = candidate, label
                    break
        rows.append({
            "step": name, "peak": peak, "threshold": threshold, "kind": kind,
            "ratio": peak / threshold if threshold else None,
        })
    return rows


def round_use(root, limits, delegated):
    """Rounds of each Sub-agent and Advisor conversation against the
    `max-rounds` of the pin that answered it, and how it ended."""
    main = (limits or {}).get("model") or {}
    advisors = (limits or {}).get("advisor_models") or []
    rows = []
    for name, talk in delegated.items():
        role, _, call_id = name.partition(":")
        # A Workflow with several Advisor pins does not say which one answered.
        pin = main if role == "subagent" else advisors[0] if len(advisors) == 1 else {}
        limit = pin.get("max_rounds")
        ending = "reported" if talk["reported"] else None
        result = root / "tool_results" / (call_id + ".txt")
        if not ending and re.fullmatch(r"[\w-]+", call_id) and result.is_file():
            match = NO_REPORT.search(result.read_text(encoding="utf-8", errors="replace")[:500])
            ending = match[1] if match else None
        if not ending:
            ending = "round-limit" if limit and talk["rounds"] >= limit else "no-report"
        rows.append({"role": role, "pin": pin.get("pin"), "rounds": talk["rounds"],
                     "limit": limit, "ending": ending})
    return rows


def relay_use(limits):
    """Bounded Relay edges taken so far in the series, `source.outcome=1/2`."""
    text = ((limits or {}).get("pin") or {}).get("relay_rounds") or ""
    return [{"workflow": m[1], "outcome": m[2], "rounds": int(m[3]), "limit": int(m[4])}
            for m in RELAY_ROUNDS.finditer(text)]


def task_limits(limits, record):
    """Use of every configured limit in this Attempt, by its setting's name:
    `{setting: {used, limit, at}}`, `at` naming the step or model pin. A limit
    with several places keeps the one closest to its bound. `used` is None
    where the archive does not say."""
    if not limits:
        return {}
    table = {}

    def add(setting, used, limit, at=None):
        if limit is None:
            return
        row = {"used": used, "limit": limit, "at": at}
        if setting not in table or share(row) > share(table[setting]):
            table[setting] = row

    metered = {(x["scope"], x["dimension"]): x for x in record["limits"]}
    for dimension in DIMENSIONS:
        row = metered.get(("attempt", dimension), {})
        add(dimension.replace("_", "-"), row.get("used"),
            (limits.get("ceiling") or {}).get(dimension))
    for (scope, dimension), row in metered.items():
        if scope.startswith("step:"):
            add("step " + dimension.replace("_", "-"), row["used"], row["limit"], scope[5:])
    for row in record["context_use"]:
        add("context-tokens", row["peak"], row["threshold"], row["step"])
    entries = collections.Counter(s["step"] for s in record["steps"])
    for name, step in (limits.get("steps") or {}).items():
        # A step that may run once says nothing: every step taken is 1 of 1.
        if (step.get("max_executions") or 0) > 1:
            add("max-executions", entries[name], step["max_executions"], name)
    transcript = record["transcript"]
    talked = bool(transcript["longest_answers"])
    main = limits.get("model") or {}
    pins = [("subagent", main)] + [("advisor", p) for p in limits.get("advisor_models") or []]
    for role, pin in pins:
        # Which of several Advisor pins answered is not recorded.
        rounds = [r["rounds"] for r in record["rounds"]
                  if r["role"] == role and r["pin"] in (pin.get("pin"), None)]
        add("max-rounds " + role, max(rounds, default=0) if talked else None,
            pin.get("max_rounds"), pin.get("pin"))
        longest = transcript["longest_answers"].get("main" if role == "subagent" else role)
        add("output-cap-tokens", longest, pin.get("output_cap_tokens"), pin.get("pin"))
    add("max-parallel-subagents", transcript["parallel_subagents"] if talked else None,
        limits.get("max_parallel_subagents"))
    series = limits.get("pin") or {}
    add("max-automatic-pickups", series.get("pickup_used") or 0,
        series.get("pickup_limit") or limits.get("max_automatic_pickups"))
    add("max-resumes", series.get("resume_used") or 0,
        series.get("resume_limit") or limits.get("max_resumes"))
    for row in record["relay_rounds"]:
        add("relay max-rounds", row["rounds"], row["limit"],
            "{}.{}".format(row["workflow"], row["outcome"]))
    return table


def share(row):
    """Used / limit, for comparing; an unknown use sorts below a known one."""
    return row["used"] / row["limit"] if row["used"] is not None and row["limit"] else -1.0


def limit_events(events, steps, facts, rounds):
    """Every place where a limit changed the course of the Attempt. Reaching
    the last allowed execution is ordinary; only a refused entry counts."""
    found = []
    for event in events:
        match = REFUSED.match(event.get("text", ""))
        if event["event"] == "native.refused_entry" and match:
            found.append({"step": match[1], "n": None, "result": "refused-entry",
                          "detail": {"reason": match[2]}})
    for step in steps:
        fact = facts.get((step["step"], step["n"])) or {}
        limit = fact.get("limit")
        result = step["result"] or ""
        if limit or result == "limit-exceeded" or result.endswith("context-threshold"):
            detail = {}
            if isinstance(limit, dict):
                detail = {k: limit[k] for k in
                          ("scope", "reason", "dimensions", "dimension", "moment")
                          if limit.get(k)}
            found.append({"step": step["step"], "n": step["n"],
                          "result": step["result"], "detail": detail})
    for role in ("subagent", "advisor"):
        cut = [r for r in rounds if r["role"] == role and r["ending"] == "round-limit"]
        if cut:
            found.append({"step": role, "n": None, "result": "round-limit",
                          "count": len(cut), "detail": {"max-rounds": cut[0]["limit"]}})
    return found


def status_of(attempt):
    outcome = attempt.get("outcome") or {}
    if outcome.get("native"):
        return outcome["native"]
    if attempt.get("finished_at"):
        return attempt.get("lifecycle_state") or "finished"
    return "open"


def attempt_metrics(root, source, limits=None):
    """`source` names where the archive came from: context, instance,
    backend, repository."""
    root = pathlib.Path(root)
    with open(root / "manifest.json", encoding="utf-8") as handle:
        attempt = json.load(handle)["attempt"]
    attempt_id = attempt["attempt_id"]
    started = parse_time(attempt["started_at"])
    finished = parse_time(attempt.get("finished_at"))
    duration = seconds(started, finished)
    issue = attempt.get("issue") or {}
    pull = (attempt.get("delivery") or {}).get("pull_request") or {}
    record = dict(source)
    record.update({
        "attempt_id": attempt_id,
        "archive": str(root),
        "workflow": attempt_id.split("#")[0] if "#" in attempt_id else None,
        "issue": issue.get("number"),
        "title": issue.get("title") or (limits or {}).get("title"),
        "started_at": attempt["started_at"],
        "finished_at": attempt.get("finished_at"),
        "duration_seconds": duration,
        "status": status_of(attempt),
        "reason": (attempt.get("outcome") or {}).get("reason"),
        "sealed": attempt.get("sealed"),
        "pull_request": pull.get("number"),
        "pull_request_url": pull.get("url"),
        "model": (limits or {}).get("model"),
        "advisor_models": (limits or {}).get("advisor_models") or [],
        "pin": (limits or {}).get("pin") or {},
        "input_type": (limits or {}).get("input_type"),
        "limits_known": bool(limits),
    })
    if source["backend"] != "coding-agent":
        record.update({"yielded": False, "steps": [], "usage": None, "delegated": None,
                       "transcript": None, "validation": [], "limits": [],
                       "context_use": [], "limit_events": [], "time": None,
                       "usage_complete": False, "advisor_endings": [], "rounds": [],
                       "relay_rounds": [], "task_limits": {}, "unmeasured_limits": {}})
        return record

    events = read_jsonl(root / "events.jsonl")
    steps = read_steps(events)
    facts = read_facts(root)
    transcript = read_transcript(read_jsonl(root / "transcript.jsonl"))
    usage, by_step, delegated = sum_usage(facts)
    agent_steps = {name for (name, _n), fact in facts.items() if "spend" in fact}
    agent_seconds = sum(s["seconds"] or 0 for s in steps if s["step"] in agent_steps)
    operation_seconds = sum(s["seconds"] or 0 for s in steps if s["step"] not in agent_steps)
    model_seconds = transcript["model_seconds"]
    time = {
        "model": model_seconds,
        "tools": max(0.0, agent_seconds - model_seconds) if model_seconds is not None else None,
        "operations": operation_seconds,
        "overhead": max(0.0, duration - agent_seconds - operation_seconds)
        if duration is not None else None,
    }
    rounds = round_use(root, limits, transcript.pop("delegated"))
    record.update({
        "rounds": rounds,
        "relay_rounds": relay_use(limits),
        # Two Workers raced for one input and this one gave the Claim back.
        "yielded": record["status"] == "released" and not steps,
        "steps": steps,
        "usage": usage,
        "usage_by_step": by_step,
        # An interrupted step leaves no facts, so its spend is missing here.
        "usage_complete": all(s["result"] is not None for s in steps),
        "delegated": delegated,
        "transcript": transcript,
        "validation": read_validation(facts),
        "advisor_endings": [
            c.get("ending") for fact in facts.values()
            for c in fact.get("advisor_consultations") or []
        ],
        "limits": limit_use(limits, usage, by_step, steps, duration),
        "context_use": context_use(limits, transcript["context_peaks"], facts),
        "limit_events": limit_events(events, steps, facts, rounds),
        "time": time,
        "unmeasured_limits": {
            "config": (limits or {}).get("worker") or {},
            "code": (limits or {}).get("code") or {},
        } if limits else {},
    })
    record["task_limits"] = task_limits(limits, record)
    return record
