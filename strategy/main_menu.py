"""Application shell. Opening the program does not create an unplayed world."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import persistence as saves
from .text_history import text_histories
from .shortcuts import ShortcutRouter


class GameApplication:
    def __init__(self, root, *, save_dir=None, records_path=None, maximize=True):
        self.root, self.session = root, None
        self.save_dir = Path(save_dir) if save_dir is not None else Path(__file__).resolve().parents[1] / "saves"
        self.records_path = records_path
        self._closed = False
        self._dialog = None
        self._worker = None
        self._load_service = None
        self._poll = None
        self._job_serial = 0
        self._fullscreen = False
        self._window_state, self._window_geometry = "normal", ""
        self.future_configuration = None
        self.future_display = {"speed": "normal", "sound": True}
        self.text_histories = text_histories(root)
        self.shortcuts = ShortcutRouter(root, lambda: self.session, self)
        root.title("Захват территорий")
        root.configure(bg="#1e1e2e")
        root.resizable(True, True)
        root.minsize(min(860, root.winfo_screenwidth()), min(560, root.winfo_screenheight()))
        root.geometry(f"{int(root.winfo_screenwidth() * .92)}x{int(root.winfo_screenheight() * .88)}")
        if maximize:
            try:
                root.state("zoomed")
            except tk.TclError:
                try:
                    root.attributes("-zoomed", True)
                except tk.TclError:
                    pass
        self.frame = tk.Frame(root, bg="#11111b")
        self.frame.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self.frame, bg="#11111b")
        self.body.place(relx=.5, rely=.5, anchor=tk.CENTER, relwidth=.7)
        self.heading = tk.Label(self.body, bg="#11111b", fg="#cdd6f4",
                                font=("Segoe UI", 24, "bold"))
        self.heading.pack(pady=(0, 20))
        self.actions = tk.Frame(self.body, bg="#11111b")
        self.actions.pack()
        self.status = tk.StringVar(root)
        self._io_outcome_status = tk.StringVar(root)
        tk.Label(self.body, textvariable=self._io_outcome_status, bg="#11111b", fg="#a6adc8",
                 wraplength=680, font=("Segoe UI", 9)).pack(pady=4)
        tk.Label(self.body, textvariable=self.status, bg="#11111b", fg="#f9e2af",
                 justify=tk.CENTER, wraplength=680, font=("Segoe UI", 10)).pack(pady=18)
        tk.Label(self.body, text="Пошаговая стратегия\nF11 — полный экран • Esc — назад / пауза",
                 bg="#11111b", fg="#a6adc8", font=("Segoe UI", 10)).pack(pady=(8, 0))
        self.menu = tk.Menu(root, tearoff=False)
        self.menu.add_command(label="Главное меню", command=self.show_main)
        self.menu.add_command(label="Управление", command=self.show_controls)
        self.menu.add_command(label="F11", command=self.toggle_fullscreen)
        root.bind("<F11>", self.toggle_fullscreen)
        root.bind("<Escape>", self.on_escape)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.show_main()

    def _buttons(self, entries):
        for child in self.actions.winfo_children():
            child.destroy()
        self.buttons = {}
        for key, title, command, enabled in entries:
            button = ttk.Button(self.actions, text=title, command=command, width=34,
                                 state=tk.NORMAL if enabled else tk.DISABLED)
            button.pack(fill=tk.X, pady=4)
            self.buttons[key] = button

    def _show(self, title):
        self.status.set("")
        self._io_outcome_status.set("")
        self.heading.config(text=title)
        self.root.configure(menu=self.menu)
        self.frame.place(x=0, y=0, relwidth=1, relheight=1)
        self.frame.lift()

    def _save_exists(self):
        return any((self.save_dir / f"autosave-{index}.json").is_file() for index in range(3))

    def show_main(self):
        self._cancel_background()
        if self.session is not None:
            self.session.pause_session(mode="menu")
        self._show("Захват территорий")
        self._buttons([
            ("continue", "Продолжить", self.continue_game, self.session is not None or self._save_exists()),
            ("new", "Новая партия", self.new_game, True),
            ("load", "Загрузить…", self.load_catalog, True),
            ("tutorial", "Обучение", self.tutorials, True),
            ("settings", "Настройки", self.show_settings, True),
            ("controls", "Управление", self.show_controls, True),
            ("exit", "Выход", self.close, True),
        ])

    def show_pause(self):
        self._cancel_background()
        if self.session is None:
            return self.show_main()
        self.session.pause_session()
        self._show("Пауза")
        self._buttons([
            ("resume", "Продолжить игру", self.resume, True),
            ("save", "Сохранить…", self.save_session, True),
            ("network", "Снабжение фронта…", lambda: self.session.panels.show_network(),
             self.session.state.settings.rules_version >= 2 and not self.session.handoff_active),
            ("load", "Загрузить…", self.load_catalog, True),
            ("settings", "Настройки", self.show_settings, True),
            ("main", "Главное меню", self.show_main, True),
            ("exit", "Выход", self.close, True),
        ])

    def resume(self):
        self._cancel_background()
        if self.session is None:
            return self.continue_game()
        self.frame.place_forget()
        self.root.configure(menu=self.session._root_menu)
        self.session.resume_session()

    def save_session(self, path=None):
        if self.session is None:
            return False
        self.status.set("Сохранение состояния между действиями…")
        self.root.update_idletasks()
        result = self.session.request_save(path)
        self.status.set(self.session.save_status.get())
        return result

    def continue_game(self):
        if self.session is not None:
            return self.resume() if self.session.paused else True
        return self.continue_saved_game()

    def continue_saved_game(self):
        """The in-game Continue command reloads the autosave, unlike Resume."""
        if self.session is not None:
            self.session.pause_session()
        manager = saves.AutoSaveManager(self.save_dir, slots=3)
        def loaded(candidate):
            if candidate is None:
                self.status.set("Нет исправных автосохранений. Создайте новую партию или выберите файл.")
                return
            fallback = bool(manager.skipped_paths)
            self.install_candidate(candidate)
            self.status.set("Повреждённое последнее сохранение пропущено; выбрано предыдущее."
                            if fallback else "Партия загружена.")
        def operation():
            from .io_loading import prepare_candidate
            candidate = manager.load_latest()
            return prepare_candidate(candidate) if candidate is not None else None
        self._background(operation, loaded)

    def _background(self, operation, done, *, on_error=None, cancellable=False):
        from .io_loading import LoadCoordinator
        self._cancel_background()
        serial = self._job_serial
        if self._load_service is None:
            self._load_service = LoadCoordinator(self.root)
        self.status.set("Проверка сохранения… Текущая партия остаётся на паузе.")
        def complete(value):
            if not self._closed and serial == self._job_serial:
                done(value)
        def failed(error):
            if not self._closed and serial == self._job_serial:
                self.status.set(f"Операция отменена: {error}")
                if on_error is not None:
                    on_error(error)
        return self._load_service.submit(lambda cancelled: operation(cancelled) if cancellable else operation(), complete, failed)

    def _cancel_background(self):
        self._job_serial += 1
        if self._load_service is not None:
            self._load_service.cancel()
        if self._poll is not None:
            self.root.after_cancel(self._poll)
            self._poll = None

    def install_candidate(self, loaded, *, source="load"):
        self._cancel_background()
        if self.session is None:
            from .ui import StrategyGame
            try:
                StrategyGame.validate_loaded_presentation(loaded, self.root.winfo_width(),
                                                          self.root.winfo_height(), presentation_mode="paused")
                StrategyGame.prepare_loaded_candidate(loaded)
            except (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError) as error:
                self.status.set(f"Загрузка отменена: {error}")
                return False
            self.session = StrategyGame(self.root, prompt_new_game=False, maximize=False,
                                        save_dir=self.save_dir, records_path=self.records_path,
                                        initial_state=loaded.state, initial_presentation=loaded.presentation,
                                        application=self, manage_window=False,
                                        require_ready=source == "load", initial_mode="paused")
            self.session._fullscreen = self._fullscreen
            self.session._window_state, self.session._window_geometry = self._window_state, self._window_geometry
        elif not self.session._install_loaded(loaded, require_ready=source == "load", presentation_mode="paused"):
            self.status.set(self.session.save_status.get())
            return False
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.session.pause_session()
        self.show_pause()
        self.status.set("Партия готова. Нажмите «Продолжить игру».")
        if source == "new":
            self.resume()
        return True

    def new_game(self):
        self._cancel_background()
        if self.session is not None:
            if not self.frame.winfo_ismapped():
                self.show_pause()
            else:
                self.session.pause_session()
        from .new_game import NewGameDialog
        return NewGameDialog(self)

    def load_path(self, path):
        from .io_loading import prepare_candidate
        if self.session is not None:
            self.session.pause_session()
        self._background(lambda cancelled: prepare_candidate(saves.load_game(path, cancelled=cancelled.is_set), cancelled),
                         self.install_candidate, cancellable=True)

    def load_catalog(self):
        if self.session is not None:
            if not self.frame.winfo_ismapped():
                self.show_pause()
            else:
                self.session.pause_session()
        dialog = self._dialog_window("Загрузка сохранения")
        if dialog is None:
            return
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text="Сохранения проверяются перед заменой текущей партии.").pack(anchor="w")
        columns = ("date", "map", "sides", "turn")
        tree = ttk.Treeview(body, columns=columns, show="tree headings", height=10)
        tree.heading("#0", text="Файл")
        for name, title in zip(columns, ("Дата", "Карта", "Стороны", "Ход")):
            tree.heading(name, text=title)
            tree.column(name, width=110, stretch=True)
        tree.pack(fill=tk.BOTH, expand=True, pady=12)
        paths = {}
        record_path = Path(self.records_path) if self.records_path is not None else self.save_dir / "records.json"
        candidates = [path for path in self.save_dir.glob("*.json") if path.resolve() != record_path.resolve()]
        for index, path in enumerate(sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)):
            key = str(index)
            paths[key] = path
            tree.insert("", tk.END, iid=key, text=path.name,
                        values=(datetime.fromtimestamp(path.stat().st_mtime).strftime("%d.%m %H:%M"),
                                "проверка…", "", ""))
        def choose(path):
            if path:
                self._close_dialog()
                self.load_path(path)
        row = ttk.Frame(body)
        row.pack(fill=tk.X)
        ttk.Button(row, text="Открыть файл…", command=lambda: choose(filedialog.askopenfilename(
            parent=dialog, filetypes=(("Сохранения JSON", "*.json"),), initialdir=str(self.save_dir)))).pack(side=tk.LEFT)
        ttk.Button(row, text="Загрузить", command=lambda: choose(paths.get(tree.focus()))).pack(side=tk.RIGHT)
        ttk.Button(row, text="Назад", command=self._close_dialog).pack(side=tk.RIGHT, padx=8)
        tree.bind("<Double-1>", lambda _e: choose(paths.get(tree.focus())))
        def summaries(cancelled):
            from concurrent.futures import CancelledError
            rows = []
            for key, path in paths.items():
                if cancelled.is_set():
                    raise CancelledError()
                try:
                    metadata = saves.save_metadata(path)
                    rows.append((key, f"{metadata['map_size']}×{metadata['map_size']}",
                                 f"{metadata['human_count']} чел. / {metadata['bot_count']} ИИ",
                                 metadata['turn_number']))
                except (saves.SaveError, OSError):
                    rows.append((key, "повреждено", "", ""))
            return rows
        def fill(rows):
            if not dialog.winfo_exists():
                return
            for key, size, sides, turn in rows:
                old = tree.item(key, "values")
                tree.item(key, values=(old[0], size, sides, turn))
            self.status.set("")
        if paths:
            self._background(summaries, fill, cancellable=True)

    def _dialog_window(self, title):
        if self._dialog is not None and self._dialog.winfo_exists():
            self._dialog.lift()
            return None
        dialog = self._dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.geometry("820x540")
        dialog.minsize(620, 420)
        dialog.protocol("WM_DELETE_WINDOW", self._close_dialog)
        dialog.bind("<Escape>", lambda _e: self._close_dialog())
        dialog.update_idletasks()
        dialog.grab_set()
        return dialog

    def _close_dialog(self):
        if self._dialog is not None:
            self._cancel_background()
            self._dialog.grab_release()
            self._dialog.destroy()
            self._dialog = None
        return "break"

    def tutorials(self):
        self._cancel_background()
        if self.session is not None:
            if not self.frame.winfo_ismapped():
                self.show_pause()
            else:
                self.session.pause_session()
        from .scenarios import scenario_catalog, build_scenario
        dialog = self._dialog_window("Обучение")
        if dialog is None:
            return
        body = ttk.Frame(dialog, padding=24)
        body.pack(fill=tk.BOTH, expand=True)
        for lesson in scenario_catalog():
            box = ttk.LabelFrame(body, text=lesson["title"], padding=12)
            box.pack(fill=tk.X, pady=6)
            ttk.Label(box, text=lesson["goal"], wraplength=650).pack(anchor="w")
            def start(identifier=lesson["id"]):
                candidate = build_scenario(identifier)
                self._close_dialog()
                self.install_candidate(saves.LoadedGame(candidate, {}), source="new")
            ttk.Button(box, text="Начать урок", command=start).pack(anchor="e")
        ttk.Button(body, text="Назад", command=self._close_dialog).pack(anchor="e", pady=12)

    def show_settings(self):
        dialog = self._dialog_window("Настройки отображения")
        if dialog is None:
            return
        body = ttk.Frame(dialog, padding=24)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text="Настройки правил новой партии находятся во вкладке «Правила».\n"
                  "Отображение не меняет цены, доходы и решения ИИ.").pack(anchor="w", pady=12)
        speed = tk.StringVar(dialog, self.future_display["speed"])
        sound = tk.BooleanVar(dialog, self.future_display["sound"])
        for value, title in (("normal", "Обычная скорость"), ("accelerated", "Ускоренная"), ("fast", "Быстрая")):
            ttk.Radiobutton(body, text=title, variable=speed, value=value).pack(anchor="w", pady=4)
        ttk.Checkbutton(body, text="Звуки", variable=sound).pack(anchor="w", pady=12)
        def apply():
            self.future_display = {"speed": speed.get(), "sound": sound.get()}
            if self.session is not None:
                self.session.set_display_options(**self.future_display)
            self._close_dialog()
        ttk.Button(body, text="Применить", command=apply).pack(side=tk.RIGHT, pady=20)
        ttk.Button(body, text="Назад", command=self._close_dialog).pack(side=tk.RIGHT, padx=12)

    def show_controls(self):
        dialog = self._dialog_window("Управление")
        if dialog is None:
            return
        text = ("WASD / стрелки — камера (на Windows поддержаны физические WASD в русской раскладке).\n"
                "СКМ + движение или Пробел + ЛКМ — перемещение карты.\nКолесо — масштаб под курсором.\n"
                "ЛКМ — выбор, захват, наём; атака после прогноза и подтверждения.\n"
                "Ctrl + ЛКМ — несколько армий; ПКМ — переброска / фиксированный маршрут.\n"
                "Ctrl+Enter или кнопка — завершить ход. Пробел сам по себе никогда не завершает ход.\n"
                "Ctrl+S — сохранить; Ctrl+O — загрузить; Ctrl+Z — отменить последний неиспользованный наём.\n"
                "В полях Ctrl+Z отменяет ввод текста, игровые сочетания не выполняются.\n"
                "F11 — только переключить полный экран. Esc сначала закрывает диалог, затем отменяет\n"
                "режим атаки/выстрела/строительства/маршрута. Обычный Esc открывает паузу и выходит\n"
                "из полного экрана; Esc в паузе продолжает игру. Экран «Готов» остаётся закрытым.\n"
                "В режиме строительства: 1 — форт, 2 — казарма, 3 — рынок; подсказка видна на поле.\n"
                "На паузе очередь и маршруты сохраняются; продолжение не начисляет доход повторно.\n"
                "При передаче устройства сначала нажмите «Готов»: меню не открывает чужую карту.")
        ttk.Label(dialog, text=text, wraplength=740, justify=tk.LEFT, padding=24).pack(fill=tk.BOTH, expand=True)
        ttk.Button(dialog, text="Закрыть", command=self._close_dialog).pack(pady=16)

    def toggle_fullscreen(self, _event=None):
        if self.session is not None:
            return self.session.toggle_fullscreen()
        if self._fullscreen:
            self.root.attributes("-fullscreen", False)
            if self._window_geometry:
                self.root.geometry(self._window_geometry)
            if self._window_state == "zoomed":
                self.root.state("zoomed")
            self._fullscreen = False
        else:
            self._window_state, self._window_geometry = self.root.state(), self.root.geometry()
            try:
                self.root.attributes("-fullscreen", True)
                self._fullscreen = True
            except tk.TclError:
                self.status.set("Этот оконный менеджер не поддерживает полный экран.")
        return "break"

    def on_escape(self, _event=None):
        if self._dialog is not None:
            return self._close_dialog()
        if self.session is not None and self.session._fullscreen:
            return self.session.exit_fullscreen()
        if self._fullscreen and self.session is None:
            return self.toggle_fullscreen()
        if self.session is not None and not self.frame.winfo_ismapped():
            self.show_pause()
        elif self.session is not None and self.heading.cget("text") == "Пауза":
            self.resume()
        return "break"

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._cancel_background()
        if self._load_service is not None:
            self._load_service.close()
        self._close_dialog()
        if self.session is not None:
            self.session.close()
        else:
            self.root.destroy()
