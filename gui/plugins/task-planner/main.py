"""Picks the preferred model while its plan has room, and warns before a plan could run out."""

PLANS = {"claude": "Claude", "codex": "Codex"}
SPANS = {"5h": "5-hour", "week": "weekly"}
SAMPLE = {"5h": "five_hour", "week": "week"}


def names(text, models):
    return [m for m in (w.strip().lower() for w in text.split(",")) if m in models]


def windows(data, model):
    provider = data["models"][model]["provider"]
    return [w for w in data["windows"] if w["provider"] == provider and w.get("model") in (None, model)]


def left(data, model):
    return min((w["left"] for w in windows(data, model)), default=None)


def high(values):
    """What nearly all of them stay under: the value nine in ten do not pass."""
    values = sorted(values)
    return values[min(len(values) - 1, int(0.9 * len(values)))] if values else None


def need(data, model, effort, window):
    """(share of the window that a task like this can take, its minutes), from the tasks before it. None: nothing to go by."""
    field = SAMPLE[window]
    # Work of another agent at the same time would count as this one's.
    runs = [r for r in data["history"] if r.get("alone") and r.get(field) is not None and r.get("minutes", 0) >= 0.5 and r["model"] in data["models"]]
    same = [r for r in runs if r["model"] == model]
    exact = [r for r in same if r.get("effort") == effort]
    provider, cost = data["models"][model]["provider"], data["models"][model]["cost"]
    near = [r for r in runs if data["models"][r["model"]]["provider"] == provider]
    for some in (exact, same, near):
        if len(some) >= 3:
            return high([r[field] * cost / data["models"][r["model"]]["cost"] for r in some]), high([r["minutes"] for r in some])
    return None


def tight(data, model, effort):
    """The window that a task on this model could use up, as (window, what it can need), or None."""
    for w in sorted(windows(data, model), key=lambda w: w["left"]):
        share, minutes = need(data, model, effort, w["window"]) or (0, 0)
        until = w["resets_in"] if w["resets_in"] is not None else minutes
        part = min(1, until / minutes) if minutes else 1  # What comes after the reset is no matter.
        others = (w["speed"] or 0) * min(minutes, until) / 60 if data["busy"].get(w["provider"]) else 0
        if share and share * part + others >= w["left"]:
            return w, share * part + others
    return None


def title(w):
    return f"{PLANS[w['provider']]}'s {SPANS[w['window']]} allowance"


def choose(data, settings, effort):
    """(model, why). None leaves the choice to Freefall."""
    models = data["models"]
    prefer, reserve = names(settings["prefer"], models), names(settings["reserve"], models)
    room = [m for m in prefer if (left(data, m) or 0) >= settings["low"]]
    for m in room:
        if not tight(data, m, effort):
            return m, "" if m == prefer[0] else f"{models[prefer[0]]['label']} could use up its allowance, so I picked {models[m]['label']}."
    if room:
        return room[0], ""
    known = [m for m in prefer if left(data, m) is not None]
    if prefer and not known:
        return prefer[0], ""  # No reading is no proof that it is low.
    for m in reserve:
        if (left(data, m) or 0) >= settings["low"]:
            return m, f"{PLANS[models[known[0]]['provider']]} is really low, with {left(data, known[0]):.0f}% left, so I picked {models[m]['label']}." if known else ""
    best = max((m for m in prefer + reserve if left(data, m)), key=lambda m: left(data, m), default=None)
    return best, ""


def warning(data, model, effort):
    if found := tight(data, model, effort):
        w, share = found
        return (f"Careful: this task could use up {title(w)}. {w['left']:.0f}% is left, and a task like this can need about {min(share, 100):.0f}%."
                + (f" It resets {w['resets_text']}." if w["resets_text"] else ""))
    return ""


def plan(data, settings, state):
    model, why = (data["named"], "") if data["named"] else choose(data, settings, data["effort"])
    return {"model": model, "text": why, "say": warning(data, model, data["effort"]) if model else ""}


def minutes(hours):
    m = round(hours * 60)
    return f"{m} minutes" if m < 90 else f"{round(hours)} hours" if hours < 48 else f"{round(hours / 24)} days"


def empty(w):
    """Hours until this window is used up at its speed, if that is before it resets."""
    if w["speed"] and w["left"] > 0:
        hours = w["left"] / w["speed"]
        if w["resets_in"] is None or hours * 60 < w["resets_in"]:
            return hours
    return None


def usage(data, settings, state):
    """Speaks up once per window and reason, until it resets."""
    told, say = state.get("told", {}), []
    now = {}
    for w in data["windows"]:
        key = f"{w['provider']} {w['window']} {w.get('model') or ''}"
        old = told.get(key, {})
        # Reset times can differ by seconds from one reading to the next.
        same = abs((old.get("resets") or 0) - (w["resets"] or 0)) < 600
        seen = list(old.get("seen", [])) if same else []
        hours = empty(w)
        soon = hours is not None and hours < (1 if w["window"] == "5h" else 12)
        if w["left"] <= settings["low"] and "low" not in seen:
            seen += ["low", "soon"]
            say.append(f"{title(w)} is low: {w['left']:.0f}% left" + (f", it resets {w['resets_text']}." if w["resets_text"] else "."))
        elif soon and "soon" not in seen:
            seen.append("soon")
            say.append(f"At this pace {title(w)} runs out in about {minutes(hours)}. {w['left']:.0f}% is left" + (f", and it resets {w['resets_text']}." if w["resets_text"] else "."))
        now[key] = {"resets": w["resets"], "seen": seen}
    # A plan that could not be read this time keeps what was said about it.
    return {"say": " ".join(say[:2]), "state": {"told": {**told, **now}}}


def command(data, settings, state):
    effort = next((e for e in ("low", "medium", "high", "xhigh", "max", "ultra") if e in data["text"].lower().split()), "medium")
    lines = []
    for w in data["windows"]:
        hours = empty(w)
        lines.append(f"{title(w)}{' for ' + w['model'] if w.get('model') else ''}: {w['left']:.0f}% left"
                     + (f", falling {w['speed']:.0f}% an hour" if w["speed"] else "")
                     + (f", used up in about {minutes(hours)} at this pace" if hours is not None else "")
                     + (f", resets {w['resets_text']}" if w["resets_text"] else "") + ".")
    model, why = choose(data, settings, effort)
    if model:
        lines.append(f"A {effort} task would get {data['models'][model]['label']}. {why}".strip())
        lines.append(warning(data, model, effort) or "From earlier tasks, it should fit.")
    return {"text": "\n".join(lines or ["The plans could not be read."])}
