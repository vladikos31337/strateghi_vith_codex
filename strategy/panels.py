"""Рабочие панели инспектора, экономики, владений и уведомлений."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .reports import ReportCache, forecast_attack, inspector_report
from .rules import Action
from .intel import view_for
from .statistics import history_for, current_stats, ended_results
from .records import RecordManager, RecordError
from .rendering import BUILDING_NAMES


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
        self.inspector_text = tk.StringVar(app.root)
        self.forecast_text = tk.StringVar(app.root)
        self.source_text = tk.StringVar(app.root)
        self.economy_text = tk.StringVar(app.root)
        self.owned_text = tk.StringVar(app.root)
        self.feedback = tk.StringVar(app.root)
        self.owned_kind = tk.StringVar(app.root, value="Все владения")
        self._sort, self._reverse, self._page = "cell", False, 0
        self._rows, self._notices = (), ()
        self.refresh_count = 0
        self.amount_mode.trace_add("write", self._amount_changed)
        self.amount_value.trace_add("write", self._amount_changed)

    @property
    def viewer(self):
        # Наблюдатель остаётся человеком во время ходов ботов.
        # Текущий actor определяет очередь, а не доступ к чужим деньгам.
        return self.app.viewer_id

    def requested_amount(self):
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

    def reset_context(self):
        self.cell = None
        self.cache = ReportCache()
        self._rows, self._notices, self._page = (), (), 0
        for variable in (self.inspector_text, self.forecast_text, self.source_text,
                         self.economy_text, self.owned_text, self.feedback):
            variable.set("")
        for name in ("owned_tree", "notice_tree"):
            tree = getattr(self, name, None)
            if tree is not None:
                tree.delete(*tree.get_children())
        self.amount_mode.set("all")
        self.amount_value.set("1")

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
                           ("owned", "Владения"), ("notifications", "Уведомления")):
            frame = ttk.Frame(self.notebook, padding=10)
            self.tabs[key] = frame
            self.notebook.add(frame, text=title)
        self._build_inspector()
        ttk.Label(self.tabs["economy"], textvariable=self.economy_text, justify=tk.LEFT,
                  font=("Segoe UI", 11), wraplength=690).pack(anchor="nw")
        self._build_owned()
        self._build_notifications()
        ttk.Label(self.window, textvariable=self.feedback, wraplength=740).pack(fill=tk.X, padx=12, pady=(0, 8))
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self._render_current())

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
        source = ttk.Frame(frame)
        source.pack(fill=tk.X, pady=6)
        ttk.Label(source, textvariable=self.source_text).pack(side=tk.LEFT)
        self.source_button = ttk.Button(source, text="Сделать источником", command=self._choose_source)
        self.source_button.pack(side=tk.RIGHT)
        amount = ttk.LabelFrame(frame, text="Отправить отряды", padding=5)
        amount.pack(fill=tk.X, pady=4)
        for label, value in (("Всех кроме гарнизона", "all"), ("Один", "one"), ("Часть", "part")):
            ttk.Radiobutton(amount, text=label, variable=self.amount_mode, value=value).pack(side=tk.LEFT, padx=5)
        self.amount_entry = ttk.Entry(amount, textvariable=self.amount_value, width=8)
        self.amount_entry.pack(side=tk.LEFT, padx=4)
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
                ("build_market", "Построить рынок"))):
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

    def _show(self, tab):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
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
        selected = self.notebook.select()
        key = next((name for name, frame in self.tabs.items() if str(frame) == selected), "inspector")
        {"inspector": self._render_inspector, "economy": self._render_economy,
         "owned": self._render_owned, "notifications": self._render_notifications}[key]()

    def _can_act(self):
        return (not getattr(self.app, "handoff_active", False)
                and not getattr(self.app, "paused", False) and not getattr(self.app, "saving_active", False)
                and self.viewer == self.app.actor and not getattr(self.app, "ai_busy", False)
                and self.app.state.current_faction.controller == "human"
                and not getattr(self.app, "game_over", False))

    def _render_inspector(self):
        if getattr(self.app, "handoff_active", False):
            self.reset_context()
            return
        yellow = self.app.state.settings.rules_version >= 2
        for kind in ("build_fort", "build_barracks", "build_market"):
            for widget in (self.buttons[kind], self.reason_labels[kind]):
                widget.grid() if yellow else widget.grid_remove()
        self.amount_entry.configure(state=tk.NORMAL if self.amount_mode.get() == "part" else tk.DISABLED)
        if self.cell is None:
            self.inspector_text.set("Выберите клетку карты или строку в списке владений.")
            self.source_text.set("Источник не выбран")
            self.forecast_text.set("Для прогноза выберите вражескую клетку.")
            for kind, button in self.buttons.items():
                button.state(["disabled"])
                self.reasons[kind].set("Клетка не выбрана.")
            for button in (self.source_button, self.rally_button, self.cancel_rally_button):
                button.state(["disabled"])
            return
        invalid_amount = ""
        try:
            amount = self.requested_amount()
        except ValueError as error:
            amount, invalid_amount = None, str(error)
        report = inspector_report(self.app.state, self.viewer, self.cell,
                                  source=self.app.selected, amount=amount, rules=self.app.rules)
        power = report.power if report.power is not None else "нет сведений"
        income = report.income if report.income is not None else "нет сведений"
        tower = "нет сведений" if report.tower is None else "есть" if report.tower else "нет"
        cfg = self.app.state.settings
        building = ("нет сведений" if report.tower is None else BUILDING_NAMES.get(report.building, "нет"))
        known_now = view_for(self.app.state, self.viewer).is_visible(self.cell)
        structure_title = "Здание" if known_now else "Здание (последние данные)"
        self.inspector_text.set(
            f"Клетка {_position(report.cell)}\nВладелец: {report.owner_name} | {report.terrain}\n"
            f"Пехота: {power} | Доход: {income}"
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
            if kind in {"move", "attack"} and invalid_amount:
                enabled, reason = False, invalid_amount
            self.buttons[kind].state(["!disabled"] if enabled else ["disabled"])
            if enabled:
                reason = f"Стоимость: {availability.cost}" if availability.cost else "Доступно."
                if availability.path:
                    reason += f" Шагов маршрута: {len(availability.path) - 1}."
            self.reasons[kind].set(reason)
        for kind, title, field in (("recruit", "Пехота +1", "recruit_cost"),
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
        has_rally = self.cell in self.app.state.rallies.get(self.viewer, {})
        self.rally_button.state(["!disabled"] if owned and callable(getattr(self.app, "choose_rally", None)) else ["disabled"])
        self.cancel_rally_button.state(["!disabled"] if can_act and has_rally else ["disabled"])
        preview = forecast_attack(self.app.state, self.viewer, self.cell, source=self.app.selected,
                                  amount=amount, rules=self.app.rules,
                                  options=self.app.attack_options() if callable(getattr(self.app, "attack_options", None)) else None)
        if invalid_amount:
            self.forecast_text.set(invalid_amount)
        elif not preview.ok or preview.combat is None:
            self.forecast_text.set(preview.reason or "Для прогноза выберите вражескую клетку.")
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
            if getattr(preview, "reward_note", ""):
                self.forecast_text.set(self.forecast_text.get() + "\n" + preview.reward_note)
            final = getattr(preview, "final_target_power", None)
            if final is not None and final != combat.target_remaining:
                self.forecast_text.set(self.forecast_text.get() + f"\nПосле награды в секторе: {final} пехоты.")
        options = self.app.attack_options() if callable(getattr(self.app, "attack_options", None)) else {}
        mode = "Грабёж" if options.get("pillage") else "Аннексия"
        prefix = f"Режим: {mode}.\n"
        if options.get("pillage"):
            prefix += (f"При первом грабеже сектора: +{cfg.pillage_loot} монет, "
                       f"без дохода на {cfg.pillage_turns} начисления.\n")
        self.forecast_text.set(prefix + self.forecast_text.get())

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
        if self.cell is None or not self._can_act():
            return
        try:
            amount = self.requested_amount() if kind in {"move", "attack"} else None
        except ValueError as error:
            self.feedback.set(str(error))
            return
        if kind == "attack":
            self.app.confirm_attack(self.app.selected, self.cell, amount)
        elif kind == "move":
            self.app.issue_route(self.app.selected, self.cell, amount)
        elif kind == "spy":
            self.app.spy_at(self.cell)
        else:
            self.app._apply_action(Action(kind, self.viewer, target=self.cell))
        self.refresh()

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
