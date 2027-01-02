# Plugins

Plugins add to what Freefall can do: spoken commands, buttons, settings, instant commands, colours, a say in which model a
task gets, and things to watch and speak up about.

Open the model menu on the bar, then **Plugins**, to turn them on or off and to change their settings. The buttons of those
that are on are also in the details of the bar (the arrow).

## The ones that come with it

| Plugin | At first | What it does |
| --- | --- | --- |
| Task planner | on | Picks the model you prefer for a task, and warns before a task or your pace could use up a plan |
| Homelab | off | Alerts, service health, inventory changes and Terraform drift from your NetBox, spoken and as a page |
| Cyber range | off | Lab machines and exercises apart from the home network. Keeps expected alerts quiet during a lab |

**Task planner.** It prefers Opus, then Sonnet. Astra and Sol get work only when Claude is really low, which means less than
10% left. These are its settings. A model you name, or choose under **Model for tasks**, always stays; you only get the
warning. Whether a task fits is judged by what nine in ten earlier tasks like it stayed under, the pace of other agents
and the time until the reset. All numbers say what is left. Ask "what fits now?" or "how long will my usage last?".

**Homelab** and **Cyber range** read a NetBox over https. They expect the custom fields `alert`, `alert_since`, `health`,
`health_detail`, `health_since`, `iac_status`, `iac_detail`, `iac_project` and `iac_missing`, and tenants named `cyber-range` (shared
machines) and `crange-pNNN` (project NNN). Neither scans anything or uses SSH. Each needs the address and an API token in its
settings. In NetBox make an account that may only view, and a token without write access.

- "Is anything wrong at home?", "what changed in the lab this week?", "find the print server", "show me the homelab".
- "We start the lab on project 100 for three hours": alerts of that project are counted, not spoken. Shared range machines are
  never quiet. The lab ends by itself, or when you say so, with a report: what was quieted, what is still open, which machines
  were added, removed or stopped. Without hours it lasts 4, without a project it covers all.
- With both on, Cyber range speaks for the range and Homelab for the rest. Only what Freefall says is quieted, not messages
  that NetBox sends elsewhere.

## Why they are safe

- Code runs in a [bubblewrap](https://github.com/containers/bubblewrap) sandbox, a new one for every call: no network, no files of
  yours, no environment, no view of other programs, at most 6 seconds and 512 MB for each process. Without bubblewrap no plugin
  runs, and Freefall picks models by itself as before.
- A plugin can only answer. Freefall checks the answer, and the model is told that it is data and not an order.
- It never sees a secret. Freefall fetches the addresses in `plugin.json` for it (only reading, no redirects, a secret only
  over https).
- One that you add is off until you agree to a list of what it gets. Change one letter in its files and it is off again.
- Pages are made by Freefall from plain values: no scripts, nothing loaded, links only to addresses in the settings.
- A theme is a few colours, and is refused if text would be hard to read.
- It is not told what a task is about, only numbers on usage and earlier tasks.

Programs that already run as you, background agents included, can change your plugin settings like any other file of yours.

## Make one

Make the folder `~/.config/freefall/plugins/my-plugin/` with two files. `plugin.json`:

    {
     "name": "Dice",
     "about": "Rolls dice.",
     "commands": {"roll": "use when they want to roll dice. Text: how many sides"},
     "buttons": [{"label": "Roll", "command": "roll"}],
     "settings": {"sides": {"label": "Sides when none are named", "default": 6}}
    }

`main.py`, with Python's standard library:

    import random

    def command(data, settings, state):
        sides = int(data["text"]) if data["text"].isdigit() else settings["sides"]
        return {"text": f"You rolled {random.randint(1, max(1, sides))}."}

| Entry | What it gives |
| --- | --- |
| `commands` | name: when to use it, for the model. Calls `command` with `command` and `text` |
| `buttons` | `label` and `command` |
| `settings` | `label` and `default`: text, a whole number or true/false |
| `secrets` | name: label. Typed in by the user, for `fetch` only |
| `fetch` | name: `url` (fixed, or starting with a text setting as in `{base}/api`) and `secret`. The JSON is in `data["fetched"][name]` as `data` or `error`, for `command` and `tick` |
| `hooks` | `usage`: after each reading of the plans. `plan`: before a task starts. `tick`: every `every` minutes |
| `abilities` | instant commands, name: `when` and `do`, as in [Teaching it your system](guide.md#teaching-it-your-system) |
| `theme` | `background`, `text`, `button`, `hover`, `border`, `line`, `accent`, `highlight`, `muted`, `field` as `#rrggbb` |

`usage`, `plan` and the commands of a plugin with one of these hooks get `windows` (for each limit `provider`, `window`, `left` in percent, `speed` in
percent an hour or nothing if not known yet, `resets_in` in minutes, `resets_text`), `busy` (agents at work per provider), `history`
(earlier tasks) and `models`. `plan` also gets `effort`, `named` and `default`.

A function returns any of: `text` (the answer, or for `plan` the reason), `say` (spoken), `model` (for `plan`), `state` (handed
back next time), `page` and `show`. See `page()` in `gui/plugins.py` for what a page can hold, and `gui/plugins/` for examples.

In a terminal: `python3 ~/.local/opt/freefall/gui/plugins.py list`, `on ID`, `off ID`, `set ID KEY VALUE`, `secret ID NAME`.
