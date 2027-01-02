"""Homelab: what NetBox knows about the home lab and cyber range. Everything it sends is untrusted text."""

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

# (script, label, minutes after which the last good run counts as stale); mirrors the FEEDS of homelab_sync.py
FEEDS = (("SyncProxmox", "Sync Proxmox", 20), ("SyncHomeNetwork", "Sync home network", 45),
         ("ImportScan", "Import network scan", 150), ("ImportTerraform", "Import Terraform", 30),
         ("CheckHealth", "Check health", 20), ("FillSections", "Fill sections", 150))
# source with alerts -> (kind in words, path in NetBox)
KINDS = {"sites": ("site", "dcim/sites"), "clusters": ("cluster", "virtualization/clusters"),
         "devices": ("device", "dcim/devices"), "vms": ("machine", "virtualization/virtual-machines"),
         "services": ("service", "ipam/services"), "addresses": ("address", "ipam/ip-addresses")}
WORDS = {"sites": "sites", "clusters": "clusters", "devices": "devices", "vms": "virtual machines", "services": "services",
         "addresses": "addresses", "journal": "alert history", "changes": "changes", "jobs": "sync jobs", "scripts": "sync scripts"}
HEALTH = {"down": 0, "checking": 1, "unknown": 2, "ok": 3}
WEEK = 7 * 86400
SETUP = "Set the NetBox address and API token under Plugins menu > Homelab > Settings."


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


RANGE = "The cyber range is handled by its own plugin."
PARENTS = {"virtualization.virtualmachine": "vms", "dcim.device": "devices"}
TYPES = {**PARENTS, "dcim.site": "sites", "virtualization.cluster": "clusters", "ipam.service": "services",
         "ipam.ipaddress": "addresses"}
TERRAFORM = ("In Terraform", "Terraform")


def range_tenant(slug_):
    return slug_ == "cyber-range" or bool(re.fullmatch(r"crange-p\d{3}", slug_))


def range_owned(got):
    """{(source, id)} of what belongs to the cyber range. A service belongs to whoever its machine belongs to."""
    owned = {(source, o["id"]) for source in KINDS for o in got[source] if range_tenant(slug(o.get("tenant")))}
    for o in got["services"]:
        parent = (PARENTS.get(s(o.get("parent_object_type"))), o.get("parent_object_id"))
        if type(parent[1]) is int and parent in owned:
            owned.add(("services", o["id"]))
    return owned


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


def view(data, settings):
    got, errors, partial = read(data, settings)
    now = data["now"]
    v = dict(got=got, errors=errors, partial=partial, now=now, feeds=feeds(got, errors, now))

    # Only what the range's own plugin takes over is left out, and only while it is on.
    ids = data.get("plugins")
    v["split"] = split = isinstance(ids, list) and "cyber-range" in ids
    owned = range_owned(got)
    own = {n: [o for o in rows if not (split and (n, o["id"]) in owned)] for n, rows in got.items()}

    alerts, every = [], []
    for source, (kind, _) in KINDS.items():
        for o in got[source]:
            if text := field(o, "alert"):
                parts = text.split("; ")
                theirs = [p for p in parts if (source, o["id"]) in owned or source == "clusters" and p.startswith(TERRAFORM)]
                a = dict(source=source, id=o["id"], kind=kind, name=name_of(o) or f"{kind} {o['id']}", text=text, theirs=theirs,
                         since=moment(d(o.get("custom_fields")).get("alert_since")), url=link(o, source, settings))
                every.append(a)
                if split and theirs:
                    a = dict(a, text="; ".join(p for p in parts if p not in theirs))
                if a["text"]:
                    alerts.append(a)
    v["every"] = every
    v["alerts"] = sorted(alerts, key=lambda a: (-(a["since"] or 0), a["name"]))

    checked = []
    for o in own["services"]:
        if health := field(o, "health"):
            checked.append(dict(name=name_of(o), on=name_of(o.get("parent")), state=health if health in HEALTH else "unknown",
                                detail=field(o, "health_detail"), since=moment(field(o, "health_since")),
                                url=link(o, "services", settings)))
    v["services"] = sorted(checked, key=lambda c: (HEALTH[c["state"]], c["name"]))

    machines = [o for o in own["vms"] if slug(o.get("role")) != "template"]
    v["running"] = [o for o in machines if value_of(o.get("status")) == "active"]
    v["stopped"] = [o for o in machines if value_of(o.get("status")) != "active"]
    v["match"] = sum(field(o, "iac_status") == "match" for o in machines)
    v["drift"] = [dict(name=name_of(o), detail=field(o, "iac_detail").replace("pending: ", "seen in one report: "),
                       project=field(o, "iac_project"), url=link(o, "vms", settings))
                  for o in machines if field(o, "iac_status") == "drift"]
    missing, total = [], 0
    for o in [] if split else got["clusters"]:
        raw = d(o.get("custom_fields")).get("iac_missing")
        for row in raw.splitlines() if isinstance(raw, str) else []:
            if not (row := s(row)):
                continue
            more = re.fullmatch(r"\.\.\. and (\d{1,6}) more", row)
            total += int(more[1]) if more else 1
            missing.append((name_of(o), row.replace("pending: ", "seen in one report: ")))
    v["missing"], v["missing_total"] = missing, total
    v["changes"], v["reach"] = changes(got, partial, now, split)
    v["journal"] = [e for e in got["journal"] if not (split and (
        (TYPES.get(s(e.get("assigned_object_type"))), e.get("assigned_object_id") if type(e.get("assigned_object_id")) is int
         else None) in owned or s(e.get("comments")).split(": ", 1)[-1].startswith(TERRAFORM)))]
    return v


