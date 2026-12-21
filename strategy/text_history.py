"""Local text undo for owned Tk entries, independent of game hire undo."""
from __future__ import annotations

import tkinter as tk


def is_text_field(widget):
    try:
        return widget.winfo_class() in {"Entry", "TEntry", "Spinbox", "TSpinbox", "TCombobox", "Text"}
    except (AttributeError, tk.TclError):
        return False


def _control_z(event):
    state = getattr(event, "state", 0)
    if not state & 0x4 or state & (0x1 | 0x8 | 0x20000):
        return False
    key = getattr(event, "keysym", "").lower()
    try:
        physical = event.widget.tk.call("tk", "windowingsystem") == "win32" and event.keycode == 90
    except (AttributeError, tk.TclError):
        physical = False
    return key == "z" or physical


class _EntryHistory:
    LIMIT = 100

    def __init__(self, owner, widget):
        self.owner, self.widget = owner, widget
        self.suppress = False
        self.disposed = False
        variable = widget.cget("textvariable")
        if variable:
            self.variable_name = str(variable)
            self.owned_variable = None
        else:
            self.owned_variable = tk.StringVar(widget, value=widget.get())
            self.variable_name = str(self.owned_variable)
            widget.configure(textvariable=self.owned_variable)
        self.values = [self.value()]
        self.trace = widget.register(self.changed)
        widget.tk.call("trace", "add", "variable", self.variable_name, "write", self.trace)
        widget.bind("<KeyPress>", self.keypress, add="+")
        widget.bind("<Destroy>", self.destroyed, add="+")

    def changed(self, *_args):
        if self.suppress or self.disposed:
            return
        value = self.value()
        if value != self.values[-1]:
            self.values.append(value)
            self.values = self.values[-self.LIMIT:]

    def clear(self):
        if not self.disposed:
            self.values = [self.value()]

    def value(self):
        return str(self.widget.tk.globalgetvar(self.variable_name))

    def undo(self):
        if self.disposed:
            return
        state = str(self.widget.cget("state"))
        if state in {"readonly", "disabled"} or len(self.values) < 2:
            return
        self.values.pop()
        self.suppress = True
        try:
            self.widget.tk.globalsetvar(self.variable_name, self.values[-1])
            self.widget.icursor(tk.END)
            self.widget.selection_clear()
        finally:
            self.suppress = False

    def keypress(self, event):
        if _control_z(event):
            self.undo()
            return "break"

    def destroyed(self, event):
        if event.widget is not self.widget or self.disposed:
            return
        self.disposed = True
        try:
            self.widget.tk.call("trace", "remove", "variable", self.variable_name, "write", self.trace)
            self.widget.deletecommand(self.trace)
        except tk.TclError:
            pass
        self.owner.entries.pop(str(self.widget), None)


class TextHistories:
    def __init__(self, root):
        self.root, self.entries, self.texts = root, {}, {}
        root.bind_all("<FocusIn>", self.focused, add="+")

    def register(self, widget):
        if not is_text_field(widget):
            return
        if widget.winfo_class() == "Text":
            if str(widget.cget("state")) != "disabled":
                if not widget.cget("undo"):
                    widget.configure(undo=True, maxundo=100)
                self.texts[str(widget)] = widget
            return
        key = str(widget)
        if key not in self.entries:
            self.entries[key] = _EntryHistory(self, widget)

    def register_tree(self, widget):
        self.register(widget)
        for child in widget.winfo_children():
            self.register_tree(child)

    def focused(self, event):
        self.register(event.widget)

    def clear(self, widget=None):
        prefix = str(widget) if widget is not None else None
        for key, history in tuple(self.entries.items()):
            if prefix is None or key == prefix or key.startswith(prefix + "."):
                history.clear()
        for key, text in tuple(self.texts.items()):
            try:
                if not text.winfo_exists():
                    self.texts.pop(key, None)
                elif prefix is None or key == prefix or key.startswith(prefix + "."):
                    text.edit_reset()
            except tk.TclError:
                self.texts.pop(key, None)


def text_histories(root):
    manager = getattr(root, "_strategy_text_histories", None)
    if manager is None:
        manager = root._strategy_text_histories = TextHistories(root)
    return manager
