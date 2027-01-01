"""A note in a floating box on the screen: read-only, and it follows every edit."""

from os.path import commonprefix

from overlay import Gtk, Layer, Pango, surface

WIDTH = 430  # Of the text. With the card around it the box is 460.


class PadBox:
    def __init__(self, monitor):
        self.screen = monitor.get_geometry()
        self.name, self.text, self.at = "", "", None
        self.win = surface("freefall-pad", monitor)
        for edge in (Layer.Edge.LEFT, Layer.Edge.TOP):
            Layer.set_anchor(self.win, edge, True)
        self.win.connect("delete-event", lambda *_: self.close() or True)
        self.win.connect("size-allocate", lambda *_: self.place())  # It may have grown over an edge.
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.set_name("pad")
        head = Gtk.Box(spacing=8)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=20)
        head.pack_start(self.title, True, True, 0)
        self.button = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
        self.button.set_tooltip_text("Close the notepad")
        self.button.set_can_focus(False)
        self.button.connect("clicked", lambda *_: self.close())
        head.pack_end(self.button, False, False, 0)
        self.view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        buf = self.view.get_buffer()
        self.changed = buf.create_tag("changed", background="#6b4030")
        self.spot = buf.create_mark(None, buf.get_start_iter(), True)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.add(self.view)
        card.add(head)
        card.add(self.scroll)
        card.show_all()
        self.win.add(card)

    def show(self, name, text, at):
        new = name != self.name
        self.name, self.at = name, at or self.at
        self.title.set_text(name)
        self.write(text, new)
        self.place()
        self.win.show()

    def edit(self, name, text):
        if name != self.name:
            return
        if text is None:  # Deleted.
            self.close()
        else:
            self.write(text, False)

    def close(self):
        self.name = ""
        self.win.hide()

    def write(self, text, new):
        old, self.text = self.text, text
        if text == old and not new:
            return  # The last change stays marked.
        buf = self.view.get_buffer()
        start = 0
        if new:
            buf.set_text(text)
        else:  # Only the changed part, or GTK measures a long note anew and scrolls to the wrong place.
            start = len(commonprefix([old, text]))
            same = len(commonprefix([old[start:][::-1], text[start:][::-1]]))
            buf.remove_tag(self.changed, *buf.get_bounds())
            buf.delete(buf.get_iter_at_offset(start), buf.get_iter_at_offset(len(old) - same))
            buf.insert_with_tags(buf.get_iter_at_offset(start), text[start:len(text) - same], self.changed)
        # Measured here: a wrapped TextView reports a wrong height before it has its width.
        layout = self.view.create_pango_layout(text)
        layout.set_width(WIDTH * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        room = int(self.screen.height * 0.6) - 64  # Less the header.
        self.scroll.set_size_request(WIDTH, min(layout.get_pixel_size()[1] + 4, room))
        self.win.resize(1, 1)  # Else it does not shrink.
        buf.move_mark(self.spot, buf.get_iter_at_offset(start))
        self.view.scroll_to_mark(self.spot, 0.1, False, 0, 0)

    def place(self):
        width, height = (max(a, b) for a, b in zip(self.win.get_size(), (WIDTH + 30, 0)))
        x, y = (self.screen.width - width - 24, 90) if not self.at else (
            self.at[0] * self.screen.width / 100, self.at[1] * self.screen.height / 100)
        Layer.set_margin(self.win, Layer.Edge.LEFT, max(0, min(int(x), self.screen.width - width)))
        Layer.set_margin(self.win, Layer.Edge.TOP, max(0, min(int(y), self.screen.height - height)))
