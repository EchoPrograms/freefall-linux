"""The cyber range plugin and how homelab hands the range over to it, run for real in the sandbox. Needs bwrap.

Run: ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I test_cyber_range.py [page.html]
"""

import asyncio
import copy
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_homelab import BASE, P, SCRIPTS, at, choice, home, nested, obj, service, vm

NOW, FAIL = {}, {}
IDS = {"home": 1, "cyber-range": 2, "crange-p100": 3, "crange-p240": 4}


def tenant(o, slug):
    return dict(o, tenant=nested(IDS[slug], slug, slug=slug))


def of(id, name, slug, status="active", **cf):
    return tenant(vm(id, name, status, **cf), slug)


def served(id, name, machine):
    return dict(service(id, name, "x", "down"), custom_fields=dict(alert=f"{name} is down", health="down"),
                parent_object_type="virtualization.virtualmachine", parent_object_id=machine)


def world():
    return dict(
        vms=[of(1, "nas", "home"), of(2, "range-firewall", "cyber-range"),
             of(10, "p100-kali", "crange-p100", iac_status="match"),
             of(11, "p100-dc", "crange-p100", iac_status="drift", iac_detail="on node pve2, Terraform says pve1"),
             of(20, "p240-web", "crange-p240", iac_status="match"), of(21, "p240-db", "crange-p240", "offline")],
        devices=[], addresses=[], sites=[], journal=[], changes=[],
        services=[served(1, "web: lab.example", 10)],
        clusters=[obj(1, "virtualization/clusters", "lab", dict(iac_missing="pending: 105 p100-win (p100)\n106 image (controller)"))],
        jobs=[dict(id=i + 1, object_type="extras.script", object_id=i + 1, status=choice("completed"), completed=at(minutes=3))
              for i in range(len(SCRIPTS))],
        scripts=[dict(id=i + 1, name=name) for i, name in enumerate(SCRIPTS)])


def machine(id):
    return next(o for o in NOW["vms"] if o["id"] == id)


def alarm(id, text=None):
    machine(id)["custom_fields"]["alert"] = text if text is not None else f"{machine(id)['name']} is down"


def fake_get(plugin, name):
    if name in FAIL:
        return dict(error=FAIL[name])
    return dict(data=dict(next=None, results=copy.deepcopy(NOW[name])))


