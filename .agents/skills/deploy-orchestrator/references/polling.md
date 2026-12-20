# Polling intervals

The upstream polling settings are available in v0.1.5. Inspect the
README or `.env.example` at the deployed ref before using these knobs.
For versions with polling support, all values are finite positive numbers of
seconds. Process environment overrides a local `.env` and built-in defaults.
The deployment passes its `.env` to the container.

| Variable | Default (seconds) | Controls |
|---|---:|---|
| AGENT_ORCHESTRATOR_RECONCILE_INTERVAL_SECONDS | 1 | Reconcile and Docker discovery |
| AGENT_ORCHESTRATOR_PANEL_REFRESH_SECONDS | 2 | Automatic Worker panel refresh |
| AGENT_ORCHESTRATOR_QUEUE_REFRESH_SECONDS | 60 | Queue refresh for selected running Workers |
| AGENT_ORCHESTRATOR_PROBE_REFRESH_SECONDS | 120 | Queue Probe for selected stopped Workers |
| AGENT_ORCHESTRATOR_GATE_REFRESH_SECONDS | 60 | Gate refresh for selected running Workers |
| AGENT_ORCHESTRATOR_GATE_STOPPED_REFRESH_SECONDS | 120 | Gate refresh for selected stopped Workers |
| AGENT_ORCHESTRATOR_GATE_UNSELECTED_REFRESH_SECONDS | 600 | Gate refresh for unselected Workers |

Tune only the intervals the operator wants to change. Longer intervals reduce
background Docker and CPU activity, especially on hosts such as a Raspberry
Pi 5. Worker actions still use fresh Gate and Queue reads. Add the supported
settings to the deployment's `.env` and use the helper's `apply` command.
An invalid value prevents startup. Check container logs and panel refresh
behaviour after applying changes.
