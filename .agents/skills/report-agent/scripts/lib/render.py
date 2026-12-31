"""Render the collected records as Markdown. Numbers only, no judgement."""

import collections
import datetime as dt
import statistics

from .metrics import DIMENSIONS, parse_time, share

SECTIONS = ("task-limits", "summary", "limits", "tasks", "workflows", "workers", "days",
            "attempts", "course", "notes")

PL = {
    "Limits per task": "Limity według zadań",
    "Used / limit in the Attempt closest to the limit; limits apply to one Attempt. Bold: 80% or more.":
        "Zużyto / limit w próbie, która była najbliżej limitu; limity dotyczą jednej próby. Pogrubienie: co najmniej 80%.",
    "Set, but use is not in the archives": "Ustawione, ale archiwa nie podają zużycia",
    "Constants in the code of the installed release": "Stałe w kodzie zainstalowanego wydania",
    "No limits known in this scope.": "Brak znanych limitów w tym zakresie.",
    "context-tokens: largest request of a step against its `soft-tokens`, else `hard-tokens`, else the pin's threshold; step limits: Step Allowances (`steps.*.limits`); max-executions: only steps that may run more than once.":
        "context-tokens: największe żądanie kroku wobec jego `soft-tokens`, a bez nich `hard-tokens` lub progu pinu; step limits: limity kroków (`steps.*.limits`); max-executions: tylko kroki, które mogą się powtarzać.",
    "Agent work report": "Raport pracy agentów",
    "Scope": "Zakres", "Generated": "Wygenerowano", "attempts": "prób",
    "Summary": "Podsumowanie", "Metric": "Miara", "Value": "Wartość",
    "Attempts": "Próby", "Tasks": "Zadania", "Outcomes": "Wyniki",
    "Pull requests delivered": "Dostarczone pull requesty",
    "Agent time (sum)": "Czas pracy (suma)",
    "Attempt duration, median / max": "Czas próby, mediana / maks.",
    "Cost": "Koszt", "Cost per task, median / max": "Koszt zadania, mediana / maks.",
    "Effective tokens": "Tokeny efektywne", "All tokens": "Tokeny ogółem",
    "Output tokens": "Tokeny wyjściowe", "Cache hit rate": "Trafienia cache",
    "Model calls": "Wywołania modelu", "Tool calls": "Wywołania narzędzi",
    "subagent": "Sub-agent", "advisor": "Advisor", "Who": "Kto",
    "Rounds of Sub-agents and Advisors (max-rounds)": "Rundy Sub-agentów i Advisorów (max-rounds)",
    "Set in workflow.yml": "Ustawienie w workflow.yml", "default": "domyślnie",
    "Conversations": "Rozmowy", "Rounds, median / max": "Rundy, mediana / maks.",
    "Cut off without a report": "Ucięte bez raportu",
    "Models": "Modele", "Limit value": "Wartość limitu",
    "Claims given back to another Worker (not counted)":
        "Claimy oddane innemu Workerowi (nieliczone)", "and {} more": "i {} więcej",
    "Limit use": "Wykorzystanie limitów",
    "Share of the Attempt Ceiling, median / max.": "Udział w limicie całej próby (Attempt Ceiling), mediana / maks.",
    "Workflow": "Workflow", "Time": "Czas", "Context": "Kontekst",
    "Tightest limits": "Najbliżej limitu", "Attempt": "Próba", "Limit": "Limit",
    "Used": "Zużyto", "Share": "Udział",
    "Limits that changed the course": "Limity, które zmieniły przebieg",
    "None": "Brak", "Result": "Wynik", "Task": "Zadanie", "Title": "Tytuł",
    "Course": "Przebieg", "By Workflow": "Według Workflow",
    "By Worker": "Według Workera", "By day": "Według dnia", "Day": "Dzień",
    "Worker": "Worker", "Median time": "Mediana czasu", "Start": "Start",
    "Validation": "Walidacja", "First validation passed": "Pierwsza walidacja zaliczona",
    "Validation rounds, max": "Rundy walidacji, maks.",
    "Time split": "Podział czasu", "model": "model", "tools": "narzędzia",
    "operations": "operacje", "claim and finalisation": "claim i finalizacja",
    "Delegated work (Sub-agents and Advisors)": "Praca zlecona (Sub-agenci i Advisorzy)",
    "of cost": "kosztu", "of effective tokens": "tokenów efektywnych",
    "Advisor endings": "Zakończenia konsultacji", "Most used tools": "Najczęstsze narzędzia",
    "Data notes": "Uwagi do danych", "cost": "koszt", "effective tokens": "tokeny efektywne",
    "tool calls": "wywołania narzędzi", "time": "czas", "attempt": "próba",
    "work-pool": "pula robocza", "step": "krok",
    "offline": "Tryb offline: tylko archiwa z lokalnego cache, lista może być niepełna.",
    "context": "Kontekst nieodczytany", "instance": "Instancja nieodczytana",
    "archive": "Archiwum pominięte", "limits": "Limity nieodczytane",
    "github": "Pull request nieodczytany",
    "Limits unknown for": "Brak limitów dla",
    "Incomplete usage (interrupted or running step)": "Niepełne zużycie (krok przerwany lub w toku)",
    "Not finished when read, left out of the durations":
        "Niezakończone w chwili odczytu, pominięte w czasach",
    "No usage data for this backend": "Brak danych o zużyciu dla tego backendu",
    "Limits come from the Workers' Run Ledgers, outside the operator contract.":
        "Limity pochodzą z Run Ledgerów Workerów, spoza kontraktu operatora.",
    "Cost is the Worker's own meter: reported tokens times the prices pinned in its configuration, not a bill.":
        "Koszt to licznik Workera: zgłoszone tokeny razy ceny z jego konfiguracji, a nie faktura.",
    "merged": "scalony", "open": "otwarty", "closed": "zamknięty", "draft": "szkic",
    "Size": "Rozmiar", "files": "pl.",
}
EN = {
    "subagent": "Sub-agent", "advisor": "Advisor",
    "offline": "Offline: only archives already in the local cache; the list may be incomplete.",
    "context": "Context not read", "instance": "Instance not read",
    "archive": "Archive left out", "limits": "Limits not read",
    "github": "Pull request not read",
}
DEFAULT_ROUNDS = 8  # coding-agent's own bound for a pin without `max-rounds`
UNITS = {"cost_usd": "cost", "effective_tokens": "effective tokens",
         "tool_calls": "tool calls", "wall_clock_minutes": "time"}


