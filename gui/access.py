"""AT-SPI helper: what is under a point, what has focus, what a window says. JSON lines on stdin/stdout."""
import json
import os
import sys
import time

# Libraries may print; only replies may reach the real stdout.
OUT = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)


def reply(obj):
    OUT.write(json.dumps(obj) + "\n")
    OUT.flush()


try:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    # Atspi aborts the process when there is no bus, so look before touching it.
    address = Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
        "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None, None, 0, 1000, None).unpack()[0]
    Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None).close_sync()
except Exception:
    reply({"ready": False})
    sys.exit(0)

R, S, WINDOW = Atspi.Role, Atspi.StateType, Atspi.CoordType.WINDOW
ROLES = {
    "button": (R.PUSH_BUTTON, R.TOGGLE_BUTTON, R.PUSH_BUTTON_MENU), "link": (R.LINK,), "tab": (R.PAGE_TAB,),
    "cell": (R.TABLE_CELL,), "listitem": (R.LIST_ITEM, R.TREE_ITEM, R.ICON),
    "menuitem": (R.MENU_ITEM, R.CHECK_MENU_ITEM, R.RADIO_MENU_ITEM, R.MENU),
    "checkbox": (R.CHECK_BOX,), "radio": (R.RADIO_BUTTON,), "combobox": (R.COMBO_BOX,),
    "field": (R.ENTRY,), "securetextfield": (R.PASSWORD_TEXT,),
    "text": (R.STATIC, R.LABEL, R.PARAGRAPH, R.SECTION, R.TEXT), "heading": (R.HEADING,),
    "image": (R.IMAGE,), "terminal": (R.TERMINAL,),
}
ROLE = {role: name for name, roles in ROLES.items() for role in roles}
OFFICE = (R.DOCUMENT_TEXT, R.DOCUMENT_SPREADSHEET, R.DOCUMENT_PRESENTATION)
TARGETS = {"button", "link", "tab", "menuitem", "checkbox", "radio", "listitem", "cell", "combobox",
           "field", "searchfield", "securetextfield"}


def safe(call, default=None):
    try:
        return call()
    except Exception:
        return default


def children(el, deadline):
    # shortcut: first 500 children only; raise if long flat lists lose their tail
    for i in range(min(safe(el.get_child_count, 0), 500)):
        if time.monotonic() > deadline:
            return
        child = safe(lambda: el.get_child_at_index(i))
        if child:
            yield child


def states(el):
    return safe(el.get_state_set) or Atspi.StateSet.new([])


def attrs(el):
    return safe(el.get_attributes) or {}


def extents(el):
    return safe(lambda: el.get_extents(WINDOW)) if safe(el.get_component_iface) else None


def ancestors(el, limit):
    for _ in range(limit):
        el = safe(el.get_parent)
        if not el:
            return
        yield el


def role_of(el):
    raw = el.get_role()
    name = ROLE.get(raw, "other")
    if raw == R.PASSWORD_TEXT:
        return name
    a, st = attrs(el), states(el)
    xml = a.get("xml-roles", "").split()
    editable = st.contains(S.EDITABLE)
    entry = raw in (R.ENTRY, R.COMBO_BOX) or (raw == R.TEXT and editable)
    if ("searchbox" in xml or a.get("text-input-type") == "search" or a.get("id") == "urlbar-input"
            or entry and any("search" in attrs(p).get("xml-roles", "").split() for p in ancestors(el, 8))):
        return "searchfield"
    if raw == R.COMBO_BOX:
        return name
    if editable and (raw in OFFICE or raw in (R.PARAGRAPH, R.HEADING, R.SECTION)
                     and any(p.get_role() in OFFICE for p in ancestors(el, 8))):
        return "document"
    if raw == R.ENTRY:
        return "AXTextArea" if st.contains(S.MULTI_LINE) else "field"
    if editable and raw == R.TEXT:
        return "AXTextArea" if st.contains(S.MULTI_LINE) else "field"
    if editable and raw in (R.PARAGRAPH, R.SECTION, R.DOCUMENT_WEB, R.HEADING):
        return "AXTextArea"
    return name


