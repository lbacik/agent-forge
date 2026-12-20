#!/bin/sh
# Exercise the helper with fake Docker, git and curl. No daemon or network.
set -eu

SKILL=$(cd "$(dirname "$0")/.." && pwd)
HELPER=$SKILL/scripts/orchestrator.sh
sh -n "$HELPER"
shellcheck "$HELPER"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/bin"
export ORCHESTRATORS_DIR="$WORK/deployments" CALLS="$WORK/calls"
export PATH="$WORK/bin:$PATH"
export DOCKER_HOST=tcp://wrong-host:2375 DOCKER_CONTEXT=wrong-context ORCHESTRATOR_REF=wrong-ref DOCKER_GID=888
export FORGE_PROFILE=wrong-profile PROXY_NETWORK=wrong-network VIRTUAL_HOST=wrong-host LETSENCRYPT_HOST=wrong-host

cat >"$WORK/bin/docker" <<'STUB'
#!/bin/sh
set -eu
[ "$1" = --context ] && [ -z "${DOCKER_HOST+x}" ] && [ -z "${DOCKER_CONTEXT+x}" ]
printf '%s\n' "$*" >>"$CALLS"
shift 2
case "$1" in
  ps) printf '%s' "${EXISTING_CONTAINER:-}" ;;
  volume) [ "$2" = ls ]; printf '%s' "${EXISTING_VOLUME:-}" ;;
  run) echo 991 ;;
  network)
    [ "$2" = inspect ] && [ "$3" = main ] && [ "${MISSING_PROXY:-0}" = 0 ]
    echo main
    ;;
  inspect)
    case "$3" in
      *Config.Labels*) printf '%s\n' "${RUNNING_REF:-v0.1.4}" ;;
      *Mounts*) echo 'volume|agent-orchestrator_orchestrator-data' ;;
      *HostConfig.NetworkMode*) echo agent-orchestrator_default ;;
      *NetworkSettings.Networks*)
        printf 'agent-orchestrator_default\n'
        if [ "${MISSING_PROXY_ATTACHMENT:-0}" = 0 ]; then printf 'main\n'; fi
        ;;
      *) exit 99 ;;
    esac
    ;;
  compose)
    [ -z "${ORCHESTRATOR_REF+x}" ] && [ -z "${DOCKER_GID+x}" ]
    [ -z "${FORGE_PROFILE+x}" ] && [ -z "${PROXY_NETWORK+x}" ] && [ -z "${VIRTUAL_HOST+x}" ] && [ -z "${LETSENCRYPT_HOST+x}" ]
    [ "$2 $3 $4 $5 $6 $7" = '-p agent-orchestrator --env-file .env -f compose.yaml' ]
    [ -f .env ] && [ -f compose.yaml ]
    shift 7
    if [ -f compose.forge.yaml ]; then
      [ "$1 $2" = '-f compose.forge.yaml' ]
      shift 2
    fi
    if grep -qx 'FORGE_PROFILE=proxy' .env; then
      [ "$1 $2" = '-f compose.proxy.yaml' ] && [ -f compose.proxy.yaml ]
      shift 2
    fi
    if [ -f compose.local.yaml ]; then
      [ "$1 $2" = '-f compose.local.yaml' ]
      shift 2
    fi
    case "$1" in
      config|build|up|down) ;;
      ps) echo 'agent-orchestrator|running|healthy' ;;
      exec)
        case "$4" in
          docker) [ "${SOCKET_FAIL:-0}" = 0 ]; echo 28.3.0 ;;
          python) ;;
          *) exit 99 ;;
        esac
        ;;
      *) exit 99 ;;
    esac
    ;;
  *) exit 99 ;;
esac
STUB

cat >"$WORK/bin/git" <<'STUB'
#!/bin/sh
case "$*" in
  *refs/tags/v0.1.4|*refs/tags/v0.1.5|*refs/tags/v0.1.6|*refs/tags/v0.2.0) exit 0 ;;
  *) exit 2 ;;
esac
STUB

cat >"$WORK/bin/curl" <<'STUB'
#!/bin/sh
set -eu
if [ "$1" = -fsSL ]; then
  case "$*" in
    *v0.1.4/Dockerfile|*v0.1.5/Dockerfile|*v0.1.6/Dockerfile|*v0.2.0/Dockerfile|*0123456789abcdef0123456789abcdef01234567/Dockerfile) exit 0 ;;
    *) exit 22 ;;
  esac
fi
[ "$1 $2 $4 $5" = '-sSL -o -w %{http_code}' ]
if [ "${FETCH_FAIL:-0}" = 1 ]; then
  echo 503
  exit 0
