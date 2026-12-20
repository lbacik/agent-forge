#!/bin/sh
# Manage one agent-orchestrator per Docker context (default orbstack).
# Commands:
#   init --ref <tag|sha> [--port <port>] [--profile direct|proxy]
#        [--proxy-network <network> --virtual-host <name> [--letsencrypt-host <name>]]
#        [--bind <IPv4>] (refs with a configurable bind address only)
#   up | upgrade --ref <tag|sha> | apply | status | down
#
# Upstream compose.yaml, optional compose.proxy.yaml and .env.example
# are fetched at the pinned ref.
# A legacy template is used when that ref has no root Compose file.
# The Compose project, container and /data volume have stable names on each
# daemon. A ref is a release tag or a full commit SHA. No command removes the
# state volume or changes RUN/Selection/limit. ORCHESTRATORS_DIR is a test seam.
# Exit codes: 0 success, 1 operational failure, 2 invalid arguments.

set -eu

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
ROOT=${ORCHESTRATORS_DIR:-$(cd "$SCRIPT_DIR/../../../.." && pwd)/orchestrators}
UPSTREAM=https://github.com/lbacik/agent-orchestrator.git
RAW=https://raw.githubusercontent.com/lbacik/agent-orchestrator
PROJECT=agent-orchestrator
SOCK=/var/run/docker.sock
REF_LABEL=io.github.lbacik.agent-forge.orchestrator.ref
usage="usage: orchestrator.sh [--context <ctx>] init|up|upgrade|apply|status|down [args] (see script header)"

die() {
  printf 'error: %s\n' "$1" >&2
  exit 1
}

usage_error() {
  printf 'error: %s\n%s\n' "$1" "$usage" >&2
  exit 2
}

need_value() {
  [ "$2" -ge 2 ] || usage_error "$1 needs a value"
}

env_get() {
  sed -n "s/^$1=//p" "$DIR/.env" | tail -n 1
}

validate_ref() {
  # The ref is also an image tag and a URL fragment.
  case "$1" in
    ''|[.-]*|*[!A-Za-z0-9._-]*) usage_error "invalid ref '$1'" ;;
  esac
  [ "${#1}" -le 128 ] || usage_error "ref is too long"
  if ! printf '%s\n' "$1" | grep -Eq '^[0-9a-f]{40}$'; then
    if printf '%s\n' "$1" | grep -Eq '^[0-9a-f]{7,39}$'; then
      die "pin the full commit SHA or a release tag"
    fi
    git ls-remote --exit-code --refs "$UPSTREAM" "refs/tags/$1" >/dev/null \
      || die "'$1' is not a reachable upstream tag; pin a tag or full commit SHA"
  fi
  curl -fsSL -o /dev/null "$RAW/$1/Dockerfile" \
    || die "cannot fetch upstream Dockerfile at $1"
}

# Return 1 only when the file genuinely does not exist at a validated ref.
fetch_optional() {
  http=$(curl -sSL -o "$3" -w '%{http_code}' "$RAW/$1/$2") \
    || die "cannot fetch $2 at $1"
  case "$http" in
    200) return 0 ;;
    404) rm -f "$3"; return 1 ;;
    *) die "cannot fetch $2 at $1 (HTTP $http)" ;;
  esac
}

prepare_compose() {
  if fetch_optional "$1" compose.yaml "$2/compose.yaml"; then
    if uses_host_network "$2/compose.yaml"; then
      cp "$SCRIPT_DIR/../assets/compose.forge.host.yaml" "$2/compose.forge.yaml"
    else
      cp "$SCRIPT_DIR/../assets/compose.forge.yaml" "$2/compose.forge.yaml"
    fi
  else
    cp "$SCRIPT_DIR/../assets/compose.yaml" "$2/compose.yaml"
  fi
  if fetch_optional "$1" compose.proxy.yaml "$2/compose.proxy.yaml"; then
    : # Included only when the proxy access profile is selected.
  fi
  if fetch_optional "$1" .env.example "$2/.env.example"; then
    : # Keep upstream's settings reference, never copy its example values to .env.
  fi
}

