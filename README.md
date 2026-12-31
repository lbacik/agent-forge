# Agent Forge

Agent Forge is a clean starting point for creating and operating dedicated
agent instances for GitHub repositories: [simple-coding-agent](https://github.com/lbacik/simple-coding-agent)
by default, [coding-agent](https://github.com/lbacik/coding-agent) on request.
It follows the same workflow as the sibling
`../simple-coding-agent-env` project: create an agent with `create-agent`, build
its Docker image, start it with Docker Compose, change its Workers with
`manage-pool` (simple-coding-agent only), stop and resume them with
`operate-agent`, investigate problems with `debug-agent`, report on their work with
`report-agent`, watch them in
an agent-dashboard deployed per Docker context with `deploy-dashboard`,
and coordinate selected Workers with an agent-orchestrator deployed via
`deploy-orchestrator`.

Each instance targets one repository and has its own toolchain, repository
profile and configuration. It runs one or more Workers (containers), each
with its own persistent Docker volume. The agent's source is fetched from
upstream at build time.

## Project layout

```text
agent-forge/
├── .agents/skills/
│   ├── create-agent/          # Instance scaffolding instructions and templates
│   ├── manage-pool/           # Add, remove, stop and resume Workers of an instance
│   ├── operate-agent/         # Operator Commands (stop, resume, next-issue, handoff, recovery, errors-reset, command lookup) and helper
│   ├── debug-agent/           # Diagnostics instructions and helper scripts
│   ├── report-agent/          # Numeric (and on request qualitative) reports on finished work
│   ├── deploy-dashboard/      # One agent-dashboard per Docker context: helper and instructions
│   └── deploy-orchestrator/   # One agent-orchestrator per Docker context: helper and template
├── .claude -> .agents        # Exposes the same skills to Claude Code
├── .gitignore
├── CONTEXT.md                # Domain glossary (Instance, Worker, Pool, ...)
├── README.md
├── docs/adr/                 # Architecture decisions
├── agent-instances/          # Local instances; ignored by Git
│   └── agent-<name>/
│       ├── Dockerfile
│       ├── compose.yaml          # One service per Worker: agent, agent-2..N
│       ├── simple-coding-agent-profile.yml
│       ├── .env.example
│       ├── .env
│       ├── agent-entrypoint.sh   # Optional, for bundled services
│       ├── compose.litellm.yaml  # Optional, joins every Worker to a LiteLLM gateway network
│       └── .env.worker-<n>       # Optional, a Worker's own GITHUB_TOKEN
├── dashboards/               # Local dashboard deployments; ignored by Git
│   └── <docker-context>/
│       ├── docker-compose.yml       # Fetched from agent-dashboard at the pinned ref
│       ├── docker-compose.lan.yml   # Fetched; used by the lan profile
│       ├── .env.example             # Fetched
│       ├── docker-compose.forge.yml # Forge overlay: build from the upstream git context at DASHBOARD_REF
│       ├── .upstream-ref            # The ref the files were fetched at
│       └── .env                     # COMPOSE_FILE, DASHBOARD_REF, DOCKER_GID, access profile
├── reports/                  # Generated work reports; ignored by Git
└── orchestrators/            # Local Orchestrator deployments; ignored by Git
    └── <docker-context>/
        ├── compose.yaml             # Fetched from upstream at ORCHESTRATOR_REF (v0.1.5+)
        ├── compose.forge.yaml       # Pinned Git build, image tag and healthcheck
        ├── compose.proxy.yaml       # Fetched optional upstream reverse-proxy overlay
        ├── .env.example             # Fetched upstream settings example
        ├── .upstream-ref            # The ref the deployment files came from
        ├── compose.local.yaml       # Optional local overrides
        └── .env                     # ORCHESTRATOR_REF, DOCKER_GID, access profile, port, polling settings
```

**Create all instances inside `agent-instances/`.** The entire directory is
ignored by Git, including generated configuration and secrets. There are no
preconfigured instances in this starting version; keep backups of local
configuration separately if needed.

A `coding-agent` instance holds a different layout: `compose.yaml` (the
build-only `engine` base, the labelled `worker` — plus `worker-2` when it
runs both Workflows with one Worker each — and the unlabelled `agent` and
`validate` one-off seats on the derived image), `Dockerfile` (the derived
deployment image, rendered from its template),
`workflow/workflow.yml` (a `version: 4` Workflow Configuration with a
`skills:` block, declaring the `implement` Workflow, the `triage`
Workflow, or both) with its `workflow/prompts/*.md` prompt files and
reviewed `workflow/skill-policy.json`, `.env`/`.env.example` — plus
`workflow/project-profile.yml` only when you choose an Instance-supplied
Project Profile — and no `simple-coding-agent-profile.yml`, no
`compose.litellm.yaml` and no `.env.worker-<n>`
(one Worker per selected Workflow at creation, more added later with
`manage-pool`, each with its own state volume, and no Worker id; see the [`create-agent`](.agents/skills/create-agent/SKILL.md)
skill, its `references/coding-agent.md` and
`docs/adr/0005-coding-agent-workers-settle-claims-through-the-claim-comment.md`). Each
Worker's Workflow is set by `--workflow` in its own stanza. The
`workflow/` package is baked into the derived image and verified there at
build time, so any edit under `workflow/` needs `docker compose build`
before the containers are recreated. A gateway pin whose `url` names a
Docker service adds `compose.coding-agent.litellm.yaml`, which attaches
the Workers using such a pin — and only those — to the gateway's network.

To move an older `coding-agent` instance (a mounted `version: 2` Workflow
Configuration) to this layout, see `references/coding-agent.md`, "Upgrading
an existing coding-agent Instance".

## Prerequisites

- Docker with BuildKit and Docker Compose v2.17 or newer, for additional build
  contexts.
- A coding assistant with access to the included skills.
- Access to the target repository and a GitHub token with read/write permissions
  for its contents, issues, and pull requests.
- The model API credentials required by the generated configuration
  (`META_API_KEY` for the default Meta backend; from simple-coding-agent
  v0.3.2, `MODEL_API_KEY` with `MODEL_BASE_URL`/`MODEL_AUTH_MODE` selects
  another backend, see `.env.example`). For `muse-*` models `create-agent`
  recommends a LiteLLM gateway, which restores Meta prompt caching: the gateway
  runs separately on a shared Docker network, the agent holds only its master
  key as `MODEL_API_KEY`, and `COMPOSE_FILE` in `.env` adds
  `compose.litellm.yaml` to attach the agent to that network. Anthropic models
  connect directly. A `coding-agent` instance instead sets, alongside
  `GITHUB_TOKEN`, every model key its Workflow Configuration's pins name
  (the `implement` pin; the `triage` pin and its Advisor pin), each pin on
  its own route: `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` for a direct
  `provider:` pin, `LITELLM_PROXY_API_KEY` for a LiteLLM `gateway:` pin
  (the Meta `muse-*` route, or another model, through the gateway); a
  gateway `url` naming a Docker service additionally joins the Workers
  using it to the gateway network through
  `compose.coding-agent.litellm.yaml`. Each Worker receives only its own
  pins' keys. Values live only in `.env`.

## Workflow

### 1. Create an agent

Ask your coding assistant to use the
[`create-agent`](.agents/skills/create-agent/SKILL.md) skill, specifying the
target repository and destination. For example:

```text
Use create-agent to create an agent for https://github.com/owner/repository
in agent-instances/agent-repository-sid/.
```

**Instance names.** A new instance is named `agent-<project>-<suffix>`.
`<project>` is the product name (not always the GitHub repository name),
confirmed with you when it is not obvious. `<suffix>` is mandatory and names
the engine backend: `sid` for `simple-coding-agent`, `rex` for
`coding-agent` (the skill keeps this mapping in one table, in its step 0).
The short name `<project>-<suffix>` is also the Managed Instance name, and
Worker ids are `<project>-<suffix>-<n>`: `agent-repository-sid` with two
Workers runs the Managed Instances `repository-sid` and `repository-sid-2`,
with the Worker ids `repository-sid-1` and `repository-sid-2`. Existing
instances without a suffix, such as `agent-battles` or `agent-jsonhub-api`,
keep their names; nothing is renamed.

The skill first asks which engine backend to deploy: `simple-coding-agent`
(default) or `coding-agent`. The backend selects the deployment adapter while
target identification, token verification and the report stay shared. Choosing
`coding-agent` scaffolds the adapter described in the skill's
`references/coding-agent.md`: the `engine` service builds the `deployment`
target of coding-agent's git repository at the ref named by
`CODING_AGENT_REF` (default `main`), the derived image builds FROM it and
bakes the instance's `workflow/` package (`workflow.yml`, `prompts/`, the
reviewed `skill-policy.json`) with its prepared Skill Bundle (validating
the file once per declared Workflow), each labelled Worker runs its own
Workflow with the full v3 `agent run` invocation, and `agent`/`validate`
stay available as unlabelled one-off seats on the same derived image
against the first Worker's state volume. A bare `docker compose up -d`
starts only the Workers: `engine` has `scale: 0` and the one-off seats sit
in the `tools` profile. `docker compose run --rm agent ...` and
`run --rm validate` work without `--profile`. To list every service, run
`docker compose --profile '*' config --services`. There is no stack block — the toolchain is fixed by coding-agent's Supported
Toolchain Matrix.

For a `coding-agent` instance the skill asks which Workflows to declare
and which one each Worker runs:

- `implement` (default): issue in, pull request out — readiness,
  validation, self-review and a pull request, as before.
- `triage`: issues labelled `needs-triage` go through the `triage` skill
  (with `grilling` and `domain-modeling`) and end labelled
  `ready-for-agent` (with an agent brief), `needs-info` (with triage notes)
  or `ready-for-human` (with a recommendation, also for `wontfix`). The
  questions the skill would put to the maintainer go to an Advisor, a
  second, stronger pin (for example muse for triage, Opus as the Advisor).
  Every result posts its document, then pushes what the skill wrote
  (`CONTEXT.md`, ADRs, `.out-of-scope/`) and opens a draft pull request
  with the same document. Two policy prompts, rendered with the instance
  from the skill's `assets/prompts/`, answer the skill's interactive parts.
  Needs `CODING_AGENT_REF` `v0.5.1` or newer; the skill refuses an older
  ref (before `v0.5.1` every Attempt needs a Project Profile, so `triage`
  fails on repositories without one). `triage` itself needs no Project
  Profile.
- both: one Worker for either, or two Workers, `worker` and `worker-2`,
  one per Workflow.

A Workflow that validates (with today's template, `implement`) needs a
Project Profile, its Validation Contract. By default it is the target
repository's own `docs/agents/project-profile.yml`; a Worker on such a
Workflow refuses to start without it. When the repository has none, the
skill stops and asks you to choose: (a) commit
`docs/agents/project-profile.yml` to the target repository yourself, after
which the skill checks again (preferred), or (b) let the skill write an
Instance-supplied `workflow/project-profile.yml` that mirrors the
repository's gating CI checks. Option (b) adds `target.profile` to
`workflow.yml`, the image bakes the file, and the build fails when the
profile is broken or its toolchain is outside the image's Supported
Toolchain Matrix. For a `triage`-only instance the skill runs no profile
check and asks nothing about a profile.

Its Skill Bundle covers the declared Workflows. The reference bundle
(`implement` alone) keeps coding-agent's reviewed `skill-policy.json`
byte for byte. Any bundle with `triage` gets its policy drafted before the
image builds: the skill installs the declared skills and runs
`agent draft-skill-policy` in a one-off container on the engine base
image, shows you the review report, and writes each placeholder decision
(file disposition, reference classification, reasons) only after you
approve it; it never approves anything itself
(`docs/adr/0004-forge-drafts-skill-policy-operator-approves.md`).

Before scaffolding, the skill checks the Fleet on the target Docker context
(the context the instance will run on, `orbstack` unless the user names
another): it lists the Fleet with `agentfleet ls` and reads `identity` of
every Managed Instance — including stopped ones through Offline Read inside
`agentfleet` — comparing each Target Repository case-insensitively, and it
scans legacy instances' env files for `TARGET_REPO` (file names only, never
reading or printing tokens). A repository holds at most one instance per
engine backend, apart from a contract Pool
(`docs/adr/0003-one-instance-per-backend-without-label-checks.md`), so only
an instance of the **same** backend can refuse the new one. Such an instance
refuses unless both sides form a contract Pool: every existing Managed
Instance of that backend on that repository on the target Docker context
reports `pool` in `identity.capabilities` and the new Instance will advertise
it (`simple-coding-agent` at an `AGENT_SRC_REF` speaking the contract,
minimum `v0.9.0`, with a Worker id for every Worker). `coding-agent` never
advertises `pool`, so a second `coding-agent` instance on one repository is
always refused. An unlabelled legacy env-scan match is a `simple-coding-agent`
instance (the `coding-agent` adapter always renders discovery labels), so it
always refuses a new `simple-coding-agent` instance. A short name already
present in the Fleet refuses with a request for another name.

An instance of a **different** backend on the same repository never refuses,
on any Docker context: for example a `coding-agent` instance running a
`triage` Workflow next to a `simple-coding-agent` instance that implements
the `ready-for-agent` issues. The skill names that instance (name, backend,
context or path) and asks you once to confirm the pairing. It does not read
or compare either instance's selection labels: keeping the two Queues
apart, or deliberately not, is your responsibility, and the creation report
says so. On one shared GitHub login, overlapping labels can cause double
work, because the Claim cannot tell the two engines apart.

The skill then inspects the target repository's stack and CI, prepares its Docker
toolchain, and writes a local profile containing dependency setup and validation
commands. The profile should mirror the repository's gating CI checks. Both
backends bundle all dependencies needed by those checks in the Worker image,
including required tools, extensions and services such as MySQL or Redis.
Each validating Worker starts its services on loopback inside its own
container, so an orchestrator can start the Worker independently. Validate the
image against a clean target checkout with its bundled services.

Review the generated `.env` and supply any missing credentials before starting
the agent. `AGENT_SRC_REF` selects the upstream agent branch, tag, or commit and
defaults to `main`. Runtime versions are not pinned per instance: upstream at
`AGENT_SRC_REF` decides `claude-agent-sdk` (its `pyproject.toml`), and the
Claude Code CLI is the one bundled in that SDK release. To upgrade, move
upstream or `AGENT_SRC_REF` and rebuild; do not set `CLAUDE_AGENT_SDK_VERSION`
in `.env`. (A `coding-agent` instance names its ref `CODING_AGENT_REF` instead,
default `main`, read from the `engine` service's git URL; its toolchain and
its prepared Skill Bundle follow the same ref through the derived image —
rebuild after changing it, or after any edit under `workflow/`.)

**Conflict requeue (optional, off by default).** When the published pull
request of an issue falls behind its base branch and reports a conflict, the
issue can come back to the Queue on its own instead of waiting for a human.
To enable it, uncomment `MAX_CONFLICT_ATTEMPTS` in `.env` and set it to N:
`0` (the default) turns the path off entirely, and N is the number of
consecutive failed Conflict attempts on one issue before the Worker escalates
it with the `ready-for-human` label. A Conflict attempt is cheap: with no
model call, the Worker rebases the issue's `agent/issue-N` branch onto the
base, runs setup plus one profile check, and force-pushes only when green.
The Queue claims an issue carrying the `merge-conflict` label ahead of other
work; the Worker applies that label itself when it sees a conflicting branch,
and a human may also apply it by hand with the same effect. After N
consecutive failures the Worker adds `ready-for-human` and never removes it —
hand the issue back by removing the label, which requeues it with a fresh
budget. The setting is independent of `PR_AUTO_MERGE`: conflicts block manual
merges too. It needs an upstream agent that contains the feature
(`AGENT_SRC_REF` v0.6.0 or newer; `main` tracks upstream).

**Pools (several Workers).** An instance runs one Worker by default; ask
`create-agent` for N to get a Pool of N Workers taking issues from the same
Queue. A `coding-agent` instance runs `worker` and further Workers
`worker-<n>`, each on one Workflow; several may share one Workflow,
because coding-agent's Claim Comment settles a Claim between Workers on
one login. Nothing below about Worker ids, `claimed-by:*` Claim markers or
logins applies to it. coding-agent does not advertise `pool`, so every
Worker beyond the first departs from the operator contract's rule for a
second instance on one repository; the report says so
(`docs/adr/0005-coding-agent-workers-settle-claims-through-the-claim-comment.md`). A Pool is
always one backend: an instance of another backend on the same repository is
a pairing (see the Fleet check above), not a Pool member. A Pool is one instance and one Compose project, so it runs on one Docker
context (with one model backend for simple-coding-agent; a coding-agent
Pool may use one route per pin); Workers on another host or backend are a
separate instance (see `docs/adr/0002-one-pool-per-docker-context-without-swarm.md`).
In `compose.yaml` the first Worker is the service `agent` with the volume
`agent_data`; further Workers are `agent-2..N` with the volumes `data_2..N`.
They share one image, built once by the `agent` service, and the settings of
the `x-worker` anchor, including per-Worker limits (1.5 CPUs, 3g memory — an
estimate — and 1024 PIDs) that `WORKER_CPUS`, `WORKER_MEM_LIMIT` and
`WORKER_PIDS_LIMIT` in `.env` override.

Workers sharing one GitHub login are told apart by their Worker id
(`WORKER_ID`, `<short-name>-<n>`, e.g. `repository-sid-2`), set per Worker in
`compose.yaml` together with the commit author `Claude Code (<worker-id>)`.
It is set when the instance has two or more Workers or shares its login with
another instance of the same backend on the same repository; `create-agent`
looks for such an instance and asks. Worker ids need simple-coding-agent v0.7.0 or newer, and
two or more Workers on one login need v0.9.0 or newer (the startup recovery
fix of lbacik/simple-coding-agent#364). Never run Workers
of different Claim protocol versions on one login: stop and drain every
Worker on the login, upgrade and set `WORKER_ID` on all of them at once, and
only then add Workers. The `create-agent` skill describes the order in
`references/pools.md`; `manage-pool` carries it out for an existing instance.

**Contract discovery labels.** When the `AGENT_SRC_REF` the instance builds
from speaks the operator contract (its `agentctl` answers
`agentctl --contract 1`), every managed Worker service (`agent` and
`agent-2..N`) carries four Compose `labels:` — contract major `1`, the
Managed Instance name (`<short-name>`, or the Worker id `<short-name>-<n>`
for Worker n ≥ 2), exec user `agent` and the engine backend
(`simple-coding-agent`, or `coding-agent` on that adapter) — so
contract consumers route the instance to the contract path. The labels are
never baked into the image, and one-off containers are never labelled.
Release tags `v0.9.0` or newer (the first contract-speaking release,
simple-coding-agent#334) and `main` render with labels; older tags render
without labels, staying on the legacy path exactly as today; any other
branch or commit SHA renders with labels when that checkout contains
`simple_coding_agent/contract_adapter.py`. A `coding-agent` instance's Workers
always carry the four labels (`backend: coding-agent`; `worker-2` as
`<short-name>-2`); until that backend
ships its contract producer (step 4), its identity and readiness report as
unverified. Once the operator starts a contract
instance, the creation report carries `agentfleet identity` (backend,
repository, contract major, capabilities) and readiness (`instance.state`
other than `starting`); a Pool of N ≥ 2 Workers on the contract path needs
`pool` in `identity.capabilities`.

### 2. Build

Run Compose commands from the instance directory:

```bash
cd agent-instances/agent-repository-sid
docker compose config -q
docker compose build
```

Each instance builds independently. There is no root-level Compose deployment
or shared build command. Its repository profile is baked into the image, so
profile or Dockerfile changes require a rebuild.

### 3. Start

```bash
docker compose up -d
```

Check the container and its startup logs:

```bash
docker compose ps
docker compose logs --tail=100 -f
```

The generated `compose.yaml` sets `init: true` so that Docker's init reaps
processes orphaned by the agent's tools; without it, every attempt eventually
fails once the container runs out of process IDs. Instances created before
this setting need `init: true` added to their `agent` service, then
`docker compose up -d`.

The named `agent_data` volume (`data_2..N` for further Workers) stores the
working repository, state, and attempt logs under `/data` in the container.
These persist across container recreation.

After rebuilding an updated image, run `docker compose up -d` again to apply it.

For `coding-agent` Workers managed by an orchestrator, put `--config`,
`--state-dir` and `--workflow` in the Compose `command`. The stopped-Worker
Queue Probe reads these flags from Docker's `Config.Cmd`. To apply a
Compose-only change to a stopped Worker, run
`docker compose create --no-build --force-recreate worker` and leave startup
to the orchestrator. Verify the queue read for each affected Worker with
[`agentfleet queue`](.agents/skills/create-agent/references/coding-agent.md#stopped-worker-queue-probe)
while it is stopped.

To stop the deployment:

```bash
docker compose down
```

This preserves the named volumes. Adding `-v` deletes the volumes of every
Worker and their agent data.

To run an instance with an alternative configuration, such as `.env.claude` for
the Anthropic API, copy `.env`, change the differing settings and set
`AGENT_ENV_FILE=.env.claude` in the copy. Then pass the file to every command:

```bash
docker compose --env-file .env.claude build
docker compose --env-file .env.claude up -d
```

`--env-file` alone replaces `.env` only for interpolation in `compose.yaml`;
`AGENT_ENV_FILE` makes the container load the same file. Both configurations
share the container and the `agent_data` volume unless you also pass a separate
project name with `-p`.

An instance that uses a LiteLLM gateway needs no extra flags: `COMPOSE_FILE`
in its env file makes every `docker compose` command load
`compose.litellm.yaml` as well
(`compose.coding-agent.litellm.yaml` on a `coding-agent` gateway pin, which
attaches only the Workers using that pin).

### 4. Manage a Pool

Ask your coding assistant to use the
[`manage-pool`](.agents/skills/manage-pool/SKILL.md) skill to change the
Workers of an existing instance. For example:

```text
Use manage-pool to add a Worker to agent-instances/agent-repository-sid on the
rpi5 context.
```

It covers adding a Worker (on the shared login, or with its own GitHub
account in `.env.worker-<n>`; for a `coding-agent` instance, `worker-2` on
the declared Workflow the first Worker does not run, after asking which),
removing one, stopping and resuming one Worker or the whole Pool, and
`next issue` for a chosen Worker, including the order above when a login
gets its second Worker. The stop, resume and
`next issue` submissions themselves go through `operate-agent` (next
section). Every change waits for
your go-ahead, a Worker holding a Claim is never removed, and volumes are
deleted only by you.

### 5. Operate an instance

Ask your coding assistant to use the
[`operate-agent`](.agents/skills/operate-agent/SKILL.md) skill to stop or
resume a Worker and to read back a committed Operator Command. For example:

```text
Use operate-agent to stop agent-instances/agent-repository-sid on the rpi5
context.
```

`stop` drains the Worker (the active attempt finishes, then Intake closes);
`resume` reopens Intake. Neither ever stops or starts a container. Every
command runs only on your explicit request with a confirmed target
(instance, repository, backend, effect), carries the Target Repository and a
request ID, and reports its acknowledgement (`accepted` vs `completed`,
`superseded`, `not_fulfilled`). Read-only diagnosis stays in `debug-agent`.

### 6. Debug problems

Ask your coding assistant to use the
[`debug-agent`](.agents/skills/debug-agent/SKILL.md) skill. Include the instance,
issue number when applicable, and Docker context if it runs on another host:

```text
Use debug-agent to investigate agent-instances/agent-repository-sid.
Check the latest run for issue #42 on the orbstack context.
```

The skill examines startup logs, persisted state, attempt events, and validation
output to identify whether the problem comes from the target repository, the
instance configuration, or the upstream agent.

The bundled diagnostic helpers find instances in `agent-instances/` from their
own location, so they work from any working directory. For example, from the
project root:

```bash
.agents/skills/debug-agent/scripts/locate-agent.sh repository 42
```

They default to the `orbstack` Docker context; pass `--context <name>` for another
context.

### 7. Report on agents' work

Ask your coding assistant to use the
[`report-agent`](.agents/skills/report-agent/SKILL.md) skill and name any scope:
a Docker context, an instance or Worker, dates, issues, pull requests or a
Workflow.

```text
Use report-agent: what did coding-agent-mini-rex do on mini yesterday, and how
close to its limits did it get?
```

Every report opens with a table of each task against each limit set in
`workflow.yml` or in coding-agent's code, such as `max-rounds`. It then covers
outcomes, time, tokens, cost and the pull requests delivered. An assessment of the quality of the work is made
only on request, against the criteria you give. The script also runs on its own
and writes `report.md`, `data.json` and `attempts.csv` to `reports/<time>/`:

```bash
.agents/skills/report-agent/scripts/report.py --context mini --since yesterday
```

It covers contract Workers; usage and limits are available for `coding-agent`
only. It needs `agentfleet` (see [Operator contract](#operator-contract)) and
Python 3.12 or newer.

### 8. Deploy a dashboard

Ask your coding assistant to use the
[`deploy-dashboard`](.agents/skills/deploy-dashboard/SKILL.md) skill to run
an [agent-dashboard](https://github.com/lbacik/agent-dashboard) on one
Docker context. For example:

```text
Use deploy-dashboard to deploy the dashboard on the rpi5 context.
```

One dashboard serves one Docker context and shows the labelled Managed
Instances on it. Its deployment lives in `dashboards/<context>/`, never in
`agent-instances/`. The skill confirms the context, agrees an access profile
with you, and drives the helper (default context `orbstack`):

```bash
h=.agents/skills/deploy-dashboard/scripts/dashboard.sh
$h --context rpi5 init --ref v0.5.0       # tunnel profile off orbstack, local on it
$h --context rpi5 up                      # config -q, then up -d --build --wait
$h --context rpi5 account add alice --role controller
$h --context rpi5 tunnel                  # prints ssh -L <port>:127.0.0.1:<port> <host>
```

`--ref` is an agent-dashboard tag or a full commit SHA; branches and short
SHAs are refused. The compose files are fetched from upstream at that ref and
the image builds on the target daemon from the same ref. The access profiles
are `local` (workstation), `tunnel` (sign-in over an SSH tunnel), `lan`
(behind a TLS reverse proxy on an existing proxy network) and `readonly` (no
sign-in, Control off, trusted network only). `account add` prints a one-time
Set-password link: it is for you only. `upgrade --ref` moves to another ref
and keeps `.env` and the `state` volume, `status` checks health, Docker socket
access and accounts and lists the unlabelled containers the dashboard will
not show, and `down` never removes volumes.

### 9. Deploy an Orchestrator

Use the [`deploy-orchestrator`](.agents/skills/deploy-orchestrator/SKILL.md)
skill to run [agent-orchestrator](https://github.com/lbacik/agent-orchestrator)
on one Docker context. It discovers running and stopped contract Workers
on that host and, with RUN on, manages the selected Workers within a
Running limit.

```bash
h=.agents/skills/deploy-orchestrator/scripts/orchestrator.sh
$h --context rpi5 init --ref v0.1.6
$h --context rpi5 up
$h --context rpi5 status
```

The helper defaults to `orbstack`. Each deployment lives in
`orchestrators/<context>/`. The helper detects the daemon's socket group
during initialisation. Starting with v0.1.5, it fetches upstream
`compose.yaml`, optional `compose.proxy.yaml` and `.env.example` at a release tag or full commit SHA.
A Forge overlay builds the upstream Dockerfile on the selected daemon and
adds an HTTP healthcheck. In v0.1.6 upstream uses the default bridge network
and publishes the panel on the Docker host's `127.0.0.1:18000` by default.
The helper keeps compatibility with the host-networked v0.1.5 and older
refs that use the legacy Forge template.

The direct access profile supports local access or an SSH tunnel. The
proxy profile enables the upstream proxy overlay for an existing reverse
proxy on a shared Docker network:

```bash
$h --context rpi5 init --ref v0.1.6 --profile proxy \
  --proxy-network main --virtual-host orchestrator.example.com \
  --letsencrypt-host orchestrator.example.com
```

Use the real network and hostname of your proxy. Manage the proxy itself
through [infrastructure-builder](https://github.com/lbacik/infrastructure-builder).
The Orchestrator panel requires protected access even with TLS.

`upgrade --ref <tag|sha>` refreshes the upstream files, builds and recreates
with the new ref while retaining local `.env` settings,
`compose.local.yaml` overrides and the `orchestrator-data` volume.
Edit `.env` and use `apply` to change settings such as the host port, access profile or supported polling
intervals with the existing image. `down` stops the Orchestrator and keeps
its state. The persisted RUN switch can restore Worker management after a
restart. Fresh state starts with RUN off.

## Continuous integration

Every pull request runs the template render check
([`render-check.yml`](.github/workflows/render-check.yml)). It renders the
`create-agent` templates with placeholder values — no secrets — and runs
`docker compose config` on eight Compose variants to prove each result is
a valid Compose model: plain and LiteLLM without labels (a ref that does
not speak the operator contract, unchanged from today's layout), an N=1
instance plus an N=2 Pool with the contract discovery labels kept on every
managed Worker service, and four coding-agent instances: `implement` on a
direct pin, `implement` on a gateway pin, `triage` alone, and both
Workflows with one Worker each (a build-only `engine` base plus derived
services sharing one image, each Worker with its own state volume,
`--workflow` and Managed Instance name, the four discovery labels on the
Workers only, the full v3 `run` invocation with no bind mount at
`/etc/coding-agent`, each Worker receiving only its own pins' model keys
and joining the gateway network only for a gateway pin, the per-Workflow
`config validate` → `prepare-skill-bundle --mode install` →
`verify-skill-bundle` sequence in the rendered `Dockerfile` with
verification after the last `COPY`, and the Compose project name equal to
the instance directory name). The `triage` variants also check the
rendered Workflow: its input and exclusions, the three results and end
labels, `input.comments`, the Advisor, and a draft pull request behind
`commit-and-push` on every result path. With the `agent` CLI on `PATH`
the check also runs secret-free `config validate` once per declared
Workflow.

Run the same check locally (needs Docker with Compose v2.17 or newer):

```bash
.agents/skills/create-agent/tests/render-check.sh
```

The workflow only calls that script: to add an assertion about the rendered
Compose model (for example "service X carries label Y"), extend the script's
assertion section instead of editing the workflow.

Every pull request also runs the legacy helper check
([`legacy-helpers.yml`](.github/workflows/legacy-helpers.yml)). It parses
every skill script with its shebang shell, shellchecks them, and runs the
`debug-agent` helpers (`locate-agent.sh`, `fetch-run.sh`, `pool-status.sh`)
for an unlabelled container against a stubbed Docker — recorded replies, no
Docker host, no real agent, no secrets — asserting each helper's argv, stdout
and exit status.

Run the same check locally (needs only a POSIX shell, no Docker):

```bash
.agents/skills/debug-agent/tests/legacy-helpers.sh
```

The workflow only calls that script: to pin more behaviour, add a case to the
script plus its golden file under
`.agents/skills/debug-agent/tests/golden/`, or a new recorded reply under
`.agents/skills/debug-agent/tests/stub/replies/`, instead of editing the
workflow.

Every pull request also runs the report-agent tests
([`report-agent.yml`](.github/workflows/report-agent.yml)) against a stubbed
`agentfleet` and Docker. Run them locally (needs only Python):

```bash
.agents/skills/report-agent/tests/test_report.py
```

## Operator contract

Agent Forge follows major 1 of the
[agent operator contract](https://github.com/lbacik/agent-operator-contract),
pinned to tag `v1.0.4`. This section is the one place in the docs that names
the tag (the one place in the skills is `CONTRACT_TAG` in
`.agents/skills/debug-agent/scripts/lib/contract.sh`); everything else refers
to the contract by its major. The contract's terms are defined in the contract
repository's glossary at the pinned tag, and [CONTEXT.md](CONTEXT.md) maps them
to Forge's Instance, Worker and Pool. To move to a newer `v1.x.y`, change the
tag in both places; a new major also means reviewing that mapping.

`agentfleet` — the host-side client shipped by the contract — is installed on
the operator's host from the pinned tag. Forge ships no Python package and
vendors no library code. To install it (from the repository root; the tag is
read from the skills so it cannot drift from the pinned value):

```bash
tag=$(sed -n 's/^CONTRACT_TAG=//p' .agents/skills/debug-agent/scripts/lib/contract.sh | head -n 1)
uv tool install "agent-operator-contract @ git+https://github.com/lbacik/agent-operator-contract@$tag"
```

`locate-agent.sh` picks one of two paths per container. A container carrying
the `io.github.lbacik.agent-operator.contract` label is observed only through
`agentfleet`: the helper first checks that `agentfleet` is present and speaks
the expected contract major, and if not it stops with the install command —
it never falls back to reading the container's files. The label is only a
hint; compatibility is decided by `agentfleet`'s runtime `--contract` check,
and a `contract_mismatch`, `unsupported` or `agent_unreachable` reply is
reported as such, never retried through the legacy grammar. On the contract
path the helper prints `agentfleet identity` plus a Status Snapshot summary
(instance state and startup check, last Halt, Intake with pending stop, stop
plan and priority, current Attempt with native phase and budget Figures, last
finished Attempt, each with its `observed_at`); unknown Figures render as
`unavailable`/`not_applicable`, never `0`. A container without the label stays
on the legacy path: today's `locate-agent.sh` output (container, volume and
`state/*.json` files), unchanged. The `--context` flag (default `orbstack`) is
passed to `agentfleet` through the standard Docker context mechanism.

`pool-status.sh` answers "which Worker works on what" on the same path
selection: on a contract Instance it prints one block per Worker from its
Status Snapshot (instance state, Intake with pending stop or stop plan,
priority, current issue and native phase, each with its `observed_at`; a
stopped Worker is read through Offline Read, never reported as a gap), and
`--github` compares Claim markers only for Workers whose backend is
`simple-coding-agent`, skipping any other backend with a note, and prints a
Conflict requeue section after the Claim comparison (live and queued Conflict
attempts with their standing, Conflict escalations; a Worker's block marks a
live Conflict attempt). An unlabelled
Instance keeps today's `pool-status.sh` output, unchanged. `fleet.sh` answers
"what agents run on this host" for one Docker context (default `orbstack`,
`--context` for a remote host): one line per Managed Instance from
`agentfleet ls` (backend, Target Repository, contract, instance state and
Intake), plus a separate list of the unlabelled legacy containers on that
context, which `agentfleet` cannot manage.

Every pull request also runs the contract consumer suites
([`contract-helpers.yml`](.github/workflows/contract-helpers.yml) and
[`contract-attempts.yml`](.github/workflows/contract-attempts.yml)) from the
pinned tag — no copied fixtures. They install `agentfleet` from the tag named
in `contract.sh`, back it with the suite's replaying fake `agentctl` behind
the same stubbed Docker as the legacy regression check, and pin the contract
path: `contract-helpers.sh` pins `locate-agent.sh` (the prerequisite stop,
per-Worker name resolution, `--context` propagation, the snapshot summary, and
every failure class — success, rejection, `unsupported`, ambiguous outcome,
contract mismatch with no legacy fallback, malformed stdout);
`contract-attempts.sh` pins the Attempts listing and export (`locate-agent.sh`
with an issue number across `attempts ls` pages with the opaque cursor,
`fetch-run.sh` exporting Attempt Archives into the separate contract cache
with Sealed reuse after `sha256` verification, moving snapshots, torn-read and
Offline Read handling) and the log-layout reference, then runs the legacy
regression.

The pool and fleet consumer suite
([`contract-pool-fleet.yml`](.github/workflows/contract-pool-fleet.yml)) pins
contract-path `pool-status.sh` (every block field, Offline Read for a stopped
Worker, the `--github` skip for other backends, failure classes with no
legacy fallback, unlabelled output unchanged) and `fleet.sh` (Managed
Instances plus the separate legacy list, `--context` propagation), backed by
the same stubbed Docker.

Run the same checks locally (needs `agentfleet` from the pinned tag, no Docker):

```bash
.agents/skills/debug-agent/tests/contract-helpers.sh
.agents/skills/debug-agent/tests/contract-attempts.sh
.agents/skills/debug-agent/tests/contract-pool-fleet.sh
```

Every pull request also runs the operate-agent consumer suite
([`operate-helpers.yml`](.github/workflows/operate-helpers.yml)) from the
pinned tag — no copied fixtures. It pins `operate-agent`'s `operate.sh`
the same way: `stop`, `resume` and command lookup on the contract path
(success with `accepted` distinct from the final states, rejection,
`unsupported`, the ambiguous same-ID `command` follow-up, contract
mismatch with no legacy fallback, malformed stdout), the optional commands
(`stop --after`, `next-issue` followed to each final state, `handoff`,
`recovery-retry`, `recovery-release --saved-at` with its credential
refusal, `errors-reset`), the pre-submission refusal of each unadvertised
operation, and the legacy `agentctl` argv for an unlabelled container.

Run the same check locally (needs `agentfleet` from the pinned tag, no Docker):

```bash
.agents/skills/operate-agent/tests/operate-helpers.sh
```

Every pull request also runs the dashboard helper check
([`dashboard-helpers.yml`](.github/workflows/dashboard-helpers.yml)). It
parses and shellchecks `deploy-dashboard`'s `dashboard.sh` and runs it
against stubbed Docker, curl and git — no Docker host, no network: ref
validation (tags and full SHAs only), `init` for each access profile, the
existing `.env` guard, the `lan` proxy-network check, `up`, `upgrade`
(`.env` kept, variable report), `down` without volumes, `account`,
`tunnel` and `status`.

Run the same check locally (needs a POSIX shell, shellcheck and python3, no
Docker):

```bash
.agents/skills/deploy-dashboard/tests/dashboard-helpers.sh
```

The [Orchestrator helper check](.github/workflows/orchestrator-helpers.yml)
exercises deployment isolation, ref validation, the existing-state guard,
upgrade, configuration changes, status and shutdown against stubbed Docker,
git and curl. Run locally without a Docker daemon:

```bash
sh .agents/skills/deploy-orchestrator/tests/orchestrator-helpers.sh
```

## Relationship to simple-coding-agent-env

The skills and templates originate from `../simple-coding-agent-env`. They
have been adapted to Agent Forge: every generated deployment goes to
`agent-instances/agent-<name>/`. The reference instances the skills mention
(for example `agent-jsonhub-web-terminal`, `agent-jsonhub-api`) live in the
sibling project and are read from there when it is available.

The operating workflow remains the same:

```text
create-agent → docker compose build → docker compose up -d → manage-pool → operate-agent → debug-agent
```
