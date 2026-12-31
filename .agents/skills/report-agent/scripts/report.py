#!/usr/bin/env python3
"""Numeric report on the work of contract Workers (coding-agent first).

Selects Attempts by any mix of context, instance, time, issue, pull request,
Workflow and outcome, reads their archives and prints a Markdown report. Also
writes `report.md`, `data.json` and `attempts.csv` to the output directory.
Read-only towards agents, Docker and the code host. See ../SKILL.md.
"""

import argparse
import concurrent.futures
import csv
import datetime as dt
import fnmatch
import json
import pathlib
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from lib import fetch, render  # noqa: E402
from lib.metrics import attempt_metrics, parse_time, status_of  # noqa: E402

PRINTED_ATTEMPTS = 20  # a longer table goes to report.md, not to stdout
REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]


def log(message):
    print(message, file=sys.stderr, flush=True)


def parse_moment(text, end=False):
    """`36h`, `7d`, `today`, `yesterday`, a date or an ISO time; local time
    unless it names an offset. A bare date as an end includes that day."""
    now = dt.datetime.now().astimezone()
    match = re.fullmatch(r"(\d+)([mhdw])", text)
    if match:
        unit = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}[match[2]]
        return now - dt.timedelta(**{unit: int(match[1])})
    if text in ("today", "yesterday"):
        day = now.date() - dt.timedelta(days=text == "yesterday")
    elif re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        day = dt.date.fromisoformat(text)
    else:
        try:
            moment = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise argparse.ArgumentTypeError("not a time: {!r}".format(text))
        return moment if moment.tzinfo else moment.astimezone()
    if end:
        day += dt.timedelta(days=1)
    return dt.datetime.combine(day, dt.time()).astimezone()


def parse_numbers(values):
    numbers = set()
    for value in values or []:
        for part in value.replace("#", "").split(","):
            low, _, high = part.partition("-")
            numbers.update(range(int(low), int(high or low) + 1))
    return numbers


def matches_instance(name, patterns):
    """`x` means the whole Instance `x` (Workers x, x-2, x-3 ...); a glob or
    `=x` is literal. A fragment is tried only when nothing matches exactly."""
    for pattern in patterns:
        pattern = pattern.removeprefix("agent-") if pattern.startswith("agent-") else pattern
        if pattern.startswith("="):
            if name == pattern[1:]:
                return True
        elif any(c in pattern for c in "*?["):
            if fnmatch.fnmatchcase(name, pattern):
                return True
        elif re.fullmatch(re.escape(pattern) + r"(-\d+)?", name):
            return True
    return False


def select_instances(names, patterns):
    if not patterns:
        return list(names)
    exact = [n for n in names if matches_instance(n, patterns)]
    return exact or [n for n in names
                     if any(p.removeprefix("agent-") in n for p in patterns)]


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    scope = parser.add_argument_group("scope (all filters combine)")
    scope.add_argument("--context", action="append", required=True,
                       help="Docker context; repeatable")
    scope.add_argument("--instance", action="append",
                       help="Instance name: every Worker of it; `=name` for one Worker; "
                            "globs and fragments work; repeatable")
    scope.add_argument("--since", type=parse_moment,
                       help="24h, 7d, today, yesterday, 2026-12-29, 2026-12-29T14:00")
    scope.add_argument("--until", type=lambda t: parse_moment(t, end=True))
    scope.add_argument("--issue", action="append",
                       help="964, 960-970 or 964,967; brings the Attempts on its pull "
                            "requests too")
    scope.add_argument("--pr", action="append", help="pull request number(s)")
    scope.add_argument("--workflow", action="append", help="implement, triage, merge, ...")
    scope.add_argument("--outcome", action="append",
                       help="completed, unfinished, blocked, failed, released, open")
    scope.add_argument("--attempt", action="append", help="native Attempt ID")
    scope.add_argument("--last", type=int, help="only the newest N after the other filters")
    parser.add_argument("--github", action="store_true",
                        help="add pull request state and size (read-only gh calls)")
    parser.add_argument("--no-limits", action="store_true",
                        help="do not read limits from the Workers' Run Ledgers")
    parser.add_argument("--offline", action="store_true",
                        help="use only archives already in the local cache")
    parser.add_argument("--list", action="store_true",
                        help="only list the matching Attempts; export nothing")
    parser.add_argument("--sections", help="comma-separated: " + ",".join(render.SECTIONS))
    parser.add_argument("--lang", choices=("pl", "en"), default="en")
    parser.add_argument("--out", type=pathlib.Path,
                        help="output directory (default: reports/<time>/ in this project)")
    return parser