install_compose() {
  # A disrupted installation must not start with the previous ref's .env.
  printf 'incomplete\n' >"$DIR/.upstream-ref"
  cp "$2/compose.yaml" "$DIR/compose.yaml"
  for file in compose.forge.yaml compose.proxy.yaml .env.example; do
    if [ -f "$2/$file" ]; then
      cp "$2/$file" "$DIR/$file"
    else
      rm -f "$DIR/$file"
    fi
  done
  printf '%s\n' "$1" >"$DIR/.upstream-ref"
}

uses_host_network() {
  grep -Eq "^[[:space:]]*network_mode:[[:space:]]*(host|\"host\"|'host')[[:space:]]*(#.*)?$" "$1"
}

# Upstream bridge Compose (v0.1.6+) fixes the host publish address.
# The legacy Forge template and upstream v0.1.5 accept a configurable bind.
fixed_loopback() {
  [ -f "$1/compose.forge.yaml" ] && ! uses_host_network "$1/compose.yaml"
}

deployment_profile() {
  profile=$(env_get FORGE_PROFILE)
  printf '%s\n' "${profile:-direct}"
}

check_profile() {
  case "$1" in
    direct|proxy) ;;
    *) usage_error "unknown access profile '$1' (direct or proxy)" ;;
  esac
}

check_name() {
  case "$2" in
    ''|*[!A-Za-z0-9._-]*) usage_error "$1 must be a name containing letters, digits, '.', '_' or '-'" ;;
  esac
}

check_proxy() {
  [ -f "$1/compose.proxy.yaml" ] || die "selected ref has no upstream compose.proxy.yaml; use the direct profile"
  check_name PROXY_NETWORK "$2"
  check_name VIRTUAL_HOST "$3"
  if [ -n "$4" ]; then check_name LETSENCRYPT_HOST "$4"; fi
  network_name=$(docker_on network inspect "$2" --format '{{.Name}}') \
    || die "proxy network '$2' does not exist on context '$CONTEXT'; deploy the proxy first"
  [ "$network_name" = "$2" ] || die "use the proxy network's name '$network_name' rather than its ID"
}

check_access() {
  current_profile=$(deployment_profile)
  check_profile "$current_profile"
  if [ "$current_profile" = proxy ]; then
    check_proxy "$1" "$(env_get PROXY_NETWORK)" "$(env_get VIRTUAL_HOST)" "$(env_get LETSENCRYPT_HOST)"
  fi
}

check_bind() {
  case "$1" in
    ''|*[!0-9.]*) usage_error "--bind must be an IPv4 address" ;;
  esac
  printf '%s\n' "$1" | awk -F. '
    NF != 4 { exit 1 }
    { for (i = 1; i <= 4; i++) if ($i !~ /^[0-9]+$/ || $i > 255) exit 1 }
  ' || usage_error "--bind must be an IPv4 address"
}

check_port() {
  case "$1" in
    ''|*[!0-9]*) usage_error "--port must be a port number" ;;
  esac
  [ "$1" -ge 1 ] && [ "$1" -le 65535 ] || usage_error "--port must be between 1 and 65535"
}

docker_on() {
  docker --context "$CONTEXT" "$@"
}

compose() (
  cd "$DIR"
  if [ -f compose.local.yaml ]; then set -- -f compose.local.yaml "$@"; fi
  current_profile=$(deployment_profile)
  check_profile "$current_profile"
  if [ "$current_profile" = proxy ]; then
    [ -f compose.proxy.yaml ] || die "proxy profile needs compose.proxy.yaml at the selected ref"
    set -- -f compose.proxy.yaml "$@"
  fi
  if [ -f compose.forge.yaml ]; then set -- -f compose.forge.yaml "$@"; fi
  docker_on compose -p "$PROJECT" --env-file .env -f compose.yaml "$@"
)