def duration(value):
    if value is None:
        return "–"
    value = int(round(value))
    hours, rest = divmod(value, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "{}h {:02d}m".format(hours, minutes)
    return "{}m {:02d}s".format(minutes, secs) if minutes else "{}s".format(secs)


def money(value):
    if value is None:
        return "–"
    return "${:.2f}".format(value) if value >= 1 else "${:.4f}".format(value)


def count(value):
    if value is None:
        return "–"
    if value >= 1e6:
        return "{:.2f}M".format(value / 1e6)
    return "{:.1f}k".format(value / 1e3) if value >= 1e4 else "{:.0f}".format(value)


def percent(value):
    if value is None:
        return "–"
    return "{:.1f}%".format(value * 100) if value < 0.1 else "{:.0f}%".format(value * 100)


def amount(dimension, value):
    if dimension == "cost_usd":
        return money(value)
    if dimension == "wall_clock_minutes":
        return duration(value * 60)
    return count(value)


def mid_max(values, show):
    values = [v for v in values if v is not None]
    if not values:
        return "–"
    if len(values) == 1:
        return show(values[0])
    return "{} / {}".format(show(statistics.median(values)), show(max(values)))


def cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def table(head, rows, right=()):
    lines = ["| " + " | ".join(head) + " |",
             "|" + "|".join("---:" if i in right else "---" for i in range(len(head))) + "|"]
    lines += ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return lines


def total(records, field):
    values = [(r["usage"] or {}).get(field) for r in records]
    values = [v for v in values if v is not None]
    return sum(values) if values else None


def tally(values):
    return ", ".join("{} {}".format(name, n)
                     for name, n in collections.Counter(values).most_common())


def outcomes(records):
    return tally(r["status"] for r in records)


def by(records, key):
    groups = collections.OrderedDict()
    for record in records:
        groups.setdefault(key(record), []).append(record)
    return groups


def local(value):
    return parse_time(value).astimezone()


def course(steps):
    """`implement ×2 → validate:failed → ...`: repeated steps folded, routine
    results left out, so the eye lands on what went differently."""
    routine = {"ready", "done", "passed", "pushed", "opened", "enabled", "posted",
               "no-changes", "up-to-date", "approved", "handoff", "resolved"}
    names = []
    for step in steps:
        result = step["result"]
        names.append(step["step"] if result in routine
                     else "{}:{}".format(step["step"], result or "?"))
    folded = []
    for name in names:
        if folded and folded[-1][0] == name:
            folded[-1][1] += 1
        else:
            folded.append([name, 1])
    return " → ".join(n if c == 1 else "{} ×{}".format(n, c) for n, c in folded)


def pull_label(record, t):
    if not record["pull_request"]:
        return ""
    label = "[#{}]({})".format(record["pull_request"], record["pull_request_url"])
    remote = record.get("github")
    if remote:
        state = "draft" if remote["isDraft"] and remote["state"] == "OPEN" \
            else remote["state"].lower()
        label += " {} +{}/−{}".format(t(state), remote["additions"], remote["deletions"])
    return label


def summary(records, yielded, t):
    done = [r for r in records if r["duration_seconds"] is not None]
    tasks = by(records, lambda r: (r["repository"], r["task"]))
    costs = [total(group, "cost_usd") for group in tasks.values()]
    raw, cached = total(records, "input_tokens"), total(records, "cache_read_tokens")
    pulls = {r["pull_request_url"] for r in records if r["pull_request_url"]}
    models = collections.Counter(
        "{} ({}{})".format(m["model"], m["effort"], role)
        for r in records
        for m, role in [(r["model"], "")] + [(a, ", Advisor") for a in r["advisor_models"]]
        if m)
    rows = [
        (t("Attempts"), len(records)), (t("Tasks"), len(tasks)),
        (t("Outcomes"), outcomes(records)),
        (t("Claims given back to another Worker (not counted)"), yielded),
        (t("Pull requests delivered"), len(pulls)),
        (t("Agent time (sum)"), duration(sum(r["duration_seconds"] for r in done)) if done else "–"),
        (t("Attempt duration, median / max"), mid_max([r["duration_seconds"] for r in done], duration)),
        (t("Cost"), money(total(records, "cost_usd"))),
        (t("Cost per task, median / max"), mid_max(costs, money)),
        (t("Effective tokens"), count(total(records, "effective_tokens"))),
        (t("All tokens"), count(total(records, "tokens"))),
        (t("Output tokens"), count(total(records, "output_tokens"))),
        (t("Cache hit rate"), percent(cached / raw if raw and cached is not None else None)),
        (t("Model calls"), count(total(records, "model_calls"))),
        (t("Tool calls"), count(total(records, "tool_calls"))),
        (t("Models"), tally(models.elements()) or "–"),
    ]
    return ["## " + t("Summary"), ""] + table([t("Metric"), t("Value")], rows)


LIMIT_COLUMNS = (
    "cost-usd", "effective-tokens", "tool-calls", "wall-clock-minutes",
    "context-tokens", "step limits", "max-executions", "max-rounds subagent",
    "max-rounds advisor", "max-parallel-subagents", "output-cap-tokens",
    "max-automatic-pickups", "max-resumes", "relay max-rounds",
)


def plain(value):
    """A limit as configured: `600`, `6M`, `0.09`."""
    if value is None:
        return "–"
    if value >= 1e6:
        return "{:.2f}".format(value / 1e6).rstrip("0").rstrip(".") + "M"
    if value >= 1e4:
        return "{:.1f}".format(value / 1e3).rstrip("0").rstrip(".") + "k"
    return "{:.2f}".format(value).rstrip("0").rstrip(".") if value % 1 else str(int(value))


def limit_cell(uses, setting):
    """`uses`: the `task_limits` of the Attempts behind one row."""
    if setting == "step limits":
        # One column for all Step Allowances: few steps set more than cost.
        names = sorted({name for use in uses for name in use if name.startswith("step ")})
        return ", ".join("{} {}".format(name[5:], limit_cell(uses, name))
                         for name in names) or "–"
    rows = [use[setting] for use in uses if setting in use]
    if not rows:
        return "–"
    row = max(rows, key=share)
    text = "{} / {}".format(plain(row["used"]), plain(row["limit"]))
    # Running every allowed Sub-agent at once is the setting at work.
    return "**{}**".format(text) if share(row) >= 0.8 and setting != "max-parallel-subagents" \
        else text


def limits_per_task(records, t):
    """The first thing in every report: each task against each limit."""
    lines = ["## " + t("Limits per task"), ""]
    known = [r for r in records if r["task_limits"]]
    if not known:
        return lines + [t("No limits known in this scope.")]
    uses = [r["task_limits"] for r in known]
    columns = [c for c in LIMIT_COLUMNS if limit_cell(uses, c) != "–"]
    rows = []
    for (_repo, task), of_task in by(known, lambda r: (r["repository"], r["task"])).items():
        for workflow, group in by(of_task, lambda r: r["workflow"]).items():
            rows.append([task, workflow, len(group)] + [
                limit_cell([r["task_limits"] for r in group], c) for c in columns])
    lines += [t("Used / limit in the Attempt closest to the limit; limits apply to one Attempt. Bold: 80% or more."), ""]
    lines += table([t("Task"), t("Workflow"), t("Attempts")] + columns, rows,
                   range(2, len(columns) + 3))
    lines += ["", t("context-tokens: largest request of a step against its `soft-tokens`, else `hard-tokens`, else the pin's threshold; step limits: Step Allowances (`steps.*.limits`); max-executions: only steps that may run more than once.")]
    for kind, label in (("config", "Set, but use is not in the archives"),
                        ("code", "Constants in the code of the installed release")):
        values = collections.OrderedDict()
        for record in known:
            for name, value in record["unmeasured_limits"].get(kind, {}).items():
                name = name.replace("_", "-") if kind == "config" else name
                shown = values.setdefault(name, [])
                if plain(value) not in shown:
                    shown.append(plain(value))
        if values:
            lines += ["", "{}: {}.".format(t(label), ", ".join(
                "`{}` {}".format(name, " → ".join(shown)) for name, shown in values.items()))]
    return lines


def limits(records, t):
    known = [r for r in records if r["limits"]]
    lines = ["## " + t("Limit use")]
    if known:
        lines.append("")
        rows = []
        for name, group in by(known, lambda r: r["workflow"]).items():
            row = [name, len(group)]
            for dimension in DIMENSIONS:
                row.append(mid_max([x["ratio"] for r in group for x in r["limits"]
                                    if x["scope"] == "attempt" and x["dimension"] == dimension],
                                   percent))
            peaks = [max((c["ratio"] for c in r["context_use"] if c["ratio"] is not None),
                         default=None) for r in group]
            rows.append(row + [mid_max(peaks, percent)])
        lines += [t("Share of the Attempt Ceiling, median / max."), ""]
        lines += table([t("Workflow"), t("Attempts"), t("Cost"), t("Effective tokens"),
                        t("Tool calls"), t("Time"), t("Context")], rows, range(1, 7))
        close = []
        for record in known:
            # The tightest scope tells the story; the wider ones repeat it.
            best = max(record["limits"], key=lambda x: x["ratio"])
            close.append((best["ratio"], record, best["scope"], t(UNITS[best["dimension"]]),
                          amount(best["dimension"], best["used"]),
                          amount(best["dimension"], best["limit"])))
            for c in record["context_use"]:
                if c["ratio"] is not None:
                    close.append((c["ratio"], record, "step:" + c["step"],
                                  "{} ({})".format(t("Context").lower(), c["kind"]),
                                  count(c["peak"]), count(c["threshold"])))
        close.sort(key=lambda x: -x[0])
        rows = []
        for ratio, record, scope, unit, used, limit in close[:8]:
            scope = "{} {}".format(t("step"), scope[5:]) if scope.startswith("step:") else t(scope)
            rows.append((record["attempt_id"], record["instance"],
                         "{}: {}".format(scope, unit), used, limit, percent(ratio)))
        lines += ["", "**{}**".format(t("Tightest limits")), ""]
        lines += table([t("Attempt"), t("Worker"), t("Limit"), t("Used"), t("Limit value"), t("Share")], rows, (3, 4, 5))
    lines += round_table(records, t)
    lines += ["", "**{}**".format(t("Limits that changed the course")), ""]
    found = collections.OrderedDict()
    for record in records:
        for event in record["limit_events"]:
            detail = ", ".join("{}: {}".format(k, v) for k, v in event["detail"].items())
            text = "{} → **{}**{}".format(t(event["step"]), event["result"],
                                          " ({})".format(detail) if detail else "")
            found.setdefault(text, []).append(record)
    return lines + (["- {}: {}".format(text, names(group, t))
                     for text, group in found.items()] or [t("None")])


def names(records, t):
    shown = ["`{}` ({})".format(r["attempt_id"], r["instance"]) for r in records[:4]]
    if len(records) > len(shown):
        shown.append(t("and {} more").format(len(records) - len(shown)))
    return "{} ({})".format(len(records), ", ".join(shown))


def round_table(records, t):
    """`max-rounds` by where it is configured. A row per limit value, so that
    a changed setting can be compared with the one before."""
    groups = {}
    for record in records:
        for row in record["rounds"]:
            key = (record["workflow"], row["role"], row["pin"], row["limit"])
            groups.setdefault(key, []).append(row)
    rows = []
    for (workflow, role, pin, limit), group in sorted(groups.items(), key=str):
        cut = sum(r["ending"] == "round-limit" for r in group)
        rows.append((workflow, t(role),
                     "`models.{}.max-rounds`".format(pin) if pin else "–",
                     "–" if limit is None else limit if limit != DEFAULT_ROUNDS
                     else "{} ({})".format(limit, t("default")),
                     len(group), mid_max([r["rounds"] for r in group], count),
                     "{} ({})".format(cut, percent(cut / len(group))) if cut else 0))
    relays = {}
    for record in records:
        for row in record["relay_rounds"]:
            relays.setdefault((row["workflow"], row["outcome"], row["limit"]), []).append(row)
    for (workflow, outcome, limit), group in sorted(relays.items()):
        rows.append((workflow, "Relay",
                     "`workflows.{}.outcomes.{}.relay.max-rounds`".format(workflow, outcome),
                     limit, len(group), mid_max([r["rounds"] for r in group], count), "–"))
    if not rows:
        return []
    return ["", "**{}**".format(t("Rounds of Sub-agents and Advisors (max-rounds)")), ""] + table(
        [t("Workflow"), t("Who"), t("Set in workflow.yml"), t("Limit"), t("Conversations"),
         t("Rounds, median / max"), t("Cut off without a report")], rows, (3, 4, 5, 6))


def tasks(records, t):
    rows = []
    for (_repo, name), group in by(records, lambda r: (r["repository"], r["task"])).items():
        pulls = list(dict.fromkeys(filter(None, (pull_label(r, t) for r in group))))
        title = next((r["task_title"] for r in group if r["task_title"]), "") or ""
        known = [r["duration_seconds"] for r in group if r["duration_seconds"] is not None]
        rows.append((name, title if len(title) <= 70 else title[:69] + "…",
                     ", ".join("{} ×{}".format(w, n) if n > 1 else w for w, n in
                               collections.Counter(r["workflow"] or r["backend"] for r in group).items()),
                     group[-1]["status"], duration(sum(known)) if known else "–",
                     money(total(group, "cost_usd")), count(total(group, "effective_tokens")),
                     ", ".join(pulls) or "–"))
    return ["## " + t("Tasks"), ""] + table(
        [t("Task"), t("Title"), t("Attempts"), t("Result"), t("Time"), t("Cost"),
         t("Effective tokens"), "PR"], rows, (4, 5, 6))


def grouped(records, t, title, head, key):
    rows = []
    for name, group in by(records, key).items():
        times = [r["duration_seconds"] for r in group if r["duration_seconds"] is not None]
        rows.append((name, len(group), outcomes(group),
                     duration(sum(times)) if times else "–",
                     duration(statistics.median(times)) if times else "–",
                     money(total(group, "cost_usd")), count(total(group, "effective_tokens")),
                     count(total(group, "tool_calls"))))
    return ["## " + t(title), ""] + table(
        [t(head), t("Attempts"), t("Outcomes"), t("Time"), t("Median time"), t("Cost"),
         t("Effective tokens"), t("Tool calls")], rows, (1, 3, 4, 5, 6, 7))


def attempts(records, t):
    rows = []
    for record in records:
        rows.append((record["attempt_id"], record["instance"],
                     local(record["started_at"]).strftime("%m-%d %H:%M"),
                     duration(record["duration_seconds"]), record["status"],
                     money((record["usage"] or {}).get("cost_usd")),
                     count((record["usage"] or {}).get("effective_tokens")),
                     count((record["usage"] or {}).get("tool_calls")),
                     course(record["steps"]) or "–"))
    return ["## " + t("Attempts"), ""] + table(
        [t("Attempt"), t("Worker"), t("Start"), t("Time"), t("Result"), t("Cost"),
         t("Effective tokens"), t("Tool calls"), t("Course")], rows, (3, 5, 6, 7))


def course_section(records, t):
    lines = ["## " + t("Course"), ""]
    first = [r["validation"][0] for r in records if r["validation"]]
    if first:
        passed = sum(v["passed"] for v in first)
        lines.append("- {}: {}/{} ({}); {}: {}".format(
            t("First validation passed"), passed, len(first), percent(passed / len(first)),
            t("Validation rounds, max"), max(v["n"] for r in records for v in r["validation"])))
    parts = collections.Counter()
    for record in records:
        for name, value in (record["time"] or {}).items():
            parts[name] += value or 0
    whole = sum(parts.values())
    if whole:
        names = (("model", "model"), ("tools", "tools"), ("operations", "operations"),
                 ("overhead", "claim and finalisation"))
        lines.append("- {}: {}".format(t("Time split"), ", ".join(
            "{} {}".format(t(label), percent(parts[key] / whole)) for key, label in names)))
    split = [r for r in records if r["delegated"] is not None]
    if split:
        cost = total(split, "cost_usd")
        tokens = total(split, "effective_tokens")
        lines.append("- {}: {} {}, {} {} (Sub-agent {}, Advisor {})".format(
            t("Delegated work (Sub-agents and Advisors)"),
            percent(sum(r["delegated"]["cost_usd"] for r in split) / cost if cost else None),
            t("of cost"),
            percent(sum(r["delegated"]["effective_tokens"] for r in split) / tokens
                    if tokens else None),
            t("of effective tokens"),
            sum(r["transcript"]["subagents"] for r in split),
            sum(r["transcript"]["advisors"] for r in split)))
    endings = [e for r in records for e in r["advisor_endings"] if e]
    if endings:
        lines.append("- {}: {}".format(t("Advisor endings"), tally(endings)))
    tools = collections.Counter()
    for record in records:
        tools.update((record["transcript"] or {}).get("tools") or {})
    if tools:
        lines.append("- {}: {}".format(t("Most used tools"), ", ".join(
            "{} {}".format(n, c) for n, c in tools.most_common(8))))
    return lines if len(lines) > 2 else []


def notes(data, records, t):
    lines = ["## " + t("Data notes"), ""]
    for gap in data["gaps"]:
        lines.append("- " + t(gap["kind"]) + (": " + gap["detail"] if gap["detail"] else ""))

    native = [r for r in records if r["backend"] == "coding-agent"]
    for label, group in (
        ("No usage data for this backend", [r for r in records if r["backend"] != "coding-agent"]),
        ("Not finished when read, left out of the durations",
         [r for r in records if r["duration_seconds"] is None]),
        ("Incomplete usage (interrupted or running step)",
         [r for r in native if not r["usage_complete"]]),
        ("Limits unknown for", [r for r in native if not r["limits_known"]]),
    ):
        if group:
            lines.append("- {}: {}".format(t(label), names(group, t)))
    if any(r["limits_known"] for r in records):
        lines.append("- " + t("Limits come from the Workers' Run Ledgers, outside the operator contract."))
    lines.append("- " + t("Cost is the Worker's own meter: reported tokens times the prices pinned in its configuration, not a bill."))
    return lines


def markdown(data, lang="en", sections=None):
    def t(text):
        return (PL if lang == "pl" else EN).get(text, text)

    # A Claim given back after seconds is no work: it would halve the medians
    # and hide the real result of a task. It stays in data.json and the CSV.
    records = [r for r in data["attempts"] if not r["yielded"]]
    yielded = len(data["attempts"]) - len(records)
    scope = "; ".join("{}: {}".format(k, ", ".join(map(str, v)) if isinstance(v, list) else v)
                      for k, v in data["scope"].items())
    head = ["# " + t("Agent work report"), "",
            "{}: {}  ".format(t("Scope"), scope),
            "{}: {}".format(t("Generated"),
                            dt.datetime.fromisoformat(data["generated_at"]).strftime("%Y-%m-%d %H:%M %Z"))]
    def day(r):
        return local(r["started_at"]).strftime("%Y-%m-%d")

    def worker(r):
        return "{}/{}".format(r["context"], r["instance"])

    body = {
        "task-limits": lambda: limits_per_task(records, t),
        "summary": lambda: summary(records, yielded, t),
        "limits": lambda: limits(records, t),
        "tasks": lambda: tasks(records, t),
        "workflows": lambda: grouped(records, t, "By Workflow", "Workflow",
                                     lambda r: r["workflow"] or r["backend"]),
        "workers": lambda: grouped(records, t, "By Worker", "Worker", worker)
        if sections or len(by(records, worker)) > 1 else [],
        "days": lambda: grouped(records, t, "By day", "Day", day)
        if sections or len(by(records, day)) > 1 else [],
        "attempts": lambda: attempts(records, t),
        "course": lambda: course_section(records, t),
        "notes": lambda: notes(data, records, t),
    }
    # The limits table opens every report, a narrowed one too.
    blocks = [head] + [body[name]() for name in SECTIONS
                       if not sections or name in sections or name == "task-limits"]
    return "\n\n".join("\n".join(b) for b in blocks if b) + "\n"
