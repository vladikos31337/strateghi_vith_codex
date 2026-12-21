"""Рабочие панели инспектора, экономики, владений и уведомлений."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .reports import ReportCache, forecast_attack, forecast_shot, inspector_report
from .rules import Action
from .intel import view_for
from .statistics import history_for, current_stats, ended_results
from .records import RecordManager, RecordError
from .rendering import BUILDING_NAMES

UNIT_NAMES = {"infantry": "Пехота", "cavalry": "Конница", "archer": "Лучники", "artillery": "Полевая артиллерия"}


def upkeep_cost_text(quote):
    if quote["demobilize"]:
        return f"нужно {quote['cost']}; после сокращения к оплате {quote['final_cost']}"
    return f"к оплате {quote['final_cost']}"


def unit_name_to_key(value):
    return next((kind for kind, title in UNIT_NAMES.items() if title == value), value)


def army_description(groups):
    """Describe permitted compact groups, without exposing physical IDs."""
    lines = []
    for kind, title in UNIT_NAMES.items():
        cohorts = [group for group in groups if group["type"] == kind]
        if not cohorts:
            continue
        total = sum(group["count"] for group in cohorts)
        xp = {}
        for group in cohorts:
            xp[group["xp"]] = xp.get(group["xp"], 0) + group["count"]
        experience = ", ".join(f"{count} × {'ветеран' if level >= 3 else 'опыт ' + str(level)}"
                               for level, count in sorted(xp.items()))
        ready = ""
        if kind in {"archer", "artillery"}:
            ready = f"; готово к выстрелу {sum(group['count'] for group in cohorts if not group['shot_used'])}"
        elif kind == "cavalry":
            ready = f"; готово к натиску {sum(group['count'] for group in cohorts if not group['charge_used'])}"
        lines.append(f"{title}: {total} ({experience}){ready}.")
    return "\n".join(lines)


def _position(cell):
    return "автоматически" if cell is None else f"({cell[0] + 1}, {cell[1] + 1})"


class PanelController:
    PAGE_SIZE = 200

    def __init__(self, app):
        self.app = app
        self.window = None
        self.cell = None
        self.cache = ReportCache()
        self.amount_mode = tk.StringVar(app.root, value="all")
        self.amount_value = tk.StringVar(app.root, value="1")
        self.recruit_type = tk.StringVar(app.root, value="Пехота")
        self.composition_mode = tk.BooleanVar(app.root, value=False)
        self.composition_values = {kind: tk.StringVar(app.root, value="0") for kind in UNIT_NAMES}
        self.army_text = tk.StringVar(app.root)
        self.inspector_text = tk.StringVar(app.root)
        self.forecast_text = tk.StringVar(app.root)
        self.source_text = tk.StringVar(app.root)
        self.economy_text = tk.StringVar(app.root)
        self.owned_text = tk.StringVar(app.root)
        self.feedback = tk.StringVar(app.root)
        self.network_text = tk.StringVar(app.root)
        self.network_source_text = tk.StringVar(app.root, value="Источник не выбран")
        self.network_target_row = tk.StringVar(app.root, value="1")
        self.network_target_col = tk.StringVar(app.root, value="1")
        self.network_enabled = tk.BooleanVar(app.root, value=True)
        self.network_reserve = {kind: tk.StringVar(app.root, value="0") for kind in UNIT_NAMES}
        self._network_source, self._network_rows, self._network_page = None, (), 0
        self.owned_kind = tk.StringVar(app.root, value="Все владения")
        self._sort, self._reverse, self._page = "cell", False, 0
        self._rows, self._notices = (), ()
        self.refresh_count = 0
        self.amount_mode.trace_add("write", self._amount_changed)
        self.amount_value.trace_add("write", self._amount_changed)
        for variable in (self.recruit_type, self.composition_mode, *self.composition_values.values()):
            variable.trace_add("write", self._amount_changed)

    @property
    def viewer(self):
        # Наблюдатель остаётся человеком во время ходов ботов.
        # Текущий actor определяет очередь, а не доступ к чужим деньгам.
        return self.app.viewer_id

    def requested_amount(self):
        if self.composition_mode.get():
            composition = self.requested_composition()
            if composition is not None:
                return sum(composition.values())
        mode = self.amount_mode.get()
        if mode == "all":
            return None
        if mode == "one":
            return 1
        value = self.amount_value.get().strip()
        try:
            count = int(value) if value.isdecimal() else 0
        except ValueError:
            count = 0
        if mode != "part" or count < 1:
            raise ValueError("Укажите положительное целое число отрядов.")
        return count

    def requested_composition(self):
        if not self.composition_mode.get() or self.app.state.settings.rules_version < 2:
            return None
        counts = {}
        for kind, variable in self.composition_values.items():
            value = variable.get().strip()
            if not value.isdecimal():
                raise ValueError("Укажите целое неотрицательное число воинов каждого типа.")
            number = int(value)
            if number:
                counts[kind] = number
        if not counts:
            raise ValueError("Выберите хотя бы одного воина в составе.")
        return counts

    def requested_unit_type(self):
        if self.app.state.settings.rules_version < 2:
            return "infantry"
        return unit_name_to_key(self.recruit_type.get())

    def reset_context(self):
        self.cell = None
        self.cache = ReportCache()
        self._rows, self._notices, self._page = (), (), 0
        for variable in (self.inspector_text, self.forecast_text, self.source_text,
                         self.economy_text, self.owned_text, self.feedback, self.army_text, self.network_text):
            variable.set("")
        for variable in getattr(self, "reasons", {}).values():
            variable.set("")
        for button in getattr(self, "buttons", {}).values():
            button.state(["disabled"])
        for name in ("owned_tree", "notice_tree", "network_tree"):
            tree = getattr(self, name, None)
            if tree is not None:
                tree.delete(*tree.get_children())
        self.amount_mode.set("all")
        self.amount_value.set("1")
        self.recruit_type.set("Пехота")
        self.composition_mode.set(False)
        for variable in self.composition_values.values():
            variable.set("0")
        self._network_source, self._network_rows, self._network_page = None, (), 0
        self.network_source_text.set("Источник не выбран")
        self.network_target_row.set("1"); self.network_target_col.set("1")
        self.network_enabled.set(True)
        for variable in self.network_reserve.values():
            variable.set("0")
        manager = getattr(self.app, "text_histories", None)
        if manager is not None:
            manager.clear(self.window) if self.window is not None else None

    def _ensure_window(self):
        if self.window is not None and self.window.winfo_exists():
            return
        self.window = tk.Toplevel(self.app.root)
        self.window.title("Территории и приказы")
        self.window.geometry("790x640")
        self.window.minsize(630, 460)
        self.window.transient(self.app.root)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        self.notebook = ttk.Notebook(self.window)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        self.tabs = {}
        for key, title in (("inspector", "Клетка и приказы"), ("economy", "Экономика"),
                           ("owned", "Владения"), ("notifications", "Уведомления"),
                           ("network", "Снабжение фронта")):
            frame = ttk.Frame(self.notebook, padding=10)
            self.tabs[key] = frame
            self.notebook.add(frame, text=title)
        self._build_inspector()
        ttk.Label(self.tabs["economy"], textvariable=self.economy_text, justify=tk.LEFT,
                  font=("Segoe UI", 11), wraplength=690).pack(anchor="nw")
        self._build_owned()
        self._build_notifications()
        self._build_network()
        ttk.Label(self.window, textvariable=self.feedback, wraplength=740).pack(fill=tk.X, padx=12, pady=(0, 8))
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self._render_current())
        manager = getattr(self.app, "text_histories", None)
        if manager is not None:
            manager.register_tree(self.window)
        router = getattr(self.app.root, "_strategy_shortcut_router", None)
        if router is not None:
            router.register_tree(self.window)

    def _build_inspector(self):
        outer = self.tabs["inspector"]
        canvas = self.inspector_canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        frame = ttk.Frame(canvas, padding=(0, 0, 8, 8))
        item = canvas.create_window(0, 0, anchor=tk.NW, window=frame)
        frame.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        ttk.Label(frame, textvariable=self.inspector_text, justify=tk.LEFT,
                  font=("Segoe UI", 10), wraplength=700).pack(anchor="w")
        self.army_label = ttk.Label(frame, textvariable=self.army_text, justify=tk.LEFT, wraplength=700)
        self.army_label.pack(anchor="w", pady=5)
        source = ttk.Frame(frame)
        self._source_frame = source
        source.pack(fill=tk.X, pady=6)
        ttk.Label(source, textvariable=self.source_text).pack(side=tk.LEFT)
        self.source_button = ttk.Button(source, text="Сделать источником", command=self._choose_source)
        self.source_button.pack(side=tk.RIGHT)
        self.shot_mode_button = ttk.Button(source, text="Выбрать цель выстрела…", command=self._begin_shot)
        self.shot_mode_button.pack(side=tk.RIGHT, padx=6)
        self.recruit_frame = ttk.Frame(frame)
        self.recruit_frame.pack(fill=tk.X, pady=4)
        ttk.Label(self.recruit_frame, text="Нанять тип:").pack(side=tk.LEFT)
        self.recruit_combo = ttk.Combobox(self.recruit_frame, textvariable=self.recruit_type,
                                         values=tuple(UNIT_NAMES.values()), state="readonly", width=25)
        self.recruit_combo.pack(side=tk.LEFT, padx=8)
        ttk.Label(self.recruit_frame, text="Кроме пехоты нужна казарма.").pack(side=tk.LEFT)
        amount = ttk.LabelFrame(frame, text="Количество воинов", padding=5)
        self._amount_frame = amount
        amount.pack(fill=tk.X, pady=4)
        self._amount_radios = []
        for label, value in (("Все доступные", "all"), ("Один", "one"), ("Часть", "part")):
            radio = ttk.Radiobutton(amount, text=label, variable=self.amount_mode, value=value)
            radio.pack(side=tk.LEFT, padx=5)
            self._amount_radios.append(radio)
        self.amount_entry = ttk.Entry(amount, textvariable=self.amount_value, width=8)
        self.amount_entry.pack(side=tk.LEFT, padx=4)
        self.composition_frame = ttk.LabelFrame(frame, text="Точный состав для приказа", padding=5)
        self.composition_frame.pack(fill=tk.X, pady=4)
        ttk.Checkbutton(self.composition_frame, text="Выбирать по типам вместо общего количества",
                        variable=self.composition_mode).grid(row=0, column=0, columnspan=4, sticky="w")
        self.composition_entries = {}
        for index, (kind, title) in enumerate(UNIT_NAMES.items()):
            row, col = 1 + index // 2, (index % 2) * 2
            ttk.Label(self.composition_frame, text=title).grid(row=row, column=col, sticky="w", padx=5)
            entry = ttk.Entry(self.composition_frame, textvariable=self.composition_values[kind], width=8)
            entry.grid(row=row, column=col + 1, sticky="w", padx=5, pady=2)
            self.composition_entries[kind] = entry
        ttk.Label(self.composition_frame, text="При движении/атаке остаётся один воин. При выстреле стрелки остаются на клетке.",
                  wraplength=660).grid(row=3, column=0, columnspan=4, sticky="w", pady=4)
        if getattr(self.app, "war_available", False):
            battle_mode = ttk.LabelFrame(frame, text="Перед атакой", padding=4)
            battle_mode.pack(fill=tk.X, pady=4)
            ttk.Radiobutton(battle_mode, text="Аннексия", variable=self.app._attack_mode_var,
                            value="annex").pack(side=tk.LEFT)
            ttk.Radiobutton(battle_mode, text="Грабёж", variable=self.app._attack_mode_var,
                            value="pillage").pack(side=tk.LEFT, padx=8)
            self.app._attack_mode_var.trace_add("write", self._amount_changed)
        actions = ttk.Frame(frame)
        actions.pack(fill=tk.X, pady=4)
        actions.columnconfigure(1, weight=1)
        self.buttons, self.reasons, self.reason_labels = {}, {}, {}
        for index, (kind, title) in enumerate((
                ("capture", "Захватить"), ("recruit", "Нанять пехоту +1"),
                ("move", "Перебросить / маршрут"), ("attack", "Атаковать…"),
                ("build_tower", "Построить башню"), ("spy", "Разведать область"),
                ("build_fort", "Построить форт"), ("build_barracks", "Построить казарму"),
                ("build_market", "Построить рынок"), ("shoot", "Выстрел…"),
                ("undo_recruit", "Отменить последний наём · Ctrl+Z"))):
            button = ttk.Button(actions, text=title, command=lambda key=kind: self._act(key))
            button.grid(row=index, column=0, sticky="ew", padx=(0, 10), pady=2)
            reason = tk.StringVar(self.app.root)
            label = ttk.Label(actions, textvariable=reason, wraplength=440)
            label.grid(row=index, column=1, sticky="w")
            self.buttons[kind], self.reasons[kind] = button, reason
            self.reason_labels[kind] = label
        forecast = ttk.LabelFrame(frame, text="Прогноз до подтверждения", padding=8)
        forecast.pack(fill=tk.X, pady=6)
        ttk.Label(forecast, textvariable=self.forecast_text, justify=tk.LEFT, wraplength=700).pack(anchor="w")
        rally = ttk.Frame(frame)
        rally.pack(fill=tk.X, pady=4)
        self.rally_button = ttk.Button(rally, text="Точка сбора для этой клетки", command=self._choose_rally)
        self.rally_button.pack(side=tk.LEFT, padx=(0, 8))
        self.cancel_rally_button = ttk.Button(rally, text="Убрать точку сбора", command=self._cancel_rally)
        self.cancel_rally_button.pack(side=tk.LEFT)
        self.network_button = ttk.Button(rally, text="Постоянный маршрут…", command=lambda: self.show_network(self.cell))
        self.network_button.pack(side=tk.LEFT, padx=8)
        self.build_mode_button = ttk.Button(frame, text="Постройки: 1 — форт, 2 — казарма, 3 — рынок",
                                           command=self._begin_build)
        self.build_mode_button.pack(anchor="w", pady=5)
        tag = self._inspector_scroll_tag = f"InspectorScroll{self.window}"
        def scroll(event):
            delta, number = getattr(event, "delta", 0), getattr(event, "num", None)
            direction = (-1 if delta > 0 else 1) if delta else (-1 if number == 4 else 1)
            canvas.yview_scroll(direction * 3, "units")
            return "break"
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.window.bind_class(tag, sequence, scroll)
        def bind_scroll(widget):
            widget.bindtags((tag, *widget.bindtags()))
            for child in widget.winfo_children():
                bind_scroll(child)
        bind_scroll(canvas)

    def _build_owned(self):
        frame = self.tabs["owned"]
        controls = ttk.Frame(frame)
        controls.pack(fill=tk.X)
        combo = ttk.Combobox(controls, textvariable=self.owned_kind, state="readonly",
                             values=("Все владения", "Шахты", "Армии >1", "Башни"), width=22)
        combo.pack(side=tk.LEFT)
        combo.bind("<<ComboboxSelected>>", lambda _e: self._filter_owned())
        ttk.Button(controls, text="←", command=lambda: self._change_page(-1)).pack(side=tk.RIGHT)
        ttk.Button(controls, text="→", command=lambda: self._change_page(1)).pack(side=tk.RIGHT)
        ttk.Label(frame, textvariable=self.owned_text, wraplength=700).pack(anchor="w", pady=6)
        self.owned_tree = ttk.Treeview(frame, columns=("cell", "terrain", "power", "income", "tower"),
                                       show="headings", selectmode="browse", height=14)
        for key, title, width in (("cell", "Клетка", 100), ("terrain", "Местность", 120),
                                   ("power", "Пехота", 90), ("income", "Доход", 90),
                                   ("tower", "Башня", 90)):
            self.owned_tree.heading(key, text=title, command=lambda col=key: self._sort_owned(col))
            self.owned_tree.column(key, width=width, stretch=True)
        self.owned_tree.pack(fill=tk.BOTH, expand=True)
        self.owned_tree.bind("<Double-1>", lambda _e: self._focus_owned())
        buttons = ttk.Frame(frame)
        buttons.pack(fill=tk.X, pady=6)
        ttk.Button(buttons, text="Показать на карте", command=self._focus_owned).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Открыть в инспекторе", command=self._inspect_owned).pack(side=tk.LEFT, padx=8)

    def _build_notifications(self):
        frame = self.tabs["notifications"]
        self.notice_tree = ttk.Treeview(frame, columns=("turn", "text", "cell"), show="headings",
                                        selectmode="browse", height=16)
        for key, title, width in (("turn", "Ход", 60), ("text", "Событие", 460), ("cell", "Место", 100)):
            self.notice_tree.heading(key, text=title)
            self.notice_tree.column(key, width=width)
        self.notice_tree.pack(fill=tk.BOTH, expand=True)
        self.notice_tree.bind("<Double-1>", lambda _e: self._focus_notice())
        ttk.Button(frame, text="Перейти к событию", command=self._focus_notice).pack(anchor="w", pady=6)

    def _build_network(self):
        outer = self.tabs["network"]
        footer = ttk.Frame(outer)
        footer.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        canvas = self.network_canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(fill=tk.BOTH, expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        frame = ttk.Frame(canvas, padding=(0, 0, 8, 4))
        item = canvas.create_window(0, 0, anchor=tk.NW, window=frame)
        frame.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        ttk.Label(frame, text="Бесплатные постоянные маршруты с резервом по типам. Изменения применятся при следующей "
                  "фазе своего хода; уже отправленный пакет — отдельный приказ.", wraplength=700).pack(anchor="w")
        ttk.Label(frame, textvariable=self.network_text, wraplength=700).pack(anchor="w", pady=4)
        self.network_tree = ttk.Treeview(frame, columns=("source", "target", "reserve", "enabled", "reason"),
                                          show="headings", height=7, selectmode="browse")
        for key, title, width in (("source", "Источник", 90), ("target", "Цель", 90),
                                   ("reserve", "Оставить", 180), ("enabled", "Вкл.", 50), ("reason", "Состояние", 240)):
            self.network_tree.heading(key, text=title)
            self.network_tree.column(key, width=width)
        self.network_tree.pack(fill=tk.BOTH, expand=True)
        self.network_tree.bind("<<TreeviewSelect>>", lambda _e: self._select_network())
        pager = ttk.Frame(frame); pager.pack(fill=tk.X, pady=4)
        ttk.Button(pager, text="←", command=lambda: self._network_paging(-1)).pack(side=tk.RIGHT)
        ttk.Button(pager, text="→", command=lambda: self._network_paging(1)).pack(side=tk.RIGHT)
        ttk.Button(pager, text="Источник из выбранной клетки", command=self._network_from_selection).pack(side=tk.LEFT)
        ttk.Label(frame, textvariable=self.network_source_text).pack(anchor="w")
        target = ttk.Frame(frame); target.pack(fill=tk.X, pady=4)
        ttk.Label(target, text="Цель: строка").pack(side=tk.LEFT)
        ttk.Entry(target, textvariable=self.network_target_row, width=6).pack(side=tk.LEFT, padx=5)
        ttk.Label(target, text="столбец").pack(side=tk.LEFT)
        ttk.Entry(target, textvariable=self.network_target_col, width=6).pack(side=tk.LEFT, padx=5)
        self.network_pick_button = ttk.Button(target, text="Выбрать на карте…", command=self._pick_network_target)
        self.network_pick_button.pack(side=tk.LEFT, padx=5)
        ttk.Checkbutton(target, text="Включён", variable=self.network_enabled).pack(side=tk.RIGHT)
        reserve = ttk.LabelFrame(frame, text="Оставить в источнике; дополнительно сохраняется минимум один воин", padding=4)
        reserve.pack(fill=tk.X, pady=5)
        for index, (kind, title) in enumerate(UNIT_NAMES.items()):
            row, col = index // 2, (index % 2) * 2
            ttk.Label(reserve, text=title).grid(row=row, column=col, sticky="w", padx=4)
            ttk.Entry(reserve, textvariable=self.network_reserve[kind], width=6).grid(row=row, column=col + 1, padx=5, pady=2)
        actions = ttk.Frame(footer); actions.pack(fill=tk.X, pady=5)
        self.network_save_button = ttk.Button(actions, text="Сохранить / изменить", command=self._save_network)
        self.network_save_button.pack(side=tk.LEFT)
        self.network_pause_button = ttk.Button(actions, text="Пауза / включить", command=self._pause_network)
        self.network_pause_button.pack(side=tk.LEFT, padx=6)
        self.network_delete_button = ttk.Button(actions, text="Удалить", command=self._delete_network)
        self.network_delete_button.pack(side=tk.LEFT)
        self.network_cancel_orders = ttk.Button(footer, text="Отменить все текущие приказы (без возврата войск)",
                                                 command=self._cancel_deliveries)
        self.network_cancel_orders.pack(anchor="w", pady=4)

    def _show(self, tab):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        if tab == "network" and self.app.state.settings.rules_version < 2:
            self.feedback.set("Постоянные маршруты отключены в классических правилах.")
            return
        self._ensure_window()
        self.notebook.select(self.tabs[tab])
        self.window.deiconify()
        self.window.lift()
        self._render_current()

    def show_inspector(self, cell=None):
        if cell is not None:
            self.select_cell(cell)
        elif self.cell is None:
            self.cell = self.app.selected
        self._show("inspector")

    def show_economy(self):
        self._show("economy")

    def show_owned(self):
        self._show("owned")

    def show_notifications(self):
        self._show("notifications")

    def refresh(self, result=None):
        self.refresh_count += 1
        if self.cell is not None and not self.app.state.board.in_bounds(self.cell):
            self.cell = None
        if self.window is not None and self.window.winfo_exists() and self.window.winfo_viewable():
            self._render_current()

    def select_cell(self, cell):
        self.cell = tuple(cell) if self.app.state.board.in_bounds(cell) else None
        if (self.window is not None and self.window.winfo_exists()
                and self.window.winfo_viewable() and self.notebook.select() == str(self.tabs["inspector"])):
            self._render_inspector()

    def _render_current(self):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        if self.window is None or not self.window.winfo_exists():
            return
        yellow = self.app.state.settings.rules_version >= 2
        self.notebook.tab(self.tabs["network"], state=tk.NORMAL if yellow else tk.DISABLED)
        if not yellow and self.notebook.select() == str(self.tabs["network"]):
            self.notebook.select(self.tabs["inspector"])
        selected = self.notebook.select()
        key = next((name for name, frame in self.tabs.items() if str(frame) == selected), "inspector")
        {"inspector": self._render_inspector, "economy": self._render_economy,
         "owned": self._render_owned, "notifications": self._render_notifications,
         "network": self._render_network}[key]()

    def _can_act(self):
        return (not getattr(self.app, "handoff_active", False)
                and not getattr(self.app, "paused", False) and not getattr(self.app, "saving_active", False)
                and self.viewer == self.app.actor and not getattr(self.app, "ai_busy", False)
                and self.app.state.current_faction.controller == "human"
                and not getattr(self.app, "game_over", False))

    def show_network(self, source=None):
        if source is not None:
            self._network_source = tuple(source)
            self.network_source_text.set(f"Источник: {_position(self._network_source)}")
        self._show("network")

    def _can_edit_network(self):
        return (not getattr(self.app, "handoff_active", False) and not getattr(self.app, "saving_active", False)
                and not getattr(self.app, "ai_busy", False) and not getattr(self.app, "game_over", False)
                and self.viewer == self.app.actor and self.app.state.current_faction.controller == "human"
                and self.app.state.settings.rules_version >= 2)

    def _render_network(self):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        rows = self.cache.logistics(self.app.state, self.viewer)
        self._network_rows = rows
        pages = max(1, (len(rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self._network_page = max(0, min(pages - 1, self._network_page))
        self.network_tree.delete(*self.network_tree.get_children())
        first = self._network_page * self.PAGE_SIZE
        for index, row in enumerate(rows[first:first + self.PAGE_SIZE], first):
            reserve = ", ".join(f"{UNIT_NAMES[kind]} {count}" for kind, count in row["reserve"].items() if count) or "Только гарнизон"
            self.network_tree.insert("", tk.END, iid=str(index), values=(
                _position(row["source"]), _position(row["target"]), reserve,
                "Да" if row["enabled"] else "Пауза", row["reason"] or "Следующая фаза своего хода"))
        self.network_text.set(f"Ваших маршрутов: {len(rows)} · страница {self._network_page + 1}/{pages}.")
        can_edit = self._can_edit_network()
        for button in (self.network_save_button, self.network_pause_button, self.network_delete_button,
                       self.network_pick_button, self.network_cancel_orders):
            button.state(["!disabled"] if can_edit else ["disabled"])

    def _network_paging(self, delta):
        self._network_page += delta
        self._render_network()

    def _select_network(self):
        selected = self.network_tree.selection()
        if not selected:
            return
        index = int(selected[0])
        if index >= len(self._network_rows):
            return
        row = self._network_rows[index]
        self._network_source = tuple(row["source"])
        self.network_source_text.set(f"Источник: {_position(self._network_source)}")
        self.network_target_row.set(str(row["target"][0] + 1))
        self.network_target_col.set(str(row["target"][1] + 1))
        self.network_enabled.set(row["enabled"])
        for kind, variable in self.network_reserve.items():
            variable.set(str(row["reserve"].get(kind, 0)))

    def _network_from_selection(self):
        cell = self.app.selected or self.cell
        if cell is None:
            self.feedback.set("Выберите свою клетку на карте или строку существующего маршрута.")
            return
        self._network_source = tuple(cell)
        self.network_source_text.set(f"Источник: {_position(self._network_source)}")

    def _network_reserve_values(self):
        reserve = {}
        for kind, variable in self.network_reserve.items():
            value = variable.get().strip()
            if not value.isdecimal():
                raise ValueError("Резерв каждого типа должен быть целым неотрицательным числом.")
            reserve[kind] = int(value)
        return reserve

    def _save_network(self):
        if not self._can_edit_network() or self._network_source is None:
            return
        try:
            target = int(self.network_target_row.get()) - 1, int(self.network_target_col.get()) - 1
            reserve = self._network_reserve_values()
        except ValueError as error:
            self.feedback.set(str(error))
            return
        result = self.app.apply_logistics_action(Action("set_logistics", self.viewer,
            source=self._network_source, target=target, options={"reserve": reserve, "enabled": self.network_enabled.get()}))
        self.feedback.set(result.reason)
        self._render_network()

    def _pause_network(self):
        if not self._can_edit_network() or self._network_source is None:
            return
        directive = self.app.state.logistics.get(self.viewer, {}).get(self._network_source)
        if directive is None:
            self.feedback.set("Сначала сохраните маршрут.")
            return
        result = self.app.apply_logistics_action(Action("pause_logistics", self.viewer,
            source=self._network_source, options={"paused": bool(directive["enabled"])}))
        self.feedback.set(result.reason)
        self._render_network()

    def _delete_network(self):
        if not self._can_edit_network() or self._network_source is None:
            return
        result = self.app.apply_logistics_action(Action("cancel_logistics", self.viewer, source=self._network_source))
        self.feedback.set(result.reason)
        self._render_network()

    def _pick_network_target(self):
        if self._network_source is None or not self._can_edit_network():
            return
        if getattr(self.app, "paused", False):
            self.feedback.set("На паузе задайте координаты цели в полях; для выбора на карте продолжите игру.")
            return
        try:
            reserve = self._network_reserve_values()
        except ValueError as error:
            self.feedback.set(str(error))
            return
        self.app.choose_logistics_target(self._network_source, reserve)
        self.window.withdraw()

    def _cancel_deliveries(self):
        if self._can_edit_network():
            self.app.cancel_orders()
            self.feedback.set("Текущие приказы отменены. Воины остаются там, куда уже дошли.")
            self._render_network()

    def _render_inspector(self):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        yellow = self.app.state.settings.rules_version >= 2
        self.notebook.tab(self.tabs["network"], state=tk.NORMAL if yellow else tk.DISABLED)
        for kind in ("build_fort", "build_barracks", "build_market", "shoot"):
            for widget in (self.buttons[kind], self.reason_labels[kind]):
                widget.grid() if yellow else widget.grid_remove()
        if yellow:
            self.army_label.pack(before=self._source_frame, anchor="w", pady=5)
            self.recruit_frame.pack(before=self._amount_frame, fill=tk.X, pady=4)
            self.composition_frame.pack(after=self._amount_frame, fill=tk.X, pady=4)
        else:
            for widget in (self.recruit_frame, self.composition_frame, self.army_label):
                widget.pack_forget()
        self.shot_mode_button.pack(side=tk.RIGHT, padx=6) if yellow else self.shot_mode_button.pack_forget()
        self.network_button.pack(side=tk.LEFT, padx=8) if yellow else self.network_button.pack_forget()
        self.build_mode_button.pack(anchor="w", pady=5) if yellow else self.build_mode_button.pack_forget()
        mixed = yellow and self.composition_mode.get()
        for radio in self._amount_radios:
            radio.state(["disabled"] if mixed else ["!disabled"])
        for entry in self.composition_entries.values():
            entry.configure(state=tk.NORMAL if mixed else tk.DISABLED)
        self.amount_entry.configure(state=tk.NORMAL if self.amount_mode.get() == "part" and not mixed else tk.DISABLED)
        if self.cell is None:
            self.inspector_text.set("Выберите клетку карты или строку в списке владений.")
            self.source_text.set("Источник не выбран")
            self.forecast_text.set("Для прогноза выберите вражескую клетку.")
            self.army_text.set("")
            self.shot_mode_button.state(["disabled"])
            for kind, button in self.buttons.items():
                button.state(["disabled"])
                self.reasons[kind].set("Клетка не выбрана.")
            for button in (self.source_button, self.rally_button, self.cancel_rally_button):
                button.state(["disabled"])
            self.build_mode_button.state(["disabled"])
            if self._can_act():
                undo = self.app.rules.forecast(self.app.state, Action("undo_recruit", self.viewer))
                self.buttons["undo_recruit"].state(["!disabled"] if undo.ok else ["disabled"])
                self.reasons["undo_recruit"].set(f"Возврат: {undo.refund}" if undo.ok else undo.reason)
            return
        invalid_amount = ""
        try:
            amount = self.requested_amount()
            composition = self.requested_composition()
        except ValueError as error:
            amount, composition, invalid_amount = None, None, str(error)
        report = inspector_report(self.app.state, self.viewer, self.cell,
                                  source=self.app.selected, amount=amount, rules=self.app.rules,
                                  recruit_type=self.requested_unit_type(), composition=composition)
        power = report.power if report.power is not None else "нет сведений"
        income = report.income if report.income is not None else "нет сведений"
        tower = "нет сведений" if report.tower is None else "есть" if report.tower else "нет"
        cfg = self.app.state.settings
        unit_title = UNIT_NAMES.get(report.unit_type, "Воины") if yellow else "Пехота"
        building = ("нет сведений" if report.tower is None else BUILDING_NAMES.get(report.building, "нет"))
        known_now = view_for(self.app.state, self.viewer).is_visible(self.cell)
        structure_title = "Здание" if known_now else "Здание (последние данные)"
        self.inspector_text.set(
            f"Клетка {_position(report.cell)}\nВладелец: {report.owner_name} | {report.terrain}\n"
            f"{unit_title}: {power} | Доход: {income}"
            + (f" (после захвата: {report.potential_income})"
               if report.owner_id is None and report.potential_income is not None else "")
            + (f" | {structure_title}: {building}\n" if yellow else f" | Башня: {tower}\n")
            + f"Обзор своих клеток: {cfg.base_vision_radius}; башни: {cfg.tower_radius}. "
            + f"Разведка: {cfg.spy_radius * 2 + 1}×{cfg.spy_radius * 2 + 1} до начала вашего следующего хода.")
        if yellow:
            if report.owned_by_viewer and cfg.supply_enabled:
                supplied = "есть путь от столицы" if report.supplied else "нет пути от столицы, доход 0"
                self.inspector_text.set(self.inspector_text.get() + f"\nСнабжение: {supplied}." +
                                        (" ★ Ваша текущая столица." if report.capital else ""))
            if report.income_reason:
                self.inspector_text.set(self.inspector_text.get() + "\n" + report.income_reason)
            if report.defense_percent:
                self.inspector_text.set(self.inspector_text.get() +
                                        f"\nЗащита: +{report.defense_percent:g}% (" + "; ".join(report.defense_notes) + ").")
            if report.building == "market":
                self.inspector_text.set(self.inspector_text.get() +
                                        "\nСнабжаемый рынок удваивает базовый доход своей и четырёх соседних своих "
                                        "снабжаемых клеток без грабежа. Перекрытия не складываются; монеты — при следующем доходе.")
            market = report.actions.get("build_market")
            income_preview = getattr(market, "income_preview", None)
            if income_preview is not None:
                self.inspector_text.set(self.inspector_text.get() +
                                        f"\nРынок: следующий доход {income_preview['before']} → {income_preview['after']} "
                                        f"(+{income_preview['delta']}). Сразу монеты не начисляются.")
        else:
            self.inspector_text.set(self.inspector_text.get() +
                                    "\nСохранённые классические правила: снабжение и новые здания отключены.")
        self.army_text.set(army_description(report.army) if getattr(report, "army", ()) else
                           "Нет текущих сведений о составе и опыте." if power == "нет сведений" else "")
        if getattr(report, "recruit_quote", None):
            quote = report.recruit_quote
            self.inspector_text.set(self.inspector_text.get() +
                f"\nНаём: обычная цена {quote['base']}; скидка казармы {quote['discount']}; к оплате {quote['final']}.")
        hire_upkeep = getattr(report.actions.get("recruit"), "upkeep_preview", None)
        if hire_upkeep is not None and hire_upkeep["enabled"]:
            self.inspector_text.set(self.inspector_text.get() +
                f"\nПосле найма: следующий доход +{hire_upkeep['next_income']}; "
                f"полевая армия {hire_upkeep['field']}, бесплатно {hire_upkeep['free']}; "
                f"содержание: {upkeep_cost_text(hire_upkeep)}; остаток {hire_upkeep['gold_after']}; "
                f"вынужденные потери {hire_upkeep['demobilize']}.")
        if getattr(report, "ruin", None):
            self.inspector_text.set(self.inspector_text.get() + "\nРуины: " +
                                    ("исследованы, награда получена." if report.ruin["used"] else "награда ещё доступна.") +
                                    (f" {report.reward_note}" if report.reward_note else ""))
        if getattr(report, "pillage", None):
            remaining = report.pillage["remaining"]
            known_now = view_for(self.app.state, self.viewer).is_visible(self.cell)
            prefix = "Грабёж:" if known_now else "Грабёж (последние данные):"
            self.inspector_text.set(self.inspector_text.get() +
                                    f"\n{prefix} доход заблокирован ещё на {remaining} начисления."
                                    if remaining else self.inspector_text.get() +
                                    "\nСектор уже разграблен; повторной добычи нет.")
        self.source_text.set(f"Источник: {_position(self.app.selected)}")
        can_act = self._can_act()
        for kind, availability in report.actions.items():
            reason = availability.reason
            enabled = availability.ok and can_act
            if not can_act:
                reason = "Действия доступны в ваш ход."
            if kind in {"move", "attack", "shoot"} and invalid_amount:
                enabled, reason = False, invalid_amount
            self.buttons[kind].state(["!disabled"] if enabled else ["disabled"])
            if enabled:
                reason = (f"Возврат: {availability.refund}" if kind == "undo_recruit" else
                          f"Стоимость: {availability.cost}" if availability.cost else "Доступно.")
                if availability.path:
                    reason += f" Шагов маршрута: {len(availability.path) - 1}."
            self.reasons[kind].set(reason)
        unit = self.requested_unit_type()
        for kind, title, field in (("recruit", UNIT_NAMES.get(unit, "Воин") + " +1", "recruit_cost" if unit == "infantry" else unit + "_cost"),
                                    ("capture", "Захватить", "capture_cost"),
                                    ("build_tower", "Построить башню", "tower_cost"),
                                    ("build_fort", "Построить форт", "fort_cost"),
                                    ("build_barracks", "Построить казарму", "barracks_cost"),
                                    ("build_market", "Построить рынок", "market_cost")):
            availability = report.actions.get(kind)
            price = availability.cost if availability is not None and availability.cost else getattr(cfg, field)
            self.buttons[kind].configure(text=f"{title} ({price})")
        self.buttons["spy"].configure(text=f"Разведать {cfg.spy_radius * 2 + 1}×{cfg.spy_radius * 2 + 1} ({cfg.spy_cost})")
        owned = report.owned_by_viewer and can_act
        self.source_button.state(["!disabled"] if owned else ["disabled"])
        self.build_mode_button.state(["!disabled"] if owned else ["disabled"])
        self.network_button.state(["!disabled"] if report.owned_by_viewer and self._can_edit_network() else ["disabled"])
        source = self.app.selected
        can_target = can_act and source is not None and view_for(self.app.state, self.viewer).owner[source[0]][source[1]] == self.viewer
        self.shot_mode_button.state(["!disabled"] if yellow and can_target else ["disabled"])
        has_rally = self.cell in self.app.state.rallies.get(self.viewer, {})
        self.rally_button.state(["!disabled"] if owned and callable(getattr(self.app, "choose_rally", None)) else ["disabled"])
        self.cancel_rally_button.state(["!disabled"] if can_act and has_rally else ["disabled"])
        preview = forecast_attack(self.app.state, self.viewer, self.cell, source=self.app.selected,
                                  amount=amount, rules=self.app.rules,
                                  options=self.app.attack_options() if callable(getattr(self.app, "attack_options", None)) else None,
                                  composition=composition)
        if invalid_amount:
            self.forecast_text.set(invalid_amount)
        elif not preview.ok or preview.combat is None:
            self.forecast_text.set(preview.reason or "Для прогноза выберите вражескую клетку.")
            if preview.ok and preview.combat is None and preview.selection:
                self.forecast_text.set(self.forecast_text.get() +
                                       f"\nОтправить {preview.amount}; в источнике останется {preview.source_remaining}.\n" +
                                       army_description(preview.selection))
            if not preview.ok:
                self.buttons["attack"].state(["disabled"])
                self.reasons["attack"].set(preview.reason)
        else:
            combat = preview.combat
            self.forecast_text.set(
                f"Из {_position(preview.source)}: {combat.attacker_before}, отправить {combat.committed}.\n"
                f"Защита: {combat.defender_before}. "
                f"{'Территория будет захвачена' if combat.captured else 'Защитник удержит клетку'}.\n"
                f"Останется в источнике: {combat.source_remaining}; на цели: {combat.target_remaining}.\n"
                f"Потери атакующего: {combat.attacker_losses}; защитника: {combat.defender_losses}.")
            if getattr(combat, "effective_defense", None) is not None:
                self.forecast_text.set(self.forecast_text.get() +
                                       f"\nЭффективная защита: {combat.defense_power} (+{combat.defense_percent:g}%). "
                                       + "; ".join(combat.defense_notes))
            self.forecast_text.set(self.forecast_text.get() +
                                   f"\nСила атаки: {combat.attack_power}; сила защиты: {combat.defense_power}. "
                                   + "; ".join(combat.attack_notes))
            if getattr(preview, "reward_note", ""):
                self.forecast_text.set(self.forecast_text.get() + "\n" + preview.reward_note)
            final = getattr(preview, "final_target_power", None)
            if final is not None and final != combat.target_remaining:
                self.forecast_text.set(self.forecast_text.get() + f"\nПосле награды численность в секторе: {final}.")
        options = self.app.attack_options() if callable(getattr(self.app, "attack_options", None)) else {}
        mode = "Грабёж" if options.get("pillage") else "Аннексия"
        prefix = f"Режим: {mode}.\n"
        if options.get("pillage"):
            prefix += (f"При первом грабеже сектора: +{cfg.pillage_loot} монет, "
                       f"без дохода на {cfg.pillage_turns} начисления.\n")
        self.forecast_text.set(prefix + self.forecast_text.get())
        if yellow and not invalid_amount:
            shot = forecast_shot(self.app.state, self.viewer, self.cell, source=self.app.selected, amount=amount,
                                 rules=self.app.rules, composition=composition)
            if shot.ok and shot.ranged is not None:
                ranged = shot.ranged
                self.forecast_text.set(self.forecast_text.get() +
                                       f"\n\nВыстрел: {ranged.committed} стрелков, потери цели {ranged.damage}, "
                                       f"останется {ranged.target_remaining}. Захвата нет.\n" + "; ".join(ranged.notes))
            elif self.app.selected is not None:
                self.forecast_text.set(self.forecast_text.get() + "\nВыстрел: " + shot.reason)

    def _render_economy(self):
        if getattr(self.app, "handoff_active", False):
            self.economy_text.set("")
            return
        report = self.cache.economy(self.app.state, self.viewer)
        names = {"capture": "Захват", "recruit": "Наём", "build_tower": "Башни", "spy": "Разведка",
                 "build_fort": "Форты", "build_barracks": "Казармы", "build_market": "Рынки"}
        costs = "\n".join(f"  {names.get(kind, kind)}: {value}" for kind, value in sorted(report.expenses.items())) or "  Пока нет."
        yellow = self.app.state.settings.rules_version >= 2
        detail = (f"Леса: +{report.forest_income}; болота: +{report.swamp_income}\n"
                  f"Потери из-за изоляции: −{report.supply_lost}; из-за грабежа: −{report.pillage_lost}\n"
                  f"Бонус рынков: +{report.market_bonus} (перекрытия учтены один раз)\n"
                  if yellow else "Сохранённые классические правила: без снабжения и новых зданий.\n")
        self.economy_text.set(
            f"Ваши монеты: {report.gold}\n\nСледующий доход: +{report.next_income}\n"
            f"Земля: +{report.land_income}; шахты ({report.mines}): +{report.mine_income}\n"
            + detail +
            f"Временно недоступный доход: {report.lost_income}\n"
            f"После следующего начисления без новых расходов: {report.projected_gold}\n\n"
            f"Расходы по журналу: {report.spent_total}\n{costs}\n\n"
            f"Начальный известный баланс: {report.opening_gold}\n"
            f"Полученный доход: {report.income_received}; награды: {report.rewards_received}\n"
            f"Другие изменения баланса: {report.adjustments}\n"
            f"Итого по журналу: {report.accounted_balance}")
        if report.upkeep is not None and report.upkeep["enabled"]:
            upkeep = report.upkeep
            self.economy_text.set(self.economy_text.get() +
                f"\n\nПрогноз содержания: все воины {upkeep['troops']}, полевая армия {upkeep['field']}.\n"
                f"Бесплатный предел: {upkeep['free']} (базовый доход для льготы {upkeep['eligible_base']}).\n"
                f"Содержание: {upkeep_cost_text(upkeep)}.\n"
                f"Вынужденная демобилизация: {upkeep['demobilize']}. Баланс: {upkeep['gold_after']}.")
        self.economy_text.set(self.economy_text.get() +
                             f"\nВозвраты найма: {report.refunds_received}; чистые расходы: {report.net_spent}.")

    def _render_owned(self):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        kind = {"Все владения": "all", "Шахты": "mines", "Армии >1": "armies", "Башни": "towers"}[self.owned_kind.get()]
        report = self.cache.owned(self.app.state, self.viewer, kind=kind,
                                  sort_by=self._sort, reverse=self._reverse)
        self._rows = report.rows
        max_page = max(0, (len(self._rows) - 1) // self.PAGE_SIZE)
        self._page = max(0, min(self._page, max_page))
        start = self._page * self.PAGE_SIZE
        self.owned_tree.delete(*self.owned_tree.get_children())
        for index, row in enumerate(self._rows[start:start + self.PAGE_SIZE], start=start):
            self.owned_tree.insert("", tk.END, iid=str(index), values=(
                _position(row.cell), row.terrain, row.power, row.income, "Да" if row.tower else ""))
        self.owned_text.set(
            f"Территорий: {report.territories} | Шахт: {report.mines} | "
            f"Пехота: {report.troops} | Башен: {report.towers} | Доход: {report.income}\n"
            f"Показано {min(start + 1, len(self._rows))}–{min(start + self.PAGE_SIZE, len(self._rows))} "
            f"из {len(self._rows)}. Нажмите заголовок для сортировки.")

    def _render_notifications(self):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        self._notices = self.cache.notifications(self.app.state, self.viewer)
        self.notice_tree.delete(*self.notice_tree.get_children())
        for index, item in enumerate(self._notices):
            self.notice_tree.insert("", tk.END, iid=str(index), values=(
                item.turn if item.turn is not None else "—", item.text,
                _position(item.cell) if item.cell is not None else "не раскрыто"))

    def _amount_changed(self, *_args):
        if getattr(self.app, "handoff_active", False):
            return
        if self.window is not None and self.window.winfo_exists() and self.window.winfo_viewable():
            self._render_inspector()
        if getattr(self.app, "_shoot_target_mode", False):
            self.app.request_render("overlay", "orders")

    def _choose_source(self):
        if self.cell is None or not self._can_act():
            return
        if callable(getattr(self.app, "select_source", None)):
            self.app.select_source(self.cell)
        else:
            self.app.selected = self.cell
            self.app.request_render("overlay")
        self._render_inspector()

    def _act(self, kind):
        if kind == "undo_recruit":
            if self._can_act():
                self.app.undo_hire()
                self.refresh()
            return
        if self.cell is None or not self._can_act():
            return
        try:
            amount = self.requested_amount() if kind in {"move", "attack", "shoot"} else None
            composition = self.requested_composition() if kind in {"move", "attack", "shoot"} else None
        except ValueError as error:
            self.feedback.set(str(error))
            return
        if kind == "attack":
            self.app.confirm_attack(self.app.selected, self.cell, amount,
                                    **({"composition": composition} if composition is not None else {}))
        elif kind == "move":
            self.app.issue_route(self.app.selected, self.cell, amount,
                                 **({"composition": composition} if composition is not None else {}))
        elif kind == "shoot":
            self.app.confirm_shot(self.app.selected, self.cell, amount,
                                  **({"composition": composition} if composition is not None else {}))
        elif kind == "spy":
            self.app.spy_at(self.cell)
        else:
            unit = self.requested_unit_type()
            options = {"unit_type": unit} if kind == "recruit" and unit != "infantry" else {}
            self.app._apply_action(Action(kind, self.viewer, target=self.cell, options=options))
        self.refresh()

    def _begin_shot(self):
        if self._can_act() and callable(getattr(self.app, "begin_shot_mode", None)):
            self.app.begin_shot_mode()

    def _begin_build(self):
        if self.cell is None or not self._can_act():
            return
        view = view_for(self.app.state, self.viewer)
        if not view.is_visible(self.cell) or view.owner[self.cell[0]][self.cell[1]] != self.viewer:
            return
        self.app.select_source(self.cell)
        self.app.begin_build_mode()

    def _choose_rally(self):
        if self.cell is not None and self._can_act():
            self.app.choose_rally(self.cell)

    def _cancel_rally(self):
        if self.cell is not None and self._can_act():
            self.app.cancel_rally(self.cell)
            self.refresh()

    def _filter_owned(self):
        self._page = 0
        self._render_owned()

    def _sort_owned(self, column):
        self._reverse = not self._reverse if column == self._sort else column in {"power", "income"}
        self._sort, self._page = column, 0
        self._render_owned()

    def _change_page(self, delta):
        self._page += delta
        self._render_owned()

    def _selected_owned_cell(self):
        selection = self.owned_tree.selection()
        return self._rows[int(selection[0])].cell if selection else None

    def _focus_owned(self):
        cell = self._selected_owned_cell()
        if cell is not None:
            self.app.focus_cell(cell)
            self.select_cell(cell)

    def _inspect_owned(self):
        cell = self._selected_owned_cell()
        if cell is not None:
            self.show_inspector(cell)

    def _focus_notice(self):
        selection = self.notice_tree.selection()
        if not selection:
            return
        item = self._notices[int(selection[0])]
        if item.cell is None:
            self.feedback.set("Место этого события не раскрыто.")
            return
        self.app.focus_cell(item.cell)

    def close(self):
        if self.window is not None and self.window.winfo_exists():
            if hasattr(self, "_inspector_scroll_tag"):
                for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    self.window.unbind_class(self._inspector_scroll_tag, sequence)
            self.window.destroy()
        self.window = None


class StatisticsPanel:
    """Own live history; all-faction tables become available only after finish."""
    PAGE_SIZE = 30
    METRICS = {"Территории": "territories", "Доход": "income", "Пехота": "troops",
               "Потери с начала учёта": "losses_since_origin"}

    def __init__(self, app):
        self.app, self.window, self.chart = app, None, None
        self.history_info = tk.StringVar(app.root)
        self.results_text = tk.StringVar(app.root)
        self.record_info = tk.StringVar(app.root)
        self.metric = tk.StringVar(app.root, value="Территории")
        self.category = tk.StringVar(app.root, value="Все категории")
        self._frames, self._records, self._categories = (), (), {}
        self._page = 0

    def _ensure(self):
        if self.window is not None and self.window.winfo_exists():
            return
        self.window = tk.Toplevel(self.app.root)
        self.window.title("История и результаты")
        self.window.geometry("800x620")
        self.window.minsize(630, 440)
        self.window.transient(self.app.root)
        try:
            alpha = self.app.root.attributes("-alpha")
            if alpha < 1:
                self.window.attributes("-alpha", alpha)
        except tk.TclError:
            pass
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        self.notebook = ttk.Notebook(self.window)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.tabs = {}
        for key, title in (("history", "Ваша история"), ("results", "Итоги"), ("records", "Рекорды")):
            frame = ttk.Frame(self.notebook, padding=10)
            self.notebook.add(frame, text=title)
            self.tabs[key] = frame
        ttk.Label(self.tabs["history"], textvariable=self.history_info, justify=tk.LEFT,
                  wraplength=730).pack(fill=tk.X)
        choice = ttk.Combobox(self.tabs["history"], textvariable=self.metric,
                              values=tuple(self.METRICS), state="readonly")
        choice.pack(anchor="w", pady=8)
        choice.bind("<<ComboboxSelected>>", lambda _e: self._draw_graph())
        self.chart = tk.Canvas(self.tabs["history"], bg="#11111b", highlightthickness=0)
        self.chart.pack(fill=tk.BOTH, expand=True)
        self.chart.bind("<Configure>", lambda _e: self._draw_graph())
        ttk.Label(self.tabs["results"], textvariable=self.results_text, wraplength=730,
                  justify=tk.LEFT).pack(anchor="nw")
        controls = ttk.Frame(self.tabs["records"])
        controls.pack(fill=tk.X)
        self.category_box = ttk.Combobox(controls, textvariable=self.category, state="readonly", width=56)
        self.category_box.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.category_box.bind("<<ComboboxSelected>>", lambda _e: self._filter_records())
        ttk.Button(controls, text="←", command=lambda: self._change_page(-1)).pack(side=tk.RIGHT)
        ttk.Button(controls, text="→", command=lambda: self._change_page(1)).pack(side=tk.RIGHT)
        ttk.Label(self.tabs["records"], textvariable=self.record_info).pack(anchor="w", pady=8)
        self.records_tree = ttk.Treeview(self.tabs["records"], columns=("category", "outcome", "turns", "winner"),
                                         show="headings", selectmode="browse")
        for key, title in (("category", "Категория"), ("outcome", "Исход"), ("turns", "Ходы"),
                           ("winner", "Победитель")):
            self.records_tree.heading(key, text=title)
            self.records_tree.column(key, width=320 if key == "category" else 110, stretch=True)
        self.records_tree.pack(fill=tk.BOTH, expand=True)
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self.refresh())

    def show(self, tab="history"):
        if self.app.handoff_active:
            return False
        self._ensure()
        self.notebook.select(self.tabs[tab])
        self.refresh()
        self.window.deiconify()
        self.window.lift()
        return True

    def refresh(self):
        if self.app.handoff_active or self.window is None or not self.window.winfo_exists():
            return
        selected = self.notebook.select()
        if selected == str(self.tabs["history"]):
            self._frames = history_for(self.app.state, self.app.viewer_id)
            current = current_stats(self.app.state, self.app.viewer_id)
            losses = current["combat_losses"]
            loss_text = str(losses) if losses is not None else f"неизвестны; с начала учёта {current['losses_since_origin']}"
            self.history_info.set(
                f"Ваша сторона: {self.app.state.factions[self.app.viewer_id].name}\n"
                f"Территории: {current['territories']} · Доход: {current['income']} · Пехота: {current['troops']}\n"
                f"Боевые потери: {loss_text}. Снимков истории: {len(self._frames)}.")
            self._draw_graph()
        elif selected == str(self.tabs["results"]):
            result = ended_results(self.app.state)
            if result is None:
                self.results_text.set("Партия продолжается. Полные чужие итоги пока недоступны.")
            else:
                winner = result["winner"]
                title = "Урок не пройден" if result["outcome"] == "scenario_loss" else "Урок пройден" \
                    if result["outcome"] == "scenario_win" else f"Победитель: {self.app.state.factions[winner].name}"
                rows = [f"{item['name']}: земли {item['territories']}, доход {item['income']}, "
                        f"пехота {item['troops']}, потери "
                        f"{item['combat_losses'] if item['combat_losses'] is not None else 'история неполная'}"
                        for item in result["results"]]
                self.results_text.set(title + f"\nРаундов: {result['rounds']} · Ходов: {result['turns']}\n\n"
                                      + "\n".join(rows))
        else:
            self._load_records()

    def _draw_graph(self):
        if self.app.handoff_active or self.chart is None or not self.chart.winfo_exists():
            return
        self.chart.delete("all")
        width, height = max(200, self.chart.winfo_width()), max(140, self.chart.winfo_height())
        self.chart.create_line(48, 16, 48, height - 32, width - 18, height - 32, fill="#94a3b8")
        key = self.METRICS[self.metric.get()]
        data = [(frame["turn"], frame[key]) for frame in self._frames if frame.get(key) is not None]
        if not data:
            self.chart.create_text(width / 2, height / 2, text="Нет наблюдённой истории.", fill="white")
            return
        minimum, maximum = min(x for x, _ in data), max(x for x, _ in data)
        top = max(1, max(value for _, value in data))
        points = [(48 + (x - minimum) / max(1, maximum - minimum) * (width - 72),
                   height - 32 - value / top * (height - 56)) for x, value in data]
        if len(points) > 1:
            self.chart.create_line(*[v for point in points for v in point], fill="#3b82f6", width=2)
        else:
            x, y = points[0]
            self.chart.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#3b82f6", outline="")
        self.chart.create_text(42, 16, text=str(top), fill="#cdd6f4", anchor=tk.E)
        self.chart.create_text(48, height - 16, text=str(minimum), fill="#cdd6f4")
        self.chart.create_text(width - 22, height - 16, text=str(maximum), fill="#cdd6f4")

    @staticmethod
    def _category_name(category):
        names = {"conquest": "Завоевание", "hotseat": "По очереди", "scenario": "Урок"}
        difficulties = ", ".join(category["difficulties"]) or "люди"
        return (f"{category['map_size']}×{category['map_size']} · {names[category['mode']]}"
                f" · {category['factions']} сторон · {category['start_mode']} · {difficulties}"
                + (f" · {category['scenario_id']}" if category["scenario_id"] else ""))

    def _load_records(self):
        try:
            self._records = RecordManager(self.app.records_path).load()
        except (RecordError, OSError) as error:
            self._records = ()
            self.record_info.set(f"Не удалось прочитать рекорды: {error}")
            self.records_tree.delete(*self.records_tree.get_children())
            return
        self._categories = {self._category_name(record["category"]): record["category"] for record in self._records}
        self.category_box.configure(values=("Все категории", *sorted(self._categories)))
        if self.category.get() != "Все категории" and self.category.get() not in self._categories:
            self.category.set("Все категории")
        self._render_record_rows()

    def _filter_records(self):
        self._page = 0
        self._render_record_rows()

    def _change_page(self, delta):
        self._page += delta
        self._render_record_rows()

    def _render_record_rows(self):
        selected = self.category.get()
        rows = [record for record in reversed(self._records)
                if selected == "Все категории" or self._category_name(record["category"]) == selected]
        self._page = max(0, min(self._page, max(0, (len(rows) - 1) // self.PAGE_SIZE)))
        start = self._page * self.PAGE_SIZE
        self.records_tree.delete(*self.records_tree.get_children())
        for index, record in enumerate(rows[start:start + self.PAGE_SIZE], start=start):
            winner = next((item["name"] for item in record["results"] if item["actor"] == record["winner"]), "—")
            outcome = {"victory": "Победа", "scenario_win": "Урок пройден", "scenario_loss": "Урок не пройден"}[record["outcome"]]
            self.records_tree.insert("", tk.END, iid=str(index), values=(
                self._category_name(record["category"]), outcome, record["turns"], winner))
        self.record_info.set(f"Результатов: {len(rows)} · страница {self._page + 1}")

    def close(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.destroy()
        self.window = self.chart = None
        self._frames, self._records, self._categories = (), (), {}
        self.history_info.set("")
        self.results_text.set("")
        self.record_info.set("")
