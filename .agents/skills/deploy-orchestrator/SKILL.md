---
name: deploy-orchestrator
description: Deploy, upgrade, configure, stop, or diagnose an agent-orchestrator on one Docker context in Agent Forge. Use for requests such as "deploy the orchestrator on rpi5", "upgrade the orchestrator", "slow down its polling", or "check the orchestrator on orbstack".
---

# deploy-orchestrator

The [agent-orchestrator](https://github.com/lbacik/agent-orchestrator) discovers
labelled Workers on one Docker daemon and manages selected Workers within a
Running limit when its RUN switch is on. Deploy one per context in
`orchestrators/<context>/` (git-ignored). The coding agent working on the
agent-orchestrator repository is a separate deployment under `agent-instances/`.

Use the bundled helper from any working directory:

```bash
.agents/skills/deploy-orchestrator/scripts/orchestrator.sh [--context <ctx>] <command>
```

## Confirm the deployment

- Use the requested context throughout (default `orbstack`). Inspect its
  endpoint with `docker context inspect <ctx> --format '{{.Endpoints.docker.Host}}'`.
  Check existing containers on the daemon and the local deployment directory.
  If another Orchestrator is already deployed there, identify its Compose
  project, image, configuration and mount at `/data` before making changes.
  Only one Orchestrator may manage a host. For a manually deployed one, agree
  on how to migrate its existing state and configuration before starting a
  Forge deployment. See the migration procedure below.
- An Orchestrator's panel has no authentication. Default to host loopback
  (`127.0.0.1:18000`), using an SSH tunnel for a remote daemon. Select the
  proxy profile when the operator wants access through an existing
  authenticating reverse proxy or otherwise protected network.
- Keep `/data` on a named volume. It stores Selection, Priority, Running
  limit, RUN, pending Operations and Operation log in `state.db`. A new
  state starts with RUN off and Workers unselected. Restarting or upgrading
  an existing deployment restores its persisted RUN state, which may resume
  Worker management. Mention this before restarting an existing deployment.
  Never remove the volume without explicit authorization.

## Deploy and maintain

Select an upstream release tag or full commit SHA. Use the latest release tag
unless the operator selects a ref:

```bash
git ls-remote --tags --refs --sort=-v:refname https://github.com/lbacik/agent-orchestrator.git
```

Starting with v0.1.5, the helper fetches the upstream `compose.yaml`,
optional `compose.proxy.yaml` and `.env.example` at the selected ref, and installs a Forge overlay
(`compose.forge.yaml`) that pins the remote build context, tags the image
and adds an HTTP healthcheck appropriate to the upstream network mode.

- v0.1.6 uses the default Compose bridge network. The application listens
  on container port 8000, and Compose publishes it on host loopback at
  `AGENT_ORCHESTRATOR_PORT` (default 18000). The former
  `AGENT_ORCHESTRATOR_HOST` setting is obsolete and the helper removes it
  when upgrading to this layout.
- v0.1.5 uses host networking and listens on the host IP and port.
- Refs predating upstream Compose use the legacy Forge bridge template
  with configurable host bind and port.

Check the upstream README and Compose file at the chosen ref if its
runtime contract changes.

`.upstream-ref` must match `ORCHESTRATOR_REF` in `.env`. Use `upgrade`
to change both and fetch the matching upstream files. Keep local Compose
customizations (such as an externally named state volume) in the optional
`compose.local.yaml`, applied after the generated files.

| Helper command | Effect |
|---|---|
| `init --ref <tag/sha> [--port <port>] [--profile direct/proxy]` | Fetch deployment files and detect the target daemon's socket group. Use the access options below. Refuse existing deployment files or a conflicting named container/state volume. |
| `up` | Validate Compose, build the selected ref on the target daemon, start and wait for the HTTP healthcheck. |
| `upgrade --ref <tag/sha>` | Fetch the new Compose files and settings example, update the ref, build and recreate using the existing volume, `.env` settings and local override. |
| `apply` | Apply environment/Compose settings by recreating with the existing ref's image. |
| `status` | Read-only container, running ref, HTTP health, Docker socket and state mount checks. |
| `down` | Stop and remove the Orchestrator container and its Compose network, retaining the state volume. |

Run `up`, `upgrade`, `apply` and `down` when authorized by the operator.
After a start or upgrade, run `status`. If a build or start fails, diagnose
the reported error and the actual running ref before retrying. `.env`
records the requested ref, so a failed upgrade can leave the old container
running. Use `upgrade --ref <previous-ref>` if the operator chooses to revert.

## Access and configuration

### Direct access (default)

Open `http://localhost:18000/` for a local loopback deployment, substituting
the configured port. For a remote SSH context, use the user, host and optional
SSH port from its endpoint, for example:

```bash
ssh -L 18000:127.0.0.1:18000 user@orchestrator-host
```

Then open `http://localhost:18000/` on the workstation. If the context has
a non-SSH endpoint, establish the correct access route with the operator.

For legacy refs that support a configurable host IP, use `init --bind <IPv4>`
only when the operator has specified a protected interface. v0.1.6 publishes
on loopback and accepts a different host port through `--port`.

### Reverse proxy

For v0.1.6 and later refs supplying `compose.proxy.yaml`, use the existing
nginx-proxy/acme-companion on the chosen context:

```bash
orchestrator.sh --context <ctx> init --ref v0.1.6 \
  --profile proxy --proxy-network main \
  --virtual-host orchestrator.example.com \
  --letsencrypt-host orchestrator.example.com
```

Confirm the real external network name and DNS name with the operator.
Omit `--letsencrypt-host` if certificate issuance is unnecessary. The helper
checks the network exists during configuration and before starting, then
includes the pinned upstream proxy overlay. It joins the external network
and advertises `VIRTUAL_PORT=8000`; loopback publishing stays available.
The helper selects the Compose files from `FORGE_PROFILE` and preserves the
Forge and local overlays in the correct order.

To enable proxy access on an existing deployment, set `FORGE_PROFILE=proxy`,
`PROXY_NETWORK`, `VIRTUAL_HOST` and optionally `LETSENCRYPT_HOST` in its
`.env`, then use `apply`. Set `FORGE_PROFILE=direct` and apply to detach the
proxy network. Before downgrading to a ref without the upstream proxy
overlay, switch the profile to direct.

For provisioning or changing the proxy itself, refer to
[infrastructure-builder](https://github.com/lbacik/infrastructure-builder)
and use its `proxy-ssl` service on the same Docker context. Its configured
`NETWORK` is the network to pass as `PROXY_NETWORK`. Proxy deployment
belongs to that project. TLS termination and ACME certificate issuance do
not add authentication; verify access is protected before enabling external
access to the Orchestrator. Check DNS, TLS (if configured) and access from
the intended client after startup.

Edit `orchestrators/<ctx>/.env` (plain `KEY=value` assignments) to change
the host port or supported polling intervals. Refer to the
downloaded `.env.example` for the deployed version's settings; the example
values for the socket group and host IP are host-specific. For polling settings read
[references/polling.md](references/polling.md). Use `apply` to recreate
without rebuilding. To change versions, use `upgrade`.

## Adopt an existing deployment

The helper deliberately refuses to initialise over an existing container or
state volume. For an authorized migration, record the old ref, publish
address, proxy settings, polling settings, socket group and exact named volume mounted at
`/data`. Reconstruct the local deployment with `compose.yaml` and
`.env.example` (and `compose.proxy.yaml` when available) from the existing upstream ref,
[assets/compose.forge.yaml](assets/compose.forge.yaml) (for bridge)
or [assets/compose.forge.host.yaml](assets/compose.forge.host.yaml) (for
host networking) copied to `compose.forge.yaml`, and an
`.upstream-ref` containing the ref. For a ref predating upstream Compose,
use [assets/compose.yaml](assets/compose.yaml) as the base without the
overlay. Write a `.env` containing `ORCHESTRATOR_REF`, `DOCKER_GID`,
`AGENT_ORCHESTRATOR_PORT`, `FORGE_PROFILE` and the existing
polling settings. The default Compose volume is
`agent-orchestrator_orchestrator-data`. If the old volume has a different
name, declare it explicitly in `compose.local.yaml` under `volumes.orchestrator-data` using
`external: true` and `name: <existing-volume>`. Verify it exists on the
target daemon. Preserve any other required deployment settings.

Preserve the older host bind setting for v0.1.5 and legacy refs. Preserve
the proxy variables for the proxy profile.

For deployments made by the earlier Forge template with local edits to
`compose.yaml`, move the changes to `compose.local.yaml` and restore the
original template before upgrading.

If the existing container belongs to the same Compose project and service,
`up` will recreate it. Otherwise stop and remove the old container as part
of the authorized migration first, keeping its volume. Check the new
container's actual mount and the persisted panel settings after startup.

## Check and troubleshoot

- If status reports a socket error, verify the mounted socket's GID on the
  target host (the helper's `init` probe uses
  `docker --context <ctx> run --rm -v /var/run/docker.sock:/var/run/docker.sock alpine:3 stat -c %g /var/run/docker.sock`).
  Correct `DOCKER_GID` in `.env`, then apply the change.
- For failures or unhealthy state, run
  `docker --context <ctx> logs --tail 100 agent-orchestrator`. Inspect
  the panel for discovery errors, a read-only state lock or a missing-volume
  warning. Verify live Inventory against the target daemon, including stopped
  Workers. Unlabelled legacy Workers, unsupported contract majors and
  one-off containers are excluded upstream. A stopped Worker's Queue Count
  may be unknown, including when its contract lacks the queue capability.
- On a v0.1.6 deployment prepared by the earlier host-networking Forge
  overlay, `upgrade --ref v0.1.6` refreshes the healthcheck to use container
  port 8000. Status checks the actual network attachment for the proxy
  profile. A healthy container and proxy network attachment do not verify
  the external proxy route; check it from the intended client.
- Use the panel to inspect persisted RUN, Selection and Running limit.
  Changes to them are operational actions on the Workers and require an
  explicit request. Stopping the Orchestrator container suspends its
  reconciliation, preserving the RUN switch for the next start. Use
  `operate-agent` for direct Worker Operator Commands.

Report the context, ref, access address/tunnel, state volume, and checks
performed and pending. Report the observed RUN state if verified in the panel.
Keep upstream application fixes in its own repository.
