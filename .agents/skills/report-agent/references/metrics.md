# What the figures mean

## Contents

- [Units of work](#units-of-work)
- [Usage](#usage)
- [Limits](#limits)
- [Time](#time)
- [Course](#course)
- [Comparisons that mislead](#comparisons-that-mislead)
- [Fields of data.json](#fields-of-datajson)

## Units of work

- **Attempt**: one claimed run of one Workflow, `implement#964/3` = third round
  on issue 964, whichever Worker ran the earlier ones. Two Workers can hold the
  same ID when they raced for a Claim, so name the Worker with it.
- **Task**: an issue with all its Attempts in the scope. A `merge` or `review`
  Attempt is claimed on a pull request; it counts towards the issue when the
  Attempt that delivered that pull request is in the scope too, otherwise it
  shows as its own `PR #n`. The task's result is that of its latest Attempt.
- **Claim given back**: two Workers raced for one input and this one yielded
  within seconds. Counted once in the summary and left out of everything else;
  in `data.json` it has `yielded: true`.

## Usage

Summed over all step executions of the Attempt, Sub-agents and Advisors
included. Checked against the runtime's own remaining-budget counter.

- **Effective tokens**: input without cache reads, plus output. This is what
  the token limit counts. **All tokens** includes cache reads and mostly shows
  how long the conversations were.
- **Cost**: reported tokens × the prices pinned in the Workflow Configuration.
  Not a provider bill. A gateway that does not report cache writes makes it an
  upper bound.
- **Tool calls**: the metered count, Sub-agents included.
- **Delegated work**: the share spent by Sub-agents and Advisors. The runtime
  books both in one cell; the counts in brackets tell which it was. An Advisor
  can run on a much more expensive model, so a triage with few tokens can cost
  more than an implementation.
- An interrupted or running step leaves no usage record. Such Attempts are
  named in the notes, and their figures are a lower bound.

## Limits

The `task-limits` table has a row per task and Workflow and a column per limit,
named as in `workflow.yml`. Each cell is `used / limit` of the one Attempt that
came closest, because limits apply to an Attempt and not to a task: cells of one
row can come from different Attempts, and they do not add up to the task's
totals. `– / 64` means that the use is unknown, `–` that the limit is not set.
The columns that need a word:

- **step limits**: Step Allowances (`steps.<step>.limits`), summed over the
  executions of a step.
- **max-executions**: the step closest to its bound. Steps that may run only
  once are left out. At the bound the step has run, but a next entry is refused.
- **max-parallel-subagents**: most Sub-agent conversations open at one moment.
  Reaching it is the setting at work, so it is never bold.
- **output-cap-tokens**: the longest single model response.
- **max-automatic-pickups**, **max-resumes**: the counter of the series.

Under the table are the limits whose use the archives do not carry: worker
settings, and constants in coding-agent's code. The constants are read from the
release installed in the Worker now, so an Attempt from before an upgrade may
have run under others; every other limit is the one the Attempt recorded. For a
stopped Worker the constants are missing.

- **attempt**: the Attempt Ceiling, four meters (cost, effective tokens, tool
  calls, wall clock). Wall clock is the whole Attempt.
- **work-pool**: the ceiling minus what is reserved for the handoff step. This
  is the bound ordinary steps really hit, so it can be tighter than `attempt`.
- **step**: a Step Allowance, summed over all executions of that step.
- **context**: the largest request of a step against its soft threshold (else
  hard, else the model pin's). Crossing it is not overspending: `soft` hands
  the work over to a next round. The usable threshold is about 2,000 tokens
  below the configured one, so 99% can already be a crossing.
- **max-rounds**: how many model responses one Sub-agent or Advisor
  conversation may take. It does not bound the main conversation. It is set per
  model pin, `models.<pin>.max-rounds` in the instance's `workflow.yml`:
  Sub-agents use the pin of their Workflow, an Advisor its own. A pin without it
  gets coding-agent's default of 8. At the bound the conversation is **cut off
  without a report**: its work is paid for and lost, and the caller carries on
  without it. In `implement` that is a code review that did not happen, although
  the Attempt still ends `completed`. The table has a row per limit value, so a
  changed setting shows as before and after.
- **Relay max-rounds** is a different setting with the same name
  (`outcomes.<outcome>.relay.max-rounds`): how many times one Workflow may hand
  over to another in a series. Shown only when a bounded Relay was taken.
- **Limits that changed the course**: `limit-exceeded`, a crossed context
  threshold, a refused entry to a step whose allowed executions were used up, or
  a Sub-agent or Advisor cut off by `max-rounds`. Only these had an effect; a high percentage alone did not.

## Time

- **Attempt duration**: from Claim to finalisation. The sum is Worker time, not
  elapsed time: Workers run in parallel.
- **model**: waiting for model responses, parallel ones counted once.
  **tools**: the rest of the agent steps (commands, tests, edits).
  **operations**: steps without a model (validation, push, pull request).
- Time between Attempts, or an issue waiting in the Queue, is not measured.

## Course

- **First validation passed**: the first `validate` or `check` of an Attempt
  passed every command. The best cheap signal of implementation quality here,
  but it measures only what the repository's checks cover.
- **Path**: steps in order; routine results are left out, so `step:result`
  marks what went differently. `×2` is a repeated step.
- **Outcomes** are the backend's own words. `completed` means that the Workflow
  reached its good end, not that a pull request was merged: use `--github` for
  that. A `merge` can end `unfinished` just because CI was still running, and
  `triage` ends `unfinished` when it hands the decision to a human, which can
  be the right answer.

## Comparisons that mislead

- Across Workflows: triage, implement and merge differ by nature. Compare
  Workers only within one Workflow; Workers often run different ones.
- Across periods with a changed model, prices or limits: check `model` and the
  limit values in `data.json` first.
- Small groups: with fewer than about 10 Attempts give the individual values,
  not a trend.
- Cost per task depends on the size of the task. With `--github` the added
  lines give a rough scale, no more than that.

## Fields of data.json

`scope`, `gaps`, and `attempts[]`. Per Attempt: `context`, `instance`,
`repository`, `attempt_id`, `workflow`, `issue`, `task`, `title`, `status`,
`reason`, `started_at`, `finished_at`, `duration_seconds`, `yielded`,
`pull_request`, `github`, `model`, `advisor_models`, `steps[]` (step, n,
result, seconds), `usage`, `usage_by_step`, `delegated`, `limits[]` (scope,
dimension, used, limit, ratio), `context_use[]`, `limit_events[]`, `task_limits` (setting → used, limit, at), `unmeasured_limits`, `time`,
`validation[]`, `advisor_endings`, `transcript` (tools, sub-agent and advisor
counts), `rounds[]` (role, pin, rounds, limit, ending), `relay_rounds[]`, `pin` (automatic pickups and CI resumes used / allowed), and
`archive`: the local directory with the raw evidence.
