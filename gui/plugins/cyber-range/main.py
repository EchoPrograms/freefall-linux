"""Cyber range: its machines, projects and labs, from NetBox. Everything NetBox sends is untrusted text."""

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

# (script, label, minutes after which the last good run counts as stale); the sync jobs the range depends on
FEEDS = (("SyncProxmox", "Sync Proxmox", 20), ("ImportTerraform", "Import Terraform", 30), ("CheckHealth", "Check health", 20))
KINDS = {"vms": ("machine", "virtualization/virtual-machines"), "devices": ("device", "dcim/devices"),
         "services": ("service", "ipam/services"), "addresses": ("address", "ipam/ip-addresses"),
         "clusters": ("cluster", "virtualization/clusters")}
PARENTS = {"virtualization.virtualmachine": "vms", "dcim.device": "devices"}
WORDS = {"vms": "virtual machines", "devices": "devices", "services": "services", "addresses": "addresses",
         "clusters": "clusters", "jobs": "sync jobs", "scripts": "sync scripts"}
SETUP = "Set the NetBox address and API token under Plugins menu > Cyber range > Settings."


def d(value):
    return value if isinstance(value, dict) else {}


def s(value, most=200):
    return " ".join(value.split())[:most] if isinstance(value, str) else ""


def field(obj, name):
    return s(d(obj.get("custom_fields")).get(name), 2000)


def name_of(obj):
    obj = d(obj)
    return s(obj.get("name")) or s(obj.get("display")) or s(obj.get("address"))


def slug(value):
    return s(d(value).get("slug"))


def value_of(value):
    return s(d(value).get("value")) or s(value)


def moment(value):
    try:
        t = datetime.fromisoformat(s(value))
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError, OverflowError):
        return None


