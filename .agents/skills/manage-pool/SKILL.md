---
name: manage-pool
description: Change or steer the Pool of an existing simple-coding-agent or coding-agent Instance in this agent-forge project (`agent-instances/agent-<name>/`) - add a Worker (on the shared login or with its own GitHub identity; for coding-agent, a second Worker on the other Workflow), remove a Worker, stop or resume one Worker or the whole Pool, or point a Worker at an issue (`next issue`, submitted through operate-agent). Use this whenever the user wants more or fewer Workers, to pause or restart intake, or to prioritise an issue, e.g. "add a second worker to battles", "dodaj workera do agent-cli", "remove worker 3", "zatrzymaj pool na rpi5", "resume agent-2", "let a worker take #57 next".
---

# manage-pool

Change the Pool of one existing Instance: add, remove, stop, resume, and
`next issue`. Terms (Instance, Worker, Pool, Worker identity, Worker id,
Claim, Claim marker, Queue, Workflow) are defined in `CONTEXT.md`. The
layout a Pool follows is the one `create-agent` renders
(`create-agent/SKILL.md`, "Pools", and
`create-agent/assets/compose.yaml.template`); this skill edits it by hand,
as `docs/adr/0002-one-pool-per-docker-context-without-swarm.md` decides:
there is no generator and no script of its own. A coding-agent Instance
(discovery label `backend: "coding-agent"` in its `compose.yaml`) follows
section 6 for adding and removing a Worker; sections 2 and 3 apply to it
as written.

## Ground rules

- **Go-ahead per state change.** Every edit of instance files, every
  `docker compose up|stop|rm`, and every mutation submitted through
  `operate-agent` needs the user's go-ahead (AGENTS.md). Show the plan (files,
  commands, which Workers are affected), then act. Read-only checks
  (`/usr/local/bin/agentctl status`, `pool-status.sh`, `gh` queries) need none; reading back
  a committed command goes through `operate-agent`.
- **One context.** A Pool is one Compose project on one Docker context.
  A simple-coding-agent Pool has one model backend; a coding-agent Pool may
  use one model route per pin. Workers on another host or backend are
  another Instance, not a change to this Pool.
- **Hard rule.** Never run Workers of different Claim protocol versions on
  one Worker identity. A login's first N>=2, and any upgrade of Workers that
  share a login, follow `references/first-pool-on-a-login.md`.
- **Claims are never forced.** A Worker that holds a Claim is not removed.
  Volumes, labels and assignments are deleted only by the user or with their
  explicit authorization.
- **Secrets stay out of output.** Read single keys with
  `grep -E '^KEY=' <file>`; never print an env file, a token, or
  `docker compose config` without a `jq` filter (it inlines the env files).

## 1. Resolve the Pool

The user names the Instance or a fragment of its name; ask when several
match. Establish, and keep for the report:

- **Context.** The one the user names, else `orbstack`. An Instance on a
  LiteLLM gateway runs where the gateway runs.
- **Env file.** `.env`, unless the Instance runs with an alternative file
  (one setting `AGENT_ENV_FILE`, e.g. `.env.litellm`); that file is then the
  "shared env file" below. Ask when unsure which one is live.
- **Workers.** The services in `compose.yaml` (`agent`, `agent-<n>`; for
  coding-agent `worker` and `worker-<n>`), each one's Worker id (its
  `WORKER_ID` line, or none; coding-agent renders none), and whether it has
  its own Worker identity (an `.env.worker-<n>` in its `env_file`). For
  coding-agent, also each Worker's Workflow (the value after `--workflow`
  in its stanza) and the Workflows `workflow/workflow.yml` declares.
- `TARGET_REPO` and `AGENT_SRC_REF` (`grep -E '^(TARGET_REPO|AGENT_SRC_REF)=' <env file>`;
  no `AGENT_SRC_REF` means `main`). The version a Worker actually runs is
  the `agent version:` line of its `/usr/local/bin/agentctl status`.
