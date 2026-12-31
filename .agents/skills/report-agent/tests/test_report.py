#!/usr/bin/env python3
"""End-to-end tests of report.py against stubbed `agentfleet` and `docker`.

No Docker host, no agent, no network. The fixture is one Pool: a triage and an
implementation with a failed first validation and a crossed context threshold,
a merge claimed on the delivered pull request, and a Claim given back.
"""

import hashlib
import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "report.py"
PULL = "https://github.com/o/r/pull/20"

AGENTFLEET = r'''#!/usr/bin/env python3
import json, os, sys
root, args = os.environ["STUB"], sys.argv[1:]
with open(root + "/calls.log", "a") as log: log.write("agentfleet " + " ".join(args) + "\n")
if "down" in args:
    sys.exit("agentfleet: transport failure")
at = args.index("--context"); del args[at:at + 2]
if "identity" in args:
    print(json.dumps({"ok": True, "result": {"backend": "coding-agent", "repository": "o/r"}}))
elif "export" in args:
    data = open("%s/%s/%s.tar" % (root, args[-2], args[-1].replace("#", "_").replace("/", "_")), "rb").read()
    open(args[args.index("--output") + 1], "wb").write(data)
elif "attempts" in args:
    print(open("%s/%s/attempts.json" % (root, args[-1])).read())
else:
    print(json.dumps({"instances": [{"name": n, "duplicate": False} for n in ("demo", "demo-2", "demo-other")]}))
'''
DOCKER = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
root, args = os.environ["STUB"], sys.argv[1:]
with open(root + "/calls.log", "a") as log: log.write("docker " + " ".join(args) + "\n")
if "ps" in args:
    print("c-" + [a for a in args if a.startswith("label=")][0].split("=")[-1])
elif "inspect" in args:
    # The first Worker runs, the second is stopped.
    print(json.dumps({"cmd": ["run", "--state-dir", "/state"], "user": "agent", "running": args[-1] == "c-demo"}))
elif "exec" in args:
    sys.exit(subprocess.run([sys.executable, "-", root + "/demo/ledger"], input=sys.stdin.read(), text=True).returncode)
elif "cp" in args:
    name, path = args[-2].split(":")
    if not path.endswith("sqlite3"): sys.exit("no such file")
    open(args[-1] + "/run-ledger.sqlite3", "wb").write(open(root + "/" + name[2:] + "/ledger", "rb").read())