require_deployment() {
  [ -f "$DIR/.env" ] && [ -f "$DIR/compose.yaml" ] \
    || die "no complete deployment in $DIR; run init"
  REF=$(env_get ORCHESTRATOR_REF)
  [ -n "$REF" ] || die "ORCHESTRATOR_REF is missing from $DIR/.env"
}

check_ref_match() {
  if [ -f "$DIR/.upstream-ref" ]; then
    [ "$(cat "$DIR/.upstream-ref")" = "$REF" ] \
      || die "Compose files and ORCHESTRATOR_REF differ; run upgrade --ref $REF"
  elif [ -f "$DIR/compose.forge.yaml" ]; then
    die "missing .upstream-ref; run upgrade --ref $REF"
  fi
}

detect_gid() {
  gid=$(docker_on run --rm -v "$SOCK:$SOCK" alpine:3 stat -c %g "$SOCK") \
    || die "cannot read the socket group on context '$CONTEXT'"
  case "$gid" in
    ''|*[!0-9]*) die "unexpected socket group ID '$gid'" ;;
  esac
  printf '%s' "$gid"
}

cmd_init() {
  ref=""; bind=127.0.0.1; port=18000; profile=direct
  proxy_network=""; virtual_host=""; letsencrypt_host=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --ref) need_value "$1" $#; ref=$2; shift 2 ;;
      --bind) need_value "$1" $#; check_bind "$2"; bind=$2; shift 2 ;;
      --port) need_value "$1" $#; check_port "$2"; port=$2; shift 2 ;;
      --profile) need_value "$1" $#; check_profile "$2"; profile=$2; shift 2 ;;
      --proxy-network) need_value "$1" $#; check_name "$1" "$2"; proxy_network=$2; shift 2 ;;
      --virtual-host) need_value "$1" $#; check_name "$1" "$2"; virtual_host=$2; shift 2 ;;
      --letsencrypt-host) need_value "$1" $#; check_name "$1" "$2"; letsencrypt_host=$2; shift 2 ;;
      *) usage_error "init: unknown argument '$1'" ;;
    esac
  done
  [ -n "$ref" ] || usage_error "init needs --ref <tag|sha>"
  if [ "$profile" = direct ] && [ -n "$proxy_network$virtual_host$letsencrypt_host" ]; then
    usage_error "proxy options need --profile proxy"
  fi
  if [ -e "$DIR/.env" ] || [ -e "$DIR/compose.yaml" ]; then
    die "deployment files already exist in $DIR; use up, upgrade or edit the settings and apply"
  fi
  validate_ref "$ref"
  existing=$(docker_on ps -a --filter 'name=^/agent-orchestrator$' --format '{{.Names}}')
  [ -z "$existing" ] || die "an existing Orchestrator is named $existing on $CONTEXT; inspect and migrate it before initialising"
  volumes=$(docker_on volume ls --format '{{.Name}}')
  if printf '%s\n' "$volumes" | grep -qxE '(agent-orchestrator_)?orchestrator-data'; then
    die "existing Orchestrator state on $CONTEXT; inspect and reuse that volume during migration"
  fi
  scratch=$(mktemp -d)
  trap 'rm -rf "$scratch"' EXIT
  prepare_compose "$ref" "$scratch"
  if fixed_loopback "$scratch" && [ "$bind" != 127.0.0.1 ]; then
    usage_error "upstream Compose publishes on 127.0.0.1; use the proxy profile for external access"
  fi
  if [ "$profile" = proxy ]; then
    check_proxy "$scratch" "$proxy_network" "$virtual_host" "$letsencrypt_host"
  fi
  gid=$(detect_gid)
  umask 077
  mkdir -p "$DIR"
  install_compose "$ref" "$scratch"
  {
    printf 'ORCHESTRATOR_REF=%s\n' "$ref"
    printf 'DOCKER_GID=%s\n' "$gid"
    printf 'FORGE_PROFILE=%s\n' "$profile"
    if ! fixed_loopback "$scratch"; then printf 'AGENT_ORCHESTRATOR_HOST=%s\n' "$bind"; fi
    printf 'AGENT_ORCHESTRATOR_PORT=%s\n' "$port"
    if [ "$profile" = proxy ]; then
      printf 'PROXY_NETWORK=%s\nVIRTUAL_HOST=%s\nLETSENCRYPT_HOST=%s\n' "$proxy_network" "$virtual_host" "$letsencrypt_host"
    fi
  } >"$DIR/.env"
  printf 'initialised %s (context %s, ref %s, DOCKER_GID %s)\n' "$DIR" "$CONTEXT" "$ref" "$gid"
  printf 'next: orchestrator.sh --context %s up\n' "$CONTEXT"
  if [ "$profile" = proxy ]; then
    printf 'proxy: %s on network %s; panel requires protected access\n' "$virtual_host" "$proxy_network"
  elif [ "$bind" != 127.0.0.1 ]; then
    printf 'Panel has no authentication; bind %s must have protected access.\n' "$bind"
  fi
}

