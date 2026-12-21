"""Focus-aware application shortcuts; text widgets keep their own undo."""
import tkinter as tk
from .text_history import is_text_field


class ShortcutRouter:
    def __init__(self, root, session, application=None):
        self.root, self.session, self.application = root, session, application
        self.tag = f"StrategyShortcuts{root}"
        root.bind_class(self.tag, "<KeyPress>", self.keypress)
        root.bind_class(self.tag, "<KeyRelease>", self.keyrelease)
        self.binding = root.bind_all("<KeyPress>", self.keypress, add="+")
        root.bind_all("<FocusIn>", self.focused, add="+")
        root._strategy_shortcut_router = self
        self.register(root)

    def register(self, widget):
        try:
            tags = widget.bindtags()
            if self.tag not in tags:
                widget.bindtags((tags[0], self.tag, *tags[1:]))
        except (AttributeError, tk.TclError):
            pass

    def register_tree(self, widget):
        self.register(widget)
        for child in widget.winfo_children():
            self.register_tree(child)

    def focused(self, event):
        self.register(event.widget)

    def _space_on_end_button(self, event):
        game = self.session()
        if game is None:
            return False
        key = getattr(event, "keysym", "").lower()
        space = key == "space" or (self.root.tk.call("tk", "windowingsystem") == "win32"
                                    and getattr(event, "keycode", None) == 32)
        if not space:
            return False
        try:
            return event.widget is game.end_turn_btn or self.root.focus_get() is game.end_turn_btn
        except (tk.TclError, KeyError):
            return False

    def keyrelease(self, event):
        if self._space_on_end_button(event):
            return "break"

    def keypress(self, event):
        if self._space_on_end_button(event):
            return "break"
        game = self.session()
        key = getattr(event, "keysym", "").lower()
        state = getattr(event, "state", 0)
        control = bool(state & 0x4) and not bool(state & (0x1 | 0x8 | 0x20000))
        if self.root.tk.call("tk", "windowingsystem") == "win32":
            code = getattr(event, "keycode", None)
            if control:
                key = {83: "s", 79: "o", 90: "z", 13: "return"}.get(code, key)
            elif not state & (0x4 | 0x1 | 0x8 | 0x20000):
                key = {49: "1", 50: "2", 51: "3"}.get(code, key)
        if key == "f11":
            if game is not None:
                game.toggle_fullscreen()
            elif self.application is not None:
                self.application.toggle_fullscreen()
            return "break"
        if key == "escape":
            try:
                top = event.widget.winfo_toplevel()
            except (AttributeError, tk.TclError):
                return "break"
            if top is not self.root:
                if self.application is not None and top is self.application._dialog:
                    self.application._close_dialog()
                elif game is not None and top is getattr(game.panels, "window", None):
                    top.withdraw()
                elif game is not None and top is getattr(game.stats_panel, "window", None):
                    game.stats_panel.close()
                else:
                    top.destroy()
                return "break"
            if game is not None:
                return game._on_escape(event)
            if self.application is not None:
                return self.application.on_escape(event)
            return "break"
        try:
            focus = self.root.focus_get()
            grabbed = self.root.grab_current() is not None
        except (tk.TclError, KeyError):
            focus, grabbed = event.widget, True
        editing = is_text_field(event.widget) or is_text_field(focus)
        blocked = editing or grabbed
        if control and key in {"s", "o", "z", "return", "kp_enter"}:
            if blocked:
                return None if editing and key == "z" else "break"
            if key == "s" and game is not None:
                if self.application is not None and game.paused:
                    self.application.save_session()
                else:
                    game.request_save()
            elif key == "o":
                if self.application is not None:
                    self.application.load_catalog()
                elif game is not None:
                    game.load_game()
            elif key == "z" and game is not None and callable(getattr(game, "undo_hire", None)):
                game.undo_hire()
            elif key in {"return", "kp_enter"} and game is not None:
                game.end_turn()
            return "break"
        if (not blocked and not state & (0x4 | 0x1 | 0x8 | 0x20000) and key in {"1", "2", "3"} and game is not None
                and getattr(game, "_building_context", False)):
            game.choose_building_key(key)
            return "break"