def collect_candidates(args, gaps):
    """(source, attempt summary, cached directory or None) for the scope's
    contexts and instances, before the per-Attempt filters."""
    if args.offline:
        entries = list(fetch.cached_archives(set(args.context)))
        chosen = set(select_instances(sorted({e[0]["instance"] for e in entries}),
                                      args.instance))
        gaps.append(("offline", None))
        return [e for e in entries if e[0]["instance"] in chosen]
    targets = []
    for context in args.context:
        try:
            members = {i["name"]: i for i in fetch.list_instances(context)}
        except fetch.FetchError as error:
            gaps.append(("context", "{}: {}".format(context, error)))
            continue
        targets += [(context, name) for name in select_instances(members, args.instance)]

    def read(target):
        context, name = target
        who = fetch.identity(context, name)
        source = {"context": context, "instance": name,
                  "backend": who["backend"], "repository": who["repository"]}
        return [(source, a, None) for a in fetch.list_attempts(context, name, args.since)]

    found = []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {pool.submit(read, t): t for t in targets}
        for job in concurrent.futures.as_completed(jobs):
            try:
                found += job.result()
            except fetch.FetchError as error:
                gaps.append(("instance", "{}/{}: {}".format(*jobs[job], error)))
    return found


def filter_candidates(args, candidates):
    issues, pulls = parse_numbers(args.issue), parse_numbers(args.pr)

    def number(attempt):
        return (attempt.get("issue") or {}).get("number")

    def delivered(attempt):
        return ((attempt.get("delivery") or {}).get("pull_request") or {})

    if issues:
        # A merge Attempt is claimed on the pull request, not on the issue.
        # GitHub numbers both from one sequence, so the match is safe there.
        issues |= {
            delivered(a)["number"] for _s, a, _d in candidates
            if number(a) in issues and "github.com" in (delivered(a).get("url") or "")
        }
    chosen = []
    for entry in candidates:
        _source, attempt, _directory = entry
        started = parse_time(attempt["started_at"])
        workflow = attempt["attempt_id"].split("#")[0]
        if (
            (args.since and started < args.since)
            or (args.until and started >= args.until)
            or (issues and number(attempt) not in issues)
            or (pulls and number(attempt) not in pulls
                and delivered(attempt).get("number") not in pulls)
            or (args.workflow and workflow not in args.workflow)
            or (args.attempt and attempt["attempt_id"] not in args.attempt)
            or (args.outcome and status_of(attempt) not in args.outcome)
        ):
            continue
        chosen.append(entry)
    chosen.sort(key=lambda e: e[1]["started_at"])
    return chosen[-args.last:] if args.last else chosen


def load_limits(args, chosen, gaps):
    """Limits per (context, instance); the ledger is read only when the cache
    lacks a selected Attempt."""
    limits = {}
    wanted = {}
    for source, attempt, _directory in chosen:
        if source["backend"] == "coding-agent":
            wanted.setdefault((source["context"], source["instance"]), []).append(attempt)

    def read(target):
        known = fetch.cached_limits(*target)
        if args.offline or all(fetch.limits_for(known, a) for a in wanted[target]):
            return known
        return fetch.fetch_limits(*target)

    if args.no_limits:
        return limits
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {pool.submit(read, t): t for t in wanted}
        for job in concurrent.futures.as_completed(jobs):
            target = jobs[job]
            try:
                limits[target] = job.result()
            except fetch.FetchError as error:
                gaps.append(("limits", "{}/{}: {}".format(*target, error)))
                limits[target] = fetch.cached_limits(*target)
    return limits


def load_records(chosen, limits, gaps):
    def read(entry):
        source, attempt, directory = entry
        if directory is None:
            directory, _reused = fetch.fetch_archive(
                source["context"], source["instance"], source["backend"],
                source["repository"], attempt,
            )
        known = limits.get((source["context"], source["instance"]), {})
        return attempt_metrics(directory, source, fetch.limits_for(known, attempt))

    records = []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {pool.submit(read, e): e for e in chosen}
        for done, job in enumerate(concurrent.futures.as_completed(jobs), 1):
            source, attempt, _directory = jobs[job]
            try:
                records.append(job.result())
            except (fetch.FetchError, OSError, ValueError, KeyError) as error:
                gaps.append(("archive", "{} {}: {!r}".format(
                    source["instance"], attempt["attempt_id"], error)))
            if done % 10 == 0:
                log("  {}/{} archives".format(done, len(chosen)))
    records.sort(key=lambda r: r["started_at"])
    return records