async def main():
    real_get, P.get = P.get, fake_get
    NOW.update(world())
    host = P.Host(home / "state")
    plugins = {id: P.find(id) for id in ("cyber-range", "homelab")}
    assert all(not p.problem and not p.on for p in plugins.values()), [p.problem for p in plugins.values()]
    for p in plugins.values():
        p.settings["netbox"] = BASE
    ranged, homely = plugins["cyber-range"], plugins["homelab"]
    assert set(ranged.manifest["fetch"]) == {"vms", "devices", "services", "addresses", "clusters", "jobs", "scripts"}
    memory = home / "state/plugins/cyber-range.json"

    async def call(p, function, command="", text=""):
        host.cache.clear()
        return await host.call(p, function, dict(command=command, text=text) if command else {})

    async def tick(p=ranged):
        return (await call(p, "tick"))["say"]

    async def ask(verb, text="", p=ranged):
        return (await call(p, "command", verb, text))["text"]

    def labs():
        return json.loads(memory.read_text()).get("labs", [])

    def sleep(hours):
        state = json.loads(memory.read_text())
        for lab in state["labs"]:
            lab["start"] -= hours * 3600
            lab["end"] -= hours * 3600
        memory.write_text(json.dumps(state))

    # The split. Without the range plugin homelab covers everything; switching it says nothing either way.
    P.set_on("homelab", True)
    await tick(homely)
    alarm(10)
    alarm(1)
    said = await tick(homely)
    assert "p100-kali" in said and "nas" in said, said
    assert "range-firewall" not in await ask("status", p=homely)
    P.set_on("cyber-range", True)
    assert await tick(homely) == ""
    status = await ask("status", p=homely)
    assert "handled by its own plugin" in status and "p100" not in status and "1 open alert" in status, status
    assert "2 machines" not in status and "1 machine running, 0 stopped" in status, status
    assert "p100-dc" not in await ask("terraform", p=homely) and "p100-kali" in await ask("find", "kali", p=homely)
    alarm(20)
    alarm(1, "")
    said = await tick(homely)
    assert "p240" not in said and said == "Resolved: nas.", said
    P.set_on("cyber-range", False)
    assert await tick(homely) == ""
    assert "p100-kali" in await ask("alerts", p=homely)
    P.set_on("cyber-range", True)
    assert await tick(homely) == ""

    # The range on its own: first run silent, new ones spoken, home's ignored.
    NOW.update(world())
    assert await tick() == ""
    alarm(1)
    assert await tick() == ""
    NOW["services"][0]["custom_fields"]["alert"] = ""
    assert "Resolved: web: lab.example" in await tick()
    status = await ask("status")
    assert "range-firewall running" in status and "Project 100: 2 running, 0 stopped" in status and "Project 240: 1 running, 1 stopped" in status, status
    assert "p100-dc: running, 192.0.2.11/24, on pve1, Terraform drift" in await ask("machines", "100")
    assert "105 p100-win" in await ask("machines", "project 100") and "Project 240" in await ask("machines")

    # Starting.
    text = await ask("start", "project 999 for 3 hours")
    assert "no project 999" in text and "100, 240" in text and not labs(), text
    assert "no project 4" in await ask("start", "project 4")
    for hours in "0 hours", "73 hours", "-2 hours", "1.5 hours", "some hours":
        assert "No lab was started" in await ask("start", f"100 for {hours}"), hours
    assert not labs()
    assert "Started the lab project 100 on project 100 for 3 hours" in await ask("start", "project 100 for 3 hours")
    assert "now ends in 5 hours" in await ask("start", "100 for 5 hours") and len(labs()) == 1

    # Quiet for the lab's project only, never for shared machines.
    alarm(10)
    assert await tick() == ""
    alarm(20)
    said = await tick()
    assert "p240-web" in said and "p100" not in said, said
    alarm(2)
    assert "range-firewall" in await tick()
    text = await ask("alerts")
    assert "1 alert quieted by a lab" in text and "2 open alerts" in text, text
    alarm(10, "")
    assert await tick() == ""

    # A failed source during the lab resolves nothing.
    alarm(11)
    assert await tick() == ""
    FAIL["vms"] = "it answered 500"
    assert await tick() == ""
    assert "Could not read virtual machines" in await ask("alerts")
    del FAIL["vms"]
    assert await tick() == ""

    # Stopping: the report, and what is still open is not announced again.
    machine(10)["status"] = choice("offline")
    NOW["vms"].append(of(12, "p100-new", "crange-p100"))
    alarm(12)
    text = await ask("stop")
    assert "3 alerts quieted" in text and "2 still open" in text and "p100-new" in text, text
    assert "1 added (p100-new), 1 stopped (p100-kali)" in text and not labs(), text
    assert await tick() == ""
    assert "No lab is running" in await ask("stop")

    # The laptop slept: the first tick after the end reports, including what arrived meanwhile.
    await ask("start", "red team night, project 240")
    await ask("start", "")
    assert [x["name"] for x in labs()] == ["red team night", "all projects"]
    assert "Which lab" in await ask("stop")
    alarm(21)
    NOW["vms"] = [o for o in NOW["vms"] if o["id"] != 12]
    sleep(30)
    said = await tick()
    assert "The lab red team night ended: 1 alert quieted; 2 still open" in said and "The lab all projects ended" in said, said
    assert "1 removed (p100-new)" in said and len(said) <= 400 and not labs(), said
    assert await tick() == ""
    assert "red team night" in await ask("exercises")

    # A baseline that could not be read is said. A command also ends an expired lab.
    FAIL["vms"] = "it answered 500"
    assert "will not say what changed" in await ask("start", "100 for 1 hour")
    FAIL.clear()
    sleep(2)
    assert "unknown, NetBox could not be read at the start" in await ask("status") and not labs()
    FAIL.update({n: "no route" for n in NOW})
    await ask("start", "100")
    assert await tick() == "" and "cannot be reached" in await tick()
    assert "unknown" in await ask("stop")
    FAIL.clear()
    assert "reachable again" in await tick()

    await ask("start", "100")
    NOW["jobs"] = []
    assert "Stale data. Sync Proxmox" in await ask("alerts")
    assert "stale data from Sync Proxmox" in await ask("stop")
    NOW.update(world())

    # The page.
    await ask("start", "ctf evening, 100 for 2 hours")
    alarm(11)
    alarm(20)
    await tick()
    out = await call(ranged, "command", "dashboard")
    shown = (home / "state/plugins/cyber-range.html").read_text()
    assert out["page"] and "ctf evening" in shown and "Quieted alerts" in shown and "nas" not in shown
    assert all(link.startswith(BASE + "/") for link in shown.split('href="')[1:])
    if sys.argv[1:]:
        shutil.copy(out["page"], sys.argv[1])

    # Rubbish from NetBox.
    junk = [None, 5, "x", [], {}, dict(id=7), dict(id=8, name=None, custom_fields=5, tenant="x", status=[], time=[]),
            dict(id=9, custom_fields=dict(alert=["x"], iac_missing=3), tenant=dict(slug=[]), primary_ip=3,
                 parent_object_type=[], parent_object_id={}, object_id=[])]
    NOW.update({n: junk for n in NOW})
    for p in ranged, homely:
        for verb in p.manifest["commands"]:
            await ask(verb, "100", p=p)
        await tick(p)

    P.get, ranged.settings["netbox"] = real_get, ""
    assert await tick() == "" and "Settings" in await ask("start", "100")
    print("cyber range: all passed")


if not shutil.which("bwrap"):
    print("cyber range: skipped, no bwrap")
else:
    asyncio.run(main())
