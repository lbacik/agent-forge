# Bundled services (database, cache, …)

Apply this to both engine backends when a test or gating check needs a live
service. Inspect CI `services:`, the test configuration, the Project Profile
and any development Compose stack used by tests. Include the required service
binaries, tools and system libraries in the agent image. Each Worker starts
and waits for the services in its own container, including when an
orchestrator starts just that container. Keep Compose services and
`depends_on` for these test dependencies out of the deployment. Bind the
daemons to loopback and use separate writable test data per Worker. Use the
same endpoints for both the agent's shell and the validation contract. Cover
service-dependent tests that CI runs even if they can silently skip locally.

Validate the complete test path from a one-off container of the final image
against a clean target checkout. Confirm that the services become ready and
that the service-dependent tests execute. Report any difference from CI, such
as an engine version or a test that still skips.

## coding-agent

Extend the derived deployment Dockerfile with the toolchain dependencies and
service binaries. Keep the Worker and `validate` seat on this same image.
Run the service launcher for Workers whose Workflows validate and for the
`validate` seat. When the Worker uses a launcher in `entrypoint`, pass
`--config`, `--state-dir` and `--workflow` with their values through its
Compose `command` for the [stopped-Worker Queue Probe](coding-agent.md#stopped-worker-queue-probe).
Reserve the unlabelled `agent` seat for commands such as
secret-free `config validate` and the GitHub `startup-check`. Preserve the
runtime user, `init: true`, read-only root filesystem and Worker signal
handling. Use writable mounts for temporary service data and sockets, let the
agent receive shutdown signals, and stop the bundled daemons when the agent
exits. Choose service versions that match CI and verify them on the target
architecture.

## simple-coding-agent

Reference instance: `../simple-coding-agent-env/agent-jsonhub-api/` with
MySQL and Redis.

- Dockerfile installs the service binaries and `gosu`, stays `USER root`, and
  uses `agent-entrypoint.sh` as ENTRYPOINT.
- `agent-entrypoint.sh` (runs as root, `set -e`):
  1. initialize the data dir on first start (ephemeral — not the `/data`
     volume; the profile resets state per attempt anyway),
  2. start the daemon bound to `127.0.0.1` in the background,
  3. wait until it answers,
  4. on first init, create the users/passwords CI uses,
  5. `exec gosu agent python -m simple_coding_agent`.
- Compose keeps `init: true`, as in every shape: Docker's init is PID 1 and
  the entrypoint runs as its child. Keep the `exec`, so the agent replaces the
  shell and receives the stop signal init forwards.
- Profile `setup:` waits for the daemon again (cheap, and guards against a
  restart race) and resets it to a clean state (drop/create database) — the
  role CI's ephemeral service containers play. It cannot start daemons: it
  runs as `agent`.
- Profile `env:` sets the connection vars CI sets (e.g. `DATABASE_URL`),
  pointing at `127.0.0.1`.
- Every Worker of the Instance runs its own copy of the services, inside its
  memory limit. Set `WORKER_MEM_LIMIT=4g` in `.env` instead of the 3g
  default (also an estimate; raise it if a service is killed for memory).

## Lessons from agent-jsonhub-api

- **Match the engine CI uses**, not a lookalike. MariaDB is not MySQL (its
  `JSON` is `LONGTEXT` + CHECK); a subtly different engine produces agent PRs
  that are green locally and red in CI.
- **arm64 hosts (Apple Silicon)**: vendor APT repos are often amd64-only
  (Oracle's MySQL APT repo has no arm64 for any Debian codename). Official
  Docker images are usually multi-arch — lift binaries with a
  `FROM <image> AS <name>-bin` stage and `COPY --from=`, including plugins,
  share/ data and any shared libs the base image doesn't have (check with
  `ldd`). Ask the user which architecture they deploy on if unclear.
- Taking a newer major for arm64 availability can change behaviour (MySQL 9
  dropped `mysql_native_password`) — document the drift from CI's version in
  the Dockerfile.
- MySQL `root@localhost` matches the Unix socket, not `-h127.0.0.1`; add a
  `root@%` grant for TCP. Services generally: be explicit about socket vs TCP.
- PHP-style stacks: install every extension the app needs to *boot*, not just
  to test (`composer install` scripts run `cache:clear`), plus zip/unzip so
  Composer uses dist archives.