fi
case "$6" in
  *v0.1.4/*|*0123456789abcdef0123456789abcdef01234567/*)
    printf '404: Not Found' >"$3"
    printf '404'
    ;;
  *v0.1.5/compose.yaml)
    cat >"$3" <<'COMPOSE'
services:
  orchestrator:
    build: .
    image: agent-orchestrator
    container_name: agent-orchestrator
    network_mode: host
    group_add:
      - "${DOCKER_GID:-116}"
    env_file: .env
    command: ["agent-orchestrator", "--host", "${AGENT_ORCHESTRATOR_HOST:-127.0.0.1}", "--port", "${AGENT_ORCHESTRATOR_PORT:-18000}"]
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - orchestrator-data:/data
volumes:
  orchestrator-data:
COMPOSE
    printf '200'
    ;;
  *v0.1.5/compose.proxy.yaml)
    printf '404: Not Found' >"$3"
    printf '404'
    ;;
  *v0.1.5/.env.example)
    printf 'DOCKER_GID=116\nAGENT_ORCHESTRATOR_HOST=10.0.1.11\nAGENT_ORCHESTRATOR_RECONCILE_INTERVAL_SECONDS=1\n' >"$3"
    printf '200'
    ;;
  *v0.1.6/compose.yaml|*v0.2.0/compose.yaml)
    cat >"$3" <<'COMPOSE'
services:
  orchestrator:
    build: .
    image: agent-orchestrator
    container_name: agent-orchestrator
    ports:
      - "127.0.0.1:${AGENT_ORCHESTRATOR_PORT:-18000}:8000"
    group_add:
      - "${DOCKER_GID:-116}"
    env_file: .env
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - orchestrator-data:/data
volumes:
  orchestrator-data:
COMPOSE
    printf '200'
    ;;
  *v0.1.6/compose.proxy.yaml|*v0.2.0/compose.proxy.yaml)
    cat >"$3" <<'COMPOSE'
services:
  orchestrator:
    environment:
      VIRTUAL_HOST: "${VIRTUAL_HOST:?set VIRTUAL_HOST}"
      VIRTUAL_PORT: "8000"
      LETSENCRYPT_HOST: "${LETSENCRYPT_HOST:-}"
    networks: [default, proxy]
networks:
  proxy:
    external: true
    name: "${PROXY_NETWORK:?set PROXY_NETWORK}"
COMPOSE
    printf '200'
    ;;
  *v0.1.6/.env.example|*v0.2.0/.env.example)
    printf 'DOCKER_GID=116\nAGENT_ORCHESTRATOR_PORT=18000\n#PROXY_NETWORK=main\n#VIRTUAL_HOST=orchestrator.example.com\n' >"$3"
    printf '200'
    ;;
  *) exit 99 ;;
esac
STUB
chmod +x "$WORK/bin/"*

run() {
  sh "$HELPER" "$@" >"$WORK/stdout" 2>"$WORK/stderr" || {
    cat "$WORK/stdout" "$WORK/stderr" >&2
    exit 1
  }
}

reject() {
  if sh "$HELPER" "$@" >"$WORK/stdout" 2>"$WORK/stderr"; then
    printf 'unexpected success: %s\n' "$*" >&2
    exit 1
  fi
}

reject --context ../escape init --ref v0.1.4
reject --context rpi5 init --ref main
reject --context rpi5 init --ref 0123456
reject --context rpi5 init --ref v0.1.4 --bind 999.0.0.1
reject --context rpi5 init --ref v0.1.4 --port 0
[ ! -e "$ORCHESTRATORS_DIR/rpi5" ]

export EXISTING_CONTAINER=agent-orchestrator
reject --context rpi5 init --ref v0.1.4
unset EXISTING_CONTAINER
export EXISTING_VOLUME=agent-orchestrator_orchestrator-data
reject --context rpi5 init --ref v0.1.4
unset EXISTING_VOLUME
[ ! -e "$ORCHESTRATORS_DIR/rpi5" ]

run --context rpi5 init --ref v0.1.4
ENV_FILE="$ORCHESTRATORS_DIR/rpi5/.env"
grep -qx 'ORCHESTRATOR_REF=v0.1.4' "$ENV_FILE"
grep -qx 'DOCKER_GID=991' "$ENV_FILE"
grep -qx 'AGENT_ORCHESTRATOR_HOST=127.0.0.1' "$ENV_FILE"
grep -qx 'AGENT_ORCHESTRATOR_PORT=18000' "$ENV_FILE"
grep -qx 'v0.1.4' "$ORCHESTRATORS_DIR/rpi5/.upstream-ref"
[ ! -f "$ORCHESTRATORS_DIR/rpi5/compose.forge.yaml" ]
reject --context rpi5 init --ref v0.2.0
grep -qx 'ORCHESTRATOR_REF=v0.1.4' "$ENV_FILE"

run init --ref 0123456789abcdef0123456789abcdef01234567 --port 18001
grep -qx 'AGENT_ORCHESTRATOR_PORT=18001' "$ORCHESTRATORS_DIR/orbstack/.env"

run --context remote init --ref v0.1.5
grep -q 'network_mode: host' "$ORCHESTRATORS_DIR/remote/compose.yaml"
[ -f "$ORCHESTRATORS_DIR/remote/compose.forge.yaml" ]
grep -qx 'AGENT_ORCHESTRATOR_HOST=127.0.0.1' "$ORCHESTRATORS_DIR/remote/.env"
grep -qx 'AGENT_ORCHESTRATOR_HOST=10.0.1.11' "$ORCHESTRATORS_DIR/remote/.env.example"
cmp "$SKILL/assets/compose.forge.host.yaml" "$ORCHESTRATORS_DIR/remote/compose.forge.yaml"

reject --context current init --ref v0.1.6 --bind 10.0.1.11
reject --context current init --ref v0.1.6 --proxy-network main
reject --context current init --ref v0.1.6 --profile proxy --proxy-network missing --virtual-host orchestrator.example.com
reject --context current init --ref v0.1.5 --profile proxy --proxy-network main --virtual-host orchestrator.example.com
[ ! -e "$ORCHESTRATORS_DIR/current" ]
run --context current init --ref v0.1.6 --port 18001
grep -qx 'FORGE_PROFILE=direct' "$ORCHESTRATORS_DIR/current/.env"
grep -qx 'AGENT_ORCHESTRATOR_PORT=18001' "$ORCHESTRATORS_DIR/current/.env"
if grep -q '^AGENT_ORCHESTRATOR_HOST=' "$ORCHESTRATORS_DIR/current/.env"; then exit 1; fi
cmp "$SKILL/assets/compose.forge.yaml" "$ORCHESTRATORS_DIR/current/compose.forge.yaml"
[ -f "$ORCHESTRATORS_DIR/current/compose.proxy.yaml" ]
run --context current up
grep -Fq -- '--context current compose -p agent-orchestrator --env-file .env -f compose.yaml -f compose.forge.yaml build orchestrator' "$CALLS"

run --context proxybox init --ref v0.1.6 --profile proxy --proxy-network main --virtual-host orchestrator.example.com --letsencrypt-host orchestrator.example.com
PROXY_ENV="$ORCHESTRATORS_DIR/proxybox/.env"
grep -qx 'FORGE_PROFILE=proxy' "$PROXY_ENV"
grep -qx 'PROXY_NETWORK=main' "$PROXY_ENV"
grep -qx 'VIRTUAL_HOST=orchestrator.example.com' "$PROXY_ENV"
grep -qx 'LETSENCRYPT_HOST=orchestrator.example.com' "$PROXY_ENV"
run --context proxybox up
grep -Fq -- '--context proxybox compose -p agent-orchestrator --env-file .env -f compose.yaml -f compose.forge.yaml -f compose.proxy.yaml build orchestrator' "$CALLS"
export RUNNING_REF=v0.1.6
run --context proxybox status
grep -q 'proxy network: main (host orchestrator.example.com)' "$WORK/stdout"
export MISSING_PROXY_ATTACHMENT=1
reject --context proxybox status
unset MISSING_PROXY_ATTACHMENT RUNNING_REF
export MISSING_PROXY=1
reject --context proxybox apply
unset MISSING_PROXY
reject --context proxybox upgrade --ref v0.1.5
grep -qx 'ORCHESTRATOR_REF=v0.1.6' "$PROXY_ENV"
run --context proxybox upgrade --ref v0.2.0
grep -qx 'FORGE_PROFILE=proxy' "$PROXY_ENV"
grep -qx 'VIRTUAL_HOST=orchestrator.example.com' "$PROXY_ENV"
printf 'FORGE_PROFILE=direct\n' >>"$PROXY_ENV"
# Mimic editing the profile (one assignment) while retaining the proxy parameters.
awk '/^FORGE_PROFILE=/ { if ($0 == "FORGE_PROFILE=proxy") next } { print }' "$PROXY_ENV" >"$WORK/direct.env"
mv "$WORK/direct.env" "$PROXY_ENV"
run --context proxybox apply
grep -Fq -- '--context proxybox compose -p agent-orchestrator --env-file .env -f compose.yaml -f compose.forge.yaml up -d --no-build' "$CALLS"

run --context rpi5 up
grep -Fq -- '--context rpi5 compose -p agent-orchestrator --env-file .env -f compose.yaml build orchestrator' "$CALLS"
grep -Fq -- '--context rpi5 compose -p agent-orchestrator --env-file .env -f compose.yaml up -d --no-build --pull never --wait --wait-timeout 120 orchestrator' "$CALLS"
run --context rpi5 status
export SOCKET_FAIL=1
reject --context rpi5 status
unset SOCKET_FAIL
export RUNNING_REF=v0.2.0
reject --context rpi5 status
unset RUNNING_REF

printf 'AGENT_ORCHESTRATOR_RECONCILE_INTERVAL_SECONDS=5\n' >>"$ENV_FILE"
printf 'volumes:\n  orchestrator-data:\n    external: true\n    name: old-state\n' >"$ORCHESTRATORS_DIR/rpi5/compose.local.yaml"
run --context rpi5 upgrade --ref v0.1.5
grep -qx 'ORCHESTRATOR_REF=v0.1.5' "$ENV_FILE"
grep -qx 'v0.1.5' "$ORCHESTRATORS_DIR/rpi5/.upstream-ref"
grep -q 'network_mode: host' "$ORCHESTRATORS_DIR/rpi5/compose.yaml"
grep -q 'name: old-state' "$ORCHESTRATORS_DIR/rpi5/compose.local.yaml"
grep -Fq -- '-f compose.yaml -f compose.forge.yaml -f compose.local.yaml build orchestrator' "$CALLS"
grep -qx 'AGENT_ORCHESTRATOR_RECONCILE_INTERVAL_SECONDS=5' "$ENV_FILE"
grep -qx 'DOCKER_GID=991' "$ENV_FILE"
export RUNNING_REF=v0.1.5
run --context rpi5 status
unset RUNNING_REF

export FETCH_FAIL=1
reject --context rpi5 upgrade --ref v0.2.0
unset FETCH_FAIL
grep -qx 'ORCHESTRATOR_REF=v0.1.5' "$ENV_FILE"
grep -qx 'v0.1.5' "$ORCHESTRATORS_DIR/rpi5/.upstream-ref"
printf 'other-ref\n' >"$ORCHESTRATORS_DIR/rpi5/.upstream-ref"
reject --context rpi5 up
reject --context rpi5 apply
printf 'v0.1.5\n' >"$ORCHESTRATORS_DIR/rpi5/.upstream-ref"

run --context rpi5 upgrade --ref v0.1.6
grep -qx 'ORCHESTRATOR_REF=v0.1.6' "$ENV_FILE"
grep -qx 'v0.1.6' "$ORCHESTRATORS_DIR/rpi5/.upstream-ref"
grep -qx 'AGENT_ORCHESTRATOR_RECONCILE_INTERVAL_SECONDS=5' "$ENV_FILE"
if grep -q '^AGENT_ORCHESTRATOR_HOST=' "$ENV_FILE"; then exit 1; fi
cmp "$SKILL/assets/compose.forge.yaml" "$ORCHESTRATORS_DIR/rpi5/compose.forge.yaml"

: >"$CALLS"
run --context rpi5 apply
grep -Fq -- 'up -d --no-build --pull never --force-recreate --wait --wait-timeout 120 orchestrator' "$CALLS"
if grep -q ' build orchestrator' "$CALLS"; then exit 1; fi
run --context rpi5 down
grep -qx -- '--context rpi5 compose -p agent-orchestrator --env-file .env -f compose.yaml -f compose.forge.yaml -f compose.local.yaml down' "$CALLS"
reject --context rpi5 down -v
[ -f "$ENV_FILE" ]

run --context rpi5 upgrade --ref v0.1.4
grep -qx 'v0.1.4' "$ORCHESTRATORS_DIR/rpi5/.upstream-ref"
[ ! -f "$ORCHESTRATORS_DIR/rpi5/compose.forge.yaml" ]
[ ! -f "$ORCHESTRATORS_DIR/rpi5/compose.proxy.yaml" ]
[ ! -f "$ORCHESTRATORS_DIR/rpi5/.env.example" ]
grep -q 'name: old-state' "$ORCHESTRATORS_DIR/rpi5/compose.local.yaml"

printf 'orchestrator-helpers: all checks passed\n'
