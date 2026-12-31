"""Select Attempts and bring their archives and limits to this machine.

Archives come from `agentfleet` and land in the same verified cache that
debug-agent's fetch-run.sh uses. Nothing here changes an agent: it lists,
exports and reads.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import urllib.parse

from .metrics import parse_time

LIB = pathlib.Path(__file__).resolve().parent
VERIFY = LIB.parents[2] / "debug-agent" / "scripts" / "lib" / "verify_archive.py"
CACHE = pathlib.Path(
    os.environ.get("AGENT_LOG_CACHE")
    or pathlib.Path.home() / ".cache" / "simple-coding-agent-env"
)
INSTANCE_LABEL = "io.github.lbacik.agent-operator.instance"
USER_LABEL = "io.github.lbacik.agent-operator.exec-user"
LEDGER = "run-ledger.sqlite3"
DEFAULT_STATE_DIR = "/var/lib/coding-agent"
_limits_lock = threading.Lock()


class FetchError(Exception):
    pass


def run(command, timeout=120, **kwargs):
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, **kwargs
        )
    except FileNotFoundError:
        raise FetchError("{} is not installed".format(command[0]))
    except subprocess.TimeoutExpired:
        raise FetchError("timed out: {}".format(" ".join(command[:6])))
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
        raise FetchError("{}: {}".format(" ".join(command[:3]), tail[0][:300]))
    return done.stdout


def fleet(context, *command):
    data = json.loads(run(["agentfleet", *command, "--context", context]))
    if data.get("ok") is False:
        raise FetchError((data.get("error") or {}).get("message", "agentfleet failed"))
    return data.get("result", data)


def list_instances(context):
    data = json.loads(run(["agentfleet", "--json", "--context", context, "ls"]))
    return [i for i in data.get("instances", []) if not i.get("duplicate")]


def identity(context, name):
    data = json.loads(
        run(["agentfleet", "--json", "--context", context, "identity", name])
    )
    if data.get("ok") is False:
        raise FetchError((data.get("error") or {}).get("message", "identity failed"))
    return data["result"]


def list_attempts(context, name, since=None):
    """All Attempts, newest first; stops paging once past `since`."""
    cursor, found = None, []
    while True:
        command = ["attempts", "ls", "--json", "--limit", "100"]
        if cursor:
            command += ["--before", cursor]
        page = fleet(context, *command, name)
        found += page["attempts"]
        cursor = page.get("next_cursor")
        if not cursor or not page["attempts"]:
            return found
        if since and all(parse_time(a["started_at"]) < since for a in page["attempts"]):
            return found


def archive_dir(context, instance, backend, repository, attempt_id):
    parts = [urllib.parse.quote(p, safe="") for p in
             (context, instance, backend, repository, attempt_id)]
    return CACHE.joinpath("contract-attempts", *parts)


def verified(root, sealed_at=None):
    command = ["python3", str(VERIFY)]
    if sealed_at:
        command += ["--sealed-at", sealed_at]
    return subprocess.run(
        command + [str(root)], capture_output=True
    ).returncode == 0


def fetch_archive(context, instance, backend, repository, attempt):
    """Return (directory, reused). Sealed archives never change, so a verified
    copy is reused; an open Attempt is a moving snapshot, exported every time."""
    target = archive_dir(context, instance, backend, repository, attempt["attempt_id"])
    if attempt.get("sealed") and (target / "manifest.json").exists() \
            and verified(target, attempt["sealed_at"]):
        return target, True
    target.parent.mkdir(parents=True, exist_ok=True)
    for _try in range(3):
        with tempfile.TemporaryDirectory(dir=target.parent) as work:
            tar = pathlib.Path(work) / "export.tar"
            run(["agentfleet", "attempts", "export", "--context", context,
                 "--output", str(tar), instance, attempt["attempt_id"]], timeout=600)
            unpacked = pathlib.Path(work) / "archive"
            unpacked.mkdir()
            with tarfile.open(tar) as handle:
                handle.extractall(unpacked, filter="data")
            if verified(unpacked):
                shutil.rmtree(target, ignore_errors=True)
                unpacked.rename(target)
                return target, False
    raise FetchError("export of {} stayed torn after 3 tries".format(attempt["attempt_id"]))


def cached_archives(contexts):
    """Everything already in the cache, for hosts that cannot be reached."""
    root = CACHE / "contract-attempts"
    for manifest in sorted(root.glob("*/*/*/*/*/manifest.json")):
        parts = [urllib.parse.unquote(p) for p in manifest.parent.relative_to(root).parts]
        if contexts and parts[0] not in contexts:
            continue
        with open(manifest, encoding="utf-8") as handle:
            attempt = json.load(handle)["attempt"]
        yield dict(zip(("context", "instance", "backend", "repository"), parts)), \
            attempt, manifest.parent


# --- limits -----------------------------------------------------------------

def _limits_path(context, instance):
    # Bump the version when ledger_extract.py prints different fields.
    return CACHE / "report-limits" / "v3" / urllib.parse.quote(context, safe="") \
        / (urllib.parse.quote(instance, safe="") + ".json")


def _limits_key(attempt_id, created_at):
    # The start time guards against a recreated volume that reuses IDs.
    return "{}|{}".format(attempt_id, parse_time(created_at).isoformat())


def cached_limits(context, instance):
    try:
        with open(_limits_path(context, instance), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def limits_for(limits, attempt):
    return limits.get(_limits_key(attempt["attempt_id"], attempt["started_at"]))


def _container(context, instance):
    names = run(["docker", "--context", context, "ps", "-a", "--filter",
                 "label={}={}".format(INSTANCE_LABEL, instance),
                 "--format", "{{.Names}}"]).split()
    if not names:
        raise FetchError("no container carries instance {}".format(instance))
    raw = run(["docker", "--context", context, "inspect", "--format",
               '{"cmd":{{json .Config.Cmd}},"running":{{json .State.Running}},'
               '"user":{{json (index .Config.Labels "' + USER_LABEL + '")}}}',
               names[0]])
    return names[0], json.loads(raw)


def fetch_limits(context, instance):
    """Read the limits from the Worker's Run Ledger and merge them into the
    cache. A running container answers through `exec`; from a stopped one the
    ledger file is copied out, so nothing has to be started."""
    name, info = _container(context, instance)
    command = info["cmd"] or []
    state = DEFAULT_STATE_DIR
    if "--state-dir" in command[:-1]:
        state = command[command.index("--state-dir") + 1]
    script = (LIB / "ledger_extract.py").read_text(encoding="utf-8")
    docker = ["docker", "--context", context]
    if info["running"]:
        user = ["--user", info["user"]] if info.get("user") else []
        output = run(docker + ["exec", "-i", *user, name, "python3", "-",
                               "{}/{}".format(state, LEDGER)], input=script)
    else:
        with tempfile.TemporaryDirectory() as work:
            for suffix in ("", "-wal", "-shm"):
                try:
                    run(docker + ["cp", "-q", "{}:{}/{}{}".format(name, state, LEDGER, suffix),
                                  work])
                except FetchError:
                    if not suffix:
                        raise
            output = run(["python3", "-", str(pathlib.Path(work) / LEDGER), "rw"],
                         input=script)
    limits = cached_limits(context, instance)
    for entry in json.loads(output)["attempts"]:
        limits[_limits_key(entry["attempt_id"], entry["created_at"])] = entry
    path = _limits_path(context, instance)
    with _limits_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(limits), encoding="utf-8")
    return limits


# --- code host ----------------------------------------------------------------

def pull_request(url):
    if not re.match(r"https://github\.com/[^/]+/[^/]+/pull/\d+$", url or ""):
        return None
    data = json.loads(run([
        "gh", "pr", "view", url, "--json",
        "state,isDraft,mergedAt,additions,deletions,changedFiles,title,reviewDecision",
    ]))
    return data