def changes(got, partial, now, split):
    """[(group, what, name, when)] of the last week, newest first; and how far back the list reaches if it is cut."""
    roles = {d(o.get("role")).get("id"): slug(o.get("role")) for o in got["vms"] if type(d(o.get("role")).get("id")) is int}
    now_role = {o["id"]: slug(o.get("role")) for o in got["vms"]}
    kinds = {"virtualization.virtualmachine": "virtual machine", "dcim.device": "device",
             "ipam.ipaddress": "address", "virtualization.cluster": "cluster"}
    # A change record names its tenant by number only; what is known about the numbers comes from what exists now.
    theirs = {d(o.get("tenant")).get("id") for source in KINDS for o in got[source]
              if range_tenant(slug(o.get("tenant"))) and type(d(o.get("tenant")).get("id")) is int}
    seen, oldest = {}, now
    for c in sorted(got["changes"], key=lambda c: -(moment(c.get("time")) or 0)):
        at = moment(c.get("time"))
        if at is None:
            continue
        oldest = min(oldest, at)
        group, action = kinds.get(s(c.get("changed_object_type"))), value_of(c.get("action"))
        if now - at > WEEK or not group or action not in ("create", "delete"):
            continue
        kept = d(c.get("postchange_data")) or d(c.get("prechange_data"))
        name = s(c.get("object_repr")) or name_of(c.get("changed_object")) or name_of(kept)
        if not name or split and type(kept.get("tenant")) is int and kept["tenant"] in theirs:
            continue
        if group == "virtual machine":
            role = kept.get("role")
            role = (roles.get(role, "") if type(role) is int else "") or now_role.get(c.get("changed_object_id") if type(c.get("changed_object_id")) is int else None, "")
            group = "template" if role == "template" else "container" if role.endswith("container") else group
        cluster = kept.get("cluster")
        key = (s(c.get("changed_object_type")), name, cluster if type(cluster) is int else None)
        seen.setdefault(key, dict(group=group, name=name, at=at, actions=[]))["actions"].append(action)
    out = []
    for e in seen.values():  # newest first: actions[0] is the latest
        what = "removed" if e["actions"][0] == "delete" else "re-created" if "delete" in e["actions"] else "added"
        out.append((e["group"], what, e["name"], e["at"]))
    return out, oldest if "changes" in partial and now - oldest < WEEK else None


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


def missing_data(v, *sources):
    return any(n in v["errors"] or n in v["partial"] for n in sources)


