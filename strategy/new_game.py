"""Tk editor for the independently validated NEW-party configuration."""
from __future__ import annotations

import json
import secrets
import tkinter as tk
from tkinter import ttk

from .configuration import (default_new_config, config_from_form, apply_all_bots)
from .persistence import LoadedGame
from .settings import FACTION_COLORS

DIFFICULTY_NAMES = {"novice": "Новичок", "tactician": "Тактик"}
PERSONALITY_NAMES = {"aggressor": "Агрессор", "economist": "Экономист", "defender": "Защитник"}


def _enum(value, labels):
    return next((key for key, label in labels.items() if label == value), value)


class NewGameDialog:
    def __init__(self, application):
        self.application = application
        self.window = application._dialog_window("Новая партия")
        if self.window is None:
            return
        self.window.geometry(f"{min(850, self.window.winfo_screenwidth() - 60)}x"
                             f"{min(620, self.window.winfo_screenheight() - 80)}")
        self.window.minsize(720, 500)
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)
        self.window.bind("<Escape>", lambda _e: self.cancel())
        self.config = application.future_configuration or default_new_config()
        self.busy = False
        self.body = ttk.Frame(self.window, padding=14)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.footer = ttk.Frame(self.body)
        self.footer.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        self.summary = tk.StringVar(self.window)
        self.error = tk.StringVar(self.window)
        ttk.Label(self.footer, textvariable=self.summary, wraplength=800).pack(fill=tk.X)
        ttk.Label(self.footer, textvariable=self.error, wraplength=800, foreground="#a62626").pack(fill=tk.X, pady=4)
        row = ttk.Frame(self.footer)
        row.pack(fill=tk.X)
        self.start_button = ttk.Button(row, text="Начать партию", command=self.start)
        self.start_button.pack(side=tk.RIGHT)
        self.back_button = ttk.Button(row, text="Назад", command=self.cancel)
        self.back_button.pack(side=tk.RIGHT, padx=10)
        self.notebook = ttk.Notebook(self.body)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.vars = {}
        self.players = self._tab("Игроки", scroll=True)
        self.map_tab = self._tab("Карта", scroll=True)
        self.rules = self._tab("Правила", scroll=True)
        self._players()
        self._map()
        self._rules()
        self._refresh()
        application.new_game_editor = self
        application.text_histories.register_tree(self.window)
        application.shortcuts.register_tree(self.window)

    def _tab(self, title, *, scroll=False):
        outer = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(outer, text=title)
        if not scroll:
            return outer
        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        bar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        canvas.configure(yscrollcommand=bar.set)
        content = ttk.Frame(canvas, padding=(2, 0, 10, 4))
        item = canvas.create_window(0, 0, anchor=tk.NW, window=content)
        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        def wheel(event):
            delta = getattr(event, "delta", 0)
            number = getattr(event, "num", None)
            steps = (-1 if delta > 0 else 1) if delta else (-1 if number == 4 else 1)
            canvas.yview_scroll(steps * 3, "units")
            return "break"
        canvas.bind("<MouseWheel>", wheel)
        canvas.bind("<Button-4>", wheel)
        canvas.bind("<Button-5>", wheel)
        return content

    def _variable(self, name, value, cls=tk.StringVar):
        variable = cls(self.window, value=value)
        self.vars[name] = variable
        variable.trace_add("write", lambda *_: self._refresh())
        return variable

    def _players(self):
        cfg = self.config
        mode = self._variable("mode", cfg.mode)
        ttk.Label(self.players, text="Режим").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(self.players, text="Один человек", variable=mode, value="single",
                        command=self._mode_changed).grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(self.players, text="Два человека на одном устройстве", variable=mode, value="hotseat",
                        command=self._mode_changed).grid(row=0, column=2, columnspan=2, sticky="w")
        counts = ttk.Frame(self.players)
        counts.grid(row=1, column=0, columnspan=4, sticky="ew", pady=12)
        ttk.Label(counts, text="Людей:").pack(side=tk.LEFT)
        ttk.Spinbox(counts, from_=1, to=2, width=4,
                    textvariable=self._variable("human_count", len(cfg.human_names))).pack(side=tk.LEFT, padx=(6, 20))
        ttk.Label(counts, text="Ботов:").pack(side=tk.LEFT)
        ttk.Spinbox(counts, from_=0, to=7, width=4,
                    textvariable=self._variable("bot_count", len(cfg.bots))).pack(side=tk.LEFT, padx=6)
        ttk.Label(counts, text="Всего 2–8 сторон; в новых партиях не больше двух людей.").pack(side=tk.LEFT, padx=12)
        self.human_names = []
        self._human_widgets = []
        for index in range(2):
            variable = tk.StringVar(self.window, cfg.human_names[index] if index < len(cfg.human_names) else f"Игрок {index + 1}")
            variable.trace_add("write", lambda *_: self._refresh())
            self.human_names.append(variable)
            label = tk.Label(self.players, text=f"● Игрок {index + 1}", fg=FACTION_COLORS[index])
            label.grid(row=2 + index, column=0, sticky="w", pady=4)
            entry = ttk.Entry(self.players, textvariable=variable)
            entry.grid(row=2 + index, column=1, columnspan=3, sticky="ew")
            self._human_widgets.append((label, entry))
        apply_row = ttk.Frame(self.players)
        apply_row.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(16, 8))
        ttk.Label(apply_row, text="Для всех ботов:").pack(side=tk.LEFT)
        self.all_difficulty = tk.StringVar(self.window, "Тактик")
        self.all_personality = tk.StringVar(self.window, "Агрессор")
        ttk.Combobox(apply_row, textvariable=self.all_difficulty, values=tuple(DIFFICULTY_NAMES.values()),
                      state="readonly", width=12).pack(side=tk.LEFT, padx=6)
        ttk.Combobox(apply_row, textvariable=self.all_personality,
                      values=tuple(PERSONALITY_NAMES.values()), state="readonly", width=13).pack(side=tk.LEFT)
        ttk.Button(apply_row, text="Применить всем", command=self.apply_all).pack(side=tk.LEFT, padx=10)
        for column, title in enumerate(("Сторона", "Имя бота", "Сложность", "Характер")):
            ttk.Label(self.players, text=title).grid(row=5, column=column, sticky="w", pady=6)
        self.bot_slots = []
        self._bot_widgets = []
        for index in range(7):
            bot = cfg.bots[index] if index < len(cfg.bots) else None
            variables = (tk.StringVar(self.window, bot.name if bot else f"ИИ {index + 1}"),
                         tk.StringVar(self.window, DIFFICULTY_NAMES[bot.difficulty] if bot else "Тактик"),
                         tk.StringVar(self.window, PERSONALITY_NAMES[bot.personality] if bot else "Агрессор"))
            for variable in variables:
                variable.trace_add("write", lambda *_: self._refresh())
            self.bot_slots.append(variables)
            color = FACTION_COLORS[(index + 1) % len(FACTION_COLORS)]
            label = tk.Label(self.players, text=f"● ИИ {index + 1}", fg=color)
            label.grid(row=6 + index, column=0, sticky="w", pady=4)
            entry = ttk.Entry(self.players, textvariable=variables[0])
            entry.grid(row=6 + index, column=1, sticky="ew", padx=4)
            difficulty = ttk.Combobox(self.players, textvariable=variables[1], values=tuple(DIFFICULTY_NAMES.values()),
                                       state="readonly", width=12)
            difficulty.grid(row=6 + index, column=2, sticky="ew", padx=4)
            personality = ttk.Combobox(self.players, textvariable=variables[2], values=tuple(PERSONALITY_NAMES.values()),
                                        state="readonly", width=13)
            personality.grid(row=6 + index, column=3, sticky="ew", padx=4)
            self._bot_widgets.append((label, entry, difficulty, personality))
        self.players.columnconfigure(1, weight=1)
        ttk.Label(self.players, text="Сложность и характер выбираются отдельно для каждого бота.\n"
                  "У всех сторон одни правила и цены.").grid(
                      row=13, column=0, columnspan=4, sticky="w", pady=12)

    def _map(self):
        cfg = self.config
        size = self._variable("map_size", cfg.map_size, tk.IntVar)
        ttk.Label(self.map_tab, text="Размер мира").grid(row=0, column=0, sticky="w", pady=6)
        row = ttk.Frame(self.map_tab)
        row.grid(row=0, column=1, sticky="w")
        for value in (64, 100, 150):
            ttk.Radiobutton(row, text=f"{value}×{value}", variable=size, value=value).pack(side=tk.LEFT, padx=6)
        seed = "" if cfg.seed is None else json.dumps(cfg.seed, ensure_ascii=False) if isinstance(cfg.seed, str) else str(cfg.seed)
        ttk.Label(self.map_tab, text="Seed").grid(row=1, column=0, sticky="w", pady=6)
        row = ttk.Frame(self.map_tab)
        row.grid(row=1, column=1, sticky="ew")
        seed_var = self._variable("seed", seed)
        ttk.Entry(row, textvariable=seed_var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row, text="Создать", command=lambda: seed_var.set(str(secrets.randbits(64)))).pack(side=tk.LEFT, padx=6)
        ttk.Button(row, text="Копия", command=self.copy_seed).pack(side=tk.LEFT)
        ttk.Label(self.map_tab, text='Пусто — случайный. 123 — число; "123" — строка; текст — строка.').grid(
            row=2, column=0, columnspan=2, sticky="w", pady=4)
        for index, (name, title, options) in enumerate((
                ("start_mode", "Начальная территория", (("single", "Одна клетка"), ("district", "Район из 4 клеток"))),
                ("placement_mode", "Размещение сторон", (("close", "Близко"), ("normal", "Обычно"), ("far", "Далеко"))))):
            ttk.Label(self.map_tab, text=title).grid(row=3 + index, column=0, sticky="w", pady=8)
            row = ttk.Frame(self.map_tab)
            row.grid(row=3 + index, column=1, sticky="w")
            variable = self._variable(name, getattr(cfg, name))
            for value, label in options:
                ttk.Radiobutton(row, text=label, variable=variable, value=value).pack(side=tk.LEFT, padx=6)
        ttk.Label(self.map_tab, text="Размещение меняет проходимое расстояние между стартовыми районами,\n"
                  "сохраняя выбранный размер мира. Номер хода встречи заранее не обещается.").grid(
                      row=5, column=0, columnspan=2, sticky="w", pady=8)
        for index, (name, title) in enumerate((("mountain_density", "Плотность гор"),
                                               ("mine_density", "Плотность шахт"),
                                               ("ruin_density", "Плотность руин"),
                                               ("forest_density", "Плотность лесов"),
                                               ("swamp_density", "Плотность болот"),
                                               ("river_density", "Плотность рек"))):
            ttk.Label(self.map_tab, text=title).grid(row=6 + index, column=0, sticky="w", pady=6)
            ttk.Entry(self.map_tab, textvariable=self._variable(name, str(getattr(cfg, name))), width=12).grid(
                row=6 + index, column=1, sticky="w")
        ttk.Label(self.map_tab, text="Плотности задаются долей площади: 0.01 = 1%.").grid(
            row=12, column=0, columnspan=2, sticky="w", pady=8)
        self.map_tab.columnconfigure(1, weight=1)

    def _rules(self):
        settings = self.config.settings()
        ttk.Checkbutton(self.rules, text="Туман войны", variable=self._variable(
            "fog_enabled", self.config.fog_enabled, tk.BooleanVar)).pack(anchor="w", pady=12)
        ttk.Label(self.rules, text="Снабжение включено: собственный проходимый путь от текущей столицы.\n"
                  "Изолированные территории не дают дохода. Потеря столицы переносит её автоматически.\n\n"
                  "Лес: защита +25%, доход 0. Болото: захват дороже, доход 1.\n"
                  "Река непроходима; мосты и броды пропускают войска и снабжение.\n"
                  "В клетке один слот здания: форт, казарма, рынок или сторожевая башня.\n"
                  "Лес и форт складывают защиту; казарма снижает цену найма; рынок повышает будущий доход.\n\n"
                  "Приказы не ограничены общим числом действий; в гарнизоне остаётся минимум один воин.",
                  wraplength=740, justify=tk.LEFT).pack(anchor="w", pady=12)
        ttk.Checkbutton(self.rules, text="Потери от изоляции: один воин сверх гарнизона в начале своего хода",
                        variable=self._variable("isolation_attrition", self.config.isolation_attrition,
                                                tk.BooleanVar)).pack(anchor="w", pady=8)
        ttk.Label(self.rules, text="Настройки применяются к новой партии. Загруженные старые правила сохраняются\n"
                  "до конца той партии; новая игра использует текущие правила.", wraplength=740,
                  justify=tk.LEFT).pack(anchor="w", pady=8)
        ttk.Label(self.rules, text=(
            "Пехота нанимается в любой своей клетке; конница, лучники и полевая артиллерия — в казарме.\n"
            f"Лучники стреляют на {settings.archer_range}, артиллерия — на {settings.artillery_range} клетки по прямоугольной сетке. "
            "Нужны видимый противник и разведанная линия огня без гор. Выстрел не захватывает клетку.\n"
            "Один выстрел на каждого участвующего стрелка за собственный ход; перемещение его не восстанавливает.\n"
            f"Первый подходящий натиск конницы: +{settings.cavalry_charge_bonus * 100:g}% к её вкладу. "
            f"Против форта натиска нет, вклад атаки конницы −{settings.cavalry_fort_penalty * 100:g}%.\n"
            f"Выжившие участники реального боя получают опыт; при {settings.veteran_xp} они ветераны "
            f"(+{settings.veteran_bonus * 100:g}% к собственному вкладу). Без потерь опыта нет.\n"
            f"Три свободных ортогональных направления атаки дают фланг +{settings.flank_bonus * 100:g}%. "
            "Гарнизон и чужие резервы не считаются свободной поддержкой."), wraplength=740,
                  justify=tk.LEFT).pack(anchor="w", pady=8)
        ttk.Label(self.rules, text=(
            "Содержание включено. Полевая армия — все воины минус число своих клеток.\n"
            f"Бесплатно: {settings.upkeep_base_free} + {settings.upkeep_income_factor} × базовый доход "
            "снабжаемых неразграбленных клеток, до бонуса рынков.\n"
            f"За каждые {settings.upkeep_divisor} сверх предела платится монета с округлением вверх. "
            "При нехватке средств лишние подкрепления демобилизуются; гарнизон сохраняется.\n"
            "Постоянные маршруты бесплатны: отправляют начальный свободный состав сверх резерва\n"
            "один раз в начале своего хода. Прибывшие войска в этой фазе повторно не отправляются.\n"
            "Последний неиспользованный наём можно отменить с возвратом фактически уплаченной цены;\n"
            "движение, бой, поддержка, резервирование или точка сбора блокируют отмену."),
                  wraplength=740, justify=tk.LEFT).pack(anchor="w", pady=8)

    def _mode_changed(self):
        self.vars["human_count"].set("2" if self.vars["mode"].get() == "hotseat" else "1")
        self._refresh()

    @staticmethod
    def _active_count(raw, maximum):
        try:
            return max(0, min(maximum, int(raw)))
        except ValueError:
            return maximum

    def collect(self):
        values = {name: variable.get() for name, variable in self.vars.items()}
        count_h = self._active_count(values["human_count"], 2)
        count_b = self._active_count(values["bot_count"], 7)
        values["human_names"] = tuple(variable.get() for variable in self.human_names[:count_h])
        values["bots"] = tuple({"name": name.get(), "difficulty": _enum(difficulty.get(), DIFFICULTY_NAMES),
                                "personality": _enum(personality.get(), PERSONALITY_NAMES)}
                               for name, difficulty, personality in self.bot_slots[:count_b])
        values.update(display_speed=self.application.future_display["speed"],
                      sound_enabled=self.application.future_display["sound"])
        return config_from_form(**values)

    def _refresh(self):
        if not hasattr(self, "bot_slots") or "fog_enabled" not in self.vars:
            return
        humans = self._active_count(self.vars["human_count"].get(), 2)
        bots = self._active_count(self.vars["bot_count"].get(), 7)
        for index, (label, entry) in enumerate(self._human_widgets):
            entry.config(state=tk.NORMAL if index < humans else tk.DISABLED)
            label.config(fg=FACTION_COLORS[index] if index < humans else "#888888")
        for index, (label, entry, difficulty, personality) in enumerate(self._bot_widgets):
            entry.config(state=tk.NORMAL if index < bots else tk.DISABLED)
            for combo in (difficulty, personality):
                combo.config(state="readonly" if index < bots else tk.DISABLED)
            label.config(fg=FACTION_COLORS[(humans + index) % len(FACTION_COLORS)] if index < bots else "#888888")
        try:
            cfg = self.collect()
        except (ValueError, tk.TclError) as error:
            self.summary.set(f"Проверьте настройки: {error}")
            return
        colors = ", ".join(f"{index + 1}: {name[:24]}" for index, name in enumerate(
            (*cfg.human_names, *(bot.name for bot in cfg.bots))))
        start = {"single": "Одна клетка", "district": "Район"}[cfg.start_mode]
        placement = {"close": "Близко", "normal": "Обычно", "far": "Далеко"}[cfg.placement_mode]
        self.summary.set(f"Людей {len(cfg.human_names)}, ботов {len(cfg.bots)} · Мир {cfg.map_size}×{cfg.map_size} · "
                         f"{start} / {placement}\n{colors}")

    def apply_all(self):
        try:
            cfg = apply_all_bots(self.collect(), difficulty=_enum(self.all_difficulty.get(), DIFFICULTY_NAMES),
                                 personality=_enum(self.all_personality.get(), PERSONALITY_NAMES))
        except (ValueError, tk.TclError) as error:
            self.error.set(str(error))
            return
        for variables, bot in zip(self.bot_slots, cfg.bots):
            variables[1].set(DIFFICULTY_NAMES[bot.difficulty])
            variables[2].set(PERSONALITY_NAMES[bot.personality])
        self.error.set("")

    def copy_seed(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.vars["seed"].get())

    def start(self):
        if self.busy:
            return
        try:
            cfg = self.collect()
        except (ValueError, tk.TclError) as error:
            self.error.set(str(error))
            return
        self.busy = True
        self.start_button.config(state=tk.DISABLED)
        self.error.set("Создание и проверка мира… Можно отменить кнопкой «Назад».")
        def done(candidate):
            if not self.window.winfo_exists():
                return
            self.application.future_configuration = cfg
            self.application._close_dialog()
            self.application.install_candidate(LoadedGame(candidate, {}), source="new")
        def failed(error):
            if self.window.winfo_exists():
                self.busy = False
                self.start_button.config(state=tk.NORMAL)
                self.error.set(str(error))
        self.application._background(cfg.prepare, done, on_error=failed)

    def cancel(self):
        self.application._cancel_background()
        self.application._close_dialog()
        return "break"
