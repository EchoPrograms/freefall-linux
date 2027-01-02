"""The homelab plugin, run for real in the sandbox on made-up NetBox answers. Needs bwrap.

Run: ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I test_homelab.py [page.html]
"""

import asyncio
import copy
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plugins as P

home = Path(tempfile.mkdtemp())
P.CONFIG, P.ADDED, P.FILE, P.SECRETS = home, home / "plugins", home / "plugins.json", home / "plugin-secrets.json"
BASE = "https://netbox.example"


def at(**ago):
    return (datetime.now(timezone.utc) - timedelta(**ago)).isoformat().replace("+00:00", "Z")


def obj(id, path, name, cf=None, **more):
    return dict(id=id, url=f"{BASE}/api/{path}/{id}/", display_url=f"{BASE}/{path}/{id}/", display=name, name=name,
                custom_fields=cf or {}, **more)


def choice(value):
    return dict(value=value, label=value.title())


def nested(id, name, **more):
    return dict(id=id, display=name, name=name, **more)


def vm(id, name, status="active", role="virtual-machine", node="pve1", **cf):
    return obj(id, "virtualization/virtual-machines", name, cf, status=choice(status),
               role=nested({"virtual-machine": 1, "container": 2, "template": 3}[role], role, slug=role),
               cluster=nested(1, "lab"), device=nested(1 if node == "pve1" else 2, node),
               primary_ip=dict(id=id, address=f"192.0.2.{id}/24", display=f"192.0.2.{id}/24"))


def service(id, name, parent, health, detail="", **cf):
    return obj(id, "ipam/services", name, dict(health=health, health_detail=detail, health_since=at(hours=2), **cf),
               parent=nested(1, parent), ports=[443])


def change(action, name, kind="virtualization.virtualmachine", role=1, **ago):
    body = dict(name=name, role=role, cluster=1)
    return dict(id=len(name) * 97 + ago.get("hours", 0), time=at(**ago), action=choice(action), changed_object_type=kind,
                changed_object_id=999, changed_object=None, object_repr=name,
                prechange_data=body if action == "delete" else None, postchange_data=body if action == "create" else None)


SCRIPTS = ["SyncProxmox", "SyncHomeNetwork", "ImportScan", "ImportTerraform", "CheckHealth", "FillSections"]


def world():
    return dict(
        vms=[vm(10, "web01", iac_status="match"),
             vm(11, "db01", "offline", alert="db01 is down", alert_since=at(minutes=20)),
             vm(12, "range-kali", node="pve2", iac_status="drift", iac_detail="on pve2, Terraform says pve1", iac_project="crange"),
             vm(13, "dns", role="container", node="pve2", iac_status="match"), vm(14, "debian-template", "offline", "template")],
        services=[service(1, "web: app.example", "web01", "ok", "HTTP 200"),
                  service(2, "web: wiki.example", "web01", "down", "connection refused", alert="web: wiki.example is down",
                          alert_since=at(hours=2)),
                  service(3, "prometheus", "dns", "checking", "timed out")],
        devices=[obj(1, "dcim/devices", "pve1", status=choice("active")), obj(2, "dcim/devices", "pve2", status=choice("active"))],
        addresses=[obj(5, "ipam/ip-addresses", "192.0.2.77/24", address="192.0.2.77/24", dns_name="printer.example")],
        clusters=[obj(1, "virtualization/clusters", "lab", dict(iac_missing="range-dc01 (105)\npending: range-win (106)"),
                      type=nested(1, "Proxmox VE", slug="proxmox-ve"))],
        sites=[obj(1, "dcim/sites", "Home Lab")],
        journal=[dict(id=1, created=at(hours=2), comments="Alert: web: wiki.example is down", assigned_object=nested(2, "web: wiki.example")),
                 dict(id=2, created=at(days=1), comments="Resolved: web01 is down", assigned_object=nested(10, "web01")),
                 dict(id=3, created=at(days=1), comments="a note of the user", assigned_object=None)],
        changes=[change("create", "range-web", hours=3), change("create", "dns", role=2, hours=5), change("delete", "dns", role=2, hours=6),
                 change("delete", "old-box", days=2), change("create", "eth0", "virtualization.vminterface", hours=1),
                 change("create", "192.0.2.77/24", "ipam.ipaddress", days=1), change("create", "ancient", days=9)],
        jobs=[dict(id=i + 1, object_type="extras.script", object_id=i + 1, status=choice("completed"), completed=at(minutes=3))
              for i in range(len(SCRIPTS))],
        scripts=[dict(id=i + 1, name=name) for i, name in enumerate(SCRIPTS)])


NOW, FAIL, CALLS = world(), {}, []


def fake_get(plugin, name):
    CALLS.append(name)
    if name in FAIL:
        return dict(error=FAIL[name])
    return dict(data=dict(count=len(NOW[name]), next=None, previous=None, results=copy.deepcopy(NOW[name])))