start() {
  check_ref_match
  check_access "$DIR"
  compose config -q
  if [ "$1" = build ]; then
    compose build orchestrator
    compose up -d --no-build --pull never --wait --wait-timeout 120 orchestrator
  else
    compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 120 orchestrator
  fi
  printf 'orchestrator up on context %s (ref %s)\n' "$CONTEXT" "$REF"
}

cmd_upgrade() {
  [ $# -eq 2 ] && [ "$1" = --ref ] || usage_error "upgrade needs --ref <tag|sha>"
  require_deployment
  validate_ref "$2"
  # Older Forge deployments allowed edits to the base file. Preserve those
  # explicitly in compose.local.yaml before replacing their generated base.
  installed_ref=$(cat "$DIR/.upstream-ref" 2>/dev/null || true)
  if [ "$installed_ref" != incomplete ] && [ ! -f "$DIR/compose.forge.yaml" ] && ! cmp -s "$DIR/compose.yaml" "$SCRIPT_DIR/../assets/compose.yaml"; then
    die "move changes in the legacy compose.yaml to compose.local.yaml and restore the legacy template before upgrading"
  fi
  scratch=$(mktemp -d)
  trap 'rm -rf "$scratch"' EXIT
  prepare_compose "$2" "$scratch"
  check_access "$scratch"
  drop_bind=0
  if fixed_loopback "$scratch"; then
    drop_bind=1
    old_bind=$(env_get AGENT_ORCHESTRATOR_HOST)
    if [ -n "$old_bind" ] && [ "$old_bind" != 127.0.0.1 ]; then
      printf 'upstream now publishes on loopback; configure proxy access to replace the previous bind %s\n' "$old_bind"
    fi
  fi
  tmp=$(mktemp "$DIR/.env.XXXXXX")
  trap 'rm -rf "$scratch"; rm -f "$tmp"' EXIT
  awk -v ref="$2" -v drop_bind="$drop_bind" '
    /^ORCHESTRATOR_REF=/ { if (!done) print "ORCHESTRATOR_REF=" ref; done = 1; next }
    /^AGENT_ORCHESTRATOR_HOST=/ && drop_bind { next }
    { print }
  ' "$DIR/.env" >"$tmp"
  install_compose "$2" "$scratch"
  mv "$tmp" "$DIR/.env"
  REF=$2
  printf 'requested ref: %s (existing settings and volume kept)\n' "$REF"
  start build
}

cmd_status() {
  require_deployment
  check_ref_match
  bind=127.0.0.1
  if ! fixed_loopback "$DIR"; then
    bind=$(env_get AGENT_ORCHESTRATOR_HOST)
  fi
  port=$(env_get AGENT_ORCHESTRATOR_PORT)
  printf 'orchestrator (context %s, requested ref %s, host %s:%s)\n' \
    "$CONTEXT" "$REF" "${bind:-127.0.0.1}" "${port:-18000}"
  ps=$(compose ps -a --format '{{.Name}}|{{.State}}|{{.Health}}' orchestrator)
  [ -n "$ps" ] || die "container not created (run up)"
  printf 'container: %s\n' "$ps"
  [ "$ps" = "$PROJECT|running|healthy" ] || die "container is not running and healthy; check Compose logs"
  running_ref=$(docker_on inspect --format "{{index .Config.Labels \"$REF_LABEL\"}}" "$PROJECT")
  printf 'running ref: %s\n' "$running_ref"
  problem=0
  if [ "$running_ref" != "$REF" ]; then
    printf 'error: requested ref differs from the running container ref\n' >&2
    problem=1
  fi
  network_mode=$(docker_on inspect --format '{{.HostConfig.NetworkMode}}' "$PROJECT")
  printf 'network mode: %s\n' "$network_mode"
  if [ "$(deployment_profile)" = proxy ]; then
    proxy_network=$(env_get PROXY_NETWORK)
    virtual_host=$(env_get VIRTUAL_HOST)
    # shellcheck disable=SC2016 # Docker inspect Go-template variables.
    networks=$(docker_on inspect --format '{{range $name, $net := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$PROJECT")
    if [ -n "$proxy_network" ] && printf '%s\n' "$networks" | grep -Fxq -- "$proxy_network"; then
      printf 'proxy network: %s (host %s)\n' "$proxy_network" "$virtual_host"
    else
      printf 'error: container is not attached to proxy network %s\n' "$proxy_network" >&2
      problem=1
    fi
  fi
  if compose exec -T orchestrator docker version --format '{{.Server.Version}}'; then
    printf 'docker socket: ok\n'
  else
    printf 'docker socket: failed; check DOCKER_GID on context %s\n' "$CONTEXT" >&2
    problem=1
  fi
  mount=$(docker_on inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}}|{{.Name}}{{end}}{{end}}' "$PROJECT")
  case "$mount" in
    volume\|?*)
      if compose exec -T orchestrator python -c 'import os; assert os.path.ismount("/data") and os.path.isfile("/data/state.db") and os.access("/data", os.W_OK)'; then
        printf 'state mount: %s\n' "${mount#*|}"
      else
        printf 'error: state directory or database is unavailable\n' >&2
        problem=1
      fi
      ;;
    *) printf 'error: /data is not a named volume\n' >&2; problem=1 ;;
  esac
  [ "$problem" -eq 0 ]
}