def link_tasks(records):
    """Give every record the task it belongs to, so that a merge Attempt on a
    pull request counts towards the issue that pull request delivers."""
    delivered = {(r["repository"], r["pull_request"]): r for r in records
                 if r["pull_request"] and r["input_type"] != "pull-request"}
    for record in records:
        origin = None
        on_pull = record["input_type"] == "pull-request"
        if on_pull or record["input_type"] is None:
            origin = delivered.get((record["repository"], record["issue"]))
            if origin and not on_pull and "github.com" not in (origin["pull_request_url"] or ""):
                origin = None
        if origin:
            record["task"] = "#{}".format(origin["issue"])
            record["task_title"] = origin["title"]
        else:
            record["task"] = ("PR #{}" if on_pull else "#{}").format(record["issue"])
            record["task_title"] = record["title"]


def add_pull_requests(records, gaps):
    urls = sorted({r["pull_request_url"] for r in records if r["pull_request_url"]})
    found = {}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {pool.submit(fetch.pull_request, u): u for u in urls}
        for job in concurrent.futures.as_completed(jobs):
            try:
                found[jobs[job]] = job.result()
            except fetch.FetchError as error:
                gaps.append(("github", "{}: {}".format(jobs[job], error)))
    for record in records:
        record["github"] = found.get(record["pull_request_url"])


def write_csv(path, records):
    columns = ["context", "instance", "repository", "attempt_id", "workflow", "task",
               "issue", "title", "status", "started_at", "finished_at",
               "duration_seconds", "pull_request"]
    usage = ["cost_usd", "effective_tokens", "tokens", "input_tokens",
             "cache_read_tokens", "output_tokens", "model_calls", "tool_calls"]
    limits = ["cost_usd", "effective_tokens", "tool_calls", "wall_clock_minutes"]
    rounds = ["delegated_conversations", "most_rounds", "ended_by_max_rounds"]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns + usage + ["model"] + ["limit_use_" + d for d in limits] + rounds)
        for record in records:
            ratios = {x["dimension"]: x["ratio"] for x in record["limits"]
                      if x["scope"] == "attempt"}
            writer.writerow(
                [record.get(c) for c in columns]
                + [(record["usage"] or {}).get(c) for c in usage]
                + [(record["model"] or {}).get("model")]
                + [ratios.get(d) for d in limits]
                + [len(record["rounds"]),
                   max((r["rounds"] for r in record["rounds"]), default=None),
                   sum(r["ending"] == "round-limit" for r in record["rounds"])]
            )


def git_sha():
    try:
        return subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    sections = args.sections.split(",") if args.sections else None
    if sections and set(sections) - set(render.SECTIONS):
        parser.error("unknown section; choose from " + ",".join(render.SECTIONS))
    gaps = []
    candidates = collect_candidates(args, gaps)
    chosen = filter_candidates(args, candidates)
    log("{} attempts match (of {} read)".format(len(chosen), len(candidates)))
    if not chosen:
        for kind, detail in gaps:
            log("gap: {} {}".format(kind, detail or ""))
        log("instances seen: " + ", ".join(sorted({
            "{}/{}".format(s["context"], s["instance"]) for s, _a, _d in candidates})))
        return 6
    if args.list:
        for source, attempt, _directory in chosen:
            print("{}  {}  {}  {}  {}".format(
                attempt["started_at"][:19] + "Z", source["context"], source["instance"],
                attempt["attempt_id"], status_of(attempt)))
        return 0
    limits = load_limits(args, chosen, gaps)
    records = load_records(chosen, limits, gaps)
    if not records:
        for kind, detail in gaps:
            log("gap: {} {}".format(kind, detail or ""))
        return 1
    link_tasks(records)
    if args.github:
        add_pull_requests(records, gaps)
    now = dt.datetime.now().astimezone()
    data = {
        "generated_at": now.isoformat(timespec="seconds"),
        "skill_revision": git_sha(),
        "scope": {k: v for k, v in {
            "context": args.context, "instance": args.instance,
            "since": args.since and args.since.isoformat(timespec="minutes"),
            "until": args.until and args.until.isoformat(timespec="minutes"),
            "issue": args.issue, "pr": args.pr, "workflow": args.workflow,
            "outcome": args.outcome, "attempt": args.attempt, "last": args.last,
        }.items() if v},
        "gaps": [{"kind": k, "detail": d} for k, d in gaps],
        "attempts": records,
    }
    text = render.markdown(data, args.lang, sections)
    shown = text
    if not sections and len(records) > PRINTED_ATTEMPTS:
        shown = render.markdown(data, args.lang,
                                [s for s in render.SECTIONS if s != "attempts"])
    out = args.out or REPO_ROOT / "reports" / now.strftime("%Y-%m-%dT%H-%M-%S")
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(text, encoding="utf-8")
    (out / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False),
                                   encoding="utf-8")
    write_csv(out / "attempts.csv", records)
    print(shown)
    if shown is not text:
        log("the per-Attempt table is only in report.md")
    log("written to {}".format(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