def clean(s, cap):
    return " ".join((s or "").replace("\ufffc", " ").split())[:cap]


def title_of(el):
    for get in (el.get_name, el.get_description, lambda: attrs(el).get("placeholder-text")):
        title = clean(safe(get), 200)
        if title:
            return title
    for rel in safe(el.get_relation_set, []):
        if rel.get_relation_type() == Atspi.RelationType.LABELLED_BY:
            names = (safe(rel.get_target(i).get_name, "") for i in range(rel.get_n_targets()))
            return clean(" ".join(names), 200)
    return ""


def shape(el, deadline):
    if not el:
        return None
    out = {"role": role_of(el)}
    title = title_of(el)
    if not title and out["role"] in ("button", "link", "tab", "cell", "listitem", "menuitem"):
        title = clean(" ".join(s for s, _ in render(el, deadline, 400)), 200)
    if title:
        out["title"] = title
    for p in [el, *ancestors(el, 30)]:
        xml = attrs(p).get("xml-roles", "").split()
        if p.get_role() in (R.DIALOG, R.ALERT, R.FILE_CHOOSER) or "dialog" in xml or "alertdialog" in xml:
            # What the dialog says, without the names of its own controls: "Sign with
            # certificate" is an option in every save dialog, not its message.
            body = "".join(
                s for s, e in render(p, deadline, 600)
                if e is None or not {role_of(e), role_of(safe(e.get_parent) or e)} & TARGETS
            )
            out["dialog"] = clean(f"{safe(p.get_name, '')} {body}", 300)
            break
    return out


def find_frame(pid, title):
    desktop = Atspi.get_desktop(0)
    frames = []
    for app in children(desktop, time.monotonic() + 1):
        if safe(app.get_process_id) == pid:
            safe(app.clear_cache)
            frames += list(children(app, time.monotonic() + 1))
    if len(frames) < 2:
        return frames[0] if frames else None
    for match in (lambda f: f.get_name() == title, lambda f: states(f).contains(S.ACTIVE),
                  lambda f: states(f).contains(S.SHOWING)):
        for f in frames:
            if safe(lambda: match(f)):
                return f
    return frames[0]


def smallest_at(root, x, y, deadline):
    best, area = None, float("inf")
    stack = [(root, 0)]
    while stack and time.monotonic() < deadline:
        el, depth = stack.pop()
        for child in children(el, deadline):
            st = states(child)
            if not st.contains(S.SHOWING):
                continue
            r = extents(child)
            # Later and deeper wins a tie: it is drawn on top.
            if r and r.x <= x < r.x + r.width and r.y <= y < r.y + r.height and r.width * r.height <= area:
                best, area = child, r.width * r.height
            if depth < 40:
                stack.append((child, depth + 1))
    return best


def element_at(frame, x, y, deadline):
    el = frame
    for _ in range(50):
        if time.monotonic() > deadline or not safe(el.get_component_iface):
            break
        hit = safe(lambda: el.get_accessible_at_point(x, y, WINDOW))
        if not hit or hit == el:
            break
        el = hit
    # Qt stops at the list or container; walk the extents below it.
    if ROLE.get(el.get_role(), "other") in ("other", "text"):
        el = smallest_at(el, x, y, deadline) or (el if el != frame else None)
    if not el:
        return None
    if ROLE.get(el.get_role()) not in ("text", "image", "heading") or states(el).contains(S.EDITABLE):
        return el
    for p in [el, *ancestors(el, 6)]:
        if p.get_role() == R.LABEL:
            for c in children(p, deadline):
                if c.get_role() in (R.CHECK_BOX, R.RADIO_BUTTON):
                    return c
            for rel in safe(p.get_relation_set, []):
                if rel.get_relation_type() == Atspi.RelationType.LABEL_FOR:
                    target = rel.get_target(0)
                    if target.get_role() in (R.CHECK_BOX, R.RADIO_BUTTON):
                        return target
        if p != el and role_of(p) in TARGETS:
            return p
    return el