async def main():
    real_get, P.get = P.get, fake_get
    p = P.find("homelab")
    assert not p.problem and not p.on and len(p.manifest["fetch"]) == 10, p.problem
    assert all("secret" in f and f["url"].startswith("{netbox}/api/") for f in p.manifest["fetch"].values())
    p.settings["netbox"] = BASE
    host = P.Host(home / "state")

    async def call(function, command="", text=""):
        host.cache.clear()
        return await host.call(p, function, dict(command=command, text=text) if command else {})

    async def tick():
        return (await call("tick"))["say"]

    async def ask(verb, text=""):
        return (await call("command", verb, text))["text"]

    def shown():
        return (home / "state/plugins/homelab.html").read_text()

    # Alerts: silent at first, each told once, resolved only when its source was read.
    assert await tick() == "" and "Homelab" in shown()
    NOW["vms"][0]["custom_fields"].update(alert="web01 is down", alert_since=at(minutes=1))
    said = await tick()
    assert "web01, web01 is down" in said and "db01" not in said and len(said) <= 300, said
    assert await tick() == ""
    FAIL["vms"] = "it answered 500"
    assert await tick() == ""
    text = await ask("alerts")
    assert "Could not read virtual machines from NetBox (it answered 500)" in text and "in what could be read" in text, text
    del FAIL["vms"]
    assert await tick() == ""
    NOW["vms"][0]["custom_fields"].update(alert="")
    said = await tick()
    assert said.startswith("Resolved: web01"), said
    for i in range(30):
        NOW["vms"].append(vm(100 + i, f"range-victim-{i:02}", alert=f"range-victim-{i:02} is down"))
    said = await tick()
    assert "more" in said and len(said) <= 300, said
    del NOW["vms"][5:]
    assert "more" in await tick()

    # Unreachable: told once after two ticks, and once when back.
    FAIL.update({n: "no route to host" for n in NOW})
    assert await tick() == ""
    assert "cannot be reached" in await tick()
    assert await tick() == ""
    assert "cannot be read" in await ask("status")
    FAIL.clear()
    assert await tick() == "NetBox is reachable again."
    p.settings["speak"] = False
    NOW["vms"][0]["custom_fields"].update(alert="web01 is down")
    assert await tick() == ""
    p.settings["speak"] = True
    NOW["vms"][0]["custom_fields"].pop("alert")
    await tick()

    # The answers.
    status = await ask("status")
    assert "2 open alerts:" in status and "1 down, 1 being rechecked" in status and "1 drifted, 2 matching, 2 missing" in status, status
    assert "3 machines running, 1 stopped." in status and "Stale" not in status, status
    assert "web: wiki.example on web01: down" in await ask("health")
    assert "seen in one report: range-win" in await ask("terraform")
    text = await ask("changes")
    assert "1 virtual machine added: range-web" in text and "1 container re-created: dns" in text and text.count("dns") == 1, text
    assert "1 virtual machine removed: old-box" in text and "1 address added" in text and "eth0" not in text and "ancient" not in text, text
    assert "web01: machine, active, on pve1" in await ask("find", "WEB01")
    assert "printer.example" in await ask("find", "printer") and "range-kali" in await ask("find", "192.0.2.12")
    assert "Nothing matches" in await ask("find", "zzz")

    NOW["jobs"][0]["completed"] = at(hours=3)
    del NOW["jobs"][3]
    for verb in "status", "alerts", "changes", "health", "terraform":
        text = await ask(verb)
        assert text.startswith("Stale data. Sync Proxmox: last good run 3 hours ago; Import Terraform: no successful run"), text
    FAIL["jobs"] = "it answered 403"
    assert "How fresh the data is cannot be told" in await ask("health")
    FAIL.clear()
    NOW.update(world())

    # The page.
    out = await call("command", "dashboard")
    assert out["page"] and "Opened" in out["text"]
    html = shown()
    assert f'href="{BASE}/virtualization/virtual-machines/11/"' in html and "Alert history" in html and "a note of" not in html
    assert all(link.startswith(BASE + "/") for link in html.split('href="')[1:])
    if sys.argv[1:]:
        shutil.copy(home / "state/plugins/homelab.html", sys.argv[1])
    NOW["vms"][1]["display_url"] = "https://evil.example/x/<script>"
    NOW["vms"][1]["name"] = "<script>alert(1)</script>"
    await call("command", "dashboard")
    assert "<script>" not in shown() and "evil.example" not in shown()

    # Rubbish from NetBox.
    junk = [None, 5, "x", [], {}, dict(id="7"), dict(id=7), dict(id=8, name=None, custom_fields=5, status=[], role="x", time=[], created=5),
            dict(id=9, custom_fields=dict(alert=["x"], health={}, iac_missing=3), primary_ip=3, display_url=7, completed={},
                 changed_object_id=[], object_id=[], action=dict(value=1), comments=None, prechange_data=[], parent=1)]
    odd = dict(change("create", "odd", hours=1), changed_object_id=[], postchange_data=dict(name="odd", role=[], cluster={}))
    NOW.update({n: junk for n in NOW}, changes=junk + [odd])
    for verb in p.manifest["commands"]:
        await ask(verb, "x")
    await tick()

    # Not set up: quiet in the background, one sentence on request. The real fetch, which sends nothing then.
    P.get, p.settings["netbox"] = real_get, ""
    assert await tick() == ""
    assert "Settings" in await ask("status")
    p.settings["netbox"] = BASE
    assert "Settings" in await ask("status") and await tick() == ""
    print("homelab: all passed")


if __name__ == "__main__":  # test_cyber_range.py uses the fixtures above.
    if not shutil.which("bwrap"):
        print("homelab: skipped, no bwrap")
    else:
        asyncio.run(main())