'''


def spend(cost, tokens, tools, delegated=0.0):
    cell = {"cost_input_usd": delegated, "effective_tokens": 100 if delegated else 0}
    return {"cost_usd": cost, "effective_tokens": tokens, "tokens": tokens * 10,
            "input_tokens": tokens * 9, "cache_read_tokens": tokens * 8,
            "output_tokens": tokens, "model_calls": 2, "tool_calls": 1,
            "tool_calls_meter": tools, "by_origin": {"main": {}, "subagent": cell}}


def event(second, kind, text):
    return {"at": "2026-12-29T10:{:02d}:{:02d}Z".format(*divmod(second, 60)),
            "event": kind, "level": "info", "text": text}


def steps(*items):
    """(step, n, start, end, result) -> events; end None = never ended."""
    out = []
    for step, n, start, end, result in items:
        out.append(event(start, "native.step_opened", "step opened {}#{}".format(step, n)))
        if end is not None:
            out.append(event(end, "native.step_ended",
                             "step ended {}#{}: {}".format(step, n, result)))
    return out


def talk(conversation, start, end, tokens, tools=()):
    at = "2026-12-29T10:{:02d}:{:02d}+00:00"
    return [
        {"kind": "request", "conversation": conversation, "at": at.format(*divmod(start, 60))},
        {"kind": "response", "conversation": conversation, "at": at.format(*divmod(end, 60)),
         "message": {"usage": {"input_tokens": tokens}, "tool_calls": [{"name": t} for t in tools]}},
    ]


def limits_config(workflow, input_type="issue"):
    pin = {"model": "m1", "effort": "high", "context_threshold_tokens": 9000, "max_rounds": 3,
           "output_cap_tokens": 400,
           "api_key_env": "SECRET_NAME", "gateway_url": "http://secret-host"}
    return {
        "pinned_model": pin,
        "advisor_pins": {"a": dict(pin, model="big", max_rounds=8)} if workflow == "triage" else {},
        "file": {"worker": {"command_timeout_seconds": 600.0, "api_key_env": "SECRET_NAME"}},
        "workflow": {
            "max_parallel_subagents": 2, "round_handoff": {"max_automatic_pickups": 6},
            "input": {"type": input_type}, "model": workflow + "-pin",
            "ceiling": {"cost_usd": 10, "effective_tokens": 10000, "tool_calls": 100,
                        "wall_clock_minutes": 60},
            "steps": {
                workflow: {"agent": {"tools": []}, "limits": {"cost-usd": 4}, "max_executions": 2,
                           "context_thresholds": {"soft_tokens": 1000}},
                "ai-handoff": {"agent": {}, "reserved": True, "limits": {"tool-calls": 20}},
            },
        },
    }


ATTEMPTS = {
    "demo": [
        ("triage#7/1", 7, 0, 60, "completed", None, limits_config("triage"),
         steps(("triage", 1, 5, 55, "ready")), {"triage.1": {
             "spend": spend(2.0, 500, 10, delegated=1.5),
             "advisor_consultations": [{"ending": "reported"}]}},
         talk("step/triage/1", 5, 15, 300) + talk("advisor:advisor-1", 15, 35, 50)),
        ("merge#20/1", 20, 900, 960, "unfinished", None,
         limits_config("merge", "pull-request"),
         steps(("merge", 1, 905, 950, "pending")), {"merge.1": {"spend": spend(0.5, 100, 1)}}, []),
    ],
    "demo-2": [
        ("implement#7/1", 7, 100, 103, "released", None, limits_config("implement"), [], {}, []),
        ("implement#7/2", 7, 120, 720, "completed", 20, limits_config("implement"),
         steps(("preflight", 1, 125, 130, "ready"),
               ("implement", 1, 130, 330, "soft-context-threshold"),
               ("validate", 1, 330, 350, "failed"),
               ("implement", 2, 350, 550, "done"), ("validate", 2, 550, 600, "passed"))
         + [event(601, "native.refused_entry", "refused entry to implement: execution-ceiling")],
         {"implement.1": {"spend": spend(1.0, 1000, 40), "limit": {
             "scope": "step", "reason": "soft-context-threshold",
             "conversation_context": {"value": 1100}}},
          "implement.2": {"spend": spend(1.0, 1000, 20)},
          "validate.1": {"commands": [{"name": "tests", "exit_code": 1, "executed": 9,
                                       "failure_ids": ["a", "b"]}]},
          "validate.2": {"commands": [{"name": "tests", "exit_code": 0, "executed": 9}]}},
         # Two overlapping Sub-agents: 130-170 must count once.
         talk("step/implement/1", 130, 150, 900, ["run_command", "run_command"])
         + talk("subagent:a", 140, 160, 10, ["report_subagent"])
         + talk("subagent:b", 140, 150, 10) + talk("subagent:b", 150, 160, 10)
         + talk("subagent:b", 160, 170, 10)),
        ("implement#9/1", 9, 1000, None, None, None, limits_config("implement"),
         steps(("implement", 1, 1005, None, None)), {}, []),
    ],
    "demo-other": [],
}


def stamp(second):
    return "2026-12-29T{:02d}:{:02d}:{:02d}.000001Z".format(
        10 + second // 3600, second // 60 % 60, second % 60)


def build(root):
    for name, rows in ATTEMPTS.items():
        home = root / name
        home.mkdir()
        ledger = sqlite3.connect(home / "ledger")
        ledger.execute("create table attempts (attempt_id, effective_configuration, created_at)")
        ledger.execute("create table attempt_pins (attempt_id, title, pickup_used, relay_rounds)")
        listed = []
        for (attempt_id, issue, start, end, status, pull, config, events, facts, talks) in rows:
            released = status == "released"
            attempt = {
                "attempt_id": attempt_id, "issue": {"number": issue, "title": None},
                "started_at": stamp(start), "finished_at": stamp(end) if end else None,
                "sealed": end is not None, "sealed_at": stamp(end) if end else None,
                "lifecycle_state": "released" if released else "finished" if end else "open",
                "outcome": None if released or not status else {"native": status, "reason": "r"},
                "delivery": {"pull_request": {"number": pull, "url": PULL} if pull else None},
            }
            listed.insert(0, attempt)
            files = {"events.jsonl": "\n".join(map(json.dumps, events))}
            if talks:
                files["transcript.jsonl"] = "\n".join(map(json.dumps, talks))
            files.update({k + ".facts.json": json.dumps(v) for k, v in facts.items()})
            entries = [{"path": k, "size": len(v.encode()),
                        "sha256": hashlib.sha256(v.encode()).hexdigest()} for k, v in files.items()]
            files["manifest.json"] = json.dumps({"attempt": attempt, "files": entries})
            safe = attempt_id.replace("#", "_").replace("/", "_")
            with tarfile.open(home / (safe + ".tar"), "w") as tar:
                for path, text in files.items():
                    info = tarfile.TarInfo(path)
                    info.size = len(text.encode())
                    tar.addfile(info, io.BytesIO(text.encode()))
            ledger.execute("insert into attempts values (?,?,?)",
                           (attempt_id, json.dumps(config), stamp(start).replace("Z", "+00:00")))
            ledger.execute("insert into attempt_pins values (?,?,?,?)",
                           (attempt_id, "Title of {}".format(issue), 1,
                            "review.blocked=1/2"))
        ledger.commit()
        ledger.close()
        (home / "attempts.json").write_text(json.dumps(
            {"ok": True, "result": {"attempts": listed, "next_cursor": None}}))


class ReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = pathlib.Path(cls._tmp.name)
        build(cls.root)
        (cls.root / "bin").mkdir()
        for name, text in (("agentfleet", AGENTFLEET), ("docker", DOCKER)):
            (cls.root / "bin" / name).write_text(text)
            (cls.root / "bin" / name).chmod(0o755)
        cls.env = dict(os.environ, STUB=str(cls.root), TZ="UTC",
                       AGENT_LOG_CACHE=str(cls.root / "cache"),
                       PATH="{}:{}".format(cls.root / "bin", os.environ["PATH"]))
        cls.full = cls.report("--instance", "demo")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def run_script(cls, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--context", "c1",
                               "--out", str(cls.root / "out"), *args],
                              capture_output=True, text=True, env=cls.env)

    @classmethod
    def report(cls, *args):
        done = cls.run_script(*args)
        if done.returncode:
            raise AssertionError(done.stderr)
        data = json.loads((cls.root / "out" / "data.json").read_text())
        return done.stdout, {a["attempt_id"]: a for a in data["attempts"]}, data

    def ids(self, *args):
        return set(self.report(*args)[1])

    def test_usage_is_summed_over_executions_and_uses_the_metered_tool_calls(self):
        usage = self.full[1]["implement#7/2"]["usage"]
        self.assertEqual((usage["cost_usd"], usage["effective_tokens"], usage["tool_calls"]),
                         (2.0, 2000, 60))

    def test_limits_cover_ceiling_work_pool_and_step(self):
        rows = {(x["scope"], x["dimension"]): x for x in self.full[1]["implement#7/2"]["limits"]}
        self.assertAlmostEqual(rows["attempt", "tool_calls"]["ratio"], 0.6)
        self.assertEqual(rows["work-pool", "tool_calls"]["limit"], 80)
        self.assertAlmostEqual(rows["step:implement", "cost_usd"]["ratio"], 0.5)
        self.assertAlmostEqual(rows["attempt", "wall_clock_minutes"]["ratio"], 1 / 6)

    def test_context_peak_uses_the_crossing_and_the_soft_threshold(self):
        row = self.full[1]["implement#7/2"]["context_use"][0]
        self.assertEqual((row["peak"], row["threshold"], row["kind"]), (1100, 1000, "soft"))

    def test_only_limits_that_acted_are_events(self):
        results = [e["result"] for e in self.full[1]["implement#7/2"]["limit_events"]]
        self.assertEqual(sorted(results),
                         ["refused-entry", "round-limit", "soft-context-threshold"])
        self.assertEqual(self.full[1]["triage#7/1"]["limit_events"], [])

    def test_max_rounds_names_its_setting_and_the_lost_reports(self):
        text, records, _data = self.full
        rows = {r["ending"]: r for r in records["implement#7/2"]["rounds"]}
        self.assertEqual((rows["reported"]["rounds"], rows["round-limit"]["rounds"]), (1, 3))
        self.assertIn("| implement | Sub-agent | `models.implement-pin.max-rounds` | 3 | 2 "
                      "| 2 / 3 | 1 (50%) |", text)
        self.assertIn("| triage | Advisor | `models.a.max-rounds` | 8 (default) | 1 |", text)
        self.assertIn("`workflows.review.outcomes.blocked.relay.max-rounds` | 2 | 4 | 1 | – |",
                      text.replace("1 / 1", "1"))

    def test_every_report_opens_with_each_task_against_each_limit(self):
        for text in (self.full[0], self.report("--instance", "demo-2", "--sections", "notes")[0]):
            self.assertEqual([x for x in text.splitlines() if x.startswith("## ")][0],
                             "## Limits per task")
        table = [[c.strip() for c in line.strip("|").split("|")] for line in
                 self.full[0].split("## Limits per task")[1].split("## ")[0].splitlines()
                 if line.startswith("|")]
        rows = {(r[0], r[1]): dict(zip(table[0], r)) for r in table[2:]}
        self.assertEqual(set(rows), {("#7", "triage"), ("#7", "implement"), ("#7", "merge"),
                                     ("#9", "implement")})
        row = rows["#7", "implement"]
        self.assertEqual(row["cost-usd"], "2 / 10")
        self.assertEqual(row["wall-clock-minutes"], "10 / 60")
        self.assertEqual(row["context-tokens"], "**1100 / 1000**")
        self.assertEqual(row["step limits"], "cost-usd 2 / 4")
        self.assertEqual(row["max-executions"], "**2 / 2**")
        self.assertEqual(row["max-rounds subagent"], "**3 / 3**")
        self.assertEqual(row["max-parallel-subagents"], "2 / 2")
        self.assertEqual(rows["#7", "triage"]["max-rounds advisor"], "1 / 8")
        # An open Attempt has a limit but no use yet: no data, not zero.
        self.assertEqual(rows["#9", "implement"]["cost-usd"], "– / 10")
        self.assertEqual(rows["#9", "implement"]["max-rounds subagent"], "– / 3")
        self.assertIn("`command-timeout-seconds` 600", self.full[0])

    def test_limits_in_the_code_are_read_without_importing_it(self):
        package = self.root / "installed" / "coding_agent"
        (package / "runtime" / "graph").mkdir(parents=True)
        (package / "__init__.py").write_text("raise SystemExit('imported')")
        (package / "runtime" / "result_capping.py").write_text(
            "DEFAULT_RESULT_CAP_LIMIT: int = 4_000\nOTHER = 1\n")
        (package / "runtime" / "graph" / "subagent.py").write_text(
            "SUBAGENT_REPORT_MAX_CHARS = 32 * 1024\n")
        extract = SCRIPT.parent / "lib" / "ledger_extract.py"
        done = subprocess.run(
            [sys.executable, str(extract), str(self.root / "demo" / "ledger")],
            env=dict(os.environ, PYTHONPATH=str(package.parent)),
            capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout)["attempts"][0]["code"],
                         {"DEFAULT_RESULT_CAP_LIMIT": 4000, "SUBAGENT_REPORT_MAX_CHARS": 32768})

    def test_parallel_model_time_counts_once(self):
        self.assertEqual(self.full[1]["implement#7/2"]["time"]["model"], 40)

    def test_validation_rounds(self):
        runs = self.full[1]["implement#7/2"]["validation"]
        self.assertEqual([r["passed"] for r in runs], [False, True])
        self.assertEqual(runs[0]["failing_tests"], 2)
        self.assertIn("0/1 (0.0%)", self.full[0])

    def test_merge_on_a_pull_request_belongs_to_its_issue(self):
        self.assertEqual(self.full[1]["merge#20/1"]["task"], "#7")
        self.assertIn("| #7 | Title of 7 | triage, implement, merge | unfinished |", self.full[0])

    def test_claim_given_back_is_not_counted_as_work(self):
        text, records, _data = self.full
        self.assertTrue(records["implement#7/1"]["yielded"])
        self.assertIn("| Attempts | 4 |", text)
        self.assertIn("(not counted) | 1 |", text)

    def test_open_attempt_is_reported_as_incomplete_not_zero(self):
        text, records, _data = self.full
        self.assertEqual(records["implement#9/1"]["status"], "open")
        self.assertIsNone(records["implement#9/1"]["usage"])
        self.assertIn("Incomplete usage (interrupted or running step): 1", text)

    def test_advisor_model_is_named(self):
        self.assertIn("big (high, Advisor) 1", self.full[0])

    def test_nothing_about_credentials_or_gateways_is_kept(self):
        for path in [*self.root.glob("out/*"), *self.root.glob("cache/report-limits/**/*.json")]:
            self.assertNotIn("SECRET_NAME", path.read_text())
            self.assertNotIn("secret-host", path.read_text())

    def test_only_reading_commands_are_used(self):
        for line in (self.root / "calls.log").read_text().splitlines():
            if line.startswith("agentfleet"):
                self.assertRegex(line, r" (ls|identity|attempts (ls|export)) ?")
            else:
                self.assertRegex(line, r"--context \S+ (ps|inspect|exec -i|cp -q c-)")

    def test_instance_name_means_its_workers_only(self):
        self.assertEqual({a["instance"] for a in self.full[1].values()}, {"demo", "demo-2"})
        self.assertEqual({a["instance"] for a in self.report("--instance", "=demo")[1].values()},
                         {"demo"})

    def test_filters(self):
        self.assertEqual(self.ids("--issue", "7"),
                         {"triage#7/1", "implement#7/1", "implement#7/2", "merge#20/1"})
        self.assertEqual(self.ids("--pr", "20"), {"implement#7/2", "merge#20/1"})
        self.assertEqual(self.ids("--workflow", "triage"), {"triage#7/1"})
        self.assertEqual(self.ids("--outcome", "unfinished"), {"merge#20/1"})
        self.assertEqual(self.ids("--last", "1"), {"implement#9/1"})
        self.assertEqual(self.ids("--until", "2026-12-29T10:01+00:00"), {"triage#7/1"})
        self.assertEqual(len(self.ids("--since", "2026-12-29", "--until", "2026-12-29")), 5)

    def test_nothing_matching_exits_6_and_names_instances(self):
        done = self.run_script("--issue", "999")
        self.assertEqual(done.returncode, 6)
        self.assertIn("c1/demo-2", done.stderr)

    def test_sealed_archives_and_limits_are_reused_and_work_offline(self):
        log = self.root / "calls.log"
        before = len(log.read_text().splitlines())
        self.report("--instance", "demo", "--workflow", "triage")
        calls = log.read_text().splitlines()[before:]
        self.assertFalse([c for c in calls if "export" in c or c.startswith("docker")])
        before += len(calls)
        text, records, _data = self.report("--offline", "--instance", "demo")
        self.assertEqual(log.read_text().splitlines()[before:], [])
        self.assertEqual(records["triage#7/1"]["usage"]["cost_usd"], 2.0)
        self.assertTrue(records["triage#7/1"]["limits"])
        self.assertIn("Offline:", text)

    def test_unreachable_context_is_a_gap_not_an_error(self):
        text, _records, data = self.report("--context", "down", "--instance", "demo")
        self.assertEqual([g["kind"] for g in data["gaps"]], ["context"])
        self.assertIn("Context not read: down", text)

    def test_polish_labels(self):
        text = self.report("--instance", "demo", "--lang", "pl")[0]
        self.assertIn("## Wykorzystanie limitów", text)
        self.assertNotIn("Limit use", text)


if __name__ == "__main__":
    unittest.main()