CONTEXT=orbstack
while [ $# -gt 0 ]; do
  case "$1" in
    --context) need_value "$1" $#; CONTEXT=$2; shift 2 ;;
    -h|--help) printf '%s\n' "$usage"; exit 0 ;;
    -*) usage_error "unknown option '$1'" ;;
    *) break ;;
  esac
done
case "$CONTEXT" in
  ''|.|..|*[!A-Za-z0-9._-]*) usage_error "invalid context name '$CONTEXT'" ;;
esac
DIR=$ROOT/$CONTEXT
[ $# -ge 1 ] || usage_error "missing command"
cmd=$1
shift

# These deployment settings must come from the selected directory's .env.
unset DOCKER_HOST DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME ORCHESTRATOR_REF DOCKER_GID AGENT_ORCHESTRATOR_HOST AGENT_ORCHESTRATOR_PORT FORGE_PROFILE PROXY_NETWORK VIRTUAL_HOST LETSENCRYPT_HOST

case "$cmd" in
  init) cmd_init "$@" ;;
  upgrade) cmd_upgrade "$@" ;;
  up|apply|status|down)
    [ $# -eq 0 ] || usage_error "$cmd takes no arguments"
    case "$cmd" in
      up) require_deployment; validate_ref "$REF"; start build ;;
      apply) require_deployment; start reuse ;;
      status) cmd_status ;;
      down)
        require_deployment
        compose down
        printf 'orchestrator stopped on context %s; state volume kept\n' "$CONTEXT"
        ;;
    esac
    ;;
  *) usage_error "unknown command '$cmd'" ;;
esac