def ago(at, now):
    if at is None:
        return "at an unknown time"
    minutes = max(0, int((now - at) // 60))
    for size, word in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {word}{'s' * (n != 1)} ago"
    return "just now"


def count(n, word, many=None):
    return f"{n} {word if n == 1 else many or word + 's'}"


def cut(items, most=10, sep="\n"):
    return sep.join(items[:most] + ([f"and {len(items) - most} more"] if len(items) > most else []))


def link(obj, source, settings):
    """Into NetBox, always at the address from the settings: the page may link nowhere else."""
    base = s(settings.get("netbox"), 500).rstrip("/")
    try:
        path = urlsplit(s(obj.get("display_url"), 500)).path
        home = urlsplit(base)
    except ValueError:
        return ""
    if path.startswith("/"):
        return f"{home.scheme}://{home.netloc}{path}"
    return f"{base}/{KINDS[source][1]}/{obj['id']}/"


def read(data, settings):
    """The fetched sources as lists of objects, and what is wrong with reading them."""
    got, errors, partial = {}, {}, {}
    for name in WORDS:
        answer = d(d(data.get("fetched")).get(name))
        body = d(answer.get("data"))
        if "error" in answer or not isinstance(body.get("results"), list):
            errors[name] = s(answer.get("error")) or "no usable answer"
            got[name] = []
            continue
        got[name] = [o for o in body["results"] if isinstance(o, dict) and type(o.get("id")) is int]
        if body.get("next"):
            partial[name] = len(body["results"])
    return got, errors, partial


def feeds(got, errors, now):
    """(label, state, words) of every sync job."""
    if "jobs" in errors or "scripts" in errors:
        return [(label, "unknown", "unknown") for _, label, _ in FEEDS]
    names = {o["id"]: s(o.get("name")) for o in got["scripts"]}
    last = {}
    for job in got["jobs"]:
        script = names.get(job.get("object_id")) if type(job.get("object_id")) is int else None
        done = moment(job.get("completed"))
        if script and done and s(job.get("object_type")) == "extras.script" and value_of(job.get("status")) == "completed":
            last[script] = max(done, last.get(script, done))
    out = []
    for script, label, minutes in FEEDS:
        done = last.get(script)
        if done is None:
            out.append((label, "never", "no successful run found"))
        else:
            out.append((label, "stale" if now - done > minutes * 60 else "ok", f"last good run {ago(done, now)}"))
    return out


def warnings(v):
    """Why an answer may be out of date or incomplete. Every answer starts with these."""
    out = [f"Could not read {WORDS[n]} from NetBox ({why})." for n, why in v["errors"].items()]
    out += [f"Only the first {n} {WORDS[name]} were read." for name, n in v["partial"].items() if name not in ("changes", "journal", "jobs")]
    bad = [f"{label}: {words}" for label, state, words in v["feeds"] if state in ("stale", "never")]
    if bad:
        out.append("Stale data. " + "; ".join(bad) + ".")
    if any(state == "unknown" for _, state, _ in v["feeds"]):
        out.append("How fresh the data is cannot be told.")
    return out


def key(problem):
    """The part of an alert that stays the same while the problem does."""
    return re.sub(r"( is down| has not succeeded|^Terraform drift|^New device).*", r"\1", problem)


def unset(data):
    return any(s(d(a).get("error")).endswith("is not set") for a in d(data.get("fetched")).values())


def owner(obj):
    """A project number, "range" for the shared machines, or None: not the range's."""
    tenant = slug(obj.get("tenant"))
    if tenant == "cyber-range":
        return "range"
    match = re.fullmatch(r"crange-p(\d{3})", tenant)
    return match[1] if match else None


def named(text):
    """The one project a Terraform line names; "range" if it names none or several."""
    found = set(re.findall(r"(?<![a-z0-9])(?:crange-)?p(\d{3})(?:t\d{3})?(?![0-9])", text.lower()))
    return found.pop() if len(found) == 1 else "range"


def title(project):
    return "shared" if project == "range" else f"project {project}"


def view(data, settings):
    got, errors, partial = read(data, settings)
    now = data["now"]
    v = dict(got=got, errors=errors, partial=partial, now=now, feeds=feeds(got, errors, now))
    owners = {(source, o["id"]): p for source in ("vms", "devices", "addresses") for o in got[source] if (p := owner(o))}
    for o in got["services"]:
        parent = (PARENTS.get(s(o.get("parent_object_type"))), o.get("parent_object_id"))
        if type(parent[1]) is int and parent in owners:
            owners["services", o["id"]] = owners[parent]

    alerts = {}
    for source, (kind, _) in KINDS.items():
        for o in got[source]:
            if not (text := field(o, "alert")):
                continue
            for part in text.split("; "):  # A cluster's alert can be about several projects.
                if source != "clusters":
                    project = owners.get((source, o["id"]))
                else:
                    project = named(part) if part.startswith(("In Terraform", "Terraform")) else None
                if not project:
                    continue
                id = f"{o['id']}:{project}"
                if a := alerts.get((source, id)):
                    a["text"] += "; " + part
                else:
                    alerts[source, id] = dict(source=source, id=id, project=project, text=part, url=link(o, source, settings),
                                              name=name_of(o) or f"{kind} {o['id']}",
                                              since=moment(d(o.get("custom_fields")).get("alert_since")))
    v["alerts"] = sorted(alerts.values(), key=lambda a: (-(a["since"] or 0), a["name"]))

    v["machines"] = [dict(id=str(o["id"]), name=name_of(o), project=owners["vms", o["id"]],
                          running=value_of(o.get("status")) == "active", address=name_of(d(o.get("primary_ip"))),
                          node=name_of(o.get("device")) or name_of(o.get("cluster")), url=link(o, "vms", settings),
                          iac=field(o, "iac_status"), detail=field(o, "iac_detail").replace("pending: ", "seen in one report: "))
                     for o in got["vms"] if ("vms", o["id"]) in owners and slug(o.get("role")) != "template"]
    v["machines"].sort(key=lambda m: (m["project"] != "range", m["project"], m["name"]))

    v["missing"] = []
    for o in got["clusters"]:
        raw = d(o.get("custom_fields")).get("iac_missing")
        for row in raw.splitlines() if isinstance(raw, str) else []:
            if row := s(row):
                v["missing"].append((named(row), row.replace("pending: ", "seen in one report: ")))
    v["projects"] = sorted({p for p in owners.values() if p != "range"} | {p for p, _ in v["missing"] if p != "range"})
    return v


def blind(v, source):
    """Not everything of this source can be told apart, so nothing in it may be taken as gone."""
    needs = (source, "vms", "devices") if source == "services" else (source,)
    return any(n in v["errors"] or n in v["partial"] for n in needs)


# ---------------------------------------------------------------- labs

def covers(lab, project):
    """Shared machines are never quiet: a failing controller or firewall matters most during a lab."""
    return project != "range" and (not lab["projects"] or project in lab["projects"])


def quiet(labs, project, id, words):
    hit = [lab for lab in labs if covers(lab, project)]
    for lab in hit:
        if len(lab["quieted"]) < 200:
            lab["quieted"][id] = words[:200]
    return bool(hit)


def snapshot(v, projects):
    if "vms" in v["errors"] or "vms" in v["partial"]:
        return None
    return {m["id"]: [m["name"][:80], m["running"]] for m in v["machines"] if not projects or m["project"] in projects}


def left(lab, now):
    minutes = max(1, round((lab["end"] - now) / 60))
    hours, minutes = divmod(minutes, 60)
    return " ".join(filter(None, [count(hours, "hour") if hours else "", count(minutes, "minute") if minutes else ""]))


def finish(v, state, lab, most=300):
    """Ends the lab and returns its report, at most `most` characters."""
    known = state.get("alerts", {})
    open_now = [a for a in v["alerts"] if covers(lab, a["project"])]
    for a in open_now:  # Told now, so no longer news.
        if a["source"] in known and a["id"] not in known[a["source"]]:
            known[a["source"]][a["id"]] = dict(name=a["name"], text=a["text"], project=a["project"])
            quiet([lab], a["project"], f"{a['source']}:{a['id']}", f"{a['name']}: {a['text']}")
    still = [a["name"][:60] for a in open_now]
    unseen = any(blind(v, source) for source in KINDS)
    base, after = lab.get("base"), snapshot(v, lab["projects"])
    moved = []
    if base is not None and after is not None:
        moved = [("added", [n for id, (n, _) in after.items() if id not in base]),
                 ("removed", [n for id, (n, _) in base.items() if id not in after]),
                 ("stopped", [n for id, (n, up) in after.items() if not up and base.get(id, [0, False])[1]])]
    hours = max(0, min(v["now"], lab["end"]) - lab["start"]) / 3600
    state["past"] = [dict(name=lab["name"], start=lab["start"], hours=round(hours, 1), count=len(lab["quieted"]),
                          quieted=list(lab["quieted"].values())[:10]), *state.get("past", [])][:20]
    state["labs"] = [x for x in state.get("labs", []) if x is not lab]

    for n in (5, 3, 2, 1, 0):
        def names(items):
            return f" ({cut(items, n, ', ')})" if n and items else ""

        out = [f"The lab {lab['name'][:60]} ended: {count(len(lab['quieted']), 'alert')} quieted",
               f"{len(still)} still open{names(still)}" + (" as far as could be read" if unseen else "")]
        if base is None or after is None:
            out.append(f"machine changes unknown, NetBox could not be read at the {'start' if base is None else 'end'}")
        else:
            out.append(", ".join(f"{len(items)} {what}{names(items)}" for what, items in moved if items)
                       or "no machines added, removed or stopped")
        if old := [label for label, kind, _ in v["feeds"] if kind != "ok"]:
            out.append(f"stale data from {cut(old, n or 1, ', ')}")
        text = "; ".join(out) + "."
        if len(text) <= most:
            break
    return text[:most]


def expire(v, state, most=300):
    return [finish(v, state, lab, most) for lab in list(state.get("labs", [])) if lab["end"] <= v["now"]]


def start(v, settings, state, text):
    text = s(text, 300)
    hours = d(settings).get("hours", 4)
    if found := re.search(r"(?:\bfor\s+)?(-?\d+(?:[.,]\d+)?)\s*-?\s*(?:hours?|hrs?|h)\b", text, re.I):
        hours = int(found[1]) if found[1].isdigit() else 0
        text = text[:found.start()] + " " + text[found.end():]
    elif re.search(r"\bhours?\b", text, re.I):
        return "Say the hours as a number. No lab was started."
    if type(hours) is not int or not 1 <= hours <= 72:
        return "A lab lasts 1 to 72 whole hours. No lab was started."
    wanted = r"\bprojects?\s*\d+(?:(?:\s*,\s*|\s+and\s+)\d+\b)*|\bp\d+\b|\b\d{3}\b"
    projects = sorted({n for hit in re.findall(wanted, text, re.I) for n in re.findall(r"\d+", hit)})
    unknown = [p for p in projects if p not in v["projects"]]
    checked = not ({"vms", "clusters"} & set(v["errors"]))
    if unknown and (checked or any(len(p) != 3 for p in unknown)):
        have = ", ".join(v["projects"]) or "none that I can see"
        return f"There is no project {', '.join(unknown)}. The projects are {have}. No lab was started."
    name = re.sub(wanted + r"|\ball(?:\s+the)?\s+projects?\b", " ", text, flags=re.I)
    name = " ".join(name.split()).strip(" ,.;:-")
    name = re.sub(r"^(?:(?:start|begin|a|the|lab|on|for)\b\s*)+|(?:\s*\b(?:for|on|with|and))+$", "", name, flags=re.I).strip(" ,.;:-")
    if name.lower() in ("", "lab", "all", "everything"):
        name = ""
    labs = state.setdefault("labs", [])
    end = v["now"] + hours * 3600
    for lab in labs:
        if lab["projects"] == projects:
            lab["end"], lab["name"] = end, name[:60] or lab["name"]
            return f"The lab {lab['name']} now ends in {left(lab, v['now'])}."
    if len(labs) >= 10:
        return "Ten labs run already. End one first."
    which = f"project{'s' * (len(projects) > 1)} {' and '.join(projects)}" if projects else "all projects"
    lab = dict(name=name[:60] or which, projects=projects, start=v["now"], end=end, base=snapshot(v, projects), quieted={})
    labs.append(lab)
    out = (f"Started the lab {lab['name']} on {which} for {count(hours, 'hour')}. Its alerts stay quiet; "
           "shared range machines are still announced.")
    if lab["base"] is None:
        out += " The machines could not be read, so the report will not say what changed."
    if unknown:
        out += " I could not check that the project exists."
    return out


def stop(v, state, text):
    labs, query = state.get("labs", []), s(text, 100).lower()
    if not labs:
        return "No lab is running."
    numbers = re.findall(r"\d{3}", query)
    hits = [x for x in labs if query and (query in x["name"].lower() or x["name"].lower() in query
                                          or set(numbers) & set(x["projects"]))]
    if not query or query in ("lab", "the lab"):
        hits = labs
    if len(hits) != 1:
        return "Which lab? Running: " + ", ".join(x["name"] for x in labs) + "."
    return finish(v, state, hits[0], 1500)


# ---------------------------------------------------------------- answers

def lab_lines(v, state):
    return [f"Lab running: {x['name']}, {left(x, v['now'])} left, {count(len(x['quieted']), 'alert')} quieted."
            for x in state.get("labs", [])]


def split_alerts(v, state):
    """(open and worth attention, open but expected because a lab runs)"""
    loud, hushed = [], []
    for a in v["alerts"]:
        (hushed if any(covers(x, a["project"]) for x in state.get("labs", [])) else loud).append(a)
    return loud, hushed


def alert_lines(v, state, most=10):
    loud, hushed = split_alerts(v, state)
    seen = " in what could be read" if any(blind(v, x) for x in KINDS) else ""
    out = []
    for head, rows in ((count(len(loud), "open alert") if loud else "No open alerts", loud),
                       (f"{count(len(hushed), 'alert')} quieted by a lab", hushed)):
        if rows or not out:
            out.append(head + seen + (":" if rows else "."))
        if rows:
            out.append(cut([f"{a['name']} ({title(a['project'])}): {a['text']}" for a in rows], most))
    return out


def tally(machines):
    up = sum(m["running"] for m in machines)
    return f"{up} running, {len(machines) - up} stopped"


def project_lines(v, most=30):
    return [cut([f"Project {p}: {tally([m for m in v['machines'] if m['project'] == p])}" for p in v["projects"]], most)] \
        if v["projects"] else ["No projects seen."]


def machine_lines(v, text):
    if "vms" in v["errors"]:
        return ["The lab machines are unknown."]
    wanted = re.findall(r"\d+", s(text))
    if wanted:
        project = wanted[0]
        if project not in v["projects"]:
            return [f"There is no project {project}. The projects are {', '.join(v['projects']) or 'none'}."]
    elif "shared" in s(text).lower():
        project = "range"
    else:
        shared = [m for m in v["machines"] if m["project"] == "range"]
        return [f"Shared machines: {tally(shared)}.", *project_lines(v)]
    mine = [m for m in v["machines"] if m["project"] == project]
    rows = [f"{m['name']}: {'running' if m['running'] else 'stopped'}"
            + "".join(filter(None, [m["address"] and f", {m['address']}", m["node"] and f", on {m['node']}",
                                    m["iac"] and f", Terraform {m['iac']}", m["iac"] == "drift" and f": {m['detail']}"]))
            for m in sorted(mine, key=lambda m: (m["iac"] != "drift", m["running"], m["name"]))]
    rows += [f"Missing: {line}" for p, line in v["missing"] if p == project]
    return [f"{title(project).capitalize()}: {tally(mine)}."] + ([cut(rows, 25)] if rows else [])


def exercise_lines(v, state):
    out = lab_lines(v, state) or ["No lab is running."]
    rows = [f"{x['name']}, {ago(x['start'], v['now'])}, lasted {x['hours']:g} hours, {count(x['count'], 'alert')} quieted"
            + (f": {cut(x['quieted'], 2, '; ')}" if x["quieted"] else "") for x in state.get("past", [])]
    return out + (["Earlier labs:", cut(rows, 8)] if rows else [])


def page(v, state):
    now, errors = v["now"], v["errors"]
    labs = state.get("labs", [])
    loud, hushed = split_alerts(v, state)
    drift = sum(m["iac"] == "drift" for m in v["machines"]) + len(v["missing"])
    up = sum(m["running"] for m in v["machines"])

    def tile(label, n, tone, source):
        return dict(value="?" if source in errors else n, label=label, tone="warn" if source in errors else tone)

    def section(heading, head, rows, empty, source=""):
        part = dict(title=heading)
        if rows:
            part["table"] = dict(head=head, rows=rows[:150])
            if len(rows) > 150:
                part["text"] = f"The first 150 of {len(rows)}."
        else:
            part["text"] = "Unknown: NetBox could not be read." if source in errors else empty
        return part

    parts = [dict(text=" ".join(warnings(v)))] if warnings(v) else []
    parts.append(dict(tiles=[
        dict(value=len(labs), label="Labs running"),
        tile("Machines running", up, "", "vms"),
        tile("Machines stopped", len(v["machines"]) - up, "warn" if len(v["machines"]) > up else "", "vms"),
        tile("Open alerts", len(loud), "bad" if loud else "good", "vms"),
        dict(value=len(hushed), label="Quieted by a lab", tone="warn" if hushed else ""),
        tile("Terraform drift or missing", drift, "warn" if drift else "good", "vms")]))
    parts.append(section("Running labs", ["Lab", "Projects", "Time left", "Alerts quieted"],
                         [[x["name"], ", ".join(x["projects"]) or "all", left(x, now), len(x["quieted"])] for x in labs],
                         "No lab is running."))
    groups = [(p, [m for m in v["machines"] if m["project"] == p]) for p in ["range", *v["projects"]]]
    most = max((len(g) for _, g in groups), default=0)
    bars = [dict(label=title(p), text=tally(g), max=most,
                 values=[[sum(m["running"] for m in g), "good"], [sum(not m["running"] for m in g), "warn"]])
            for p, g in groups if g]
    parts.append(dict(title="Projects", bars=bars) if bars else section("Projects", [], [], "No machines.", "vms"))
    tones = dict(match="good", drift="warn")
    parts.append(section("Machines", ["Project", "Machine", "State", "Address", "Node", "Terraform"],
                         [[title(m["project"]), dict(text=m["name"], url=m["url"]),
                           dict(text="running" if m["running"] else "stopped", tone="good" if m["running"] else "warn"),
                           m["address"], m["node"], dict(text=f"drift: {m['detail']}" if m["iac"] == "drift" else m["iac"],
                                                         tone=tones.get(m["iac"]))] for m in v["machines"]]
                         + [[title(p), line, dict(text="missing", tone="bad"), "", "", ""] for p, line in v["missing"]],
                         "No machines.", "vms"))
    for heading, rows, empty in (("Open alerts", loud, "No open alerts."), ("Quieted alerts", hushed, "Nothing is quieted.")):
        parts.append(section(heading, ["Project", "What", "Alert", "Since"],
                             [[title(a["project"]), dict(text=a["name"], url=a["url"]),
                               dict(text=a["text"], tone="bad" if rows is loud else "warn"),
                               ago(a["since"], now) if a["since"] else ""] for a in rows], empty, "vms"))
    parts.append(section("Earlier exercises", ["Lab", "Started", "Hours", "Quieted", "Which"],
                         [[x["name"], ago(x["start"], now), f"{x['hours']:g}", x["count"], cut(x["quieted"], 3, "; ")]
                          for x in state.get("past", [])], "No earlier exercises."))
    tones = dict(ok="good", stale="warn", never="bad", unknown="warn")
    parts.append(section("Data sources", ["Source", "State"],
                         [[label, dict(text=words, tone=tones[kind])] for label, kind, words in v["feeds"]]
                         + [[f"NetBox {WORDS[n]}", dict(text=why, tone="bad")] for n, why in errors.items()], ""))
    return dict(title="Cyber range", parts=parts)


def command(data, settings, state):
    if unset(data):
        return dict(text=SETUP)
    v, state = view(data, settings), dict(state)
    verb, text = data.get("command"), data.get("text")
    ended = expire(v, state, 1500)
    gone = len(v["errors"]) == len(WORDS)
    if verb == "start":
        lines = [start(v, settings, state, text)]
    elif verb == "stop":
        # One that just ran out was the one meant: do not end another in its place.
        lines = [] if ended and (not s(text) or not state.get("labs")) else [stop(v, state, text)]
    elif verb == "exercises":
        lines = exercise_lines(v, state)
    elif gone:
        why = next(iter(v["errors"].values()))
        lines = [f"NetBox cannot be read ({why}), so nothing is known about the range right now.", *lab_lines(v, state)]
    elif verb == "dashboard":
        lines = ["Opened the cyber range dashboard."]
    elif verb == "alerts":
        lines = alert_lines(v, state, 20)
    elif verb == "machines":
        lines = machine_lines(v, text)
    else:
        shared = [m for m in v["machines"] if m["project"] == "range"]
        names = cut([f"{m['name']} {'running' if m['running'] else 'stopped'}" for m in sorted(shared, key=lambda m: m["running"])],
                    8, ", ")
        lines = [*alert_lines(v, state, 5), f"Shared machines: {names or 'none seen'}." if "vms" not in v["errors"]
                 else "The lab machines are unknown.", *(project_lines(v, 12) if "vms" not in v["errors"] else []),
                 *(lab_lines(v, state) or ["No lab is running."])]
    out = dict(text="\n".join([*ended, *warnings(v), *lines]), state=state, page=page(v, state))
    if verb == "dashboard":
        out["show"] = True
    return out


def sentence(new, gone):
    """One sentence of at most 300 characters: as many names as fit."""
    def part(head, items, n):
        if not items:
            return ""
        more = f" and {len(items) - n} more" if len(items) > n else ""
        return f"{head} {'; '.join(items[:n])}{more}" if n else f"{count(len(items), 'alert')} {head.split()[0].rstrip(':').lower()}"

    for n in (6, 4, 3, 2, 1, 0):
        text = ", and ".join(filter(None, [part("New in the range:", new, n), part("resolved:", gone, n)]))
        if len(text) < 300:
            return text[0].upper() + text[1:] + "." if text else ""
    return "The range alerts changed."


def tick(data, settings, state):
    if unset(data):
        return {}
    v, state = view(data, settings), dict(state)
    if state.get("netbox") != settings.get("netbox"):
        state.pop("alerts", None)
        state["netbox"] = settings.get("netbox")
    say, back, new, gone = [], False, [], []
    if len(v["errors"]) == len(WORDS):
        state["failures"] = min(state.get("failures", 0) + 1, 2)
        if state["failures"] == 2 and not state.get("told"):
            state["told"] = True
            say.append("NetBox cannot be reached, so I am not seeing range alerts.")
    else:
        back = state.pop("told", False)
        state["failures"] = 0
        known, labs = dict(state.get("alerts", {})), state.get("labs", [])
        for source in KINDS:
            if source in v["errors"]:
                continue
            before = known.get(source)
            current = {a["id"]: dict(name=a["name"], text=a["text"], project=a["project"])
                       for a in v["alerts"] if a["source"] == source}
            if blind(v, source):  # Not seeing it is not the same as resolved.
                current = {**(before or {}), **current}
                if before is None:
                    continue
            known[source] = current
            if before is None:
                continue
            for id, a in current.items():
                old = {key(p) for p in before.get(id, {}).get("text", "").split("; ")}
                fresh = [p for p in a["text"].split("; ") if key(p) not in old]
                if fresh and not quiet(labs, a["project"], f"{source}:{id}", f"{a['name']}: {'; '.join(fresh)}"):
                    new.append(f"{a['name']}, {'; '.join(fresh)}"[:200])
            for id, a in before.items():
                if id not in current and not quiet(labs, a["project"], f"{source}:{id}", f"{a['name']}: {a['text']}"):
                    gone.append(a["name"][:80])
        state["alerts"] = known
    # Only now, so that what arrived while the laptop slept is part of the report.
    ended = expire(v, state)
    say = [*(["NetBox is reachable again."] if back else []), *ended, *say, sentence(new, gone)]
    say = " ".join(filter(None, say))
    if len(say) > 400:
        say = say[:399].rstrip() + "."
    return dict(state=state, page=page(v, state), say=say if settings.get("speak") is not False else "")