focused = {}


def on_focus(event):
    if event.detail1:
        pid = safe(lambda: event.source.get_application().get_process_id())
        focused[pid] = event.source


def focus_in(pid, frame, deadline):
    el = focused.get(pid)
    if el:
        safe(el.clear_cache_single)
        if states(el).contains(S.FOCUSED):
            return el
    found, stack = None, [frame]
    while stack and time.monotonic() < deadline:
        for child in children(stack.pop(), deadline):
            st = states(child)
            if st.contains(S.FOCUSED):
                found = child
                stack = [child]  # anything deeper is more precise
                break
            # A document can lack SHOWING extents but still hold the focus.
            if st.contains(S.SHOWING):
                stack.append(child)
    return found


def web_document(frame, deadline):
    # shortcut: first visible document wins; rank them if a browser sidebar gets read instead of the page
    stack = [frame]
    while stack and time.monotonic() < deadline:
        el = stack.pop()
        if el.get_role() == R.DOCUMENT_WEB:
            if states(el).contains(S.SHOWING):
                return el
            continue
        stack += reversed(list(children(el, deadline)))
    return None


def render(root, deadline, limit=float("inf")):
    """Flat list of (string, element) in reading order; "\n" strings separate blocks."""
    out, size = [], 0

    def emit(s, el):
        nonlocal size
        out.append((s, el))
        size += len(s)

    def walk(el, depth):
        if depth > 60 or size > limit or time.monotonic() > deadline:
            return
        role = el.get_role()
        st = states(el)
        if role == R.PASSWORD_TEXT or role == R.MENU and not st.contains(S.SHOWING):
            return
        if not st.is_empty() and not st.contains(S.VISIBLE):
            return
        block = role not in (R.LINK, R.STATIC) and not attrs(el).get("display", "").startswith("inline")
        emit("\n" if block else "", el)
        text = safe(lambda: Atspi.Text.get_text(el, 0, -1), "") if safe(el.get_text_iface) else ""
        start = len(out)
        if "\ufffc" in text:
            used = set()
            parts = text.split("\ufffc")
            offset = 0
            for i, part in enumerate(parts):
                emit(part, el)
                offset += len(part)
                if i == len(parts) - 1:
                    break
                index = safe(lambda: Atspi.Hypertext.get_link_index(el, offset), -1)
                child = safe(lambda: Atspi.Hypertext.get_link(el, index).get_object(0)) if index >= 0 else None
                if child:
                    used.add(child.get_index_in_parent())
                    walk(child, depth + 1)
                offset += 1
            for child in children(el, deadline):
                if safe(child.get_index_in_parent) not in used and child.get_role() != R.STATIC:
                    walk(child, depth + 1)
        else:
            if text.strip():
                emit(text, el)
            for child in children(el, deadline):
                mark = len(out)
                walk(child, depth + 1)
                # Drop what the parent's own text already said.
                said = clean("".join(s for s, _ in out[mark:]), None)
                if text and said in clean(text, None):
                    del out[mark:]
            # A box inside its <label> only repeats the label.
            boxed = role in (R.CHECK_BOX, R.RADIO_BUTTON) and el.get_parent().get_role() == R.LABEL
            if not boxed and not text.strip() and not any(s.strip() for s, _ in out[start:]):
                emit(safe(el.get_name, "") or "", el)
        if block:
            emit("\n", el)

    safe(lambda: walk(root, 0))
    return out


def assemble(tokens):
    """Join into clean lines; also return where each token starts."""
    lines, line, marks, length = [], "", [], 0
    for s, el in tokens + [("\n", None)]:
        for i, piece in enumerate(s.replace("\ufffc", " ").split("\n")):
            if i:
                done = " ".join(line.split())
                if done:
                    lines.append(done)
                    length += len(done) + 1
                line = ""
            if piece.strip():
                marks.append((length + len(" ".join(line.split())), el))
            line += piece
    return "\n".join(lines), marks