def alert_lines(v, most=10):
    head = f"{count(len(v['alerts']), 'open alert')}" if v["alerts"] else "No open alerts"
    if missing_data(v, *KINDS):
        head += " in what could be read"
    rows = [f"{a['name']} ({a['kind']}): {a['text']}" + (f", since {ago(a['since'], v['now'])}" if a["since"] else "")
            for a in v["alerts"]]
    return [head + (":" if rows else "."), *([cut(rows, most)] if rows else [])]


def health_lines(v, most=10):
    if "services" in v["errors"]:
        return ["Service health is unknown."]
    tally = {k: sum(c["state"] == k for c in v["services"]) for k in HEALTH}
    out = [f"{count(len(v['services']), 'checked service')}: {tally['down']} down, {tally['checking']} being rechecked, "
           f"{tally['unknown']} unknown, {tally['ok']} ok."]
    bad = [f"{c['name']} on {c['on'] or 'an unknown machine'}: {c['state']}"
           + (f", {c['detail']}" if c["detail"] else "") + (f", since {ago(c['since'], v['now'])}" if c["since"] else "")
           for c in v["services"] if c["state"] != "ok"]
    return out + ([cut(bad, most)] if bad else [])


def terraform_lines(v, most=10):
    if "vms" in v["errors"]:
        return ["Terraform drift is unknown."]
    out = [f"Terraform: {len(v['drift'])} drifted, {v['match']} matching, "
           + ("missing machines unknown." if "clusters" in v["errors"] else f"{v['missing_total']} missing.")]
    if v["split"]:
        return [RANGE]
    rows = [f"{r['name']} drifted: {r['detail']}" for r in v["drift"]] + [f"Missing from {c}: {t}" for c, t in v["missing"]]
    return out + ([cut(rows, most)] if rows else [])


def change_lines(v, most=10):
    if "changes" in v["errors"]:
        return ["Recent changes are unknown."]
    if not v["changes"]:
        return ["No inventory changes " + ("in the part that was read." if v["reach"] else "in the last 7 days.")]
    groups = {}
    for group, what, name, at in v["changes"]:
        groups.setdefault((what, group), []).append(f"{name} ({ago(at, v['now'])})")
    out = ["Changes in the last 7 days:"]
    for (what, group), names in groups.items():
        many = count(len(names), group, "addresses" if group == "address" else None)
        out.append(f"{many} {what}: {cut(names, most, ', ')}.")
    if v["reach"]:
        out.append(f"The change list only reaches back to {ago(v['reach'], v['now'])}.")
    return out


def find(v, query):
    query = s(query).lower()
    if not query:
        return ["Say a name, an address or part of it."]
    hits = []
    for source in ("vms", "devices", "addresses", "services", "clusters"):
        for o in v["got"][source]:
            ip = name_of(d(o.get("primary_ip")))
            if any(query in t.lower() for t in (name_of(o), ip, s(o.get("dns_name")))):
                facts = [KINDS[source][0], value_of(o.get("status"))]
                if source == "vms" and slug(o.get("role")) == "template":
                    facts.append("template")
                if where := name_of(o.get("device")) or name_of(o.get("cluster")) or name_of(o.get("parent")):
                    facts.append(f"on {where}")
                if source == "addresses" and (owner := name_of(d(o.get("assigned_object")).get("device")
                                                              or d(o.get("assigned_object")).get("virtual_machine"))):
                    facts.append(f"of {owner}")
                facts += [f"address {ip}" if ip else "", s(o.get("dns_name")), s(o.get("description"), 80)]
                facts += [f"health {field(o, 'health')}" if field(o, "health") else "",
                          f"ALERT: {field(o, 'alert')}" if field(o, "alert") else ""]
                hits.append((name_of(o).lower() != query, not field(o, "alert"), f"{name_of(o)}: " + ", ".join(filter(None, facts))))
    if not hits:
        return [f"Nothing matches {query}" + (" in what could be read." if missing_data(v, *KINDS) else ".")]
    return [f"{count(len(hits), 'match', 'matches')}:", cut([h[2] for h in sorted(hits)], 8)]