- **Live state.** One read-only overview (it reads `TARGET_REPO` from `.env`
  only, so `--github` needs that file to carry it):

  ```bash
  .agents/skills/debug-agent/scripts/pool-status.sh --context <ctx> --github <name>
  ```

  It prints, per Worker, container state, intake, active issue and
  `pending_next_issue`, and flags orphaned Claim markers and claims without
  labels. On a contract Instance the same overview reads each Worker from its
  Status Snapshot (a stopped Worker through Offline Read), and `--github`
  skips the Claim-marker comparison for non-`simple-coding-agent` backends —
  see the `debug-agent` skill.

**Command conventions** for this skill and its references: repository paths
(`.agents/…`, `agent-instances/…`) are relative to the project root;
`docker` and `docker compose` commands run in `agent-instances/agent-<name>/`
with `DOCKER_CONTEXT=<ctx>` set and, for an alternative env file,
`docker compose --env-file <file>`. The examples leave both out.

Talking to one Worker (`<service>` is `agent` or `agent-<n>`, for
coding-agent `worker` or `worker-<n>`; upstream's
operator docs require the absolute path, because the target repo's venv can
come first on `PATH` in the container and a target repo can ship its own
`agentctl` that shadows the agent's):

```bash
docker compose exec -u agent <service> /usr/local/bin/agentctl status
```

`status` is read-only and stays here. Every mutation — `stop`, `resume`,
`next issue`, `handoff` — goes through
[operate-agent](../operate-agent/SKILL.md) instead of a raw `agentctl`
call: that skill owns the confirmed target, the `--expect-repo` guard, the
request ID, and the acknowledgement report. Its helper resolves the same
Worker from the instance name:

```bash
.agents/skills/operate-agent/scripts/operate.sh [--context <ctx>] [--worker <n|worker-id>] [--expect-repo <owner/repo>] [--request-id <id>] [--follow] <name> <stop [--after <n>]|resume|next-issue <n>|handoff|recovery-retry <attempt-id>|recovery-release <attempt-id> --saved-at <location>|errors-reset|command <request-id>>
```

This skill picks the Worker and the order; operate-agent submits.

## 2. Stop and resume

Stopping drains: the active attempt finishes and then intake stops. The
intake state lives on the Worker's `/data`, so it survives restarts and
recreation, and a stopped Worker stays stopped until it is resumed. Submit
through [operate-agent](../operate-agent/SKILL.md), never with a raw
`agentctl` call; that skill states the drain semantics (`stop` is never
`docker stop`, `resume` never starts a container).

**Drain** a Worker: `operate.sh --worker <n> <name> stop` on it, then wait
until its `status` shows `active_attempt: none`. Other sections and the
references drain Workers this way.

- **Stop a Worker:** drain it. When the user also wants the container down,
  then `docker compose stop <service>`. Stopping the container mid-attempt
  kills the attempt and leaves recovery work for the next start; do it only
  on the user's explicit request.
- **Resume a Worker:** `docker compose up -d <service>` if its container is
  down (a separate deployment action, on the user's authorization), then
  `operate.sh --worker <n> <name> resume` on it.
- **Whole Pool:** the same on every Worker, one operate-agent submission
  each; for the containers, `docker compose stop` once every Worker is
  drained, and `docker compose up -d` to bring them back.

Done when `pool-status.sh` shows the intended intake state on every Worker
the user named.

## 3. `next issue` in a Pool

`next issue` is per Worker: it sets a one-shot priority on that Worker's
next claim. Choose the Worker:

- exactly one Worker with `intake: running` and `active_attempt: none` →
  that one;
- none, or several → ask the user, listing the Workers with their state.

Send it through [operate-agent](../operate-agent/SKILL.md)
(`operate.sh --worker <n> <name> next-issue <n>`) and keep the `request_id`.
A Worker on another login or Instance may claim the issue first: the
command then ends `not fulfilled`, naming the other claimant, which is a
normal outcome. Sending the same issue to another Worker is a new decision
for the user.

Done when `operate.sh <name> command <request-id>` shows `completed`,
`not fulfilled` or `superseded`, and the report names the Worker (service
and Worker id), the request id and that outcome; while it is still
`accepted`, report that and how to check it later.

## 4. Add a Worker

The default is a Worker on the shared login. A Worker with its own GitHub
account follows `references/own-worker-identity.md` instead of steps 4-6.

1. **Order check.** Every Worker on the shared login, in this and any other
   Instance, must run `v0.9.0` or newer with a Worker id. If they have no
   Worker id yet (the login's first N>=2) or one runs an older version,
   complete `references/first-pool-on-a-login.md` first.
2. **Capacity.** Ask before going past the rough host maximums in
   `create-agent/references/pools.md` ("Host capacity").
3. **Number.** `n = max(n ever used) + 1`, never reused, so an old Claim
   marker can never match a new Worker. "Ever used" is the maximum of:
   - the services in `compose.yaml` (`agent` counts as 1);
   - the Worker volumes on the context:
     `docker volume ls -q | grep -E '^agent-<name>_data_[0-9]+$'`;
   - the Claim marker labels in the repository:
     `gh label list --repo <TARGET_REPO> --search 'claimed-by:<short-name>-' --limit 500 --json name -q '.[].name' | grep -E '^claimed-by:<short-name>-[0-9]+$'`
     (the search is fuzzy, hence the `grep`; labels outlive the Claims that
     created them, so this also covers removed Workers).

   The Worker id is `<short-name>-<n>`: `[a-z0-9-]`, at most 32 characters.
4. **Edit the files.** In `compose.yaml`, copy an existing `agent-<m>`
   stanza (or the template's `agent-<n>` stanza when there is none), with
   `agent-<n>`, `WORKER_ID: <short-name>-<n>`, the commit author
   `Claude Code (<short-name>-<n>)` in both `GIT_*_NAME` keys, volume
   `data_<n>:/data`, and no `.env.worker-<n>` entry; add `data_<n>:` under
   `volumes:`. If the Instance has `compose.litellm.yaml`, add `agent-<n>`
   there as well: a Worker missing from it cannot reach the gateway.
5. **Validate.** `docker compose config -q`, then
   `docker compose config --format json | jq '.services | map_values({worker_id: .environment.WORKER_ID, author: .environment.GIT_AUTHOR_NAME, volumes: [.volumes[].source], networks: (.networks // {} | keys)})'`:
   distinct Worker ids, every Worker its own volume, the gateway network on
   every Worker for LiteLLM.
6. **Start only the new Worker:** `docker compose up -d agent-<n>`. The
   other Workers keep running untouched; the image is the one `agent`
   built (`pull_policy: never`).

Done when `pool-status.sh` lists `agent-<n>` running with intake running
(a fresh `/data` starts with intake running), and
`docker compose exec -u agent agent-<n> git var GIT_AUTHOR_IDENT` names
`Claude Code (<short-name>-<n>)`.

## 5. Remove a Worker

Removes Worker `agent-<n>` (n>=2). The first Worker `agent` builds the image
and keeps `agent_data`; it stays as long as the Instance exists (stop it
instead, section 2). A Worker id never changes: to rename a Worker, remove
it and add a new one.

1. **Drain** it (section 2). With the user's consent,
   `operate.sh --worker <n> <name> handoff` (via
   [operate-agent](../operate-agent/SKILL.md)) ends the active attempt
   sooner with a published handoff.
2. **Claim check.** The Worker holds a Claim while any of these is true:
   - its `status` shows an active attempt;
   - an open issue carries its Claim marker:
     `gh issue list --repo <TARGET_REPO> --label 'claimed-by:<worker-id>' --state open`;
   - with its own identity: an open issue is assigned to its login
     (`gh issue list --repo <TARGET_REPO> --assignee <login> --state open`);
   - on the shared login: an open issue assigned to that login carries no
     `claimed-by:*` label and no Worker has an active attempt on it
     (`pool-status.sh --github` lists the live attempts). Such an
     assignment cannot be told apart from this Worker's.

   While any of these holds, refuse, report what holds it, and stop. There
   is no force mode.
3. **Remove the container:** `docker compose stop agent-<n>`, then
   `docker compose rm -f agent-<n>`.
4. **Edit the files.** Drop the `agent-<n>` stanza and its `data_<n>:`
   entry from `compose.yaml`, and its entry from `compose.litellm.yaml`.
   Then `docker compose config -q`. A Worker with its own identity also has
   `.env.worker-<n>` (see `references/own-worker-identity.md`, "Removing").
5. **Volume.** `agent-<name>_data_<n>` stays on the context, and its number
   is never reused. Tell the user how to delete it, and run it only on their
   explicit authorization: `docker volume rm agent-<name>_data_<n>`.

The remaining Workers keep their Worker ids, even when one Worker is left.

Done when `pool-status.sh` no longer lists `agent-<n>`,
`docker compose config -q` passes, and the report names the volume left
behind.

**A Worker that lost its `/data`** has no attempt to drain and no state to
consult; its Claim marker and the assignment stay on the issue. Find the
issue with the Claim marker query of step 2 and point the user at it: they
remove the label, and the assignment when no other `claimed-by:*` label
remains on that issue. Continue at step 3 once the issue is clean.

## 6. coding-agent Instances

A coding-agent Pool runs `worker` and further Workers `worker-<n>` (n ≥ 2),
each on one Workflow `workflow/workflow.yml` declares; several may run the
same Workflow (`docs/adr/0005-coding-agent-workers-settle-claims-through-the-claim-comment.md`). Its Workers have no Worker id and no `claimed-by:*`
Claim marker: coding-agent's own Claim Comment settles a Claim between
Workers on one login (among Claim Comments in force the lowest comment id
wins; the loser deletes its own and records `released`). They are told
apart by their Managed Instance names, `<short-name>` and
`<short-name>-<n>`. Sections 4 and 5 do not apply; use these instead.

**Add a Worker:**

1. **Workflow.** Ask which Workflow the new Worker runs (AskUserQuestion).
   It must be declared in `workflow/workflow.yml`; it may be one another
   Worker already runs. Refuse a Workflow the file does not declare:
   declaring one means re-rendering the Workflow Configuration (its pins,
   prompts, Skill Bundle and a drafted, operator-reviewed policy) with
   `create-agent`'s coding-agent reference and rebuilding, which this skill
   does not do. When the Workflow already has a Worker, tell the user what
   another one costs before adding it: one more Attempt Ceiling of model
   spend at a time, another bootstrap and validation run on the host (on a
   host without a memory cgroup, such as rpi5, `mem_limit` is discarded),
   and another poller on the owner's GitHub rate limit.
2. **Number and state volume.** `<n>` is the lowest number ≥ 2 that no
   service in `compose.yaml` uses; the Worker is `worker-<n>` with volume
   `state_<n>`. If
   `docker volume ls -q | grep -E '^agent-<name>_state_<n>$'` finds one
   left by an earlier `worker-<n>`, ask: reuse it only when that Worker ran
   the same Workflow, otherwise delete it first on the user's explicit
   authorization (`docker volume rm agent-<name>_state_<n>`). Check that
   `<short-name>-<n>` matches `^[a-z0-9][a-z0-9-]{0,62}$`.
3. **Edit the files.** In `compose.yaml`, add the `worker-<n>` stanza and
   the `state_<n>:` volume as `create-agent/assets/compose.coding-agent.yaml.template`
   shows `worker-2` between its `worker-2-begin` and `worker-2-end` markers
   (without the markers, `2` replaced by `<n>`): instance label
   `<short-name>-<n>`, `--workflow <id>`, and exactly the model key lines of
   the new Worker's own pins (its Workflow's pin, plus the Advisor pin
   `triage-advisor` for `triage`; read each pin's `api-key-env` in
   `workflow/workflow.yml`). Every key it needs must be set in `.env`
   (`grep -cE '^KEY=.' .env` per key, never print a value); ask the user to
   add a missing one. When one of its pins is a gateway pin whose `url`
   names a Docker service, add `worker-<n>` to
   `compose.coding-agent.litellm.yaml` (creating it from the template and
   setting `COMPOSE_FILE` and `GATEWAY_NETWORK` in `.env` when the Instance
   has none yet). Never use `docker compose --scale`: every Worker needs its
   own state volume and Managed Instance name. Keep `--config`,
   `--state-dir` and `--workflow` in the new Worker's `command` so the
   stopped-Worker Queue Probe receives them.
4. **Validate.** `docker compose config -q`, then
   `docker compose --profile '*' config --format json | jq '.services | map_values({workflow: ((.command // []) | index("--workflow") as $i | if $i then .[$i + 1] else null end), instance: .labels["io.github.lbacik.agent-operator.instance"], volumes: [.volumes[]?.source], keys: ((.environment // {}) | keys | map(select(endswith("_API_KEY")))), networks: (.networks // {} | keys)})'`
   (it prints key names only, never values; do not print the rendered
   `docker compose config` itself, which carries the secrets):
   each Worker with its own instance name and volume, model keys on the
   Workers only, the gateway network only on Workers with a gateway pin.
   Check the resolved `command` against
   [Stopped-Worker Queue Probe](../create-agent/references/coding-agent.md#stopped-worker-queue-probe).
   Then the secret-free static check of the baked package for the new
   Worker's Workflow:
   `docker compose run --rm agent config validate --config /etc/coding-agent/workflow.yml --workflow <id>`.
5. **Start only the new Worker** with `docker compose up -d --no-build worker-<n>`.
   If an orchestrator owns startup, create only the new Worker with
   `docker compose create --no-build worker-<n>`, verify its Queue Probe
   while it is stopped and leave startup to the orchestrator.

For an orchestrator-managed Worker, report the Probe result and whether the
orchestrator has started it. Once the Worker runs, `pool-status.sh` should
show it with intake running and `agentfleet identity <short-name>-<n>`
should name the Target Repository. State in the report: "Each Worker is a
Managed Instance on one Target
Repository. coding-agent does not advertise the `pool` capability, so this
departs from the operator contract's rule that an adapter refuses a second
instance for the same repository on the host; coding-agent's Claim Comment
keeps each issue with one Worker (docs/adr/0005)." (translated into the
user's language without changing its meaning).

**Remove a Worker** (`worker-<n>`; `worker` stays as long as the Instance
exists — stop it instead, section 2):

1. **Drain** it (section 2, `--worker <n>`).
2. **Claim check.** Its Status Snapshot (`agentfleet status
   <short-name>-<n>`, or `/usr/local/bin/agentctl status` in the container)
   shows no active Attempt and no unfinished or unconfirmed Claim. While it
   does, refuse, report what holds it, and stop. There is no force mode.
3. **Remove the container:** `docker compose stop worker-<n>`, then
   `docker compose rm -f worker-<n>`.
4. **Edit the files.** Drop the `worker-<n>` stanza and its `state_<n>:`
   entry from `compose.yaml`, and its block from
   `compose.coding-agent.litellm.yaml` (delete the overlay, and
   `COMPOSE_FILE` and `GATEWAY_NETWORK` from `.env`, only when no Worker
   uses a gateway pin any more). Then `docker compose config -q`. The
   Workflow stays declared in `workflow/workflow.yml`: no rebuild is needed.
5. **Volume.** `agent-<name>_state_<n>` stays on the context. Tell the user
   how to delete it, and run it only on their explicit authorization:
   `docker volume rm agent-<name>_state_<n>`.

Done when `pool-status.sh` no longer lists `worker-<n>`,
`docker compose config -q` passes, and the report names the volume left
behind.

## 7. Report

Tell the user, in their language: the Instance and context, the operation,
each Worker touched (service, Worker id, identity), the commands run with
their `request_id` and outcome, files changed, what was validated, and what
remains for them (a volume to delete, a label or assignment to clear, a
Worker still draining, another Instance on the same login that needs the
same procedure). `agent-instances/` is ignored by Git; there is nothing to
commit.