def visible_offset(root, marks):
    port = extents(safe(root.get_parent)) if root.get_role() == R.DOCUMENT_WEB else extents(root)
    top = port.y if port else 0
    low, high = 0, len(marks)
    while low < high:
        mid = (low + high) // 2
        r = extents(marks[mid][1])
        if r and r.height > 0 and r.y + r.height > top:
            high = mid
        else:
            low = mid + 1
    if low == len(marks):
        return 0
    offset, el = marks[low]
    r = extents(el)
    # One huge text node (terminal, editor): ask it which character is at the top.
    if r.y < top and safe(el.get_text_iface):
        offset += max(0, safe(lambda: Atspi.Text.get_offset_at_point(el, r.x + 1, top + 2, WINDOW), 0))
    return offset


def window_text(frame, limit, deadline):
    root = web_document(frame, deadline) or frame
    text, marks = assemble(render(root, deadline - 0.2))
    if not text:
        return {"text": None, "before": 0, "after": 0}
    start = 0
    if len(text) > limit:
        start = max(0, min(visible_offset(root, marks), len(text) - 1) - min(200, limit // 10))
        start = text.rfind("\n", max(0, start - 200), start) + 1 or start
    part = text[start:start + limit]
    return {"text": part, "before": start, "after": len(text) - start - len(part), "busy": states(root).contains(S.BUSY)}


primed = set()


def prime(frame):
    """Firefox fills each kind of data only after it was first asked for, so ask once and wait."""
    deadline = time.monotonic() + 0.3
    root = web_document(frame, deadline) or frame
    for _, el in render(root, deadline, 200)[:40]:
        safe(lambda: (attrs(el), extents(el), el.get_description(), el.get_relation_set()))
    time.sleep(0.15)


def handle(line):
    req, key, result = {}, "el", None
    try:
        req = json.loads(line)
        op = req["op"]
        key = "text" if op == "text" else "el"
        budget = 1.5 if op == "text" else 0.15
        deadline = time.monotonic() + budget
        Atspi.set_timeout(400 if op == "text" else 150, 400)
        frame = find_frame(req["pid"], req.get("title"))
        if frame and req["pid"] not in primed:
            primed.add(req["pid"])
            prime(frame)
            if op != "text":  # text keeps its limit; only the short budgets start over
                deadline = time.monotonic() + budget
            frame = find_frame(req["pid"], req.get("title"))
        if frame:
            if op == "text":
                result = window_text(frame, max(1, int(req.get("max", 30000))), deadline)
            elif op == "at":
                result = shape(element_at(frame, int(req["x"]), int(req["y"]), deadline), deadline)
            elif op == "focus":
                result = shape(focus_in(req["pid"], frame, deadline), deadline)
    except Exception as e:
        print(f"access: {e!r}", file=sys.stderr)
    out = {"id": req.get("id") if isinstance(req, dict) else None}
    out.update(result if key == "text" and result else {key: result})
    reply(out)


buffer = b""


def on_stdin(fd, condition):
    global buffer
    data = os.read(fd, 65536)
    if not data:
        loop.quit()
        return False
    *lines, buffer = (buffer + data).split(b"\n")
    for line in lines:
        # Deliver focus events that arrived before this request.
        for _ in range(200):
            if not loop.get_context().iteration(False):
                break
        handle(line)
    return True


Atspi.init()
loop = GLib.MainLoop()
listener = Atspi.EventListener.new(on_focus)
listener.register("object:state-changed:focused")
# Lower priority than D-Bus, so focus events are handled first.
GLib.io_add_watch(0, GLib.PRIORITY_LOW, GLib.IOCondition.IN | GLib.IOCondition.HUP, on_stdin)
reply({"ready": True})
loop.run()
os._exit(0)  # Atspi teardown can crash on the way out.