def page(v):
    now, errors = v["now"], v["errors"]

    def tile(label, n, tone, *sources):
        if any(x in errors for x in sources):
            return dict(value="?", label=label, tone="warn")
        return dict(value=n, label=label, tone="warn" if tone == "good" and missing_data(v, *sources) else tone)

    def section(title, head, rows, empty, sources=()):
        part = dict(title=title)
        if rows:
            part["table"] = dict(head=head, rows=rows[:100])
            if len(rows) > 100:
                part["text"] = f"The first 100 of {len(rows)}."
        else:
            part["text"] = "Unknown: NetBox could not be read." if any(x in errors for x in sources) else empty
        return part

    down = sum(c["state"] == "down" for c in v["services"])
    drift = len(v["drift"]) + v["missing_total"]
    old = sum(state != "ok" for _, state, _ in v["feeds"]) + len(errors)
    notes = warnings(v) + [RANGE] * v["split"]
    parts = [dict(text=" ".join(notes))] if notes else []
    parts.append(dict(tiles=[
        tile("Open alerts", len(v["alerts"]), "bad" if v["alerts"] else "good", *KINDS),
        tile("Services down", down, "bad" if down else "good", "services"),
        tile("Machines running", len(v["running"]), "", "vms"),
        tile("Machines stopped", len(v["stopped"]), "warn" if v["stopped"] else "", "vms"),
        tile("Terraform drift or missing", drift, "warn" if drift else "good", "vms", "clusters"),
        dict(value=f"{old} old" if old else "Current", label="Data freshness", tone="warn" if old else "good")]))

    parts.append(section("Open alerts", ["What", "Alert", "Since"],
                         [[dict(text=a["name"], url=a["url"]), dict(text=a["text"], tone="bad"), ago(a["since"], now) if a["since"] else ""]
                          for a in v["alerts"]], "No open alerts.", KINDS))
    tones = dict(down="bad", checking="warn", unknown="warn", ok="good")
    parts.append(section("Service health", ["Service", "Machine", "State", "Detail", "Since"],
                         [[dict(text=c["name"], url=c["url"]), c["on"], dict(text=c["state"], tone=tones[c["state"]]), c["detail"],
                           ago(c["since"], now) if c["since"] else ""] for c in v["services"]], "No checked services.", ["services"]))

    nodes = {}
    for key, group in (("running", v["running"]), ("stopped", v["stopped"])):
        for o in group:
            node = name_of(o.get("device")) or name_of(o.get("cluster")) or "No node"
            nodes.setdefault(node, dict(running=0, stopped=0))[key] += 1
    most = max((n["running"] + n["stopped"] for n in nodes.values()), default=0)
    bars = [dict(label=name, text=f"{n['running']} running, {n['stopped']} stopped", max=most,
                 values=[[n["running"], "good"], [n["stopped"], "warn"]]) for name, n in sorted(nodes.items())]
    parts.append(dict(title="Machines by node", bars=bars) if bars else section("Machines by node", [], [], "No machines.", ["vms"]))

    parts.append(section("Terraform", ["Machine or cluster", "Problem", "Project"],
                         [[dict(text=r["name"], url=r["url"]), dict(text=r["detail"] or "drift", tone="warn"), r["project"]]
                          for r in v["drift"]] + [[c, dict(text=f"Missing: {t}", tone="bad"), ""] for c, t in v["missing"]],
                         "No drift and no missing machines.", ["vms", "clusters"]))
    parts.append(section("Inventory changes, last 7 days", ["Change", "Kind", "Name", "When"],
                         [[what, group, name, ago(at, now)] for group, what, name, at in v["changes"]],
                         "No changes in the last 7 days.", ["changes"]))
    history = []
    for e in sorted(v["journal"], key=lambda e: -(moment(e.get("created")) or 0)):
        text = s(e.get("comments"), 300)
        if text.startswith(("Alert: ", "Resolved: ")):
            history.append([ago(moment(e.get("created")), now), name_of(e.get("assigned_object")),
                            dict(text=text, tone="bad" if text[0] == "A" else "good")])
    parts.append(section("Alert history", ["When", "What", "Entry"], history[:30], "No alert history.", ["journal"]))
    tones = dict(ok="good", stale="warn", never="bad", unknown="warn")
    parts.append(section("Data sources", ["Source", "State"],
                         [[label, dict(text=words, tone=tones[state])] for label, state, words in v["feeds"]]
                         + [[f"NetBox {WORDS[n]}", dict(text=why, tone="bad")] for n, why in errors.items()], ""))
    return dict(title="Homelab", parts=parts)


