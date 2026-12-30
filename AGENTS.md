# Agent Forge

This repository hosts configuration and skills for dedicated Docker Compose
instances of [simple-coding-agent](https://github.com/lbacik/simple-coding-agent).
The agent implementation is developed separately and fetched at image build
time. Each instance targets one GitHub repository.

## Instance location

Create every instance in `agent-instances/agent-<name>/`. The entire
`agent-instances/` directory is ignored by Git; keep generated deployments and
their secrets there.

The bundled skills originate from `../simple-coding-agent-env` and are adapted
to the `agent-instances/` layout. Reference instances they name are in the
sibling `../simple-coding-agent-env` project, if available. Treat it as
reference material; make this project's instance changes here.

## Creating instances

For requests to create or configure an agent for a repository, read and use
[create-agent](.agents/skills/create-agent/SKILL.md). It owns the scaffolding,
stack analysis, runtime versions (derived from upstream, not pinned per
instance), credentials, and validation workflow. For instances
with bundled services, also read its
[bundled-services reference](.agents/skills/create-agent/references/bundled-services.md).
For the model and its route (Meta, Anthropic, or a LiteLLM gateway), read its
[model-backend reference](.agents/skills/create-agent/references/model-backend.md).
For a Pool of several Workers or a GitHub login shared with another instance,
read its [pools reference](.agents/skills/create-agent/references/pools.md).
To upgrade an existing coding-agent instance to the v3 derived-image layout
(e.g. "upgrade the sandbox agent to v3"), follow "Upgrading an existing
coding-agent Instance" in its
[coding-agent reference](.agents/skills/create-agent/references/coding-agent.md).

Use the skill's templates and write a repository profile that mirrors the
target's gating CI checks. Keep the profile local to the instance. If the model
needs service configuration, align its container environment with the profile
as described by the skill.

## Building and starting

Run Compose commands from the selected instance directory:

```bash
cd agent-instances/agent-<name>
docker compose config -q
docker compose build
docker compose up -d
```

Run the build and start steps when requested or already authorized by the user.
After Dockerfile, baked-in profile, or (coding-agent) `workflow/` changes,
rebuild before recreating the container. Validate changes using the skill's
applicable checks and report which checks were run, which passed, and which
remain unverified. The repository root has no shared application test suite or
Compose deployment.

## Managing Pools

To add, remove, stop or resume Workers of an existing instance, or to send
`next issue` to one Worker, read and use
[manage-pool](.agents/skills/manage-pool/SKILL.md). It owns Worker numbering,
the order for a login's first N>=2, and the Claim checks before removal.

## Operating instances

To stop or resume a Worker (drain and reopen Intake) or read back a
committed Operator Command, read and use
[operate-agent](.agents/skills/operate-agent/SKILL.md). It owns Operator
Commands on both paths — the contract path through `agentfleet` and the
legacy `agentctl` path for unlabelled instances — separate from the
read-only diagnosis in `debug-agent`. Every command runs only on the
operator's explicit request with a confirmed target. The helpers default to
`orbstack`; pass `--context <name>` for another context.

## Dashboards

To deploy, upgrade or check an agent-dashboard on a Docker context, or to
manage its Operator accounts and sign-in access, read and use
[deploy-dashboard](.agents/skills/deploy-dashboard/SKILL.md). A dashboard
deployment lives in `dashboards/<context>/` (git-ignored) and never under
`agent-instances/`. Its Set-password links are one-time credentials, and its
`state` volume is deleted only on the user's explicit authorization.

## Orchestrators

To deploy, upgrade, configure, stop or check an agent-orchestrator on a
Docker context, read and use
[deploy-orchestrator](.agents/skills/deploy-orchestrator/SKILL.md). An
Orchestrator deployment lives in `orchestrators/<context>/` (git-ignored).
Only one Orchestrator manages a host. Its state volume persists RUN,
Selection, Priority, the Running limit and the Operation log across restarts
and upgrades. The panel requires a protected access route.

## Debugging instances

For startup failures, unsuccessful issue attempts, logs, state, or questions
about an agent's behavior, read and use
[debug-agent](.agents/skills/debug-agent/SKILL.md). Read its
[log-layout reference](.agents/skills/debug-agent/references/log-layout.md)
before inspecting attempt files.

The diagnostic helpers find `agent-instances/` from their own location, so they
work from any working directory. For example, from the project root:

```bash
.agents/skills/debug-agent/scripts/locate-agent.sh <name> [issue-number]
```

Use the Docker context selected by the user consistently for diagnosis and
operations. The helpers default to `orbstack`; pass `--context <name>` for another
context. Identify the instance, context, and relevant run in diagnostic reports,
and support the root cause with the specific logs or events.

Treat persistent agent data as read-only during diagnosis. State changes and
volume deletion require explicit user authorization. Keep credentials out of
tool output and reports.

## Reporting on work

For a report, statistics, a comparison or a quality assessment of what Workers
did (by context, instance, dates, issues, Workflow or outcome), read and use
[report-agent](.agents/skills/report-agent/SKILL.md). It is read-only and writes
to `reports/` (git-ignored). Assess quality only when the user asks for it.

## Change boundaries

Edit shared scaffolding and diagnostics in `.agents/skills/`; `.claude` is a
symlink to `.agents`, so both paths expose the same files. Edit deployment
configuration inside the selected `agent-instances/agent-<name>/` directory,
dashboard deployments inside `dashboards/<context>/`, and Orchestrator
deployments inside `orchestrators/<context>/`. Upstream agent fixes belong
in the separate `simple-coding-agent` checkout.

Keep [README.md](README.md) aligned with changes to the user workflow or instance
layout.

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues (`lbacik/agent-forge`) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
