---
name: report-agent
description: Report on the work coding-agent Workers have done in this agent-forge project, for any scope the user names - a Docker context, an instance or Worker, dates, issues, pull requests, a Workflow (implement, triage, merge, review), an outcome. By default numeric - limit use (cost, effective tokens, tool calls, wall clock, context), time, tokens, rounds, outcomes, delivered pull requests; on request also a qualitative assessment of how the agent worked against criteria the user gives. Use this whenever the user wants a report, summary, statistics, comparison or evaluation of agents' work, e.g. "zrób raport z pracy agenta na mini z wczoraj", "ile kosztowało #964", "jak blisko limitów są implementacje", "porównaj Workerów z tego tygodnia", "how much did the fleet spend since Monday", "oceń jakość implementacji #966", even without the word "report". Finding out why one run failed is debug-agent; live state of the fleet is also debug-agent.
---

# report-agent

Turns the Attempts of finished (and running) Workers into a report. A script
does all selecting, fetching and arithmetic, so the numbers are reproducible;
your part is to translate the user's scope into flags, read the result, and say
what it means. Everything is read-only towards agents, Docker and the code host.

## 1. Scope

Run from anywhere; `scripts/` is next to this file:

```bash
.claude/skills/report-agent/scripts/report.py --context mini --since yesterday --lang pl
```

Every filter combines with the others, and most repeat:

| The user says | Flag |
|---|---|
| a host ("na mini") | `--context mini` |
| an agent, all its Workers | `--instance coding-agent-mini-rex` (`agent-` prefix, globs and fragments work) |
| one Worker | `--instance =coding-agent-mini-rex-4`; the first Worker is `=coding-agent-mini-rex` |
| dates | `--since`, `--until`: `24h`, `7d`, `today`, `yesterday`, `2026-12-29`, `2026-12-29T14:00` (local time; a bare `--until` date includes that day) |
| tasks | `--issue 964`, `--issue 960-970`; Attempts on the pull requests of these issues come along |
| a pull request | `--pr 976` |
| kind of work | `--workflow implement` |
| only the bad ones | `--outcome unfinished --outcome blocked` |
| the most recent | `--last 10` |

`--context` is required because every context is a separate host with its own
runs. If the user names none, use the one from `docker context show` and say so
in the report. Do not probe every context: unreachable hosts hang for half a
minute.

If the scope is vague ("ostatnie prace agenta"), do not ask first: run `--list`
(it lists the matching Attempts in seconds and exports nothing), pick a
sensible window, and state what you picked. Ask only when two readings would
give clearly different reports.

Other flags:

- `--lang pl|en`: labels. Use the language the user writes in.
- `--github`: adds the state and size of each delivered pull request through
  `gh`. Use it when the report is about delivered work.
- `--offline`: only archives already in the local cache. For a host that is
  down; say that the list may be incomplete.
- `--no-limits`: skips the limits (see [Sources](#sources)).
- `--sections summary,limits,...`: a narrower report.
- `--out DIR`: default `reports/<time>/` in this project, ignored by Git.

A first export takes about 2 s per Attempt over SSH, four at a time; Sealed
archives are cached, so a repeat is quick. Exit code 6 means nothing matched;
the message names the instances that were seen.

## 2. Numeric report (default)

The script prints the report and writes three files: `report.md` (always
complete), `data.json` (every record, for follow-up questions) and
`attempts.csv` (one row per Attempt, for a spreadsheet). With more than 20
Attempts the per-Attempt table is only in `report.md`.

| Section | Answers |
|---|---|
| `task-limits` | used / limit for every task and Workflow, against every limit set in `workflow.yml` or in coding-agent's code; always printed first, also with `--sections` |
| `summary` | how much work, with what outcome, time, cost, tokens |
| `limits` | share of each limit used, the Attempts closest to one, `max-rounds` of Sub-agents and Advisors with the setting it comes from, limits that changed the course |
| `tasks` | per issue: all Attempts across Workflows, total time and cost, pull request |
| `workflows`, `workers`, `days` | the same figures grouped |
| `attempts` | one row per Attempt with its path through the steps |
| `course` | first-validation pass rate, time split, delegated work, tools |
| `notes` | what is missing, and why |

**Start every report with the `task-limits` table**, before any sentence of
yours, copied from the script's output with all its columns and the lines below
it. This holds for a numeric answer, an assessment and a page made from the
data. Above 20 rows, copy the rows with a bold cell, say how many rows you left
out, and point to `report.md`.

After the table, give the few figures the user asked about plus what stands
out, and the path of `report.md`. Do not paste the rest of the report unless
asked. What usually deserves a sentence:

- **limits that changed the course**, and any limit above about 80%: these are
  the ones to raise, or the tasks to split. Name the Attempt.
- **conversations that ended just under `max-rounds`** (63 of 64): the next
  larger task is likely to lose its review.
- **conversations cut off by `max-rounds`**: a review or advice that was paid for
  and never delivered, invisible in the Attempt's `completed` outcome. Give the
  number and the setting (`models.<pin>.max-rounds`).
- **outliers**: the most expensive task, the most rounds, an `unfinished` or
  `blocked` result. Say what the data shows; the cause needs `debug-agent`.
- **gaps** from `notes` that affect the answer, such as an unreachable host or
  unknown limits. A missing figure is "no data", never zero.

For a question the sections do not answer ("which day had the slowest
validations?"), compute it from `data.json` rather than by reading archives.
Before you explain what a figure means or compare two groups, read
[references/metrics.md](references/metrics.md): it defines each figure and
lists the comparisons that mislead.

## 3. Qualitative assessment (on request only)

When the user asks how *well* the agent worked, or names criteria ("oceń, czy
testy mają sens", "czy trzymał się briefu"), run the numeric report for the
scope first, then follow [references/quality.md](references/quality.md). It
covers turning the user's criteria into checkable questions, choosing which
Attempts to read, where the evidence is, and the format. Do not add an
assessment to a numeric report unasked: it costs far more to produce, and the
user may only want the figures.

## 4. Sharing

`report.md` stays local. If the user wants to show it to others or see charts,
offer to make a page from `data.json`. Reports name private repositories,
issues and internal hosts, so publish one only when the user asks for it.

## Sources

- **Attempt Archives** through `agentfleet` (contract path): outcomes, steps,
  usage, transcript. They share `debug-agent`'s verified cache in
  `~/.cache/simple-coding-agent-env/`.
- **Limits** are not part of the operator contract for a finished Attempt. The
  script reads them from the Worker's Run Ledger: read-only, through
  `docker exec` on a running container or a temporary copy from a stopped one.
  They are the limits that Attempt really ran under, not today's
  `workflow.yml`. The report flags this source as outside the contract.
- An instance whose containers were removed is invisible to `agentfleet` even
  when its volume still exists. Say so instead of reporting "no work".
- `simple-coding-agent` Workers get outcomes, times and pull requests only;
  their usage is stored differently and is reported as missing.

Instances without the contract label are not covered; use `debug-agent`.