def unset(data):
    return any(s(d(a).get("error")).endswith("is not set") for a in d(data.get("fetched")).values())


def command(data, settings, state):
    if unset(data):
        return dict(text=SETUP)
    v = view(data, settings)
    if len(v["errors"]) == len(WORDS):
        why = next(iter(v["errors"].values()))
        out = dict(text=f"NetBox cannot be read ({why}), so nothing is known about the lab right now.")
        if data.get("command") == "dashboard":
            out.update(page=page(v), show=True)
        return out
    verb = data.get("command")
    if verb == "dashboard":
        lines = ["Opened the homelab dashboard."]
    elif verb == "alerts":
        lines = alert_lines(v, 20)
    elif verb == "changes":
        lines = change_lines(v)
    elif verb == "health":
        lines = health_lines(v, 20)
    elif verb == "terraform":
        lines = terraform_lines(v, 20)
    elif verb == "find":
        lines = find(v, data.get("text"))
    else:
        machines = ("Machine states are unknown." if "vms" in v["errors"]
                    else f"{count(len(v['running']), 'machine')} running, {len(v['stopped'])} stopped.")
        recent = (["Recent changes are unknown."] if "changes" in v["errors"]
                  else [f"{count(len(v['changes']), 'inventory change')} in the last 7 days."])
        lines = [*alert_lines(v, 5), *health_lines(v, 5), *([] if v["split"] else terraform_lines(v, 3)), machines, *recent,
                 *[RANGE] * v["split"]]
    out = dict(text="\n".join([*warnings(v), *lines]), page=page(v))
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
        text = ", and ".join(filter(None, [part("New in the lab:", new, n), part("resolved:", gone, n)]))
        if len(text) < 300:
            return text[0].upper() + text[1:] + "." if text else ""
    return "The lab alerts changed."


def key(problem):
    """The part of an alert that stays the same while the problem does."""
    return re.sub(r"( is down| has not succeeded|^Terraform drift|^New device).*", r"\1", problem)


def tick(data, settings, state):
    if unset(data):
        return {}
    v = view(data, settings)
    if state.get("netbox") != settings.get("netbox"):
        state = dict(netbox=settings.get("netbox"))
    state, say = dict(state), ""
    if len(v["errors"]) == len(WORDS):
        state["failures"] = min(d(state).get("failures", 0) + 1, 2)
        if state["failures"] == 2 and not state.get("told"):
            state["told"], say = True, "NetBox cannot be reached, so I am not seeing lab alerts."
    else:
        back = state.pop("told", False)
        state["failures"] = 0
        known, new, gone = dict(d(state.get("alerts"))), [], []
        for source in KINDS:
            if source in v["errors"]:
                continue
            before = known.get(source)
            current = {str(a["id"]): dict(name=a["name"], text=a["text"], theirs=a["theirs"])
                       for a in v["every"] if a["source"] == source}
            # Whose a service is cannot be told without its machine: keep what was known.
            if source == "services" and {"vms", "devices"} & set(v["errors"]):
                for id, a in current.items():
                    a["theirs"] = a["theirs"] or d(d(before).get(id)).get("theirs", [])
            if source in v["partial"]:  # Not seeing it is not the same as resolved.
                current = {**d(before), **current}
            known[source] = current
            if before is None:
                continue
            for id, a in current.items():
                old = {key(p) for p in d(before.get(id)).get("text", "").split("; ")}
                skip = a["theirs"] if v["split"] else []
                if fresh := [p for p in a["text"].split("; ") if key(p) not in old and p not in skip]:
                    new.append(f"{a['name']}, {'; '.join(fresh)}"[:200])
            gone += [a["name"][:80] for id, a in before.items()
                     if id not in current and not (v["split"] and a.get("theirs"))]
        state["alerts"] = known
        say = " ".join(filter(None, ["NetBox is reachable again." if back else "", sentence(new, gone)]))
        if len(say) > 300:
            say = say[:299].rstrip() + "."
    return dict(state=state, page=page(v), say=say if settings.get("speak") is not False else "")
