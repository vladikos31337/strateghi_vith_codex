"""Tk interface: input, camera, minimap and action presentation."""
from __future__ import annotations
import math
import json
import re
import tkinter as tk
from tkinter import messagebox
from tkinter import ttk
from tkinter import filedialog
from tkinter import simpledialog
from collections import deque
from dataclasses import replace
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import copy
try:
    import winsound
except ImportError:
    winsound = None
from .settings import *
from .model import BoardModel, GameState, Faction
from .rules import Action, ActionResult, Rules, capture_price
from .camera import Camera
from .rendering import MapRenderer, WorldRaster, faction_color, TERRAIN_NAMES, UNIT_ABBREVIATIONS
from .ai import (iter_ai_plan, accept_plan, has_pending_plan, pending_commands,
                 advance_pending, clear_pending, execute_command)
from .ai_turn import AITurn
from . import persistence as saves
from .orders import OrdersEngine
from .panels import PanelController, StatisticsPanel, army_description, upkeep_cost_text
from .intel import view_for, ensure_intel, refresh_intel, UNKNOWN, VISIBLE
from .reports import forecast_attack, forecast_shot, shot_targets
from .statistics import finalize_game
from .records import RecordManager, RecordError
from .scenarios import scenario_catalog, build_scenario, restart_scenario, scenario_status
from .text_history import text_histories
from .shortcuts import ShortcutRouter
from .turns import pending_turn_phases


def play_sound(kind: str) -> None:
    """Асинхронный звук: Beep задерживал обработку событий на каждом ходе ИИ."""
    if winsound is not None:
        alias = "SystemHand" if kind == "error" else "SystemAsterisk"
        try:
            winsound.PlaySound(alias, winsound.SND_ALIAS | winsound.SND_ASYNC
                               | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass


class StrategyGame:
    def __init__(self, root: tk.Tk, *, prompt_new_game=True, maximize=True,
                 save_dir=None, autosave=True, records_path=None, initial_state=None,
                 initial_presentation=None, application=None, manage_window=True,
                 require_ready=False, initial_mode="running"):
        self.root = root
        self.application = application
        self.text_histories = text_histories(root)
        self.presentation_mode = initial_mode
        root.title("Захват территорий — большая карта")
        root.configure(bg="#1e1e2e")
        root.resizable(True, True)
        root.minsize(min(860, root.winfo_screenwidth()), min(560, root.winfo_screenheight()))
        if manage_window:
            root.geometry(f"{int(root.winfo_screenwidth() * .92)}x{int(root.winfo_screenheight() * .88)}")
        self._fullscreen = False
        self._window_state, self._window_geometry = "normal", ""
        if maximize:
            self._maximize_window()
        self.state = initial_state if initial_state is not None else GameState(BoardModel())
        self.rules = Rules(self.state.settings)
        self.camera = Camera(self.board.size)
        self.selected = self.hover_cell = None
        self.selected_cells = set()
        self._attack_preview = self._rally_source = self._group_target = None
        self._spy_target_mode = False
        self._shoot_target_mode = False
        self._building_context = False
        self._build_kind = None
        self._logistics_pick = None
        self._shot_targets, self._shot_cache_key = (), None
        self.map_layers = {"owners": True, "resources": True, "routes": True, "threats": False, "supply": False}
        self.float_texts = []
        self._render_after = self._float_after = self._ai_after = self._pan_after = self._orders_after = None
        self._orders_busy = False
        self._orders_pending_ids = deque()
        self._ai_turn_token = None
        self._ai_controller = self._ai_controller_token = None
        self._planning_serial = 0
        self._collapsed_events = 0
        self._render_flags = set()
        self._generation = 0
        self._keys = set()
        self._space_down = False
        self._drag = self._left_press = self._pointer = None
        self._left_moved = False
        self._setup_dialog = None
        self._handoff_pending = None
        self._curtain_frame = None
        self._player_views = {}
        self._view_cache = None
        self._menu_states = None
        self._save_executor = None
        self._save_future = None
        self._save_state = None
        self._save_serial = 0
        self._save_poll_after = None
        self._startup_after = None
        self._pending_display_options = {}
        self._handoff_ready_requested = False
        self.save_dir = Path(save_dir) if save_dir is not None else Path(__file__).resolve().parents[1] / "saves"
        self._records_path_override = Path(records_path) if records_path is not None else None
        self.autosave_enabled = autosave
        self._autosaves = saves.AutoSaveManager(self.save_dir, slots=3)
        self._pending_saves = deque()
        self._io_dialog = self._applying_action = False
        self._continue_available = False
        self._minimap_revision = None
        self.minimap_background_updates = 0
        self._build_ui()
        self.renderer = MapRenderer(self.canvas)
        self._minimap_raster = WorldRaster()
        self.orders = OrdersEngine(self.state, self.rules)
        self.panels = PanelController(self)
        self.stats_panel = StatisticsPanel(self)
        self._bind_input()
        if initial_state is None:
            self.reset_game()
        else:
            if not self._install_loaded(saves.LoadedGame(initial_state, initial_presentation or {}),
                                        require_ready=require_ready, presentation_mode=initial_mode):
                raise ValueError(self.save_status.get())
        self._refresh_continue()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if prompt_new_game:
            self._startup_after = root.after_idle(self._prompt_start)

    def _prompt_start(self):
        self._startup_after = None
        self.new_game_dialog()

    @property
    def board(self):
        return self.state.board

    @board.setter
    def board(self, board):
        self.state.board = board
        self.state.settings = board.settings
        self.rules = Rules(self.state.settings)
        self.orders = OrdersEngine(self.state, self.rules)

    @property
    def turn(self):
        """Legacy round counter; state separately records every faction turn."""
        return self.state.round_number

    @turn.setter
    def turn(self, value):
        self.state.round_number = value

    def _legacy_faction(self, preferred):
        return self.state.factions.get(preferred, self.state.current_faction)

    @property
    def gold(self):
        return self._legacy_faction(PLAYER).gold

    @gold.setter
    def gold(self, value):
        self._legacy_faction(PLAYER).gold = value

    @property
    def ai_gold(self):
        return self._legacy_faction(AI).gold

    @ai_gold.setter
    def ai_gold(self, value):
        self._legacy_faction(AI).gold = value

    @property
    def actor(self):
        return self.state.current_actor

    @property
    def handoff_active(self):
        return self._handoff_pending is not None or self.state.phase == "handoff"

    @property
    def records_path(self):
        return self._records_path_override or self.save_dir / "records.json"

    @property
    def saving_active(self):
        return self._save_future is not None and self._save_state is self.state

    @property
    def paused(self):
        return self.presentation_mode != "running"

    def pause_session(self, *, mode="paused"):
        if mode not in {"paused", "menu"}:
            raise ValueError("Некорректный режим меню.")
        self.presentation_mode = mode
        self._handoff_ready_requested = False
        for name in ("_ai_after", "_orders_after"):
            self._cancel_after(name)
        if not self.saving_active:
            planner, self._planner = self._planner, None
            if planner is not None:
                planner.pause()
        self._clear_keys()
        self._clear_shot_mode()
        if self.panels.window is not None:
            self.panels.window.withdraw()
        self.stats_panel.close()
        self.end_turn_btn.config(state=tk.DISABLED)
        self._flush_pending_saves()

    def resume_session(self):
        if not self.paused:
            return
        self.presentation_mode = "running"
        if not self.saving_active:
            self._begin_actor()

    def pause_game(self):
        self.pause_session()
        if self.application is not None:
            self.application.show_pause()
        return "break"

    def _default_viewer(self):
        return next((f.id for f in self.state.factions.values() if f.controller == "human"),
                    next(iter(self.state.factions)))

    def _maximize_window(self):
        try:
            self.root.state("zoomed")
        except tk.TclError:
            try:
                self.root.attributes("-zoomed", True)
            except tk.TclError:
                pass  # Уже задан большой размер для WM без поддержки maximized.

    def _build_ui(self):
        menu = tk.Menu(self.root, tearoff=False)
        self._root_menu = menu
        self.file_menu = tk.Menu(menu, tearoff=False)
        self.file_menu.add_command(label="Сохранить…", command=self.request_save)
        self.file_menu.add_command(label="Загрузить…", command=(self.application.load_catalog if self.application else self.load_game))
        self.file_menu.add_command(label="Продолжить последнее", command=(self.application.continue_game if self.application else self.continue_game),
                                   state=tk.DISABLED)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="Пауза", command=self.pause_game)
        if self.application is not None:
            self.file_menu.add_command(label="Главное меню", command=self.application.show_main)
        menu.add_cascade(label="Файл", menu=self.file_menu)
        controls = tk.Menu(menu, tearoff=False)
        controls.add_command(label="Инспектор / количество войск", command=lambda: self.panels.show_inspector())
        controls.add_command(label="Экономика", command=lambda: self.panels.show_economy())
        controls.add_command(label="Владения", command=lambda: self.panels.show_owned())
        controls.add_command(label="Уведомления", command=lambda: self.panels.show_notifications())
        controls.add_command(label="Ваша история / графики", command=lambda: self.stats_panel.show("history"))
        controls.add_command(label="Итоги партии", command=lambda: self.stats_panel.show("results"))
        controls.add_command(label="Рекорды", command=lambda: self.stats_panel.show("records"))
        controls.add_command(label="Разведать область…", command=self.choose_spy)
        controls.add_command(label="Выстрел выбранной армии…", command=self.begin_shot_mode)
        self._combat_controls_menu = controls
        self._shoot_menu_index = controls.index("end")
        controls.add_command(label="Строительство (1 / 2 / 3)…", command=self.begin_build_mode)
        self._building_menu_index = controls.index("end")
        controls.add_command(label="Постоянные маршруты снабжения…", command=lambda: self.panels.show_network())
        self._network_menu_index = controls.index("end")
        self._attack_mode_var = tk.StringVar(self.root, value="annex")
        self.war_available = hasattr(self.state.settings, "pillage_loot")
        if self.war_available:
            attack_menu = tk.Menu(controls, tearoff=False)
            attack_menu.add_radiobutton(label="Присоединять сектор", variable=self._attack_mode_var, value="annex")
            attack_menu.add_radiobutton(label="Грабить при захвате", variable=self._attack_mode_var, value="pillage")
            controls.add_cascade(label="Режим атаки", menu=attack_menu)
        controls.add_separator()
        controls.add_command(label="Сохранить выбранные армии как группу…", command=self.save_selected_group)
        controls.add_command(label="Отправить сохранённую группу…", command=self.choose_group_target)
        controls.add_command(label="Отменить маршруты", command=self.cancel_orders)
        controls.add_command(label="Очистить выбор", command=self.clear_selection)
        menu.add_cascade(label="Управление", menu=controls)
        camera_menu = tk.Menu(menu, tearoff=False)
        camera_menu.add_command(label="Исходная база", command=lambda: self.jump_bookmark("base"))
        camera_menu.add_command(label="Ваша текущая столица", command=self.focus_capital)
        self._capital_menu = camera_menu
        camera_menu.add_command(label="Выбранная армия", command=lambda: self.jump_bookmark("army"))
        camera_menu.add_command(label="Запомнить вид", command=self.save_bookmark)
        camera_menu.add_command(label="К сохранённому виду", command=lambda: self.jump_bookmark("user"))
        camera_menu.add_command(label="Предыдущий вид", command=lambda: self.jump_bookmark("previous"))
        menu.add_cascade(label="Камера", menu=camera_menu)
        layers = tk.Menu(menu, tearoff=False)
        self._layers_menu = layers
        self._layer_vars = {}
        for key, title in (("owners", "Владельцы"), ("resources", "Шахты"),
                           ("routes", "Маршруты"), ("threats", "Известные угрозы"), ("supply", "Моё снабжение")):
            variable = tk.BooleanVar(self.root, value=self.map_layers[key])
            self._layer_vars[key] = variable
            layers.add_checkbutton(label=title, variable=variable,
                                    command=lambda name=key: self.set_layer(name, self._layer_vars[name].get()))
            if key == "supply":
                self._supply_layer_index = layers.index("end")
        menu.add_cascade(label="Слои", menu=layers)
        display_menu = tk.Menu(menu, tearoff=False)
        self._speed_var = tk.StringVar(self.root, value=self.state.settings.display_speed)
        self._sound_var = tk.BooleanVar(self.root, value=self.state.settings.sound_enabled)
        for value, label in (("normal", "Обычная скорость"), ("accelerated", "Ускоренная"),
                              ("fast", "Быстрая")):
            display_menu.add_radiobutton(label=label, variable=self._speed_var, value=value,
                                         command=lambda speed=value: self.set_display_options(speed=speed))
        display_menu.add_separator()
        display_menu.add_checkbutton(label="Звуки", variable=self._sound_var,
                                      command=lambda: self.set_display_options(sound=self._sound_var.get()))
        menu.add_cascade(label="Отображение", menu=display_menu)
        self._scenario_menu = tk.Menu(menu, tearoff=False)
        self._scenario_menu.add_command(label="Выбрать учебный сценарий…", command=self.scenario_dialog)
        self._scenario_menu.add_command(label="Начать урок заново", command=self.restart_lesson, state=tk.DISABLED)
        menu.add_cascade(label="Уроки", menu=self._scenario_menu)
        self.root.configure(menu=menu)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        top = tk.Frame(self.root, bg="#1e1e2e", padx=12, pady=8)
        top.grid(row=0, column=0, sticky="ew")
        cfg = dict(bg="#1e1e2e", fg="#cdd6f4", font=("Segoe UI", 11, "bold"))
        self.turn_lbl = tk.Label(top, **cfg)
        self.gold_lbl = tk.Label(top, **{**cfg, "fg": "#f9e2af"})
        self.score_lbl = tk.Label(top, **cfg)
        for label in (self.turn_lbl, self.gold_lbl, self.score_lbl):
            label.pack(side=tk.LEFT, padx=(0, 16))
        tk.Button(top, text="Новая партия", command=self.new_game_dialog).pack(side=tk.RIGHT)
        tk.Button(top, text="F11", command=self.toggle_fullscreen).pack(side=tk.RIGHT, padx=8)

        main = tk.Frame(self.root, bg="#1e1e2e")
        main.grid(row=1, column=0, sticky="nsew", padx=12)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(main, bg=BACKGROUND, highlightthickness=0, takefocus=True)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        side = tk.Frame(main, bg="#1e1e2e", padx=10)
        side.grid(row=0, column=1, sticky="ns")
        tk.Label(side, text="Миникарта", **cfg).pack(pady=(0, 6))
        self.mini_size, self.mini_pad = 208, 6
        extent = self.mini_size + 2 * self.mini_pad
        self.minimap = tk.Canvas(side, width=extent, height=extent, bg=BACKGROUND,
                                 highlightthickness=0)
        self.minimap.pack()
        self._mini_image = self.minimap.create_image(self.mini_pad, self.mini_pad, anchor=tk.NW)
        self._mini_starts = [self.minimap.create_rectangle(0, 0, 0, 0, outline="white",
                                                          state=tk.HIDDEN)
                             for _ in range(8)]
        self._mini_view = self.minimap.create_rectangle(0, 0, 0, 0, outline="#f9e2af", width=2)
        self._mini_capital = self.minimap.create_polygon(0, 0, 0, 0, fill="#ffe08a", outline="#11111b", state=tk.HIDDEN)
        self.minimap.bind("<Button-1>", self.on_minimap_click)
        self.view_lbl = tk.Label(side, **{**cfg, "font": ("Segoe UI", 10)})
        self.view_lbl.pack(pady=8)
        seed_row = tk.Frame(side, bg="#1e1e2e")
        seed_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(seed_row, text="Seed", bg="#1e1e2e", fg="#a6adc8").pack(side=tk.LEFT)
        self.seed_var = tk.StringVar(self.root)
        self.seed_entry = ttk.Entry(seed_row, textvariable=self.seed_var, width=13, state="readonly")
        self.seed_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self.copy_seed_btn = tk.Button(seed_row, text="Копия", command=self.copy_seed)
        self.copy_seed_btn.pack(side=tk.RIGHT)
        tk.Button(side, text="К вашей территории", command=self.focus_player).pack(fill=tk.X)
        self.legend_lbl = tk.Label(side, bg="#1e1e2e", fg="#a6adc8", justify=tk.LEFT,
                                    font=("Segoe UI", 9), wraplength=220)
        self.legend_lbl.pack(anchor="w", pady=6)

        self.hint_lbl = tk.Label(self.root, text="", bg="#181825", fg="#94e2d5",
                                 font=("Segoe UI", 9), anchor="w", padx=12, pady=5)
        self.hint_lbl.grid(row=2, column=0, sticky="ew")
        bottom = tk.Frame(self.root, bg="#1e1e2e", padx=12, pady=8)
        bottom.grid(row=3, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        self.status_lbl = tk.Label(bottom, text="", bg="#1e1e2e", fg="#a6adc8",
                                   font=("Segoe UI", 9), anchor="w")
        self.status_lbl.grid(row=0, column=0, sticky="ew")
        self.end_turn_btn = tk.Button(bottom, text="Завершить ход ➔", command=self.end_turn,
                                      bg="#a6e3a1", fg="#11111b",
                                      font=("Segoe UI", 10, "bold"), padx=14, pady=4)
        self.end_turn_btn.grid(row=0, column=1)
        self.save_status = tk.StringVar(self.root)
        self.save_status_lbl = tk.Label(bottom, textvariable=self.save_status, bg="#1e1e2e",
                                         fg="#94a3b8", font=("Segoe UI", 8), anchor="w")
        self.save_status_lbl.grid(row=1, column=0, sticky="ew")
        self.undo_hire_btn = ttk.Button(bottom, text="Отменить наём · Ctrl+Z", command=self.undo_hire)
        self.undo_hire_btn.grid(row=1, column=1, sticky="e", pady=(4, 0))
        self.undo_reason = tk.StringVar(self.root)
        ttk.Label(bottom, textvariable=self.undo_reason, wraplength=800).grid(row=2, column=0, columnspan=2, sticky="w")
        self.finance_text = tk.StringVar(self.root)
        ttk.Label(bottom, textvariable=self.finance_text, wraplength=800).grid(row=3, column=0, columnspan=2, sticky="w")
        bottom.bind("<Configure>", lambda e: self.status_lbl.config(wraplength=max(200, e.width - 210)))
        self.scenario_goal_lbl = tk.Label(self.root, text="", bg="#181825", fg="#f9e2af",
                                          justify=tk.LEFT, anchor="w", wraplength=800, padx=12, pady=5,
                                          font=("Segoe UI", 9))
        self.scenario_goal_lbl.grid(row=4, column=0, sticky="ew")
        self.scenario_goal_lbl.grid_remove()

    def _bind_input(self):
        for sequence, callback in (
            ("<Configure>", self._on_canvas_resize),
            ("<ButtonPress-1>", self._on_left_press),
            ("<ButtonRelease-1>", self._on_left_release),
            ("<ButtonPress-2>", self._on_middle_press),
            ("<ButtonRelease-2>", self._on_middle_release),
            ("<Button-3>", self.on_right_click),
            ("<Motion>", self.on_mouse_move),
            ("<Leave>", self._on_leave),
            ("<MouseWheel>", self.on_wheel),
            ("<Button-4>", self.on_wheel),
            ("<Button-5>", self.on_wheel),
        ):
            self.canvas.bind(sequence, callback)
        self.root.bind("<KeyPress>", self._on_key_press)
        self.root.bind("<KeyRelease>", self._on_key_release)
        self.root.bind("<FocusOut>", self._on_focus_out)
        self.root.bind("<F11>", self.toggle_fullscreen)
        self.root.bind("<Escape>", self._on_escape)
        if self.application is None:
            self.shortcuts = ShortcutRouter(self.root, lambda: self)
        self.text_histories.register_tree(self.root)
        self.root._strategy_shortcut_router.register_tree(self.root)

    def new_game_dialog(self):
        if self.application is not None:
            return self.application.new_game()
        if self.handoff_active:
            return
        if self._setup_dialog and self._setup_dialog.winfo_exists():
            self._setup_dialog.lift()
            return
        self._discard_pending_saves("Отложенное сохранение отменено при выборе новой партии.")
        self._clear_keys()
        dialog = self._setup_dialog = tk.Toplevel(self.root)
        dialog.title("Новая партия — размер карты")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        frame = tk.Frame(dialog, padx=26, pady=20)
        frame.pack()
        tk.Label(frame, text="Выберите размер карты", font=("Segoe UI", 12, "bold")).pack(pady=(0, 10))
        value = tk.IntVar(dialog, value=self.board.size if self.board.size in MAP_SIZES else DEFAULT_MAP_SIZE)
        for size in MAP_SIZES:
            tk.Radiobutton(frame, text=f"{size} × {size}", variable=value, value=size).pack(anchor="w")
        seed_row = tk.Frame(frame)
        seed_row.pack(fill=tk.X, pady=(8, 0))
        tk.Label(seed_row, text="Seed:").pack(side=tk.LEFT)
        seed = tk.StringVar(dialog, value="")
        seed_input = ttk.Entry(seed_row, textvariable=seed, width=28)
        seed_input.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
        tk.Label(frame, text="Пусто — случайная карта; можно ввести число или текст.",
                 fg="#626262", wraplength=320, justify=tk.LEFT).pack(anchor="w", pady=(2, 0))
        mode = spacing = None
        if hasattr(self.state.settings, "start_mode"):
            start_row = tk.Frame(frame)
            start_row.pack(fill=tk.X, pady=(8, 0))
            mode = tk.StringVar(dialog, value=self.state.settings.start_mode)
            spacing = tk.StringVar(dialog, value=str(self.state.settings.min_start_distance))
            tk.Radiobutton(start_row, text="Одна клетка", variable=mode, value="single").pack(side=tk.LEFT)
            tk.Radiobutton(start_row, text=f"Район ({self.state.settings.district_size} клетки)",
                           variable=mode, value="district").pack(side=tk.LEFT, padx=(4, 10))
            tk.Label(start_row, text="Интервал баз:").pack(side=tk.LEFT)
            tk.Spinbox(start_row, from_=1, to=1024, width=5, textvariable=spacing).pack(side=tk.LEFT, padx=4)
        count = tk.IntVar(dialog, value=len(self.state.factions))
        count_row = tk.Frame(frame)
        count_row.pack(fill=tk.X, pady=(10, 4))
        tk.Label(count_row, text="Количество сторон:").pack(side=tk.LEFT)
        tk.Spinbox(count_row, from_=2, to=8, width=4, textvariable=count).pack(side=tk.RIGHT)
        slots = tk.Frame(frame)
        slots.pack(fill=tk.X)
        slot_vars, slot_rows, slot_traits = [], [], []
        existing = list(self.state.factions.values())
        for index in range(8):
            faction = existing[index] if index < len(existing) else None
            row = tk.Frame(slots)
            row.grid(row=index % 4, column=index // 4, sticky="ew", pady=2, padx=(0, 8))
            identity = tk.Frame(row)
            identity.pack(fill=tk.X)
            name = tk.StringVar(dialog, value=faction.name if faction else f"Сторона {index + 1}")
            controller = tk.StringVar(dialog, value="Человек" if faction and faction.controller == "human"
                                      else "ИИ")
            tk.Label(identity, text=f"{index + 1}.", width=2).pack(side=tk.LEFT)
            tk.Entry(identity, textvariable=name, width=18).pack(side=tk.LEFT, padx=4)
            ttk.Combobox(identity, textvariable=controller, values=("Человек", "ИИ"),
                         state="readonly", width=10).pack(side=tk.LEFT)
            traits = tk.Frame(row)
            traits.pack(fill=tk.X, pady=(2, 4))
            difficulty = tk.StringVar(dialog, value="Новичок" if faction and faction.difficulty in
                                       {"novice", "easy"} else "Тактик")
            personality_names = {"aggressor": "Агрессор", "economist": "Экономист", "defender": "Защитник"}
            personality = tk.StringVar(dialog, value=personality_names.get(
                                        faction.personality if faction else "economist", "Экономист"))
            difficulty_combo = ttk.Combobox(traits, textvariable=difficulty, values=("Новичок", "Тактик"),
                                             state="readonly", width=12)
            difficulty_combo.pack(side=tk.LEFT, padx=(25, 4))
            personality_combo = ttk.Combobox(traits, textvariable=personality,
                                              values=("Агрессор", "Экономист", "Защитник"),
                                              state="readonly", width=12)
            personality_combo.pack(side=tk.LEFT)
            def update_traits(*_, variable=controller, widgets=(difficulty_combo, personality_combo)):
                for widget in widgets:
                    widget.configure(state="readonly" if variable.get() == "ИИ" else "disabled")
            controller.trace_add("write", update_traits)
            update_traits()
            slot_vars.append((name, controller))
            slot_traits.append((difficulty, personality))
            slot_rows.append(row)

        def resize_slots(*_):
            try:
                total = count.get()
            except tk.TclError:
                return
            for index, row in enumerate(slot_rows):
                row.grid() if index < total else row.grid_remove()

        count.trace_add("write", resize_slots)
        resize_slots()
        self._setup_vars = dict(size=value, seed=seed, seed_entry=seed_input,
                                count=count, slots=slot_vars, traits=slot_traits,
                                start_mode=mode, spacing=spacing)

        def dismiss():
            dialog.grab_release()
            dialog.destroy()
            self._setup_dialog = None
            self.canvas.focus_set()

        def start():
            size = value.get()
            try:
                seed_value = self.parse_seed(seed.get())
                total = count.get()
                if not 2 <= total <= 8:
                    raise ValueError
            except json.JSONDecodeError:
                messagebox.showerror("Новая партия", "Проверьте кавычки в строке seed.", parent=dialog)
                return
            except (tk.TclError, ValueError):
                messagebox.showerror("Новая партия", "Выберите от 2 до 8 сторон.", parent=dialog)
                return
            try:
                options = dict(map_size=size, seed=seed_value, generator_version=GENERATOR_VERSION)
                if mode is not None:
                    options.update(start_mode=mode.get(), min_start_distance=int(spacing.get()))
                base_settings = (replace(GameSettings(), display_speed=self.state.settings.display_speed,
                                          sound_enabled=self.state.settings.sound_enabled)
                                 if self.state.scenario else self.state.settings)
                settings = replace(base_settings, **options)
                personalities = {"Агрессор": "aggressor", "Экономист": "economist", "Защитник": "defender"}
                factions = [Faction(index + 1, name.get().strip() or f"Сторона {index + 1}",
                                    controller="human" if controller.get() == "Человек" else "bot",
                                    gold=settings.initial_gold,
                                    difficulty="novice" if slot_traits[index][0].get() == "Новичок" else "tactician",
                                    personality=personalities[slot_traits[index][1].get()])
                            for index, (name, controller) in enumerate(slot_vars[:total])]
                self.reset_game(size, factions=factions, settings=settings)
            except (ValueError, tk.TclError) as error:
                messagebox.showerror("Новая партия", str(error), parent=dialog)
                return
            dismiss()

        buttons = tk.Frame(frame)
        buttons.pack(pady=(16, 0))
        tk.Button(buttons, text="Начать", command=start, width=12).pack(side=tk.LEFT, padx=4)
        tk.Button(buttons, text="Отмена", command=dismiss, width=12).pack(side=tk.LEFT)
        if self._continue_available:
            def continue_saved():
                dismiss()
                self.continue_game()
            tk.Button(buttons, text="Продолжить", command=continue_saved).pack(side=tk.LEFT, padx=4)
        dialog.protocol("WM_DELETE_WINDOW", dismiss)
        dialog.bind("<Escape>", lambda _e: dismiss())
        dialog.bind("<Return>", lambda _e: start())
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.grab_set()
        dialog.focus_set()

    @staticmethod
    def parse_seed(text):
        text = text.strip()
        if not text:
            return None
        if text.startswith('"'):
            value = json.loads(text)
            if not isinstance(value, str):
                raise ValueError("Seed должен быть строкой или целым числом.")
            return value
        return int(text) if re.fullmatch(r"[+-]?[0-9]+", text) else text

    @staticmethod
    def format_seed(seed):
        # Кавычки сохраняют тип: текстовый "123" и числовой 123 — разные карты.
        return json.dumps(seed, ensure_ascii=False) if isinstance(seed, str) else str(seed)

    def copy_seed(self):
        if self.handoff_active:
            return None
        value = self.format_seed(self.state.settings.seed)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
        except tk.TclError:
            self.status_lbl.config(text="Буфер обмена недоступен. Seed можно выделить в поле.")
            return None
        self.status_lbl.config(text="Seed текущей карты скопирован.")
        return value

    def _refresh_panels(self, result=None):
        if hasattr(self, "panels"):
            self.panels.refresh(result)
        if hasattr(self, "stats_panel") and self.stats_panel.window is not None \
                and self.stats_panel.window.winfo_viewable():
            self.stats_panel.refresh()
        self._update_scenario_label()

    def _update_scenario_label(self):
        lesson = scenario_status(self.state)
        if self.handoff_active or lesson is None:
            self.scenario_goal_lbl.config(text="")
            self.scenario_goal_lbl.grid_remove()
            self._scenario_menu.entryconfigure(1, state=tk.DISABLED if lesson is None else tk.NORMAL)
            return
        outcome = {"running": "Урок", "won": "Урок пройден", "lost": "Урок не пройден"}[lesson["status"]]
        text = (f"{outcome}: {lesson['title']} · ваших ходов: {lesson['completed_own_turns']}"
                f"/{lesson['max_own_turns']} · осталось: {lesson['turns_left']}\n{lesson['goal']}")
        if lesson["status"] != "running":
            text += "\n" + lesson["message"]
        self.scenario_goal_lbl.config(text=text, wraplength=max(400, self.root.winfo_width() - 24))
        self.scenario_goal_lbl.grid()
        self._scenario_menu.entryconfigure(1, state=tk.NORMAL)

    def scenario_dialog(self):
        if self.handoff_active:
            return
        if self._setup_dialog is not None:
            self._setup_dialog.lift()
            return
        self._clear_keys()
        catalog = scenario_catalog()
        dialog = self._setup_dialog = tk.Toplevel(self.root)
        dialog.title("Учебные сценарии")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        frame = tk.Frame(dialog, padx=22, pady=18)
        frame.pack()
        tk.Label(frame, text="Короткие уроки на правилах обычной игры",
                 font=("Segoe UI", 12, "bold")).pack(pady=(0, 10))
        choice = tk.StringVar(dialog, value=catalog[0]["id"])
        detail = tk.StringVar(dialog)
        def explain():
            lesson = next(item for item in catalog if item["id"] == choice.get())
            detail.set(f"{lesson['description']}\n\nЦель: {lesson['goal']}\n"
                       f"Доступно ваших ходов: {lesson['max_own_turns']}. "
                       "В обычной партии ограничения ходов нет.")
        for lesson in catalog:
            tk.Radiobutton(frame, text=lesson["title"], variable=choice, value=lesson["id"],
                           command=explain).pack(anchor="w")
        tk.Label(frame, textvariable=detail, justify=tk.LEFT, wraplength=540).pack(pady=12, fill=tk.X)
        explain()
        def dismiss():
            dialog.grab_release()
            dialog.destroy()
            self._setup_dialog = None
            self.canvas.focus_set()
        buttons = tk.Frame(frame)
        buttons.pack()
        tk.Button(buttons, text="Начать урок", command=lambda: self.start_lesson(choice.get())).pack(side=tk.LEFT, padx=6)
        tk.Button(buttons, text="Отмена", command=dismiss).pack(side=tk.LEFT)
        self._scenario_choice = choice
        dialog.protocol("WM_DELETE_WINDOW", dismiss)
        dialog.bind("<Escape>", lambda _e: dismiss())
        dialog.update_idletasks()
        dialog.grab_set()
        dialog.focus_set()

    def _install_lesson(self, state):
        lesson = scenario_status(state)
        camera = Camera(state.board.size, self.camera.width, self.camera.height)
        focus = lesson["focus"]
        camera.center_on(focus[1] + .5, focus[0] + .5)
        presentation = {"viewer_id": lesson["human_id"],
                        "camera": {"x": camera.x, "y": camera.y, "zoom": camera.zoom},
                        "attack_mode": "annex"}
        return self._install_loaded(saves.LoadedGame(state, presentation))

    def start_lesson(self, identifier):
        if self.handoff_active:
            return False
        try:
            state = build_scenario(identifier)
        except ValueError as error:
            self.status_lbl.config(text=str(error))
            return False
        return self._install_lesson(state)

    def restart_lesson(self):
        if self.handoff_active or not self.state.scenario:
            return False
        state = restart_scenario(self.state)
        return self._install_lesson(state)

    def _view(self):
        if self.handoff_active:
            raise RuntimeError("Обзор закрыт до передачи хода.")
        entry = self.state.intel.get(self.viewer_id, {})
        runtime = getattr(self.state, "_intel_runtime", None)
        key = (self.state, self.viewer_id, entry.get("revision"), entry.get("world_revision"),
               getattr(runtime, "epoch", None), getattr(self.board, "_intel_epoch", 0),
               len(getattr(self.board, "_intel_deltas", ())))
        if self._view_cache is not None and self._view_cache[0] == key:
            return self._view_cache[1]
        view = view_for(self.state, self.viewer_id)
        key = (self.state, self.viewer_id, view.revision, view.world_revision, view.epoch,
               getattr(self.board, "_intel_epoch", 0), len(getattr(self.board, "_intel_deltas", ())))
        self._view_cache = (key, view)
        return view

    def _remember_player_view(self):
        self._player_views[self.viewer_id] = {"camera": self._view_snapshot(),
                                               "layers": dict(self.map_layers),
                                               "attack_mode": self._attack_mode_var.get()}

    @staticmethod
    def _decode_player_views(data, state):
        if data == {}:
            data = []
        if not isinstance(data, list):
            raise ValueError("Неверные профили камер игроков.")
        result = {}
        for item in data:
            if not isinstance(item, dict):
                raise ValueError("Неверный профиль камеры.")
            viewer, profile = item.get("viewer"), item.get("profile")
            if (type(viewer) not in (str, int) or viewer not in state.factions
                    or viewer in result or not isinstance(profile, dict)):
                raise ValueError("Неверный наблюдатель профиля камеры.")
            camera, layers = profile.get("camera"), profile.get("layers", {})
            if not isinstance(camera, dict) or not all(
                    isinstance(camera.get(key), (int, float)) and not isinstance(camera[key], bool)
                    and math.isfinite(camera[key]) for key in ("x", "y", "zoom")):
                raise ValueError("Неверные координаты профиля камеры.")
            if not MIN_ZOOM <= camera["zoom"] <= MAX_ZOOM:
                raise ValueError("Неверный масштаб профиля камеры.")
            if (not isinstance(layers, dict) or any(
                    key not in {"owners", "resources", "routes", "threats", "supply"} or not isinstance(value, bool)
                    for key, value in layers.items())
                    or profile.get("attack_mode", "annex") not in {"annex", "pillage"}):
                raise ValueError("Неверные параметры профиля камеры.")
            result[viewer] = {"camera": dict(camera), "layers": dict(layers),
                              "attack_mode": profile.get("attack_mode", "annex")}
        return result

    def _restore_player_view(self, viewer):
        profile = self._player_views.get(viewer, {})
        profile = profile if isinstance(profile, dict) else {}
        camera = Camera(self.board.size, self.camera.width, self.camera.height)
        start = self.state.factions[viewer].start
        if start is not None:
            camera.center_on(start[1] + .5, start[0] + .5)
        values = profile.get("camera", {})
        if isinstance(values, dict) and all(
                isinstance(values.get(key), (int, float)) and not isinstance(values[key], bool)
                and math.isfinite(values[key]) for key in ("x", "y", "zoom")):
            camera.x, camera.y = values["x"], values["y"]
            camera.zoom = max(MIN_ZOOM, min(MAX_ZOOM, values["zoom"]))
            camera.clamp()
        self.camera = camera
        self.map_layers = {"owners": True, "resources": True, "routes": True, "threats": False, "supply": False}
        layers = profile.get("layers", {})
        if isinstance(layers, dict):
            self.map_layers.update({key: value for key, value in layers.items()
                                    if key in self.map_layers and isinstance(value, bool)})
        for key, value in self.map_layers.items():
            self._layer_vars[key].set(value)
        mode = profile.get("attack_mode", "annex")
        self._attack_mode_var.set(mode if mode in {"annex", "pillage"} else "annex")
        self._sync_world_controls()

    def _set_private_menu_state(self, hidden):
        end = self._root_menu.index("end")
        if end is None:
            return
        if hidden:
            if self._menu_states is None:
                self._menu_states = [self._root_menu.entrycget(index, "state") for index in range(end + 1)]
            for index in range(end + 1):
                self._root_menu.entryconfigure(index, state=tk.DISABLED)
        elif self._menu_states is not None:
            for index, value in enumerate(self._menu_states[:end + 1]):
                self._root_menu.entryconfigure(index, state=value)
            self._menu_states = None

    def _clear_private_scene(self):
        self._view_cache = None
        for name in ("_render_after", "_float_after", "_ai_after", "_orders_after"):
            self._cancel_after(name)
        self._render_flags.clear()
        self._clear_keys()
        self._planning_serial += 1
        self._ai_turn_token = None
        self._orders_pending_ids.clear()
        self._orders_busy = self._ai_waiting_for_orders = False
        self.float_texts.clear()
        self.selected = self.hover_cell = self._pointer = None
        self.selected_cells.clear()
        self._attack_preview = self._rally_source = self._group_target = None
        self._spy_target_mode = False
        self._clear_shot_mode()
        self._building_context, self._build_kind = False, None
        self.panels.reset_context()
        if self.panels.window is not None:
            self.panels.window.withdraw()
        if hasattr(self, "stats_panel"):
            self.stats_panel.close()
        self.canvas.delete("all")
        self.renderer = MapRenderer(self.canvas)
        self.minimap.delete("all")
        self._mini_image = self.minimap.create_image(self.mini_pad, self.mini_pad, anchor=tk.NW)
        self._mini_starts = [self.minimap.create_rectangle(0, 0, 0, 0, outline="white", state=tk.HIDDEN)
                             for _ in range(8)]
        self._mini_view = self.minimap.create_rectangle(0, 0, 0, 0, outline="#f9e2af", width=2, state=tk.HIDDEN)
        self._mini_capital = self.minimap.create_polygon(0, 0, 0, 0, fill="#ffe08a", outline="#11111b", state=tk.HIDDEN)
        self._mini_photo = None
        self._minimap_raster = WorldRaster()
        self._minimap_revision = None
        self.turn_lbl.config(text="Передача хода")
        self.gold_lbl.config(text="")
        self.score_lbl.config(text="")
        self.hint_lbl.config(text="")
        self.status_lbl.config(text="")
        self.view_lbl.config(text="")
        self.seed_var.set("")
        self.save_status.set("")
        self.undo_reason.set("")
        self.finance_text.set("")
        self.undo_hire_btn.state(["disabled"])
        self.scenario_goal_lbl.config(text="")
        self.scenario_goal_lbl.grid_remove()
        self.end_turn_btn.config(state=tk.DISABLED)
        self._attack_mode_var.set("annex")
        self.text_histories.clear()

    def _prepare_handoff(self):
        if self.state.phase == "finished" or self.state.winner is not None:
            return False
        incoming = self.state.current_actor
        faction = self.state.factions[incoming]
        humans = sum(f.controller == "human" for f in self.state.factions.values())
        if faction.controller != "human" or humans < 2:
            return False
        if not self.handoff_active and incoming == self.viewer_id:
            return False
        if self._handoff_pending is None:
            self._remember_player_view()
            self._handoff_pending = {"target": incoming, "previous_viewer": self.viewer_id}
        self.ai_busy = False
        self._show_handoff()
        return True

    def _show_handoff(self):
        if self._curtain_frame is not None and self._curtain_frame.winfo_exists():
            return
        if self._handoff_pending is None:
            self._handoff_pending = {"target": self.state.current_actor, "previous_viewer": self.viewer_id}
        if self._setup_dialog is not None:
            self._setup_dialog.grab_release()
            self._setup_dialog.destroy()
            self._setup_dialog = None
        self._clear_private_scene()
        self._set_private_menu_state(True)
        curtain = self._curtain_frame = tk.Frame(self.root, bg="#11111b")
        curtain.place(x=0, y=0, relwidth=1, relheight=1)
        curtain.lift()
        body = tk.Frame(curtain, bg="#11111b")
        body.place(relx=.5, rely=.5, anchor=tk.CENTER)
        target = self._handoff_pending["target"]
        name = self.state.factions[target].name[:60]
        tk.Label(body, text=f"Ход игрока: {name}", wraplength=520, bg="#11111b", fg="#cdd6f4",
                 font=("Segoe UI", 20, "bold")).pack(pady=(0, 16))
        tk.Label(body, text="Передайте устройство следующему игроку.\n"
                 "Нажмите «Готов», когда он сможет увидеть свой экран.",
                 bg="#11111b", fg="#a6adc8", justify=tk.CENTER, font=("Segoe UI", 11)).pack()
        self.ready_btn = tk.Button(body, text="Готов", command=self.ready_handoff,
                                    font=("Segoe UI", 14, "bold"), padx=28, pady=8)
        self.ready_btn.pack(pady=24)
        self.ready_btn.bind("<Return>", lambda _e: self.ready_handoff())
        self.ready_btn.focus_set()
        self.root.update_idletasks()

    def _dismiss_handoff(self):
        if self._curtain_frame is not None:
            self._curtain_frame.destroy()
            self._curtain_frame = None
        self._handoff_pending = None
        self._set_private_menu_state(False)

    def ready_handoff(self):
        if self._handoff_pending is None:
            return
        if self.saving_active:
            self._handoff_ready_requested = True
            self.ready_btn.config(text="Сохранение…")
            return
        target = self._handoff_pending["target"]
        if target != self.state.current_actor or self.state.factions[target].controller != "human":
            return
        self.viewer_id = target
        self._dismiss_handoff()
        self._restore_player_view(target)
        self.seed_var.set(self.format_seed(self.state.settings.seed))
        self.save_status.set("")
        self.canvas.focus_set()
        self.request_render("view", "world", "overlay", "hud", "orders")
        # Reveal only. All economic phases and dispatch issuance ran on the
        # closed candidate/turn transition, never on this Ready callback.
        self.ai_busy = False
        self._ai_turn_token = None
        self.end_turn_btn.config(state=tk.DISABLED if self.orders.active else tk.NORMAL)
        self.status_lbl.config(text=f"Ход: {self.state.current_faction.name}.")
        self._refresh_panels()
        if self.orders.active and not self.paused:
            generation, state = self._generation, self.state
            def continue_orders():
                self._orders_after = None
                if generation == self._generation and state is self.state and not self.handoff_active and not self.paused:
                    self._start_orders()
            self._orders_after = self.root.after(1, continue_orders)

    def attack_options(self):
        return {"pillage": True} if self._attack_mode_var.get() == "pillage" else {}

    def _invalidate_projection(self):
        self._view_cache = None
        self.canvas.itemconfigure("all", state=tk.HIDDEN)
        for ids in (*self.renderer.tiles.values(), *self.renderer.pool):
            self.canvas.itemconfigure(ids[2], text="")
        self.canvas.itemconfigure(self.renderer.overview_item, image="")
        self.renderer.overview_photo = None
        self.renderer.board = None
        self.renderer.mode = None
        self.renderer.raster.revision = None
        self.renderer.overview_revision = None
        self._minimap_raster.revision = None
        self._minimap_revision = None

    def set_display_options(self, *, speed=None, sound=None):
        values = {}
        if speed is not None:
            values["display_speed"] = speed
        if sound is not None:
            values["sound_enabled"] = bool(sound)
        if self.saving_active:
            replace(self.state.settings, **values)
            self._pending_display_options.update(values)
            return
        settings = replace(self.state.settings, **values)
        self.state.settings = self.board.settings = settings
        self.rules = Rules(settings)
        self.orders.rules = self.rules
        self._sync_display_options()
        if settings.display_speed == "fast":
            self._cancel_after("_float_after")
            for item in self.float_texts:
                self.canvas.delete(item["id"])
            self.float_texts.clear()

    def _sync_display_options(self):
        self._speed_var.set(self.state.settings.display_speed)
        self._sound_var.set(self.state.settings.sound_enabled)

    def _sync_world_controls(self):
        yellow = self.state.settings.rules_version >= 2
        enabled = yellow and self.state.settings.supply_enabled
        self._layers_menu.entryconfigure(self._supply_layer_index, state=tk.NORMAL if enabled else tk.DISABLED)
        self._capital_menu.entryconfigure(1, state=tk.NORMAL if enabled else tk.DISABLED)
        self._combat_controls_menu.entryconfigure(self._shoot_menu_index, state=tk.NORMAL if yellow else tk.DISABLED)
        self._combat_controls_menu.entryconfigure(self._building_menu_index, state=tk.NORMAL if yellow else tk.DISABLED)
        self._combat_controls_menu.entryconfigure(self._network_menu_index, state=tk.NORMAL if yellow else tk.DISABLED)
        if not enabled:
            self.map_layers["supply"] = False
            self._layer_vars["supply"].set(False)
        world = (("Лес / болото: цвет местности\nРека синяя, переправа светлая\n" +
                  ("★ Ваша текущая столица\nСнабжение: зелёный / красный\n" if enabled else "Снабжение отключено\n"))
                 if yellow else "Горы тёмные, шахты светлые\nСохранённые классические правила\nСнабжение и новые здания отключены\n")
        self.legend_lbl.config(text=world + "WASD / стрелки / СКМ: камера\nПробел + ЛКМ: камера\nКолесо: масштаб; ПКМ: маршрут\nF11: экран; Esc: назад / пауза")

    def _sound(self, kind):
        if self.state.settings.sound_enabled:
            play_sound(kind)

    def _ai_delay(self):
        return {"normal": 240, "accelerated": 50, "fast": 1}[self.state.settings.display_speed]

    def _order_delay(self):
        return {"normal": 70, "accelerated": 20, "fast": 1}[self.state.settings.display_speed]

    def clear_selection(self):
        self.selected = None
        self.selected_cells.clear()
        self._attack_preview = self._rally_source = self._group_target = None
        self._spy_target_mode = False
        self._clear_shot_mode()
        self.request_render("overlay", "orders")
        self._refresh_panels()

    def select_source(self, cell):
        if self.handoff_active:
            return False
        view = self._view()
        if (self.ai_busy or not view.is_visible(cell) or view.owner[cell[0]][cell[1]] != self.actor):
            return False
        self.selected = cell
        self.selected_cells = {cell}
        self.request_render("overlay", "orders")
        self._refresh_panels()
        return True

    def set_layer(self, name, enabled):
        if self.handoff_active:
            return
        if name not in self.map_layers:
            raise ValueError("Неизвестный слой карты.")
        if name == "supply" and (self.state.settings.rules_version < 2 or not self.state.settings.supply_enabled):
            enabled = False
        self.map_layers[name] = bool(enabled)
        self._layer_vars[name].set(bool(enabled))
        self.request_render("view", "world", "orders")

    def _view_snapshot(self):
        return {"x": self.camera.x, "y": self.camera.y, "zoom": self.camera.zoom}

    def _bookmarks(self):
        who = getattr(self, "viewer_id", self.actor)
        value = self.state.bookmarks.get(who)
        if not isinstance(value, dict):
            value = self.state.bookmarks[who] = {}
        return value

    def focus_cell(self, cell):
        if self.handoff_active:
            return False
        r, c = cell
        if not (0 <= r < self.board.size and 0 <= c < self.board.size):
            return False
        previous = self._view_snapshot()
        self.camera.center_on(c + .5, r + .5)
        if self._view_snapshot() != previous and not self.saving_active:
            self._bookmarks()["previous"] = previous
        self.request_render("view")
        return True

    def save_bookmark(self):
        if self.handoff_active or self.saving_active:
            return
        self._bookmarks()["user"] = self._view_snapshot()
        self.status_lbl.config(text="Текущий вид сохранён в закладку.")

    def jump_bookmark(self, name):
        if self.handoff_active:
            return False
        if name == "base":
            who = getattr(self, "viewer_id", self.actor)
            cell = self.state.factions[who].start
            return self.focus_cell(cell) if cell is not None else False
        if name == "army":
            if self.selected is None or self._view().owner[self.selected[0]][self.selected[1]] != self.viewer_id:
                self.status_lbl.config(text="Сначала выберите свою армию.")
                return False
            return self.focus_cell(self.selected)
        value = self.state.bookmarks.get(self.viewer_id, {}).get(name)
        if not isinstance(value, dict):
            self.status_lbl.config(text="Закладка ещё не задана.")
            return False
        try:
            x, y, zoom = (value[key] for key in ("x", "y", "zoom"))
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                   for v in (x, y, zoom)):
                raise ValueError
        except (KeyError, ValueError, OverflowError):
            self.status_lbl.config(text="Закладка содержит неверные координаты.")
            return False
        previous = self._view_snapshot()
        self.camera.x, self.camera.y = x, y
        self.camera.zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        self.camera.clamp()
        if self._view_snapshot() != previous and not self.saving_active:
            self._bookmarks()["previous"] = previous
        self.request_render("view")
        return True

    @staticmethod
    def _composition_options(composition=None, selection=None):
        options = {}
        if composition is not None:
            options["composition"] = composition
        if selection is not None:
            options["selection"] = selection
        return options

    def undo_hire(self):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over:
            return None
        preview = self.rules.forecast(self.state, Action("undo_recruit", self.actor))
        if not preview.ok:
            self.undo_reason.set(preview.reason)
            return preview
        return self._apply_action(Action("undo_recruit", self.actor))

    def confirm_attack(self, source, target, amount=None, *, composition=None, selection=None):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over or self.state.current_faction.controller != "human":
            return None
        self._clear_shot_mode()
        self.request_render("overlay", "orders")
        options = {**self.attack_options(), **self._composition_options(composition, selection)}
        action = Action("attack", self.actor, source=source, target=target, amount=amount, options=options)
        preview = forecast_attack(self.state, self.viewer_id, target, source=source, amount=amount,
                                  rules=self.rules, options=options)
        if not preview.ok:
            self.status_lbl.config(text=preview.reason)
            self._refresh_panels(preview)
            return preview
        combat = preview.combat
        generation, revision = self._generation, self.state.revision
        self._attack_preview = {"source": preview.source, "target": target,
                                "support_cells": getattr(combat, "support_cells", ()) if combat is not None else ()}
        self.request_render("orders")
        self.root.update_idletasks()
        message = (f"Отправить {'пехоту' if combat.unit_type == 'infantry' else 'воинов'}: {combat.committed}; в источнике останется {combat.source_remaining}.\n"
                   f"Защитник: {combat.defender_before}.\n"
                   f"{'Сектор будет захвачен' if combat.captured else 'Атака будет отбита'}; "
                   f"в секторе останется {combat.target_remaining}.\n"
                   f"Потери: ваши {combat.attacker_losses}, противника {combat.defender_losses}.") if combat is not None else (
                   f"Отправить воинов: {preview.amount}; в источнике останется {preview.source_remaining}.\n"
                   + (army_description(preview.selection) + "\n" if preview.selection else "")
                   + "Нет сведений о текущем гарнизоне противника.\nИсход боя и потери неизвестны.")
        if combat is not None and getattr(combat, "effective_defense", None) is not None:
            message += (f"\nЭффективная защита: {combat.defense_power} (+{combat.defense_percent:g}%). "
                        + "Бонус местности и форта. " + "; ".join(combat.defense_notes))
        if combat is not None:
            message += (f"\nСила атаки: {combat.attack_power}; сила защиты: {combat.defense_power}.\n"
                        + "; ".join(combat.attack_notes))
        mode = "Грабёж" if options.get("pillage") else "Аннексия"
        effect = ""
        if options.get("pillage"):
            effect = (f"При успешном первом грабеже сектора: +{self.state.settings.pillage_loot} монет, "
                      f"доход сектора приостановлен на {self.state.settings.pillage_turns} начисления.\n")
        note = getattr(preview, "reward_note", "")
        final = getattr(preview, "final_target_power", None)
        if combat is not None and final is not None and final != combat.target_remaining:
            note += f" Итоговая численность в секторе после награды: {final}."
        message = (f"Режим: {mode}.\n{effect}" + message + (f"\n\n{note}" if note else "")
                   + "\n\nПодтвердить атаку?")
        self._io_dialog = True
        try:
            accepted = messagebox.askyesno("Прогноз боя", message, parent=self.root)
        finally:
            self._io_dialog = False
            self._attack_preview = None
            self.request_render("orders")
        if not accepted:
            return None
        if generation != self._generation or revision != self.state.revision:
            self.status_lbl.config(text="Обстановка изменилась. Проверьте новый прогноз перед атакой.")
            return None
        self.selected = None
        self.selected_cells.clear()
        return self._apply_action(action)

    def _clear_shot_mode(self):
        self._shoot_target_mode = False
        self._shot_targets, self._shot_cache_key = (), None
        self._building_context, self._build_kind = False, None
        self._logistics_pick = None

    def apply_logistics_action(self, action):
        if (action.kind not in {"set_logistics", "pause_logistics", "cancel_logistics"}
                or self.handoff_active or self.saving_active or self.ai_busy or self.game_over
                or self.viewer_id != self.actor or self.state.current_faction.controller != "human"):
            return ActionResult(False, "Изменение сети доступно текущему игроку вне записи сохранения.", [], code="blocked")
        self._applying_action = True
        try:
            result = self.rules.apply(self.state, action)
        finally:
            self._applying_action = False
        return self._present_result(action, result, details_allowed=True)

    def choose_logistics_target(self, source, reserve=None):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.viewer_id != self.actor:
            return False
        self._clear_shot_mode()
        self._spy_target_mode = False
        self._rally_source = self._group_target = None
        self._logistics_pick = {"source": tuple(source), "reserve": dict(reserve or {})}
        self.status_lbl.config(text="Постоянный маршрут: щёлкните свою клетку назначения. Резерв по типам сохраняется; Esc/ПКМ отменяет.")
        return True

    def begin_build_mode(self):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over or self.state.settings.rules_version < 2:
            return False
        self._clear_shot_mode()
        self._building_context = True
        self._spy_target_mode = False
        self._rally_source = self._group_target = None
        cfg = self.state.settings
        self.status_lbl.config(text=f"Постройки: 1 — форт ({cfg.fort_cost}), 2 — казарма ({cfg.barracks_cost}), "
                                   f"3 — рынок ({cfg.market_cost}). Выберите свою клетку; Esc/ПКМ отменяет.")
        self.request_render("overlay", "orders")
        return True

    def choose_building_key(self, key):
        if not self._building_context or self.paused or self.handoff_active or self.saving_active or self.ai_busy:
            return
        self._build_kind = {"1": "build_fort", "2": "build_barracks", "3": "build_market"}[key]
        if self.selected is not None:
            view = self._view()
            if view.is_visible(self.selected) and view.owner[self.selected[0]][self.selected[1]] == self.actor:
                result = self._apply_action(Action(self._build_kind, self.actor, target=self.selected))
                if result.ok:
                    self._building_context, self._build_kind = False, None
                return
        self.status_lbl.config(text="Щёлкните свою проходимую клетку для постройки. Esc/ПКМ отменяет.")

    def _refresh_shot_targets(self):
        if not self._shoot_target_mode or self.selected is None or self.handoff_active or self.paused:
            return ()
        try:
            amount = self.panels.requested_amount()
            composition = self.panels.requested_composition()
        except ValueError:
            self._shot_targets = ()
            self._shot_cache_key = None
            return ()
        key = (self.state, self.state.revision, self.viewer_id, self.selected, amount,
               tuple(sorted(composition.items())) if composition is not None else None)
        if key != self._shot_cache_key:
            self._shot_targets = shot_targets(self.state, self.viewer_id, self.selected,
                                              amount=amount, composition=composition)
            self._shot_cache_key = key
        return self._shot_targets

    def begin_shot_mode(self):
        if (self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over
                or self.state.settings.rules_version < 2):
            return False
        view = self._view()
        if self.selected is None or view.owner[self.selected[0]][self.selected[1]] != self.actor:
            self.status_lbl.config(text="Сначала выберите свою армию со стрелками.")
            return False
        self._spy_target_mode = False
        self._building_context, self._build_kind = False, None
        self._rally_source = self._group_target = None
        self._shoot_target_mode = True
        self._shot_cache_key = None
        targets = self._refresh_shot_targets()
        self.status_lbl.config(text="Выберите видимого противника для выстрела. Зелёная рамка — доступная цель; Esc/ПКМ отменяет."
                               if targets else "Для выбранного состава нет доступных видимых целей выстрела. Esc/ПКМ отменяет.")
        self.request_render("overlay", "orders")
        return True

    def confirm_shot(self, source, target, amount=None, *, composition=None, selection=None):
        if (self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over
                or self.state.current_faction.controller != "human"):
            return None
        preview = forecast_shot(self.state, self.viewer_id, target, source=source, amount=amount,
                                rules=self.rules, composition=composition, selection=selection)
        if not preview.ok or preview.ranged is None:
            self.status_lbl.config(text=preview.reason)
            self._refresh_panels(preview)
            return preview
        ranged = preview.ranged
        generation, revision = self._generation, self.state.revision
        self._attack_preview = {"source": preview.source, "target": target, "kind": "shoot",
                                "line_cells": ranged.line_cells}
        self.request_render("orders")
        self.root.update_idletasks()
        description = army_description(ranged.participants)
        message = (f"Стрелков: {ranged.committed}; выстрел нанесёт потери {ranged.damage}.\n"
                   f"На цели останется {ranged.target_remaining}. Выстрел не захватывает территорию.\n"
                   f"{description}\n" + "; ".join(ranged.notes) +
                   "\nВыбранные стрелки израсходуют свой выстрел до следующего собственного хода.\n\nПодтвердить выстрел?")
        self._io_dialog = True
        try:
            accepted = messagebox.askyesno("Прогноз выстрела", message, parent=self.root)
        finally:
            self._io_dialog = False
            self._attack_preview = None
            self.request_render("orders")
        if not accepted:
            return None
        if generation != self._generation or revision != self.state.revision:
            self.status_lbl.config(text="Обстановка изменилась. Проверьте новый прогноз.")
            return None
        self._clear_shot_mode()
        return self._apply_action(Action("shoot", self.actor, source=preview.source, target=target, amount=amount,
                                         options=self._composition_options(composition, selection)))

    def _publish_order_result(self, result):
        if hasattr(result, "results"):
            self.status_lbl.config(text=f"Маршруты: {len(result.successful)} принято,"
                                   f" {len(result.failed)} отклонено.")
        else:
            self.status_lbl.config(text=result.reason or "Приказ принят.")
        self.request_render("orders", "world", "hud")
        self._refresh_panels()
        self._start_orders()
        return result

    def issue_route(self, source, target, amount=None, *, composition=None, selection=None):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over:
            return None
        if not self.board.in_bounds(source) or not self.board.in_bounds(target):
            return self._publish_order_result(self.orders.queue_route(self.actor, source, target, amount))
        if target in self.board.neighbors(*source):
            return self._apply_action(Action("move", self.actor, source=source, target=target, amount=amount,
                                             options=self._composition_options(composition, selection)))
        return self._publish_order_result(self.orders.queue_route(self.actor, source, target, amount,
                                                                  composition=composition, selection=selection))

    def issue_selection_route(self, target, amount=None, *, composition=None):
        if self.paused or self.handoff_active or self.saving_active:
            return None
        sources = sorted(self.selected_cells) if self.selected_cells else ([self.selected] if self.selected else [])
        if len(sources) == 1:
            return self.issue_route(sources[0], target, amount, composition=composition)
        return self._publish_order_result(self.orders.batch_group(self.actor, sources, target, amount, composition=composition))

    def save_selected_group(self, name=None):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or not (self.selected_cells or self.selected):
            self.status_lbl.config(text="Выберите свои армии через Ctrl + ЛКМ.")
            return None
        if name is None:
            self._io_dialog = True
            try:
                name = simpledialog.askstring("Группа", "Имя группы:", parent=self.root)
            finally:
                self._io_dialog = False
        if not name:
            return None
        sources = sorted(self.selected_cells or {self.selected})
        return self._publish_order_result(self.orders.save_group(self.actor, name, sources))

    def choose_group_target(self, name=None):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy:
            return
        self._clear_shot_mode()
        groups = self.state.groups.get(self.actor, {})
        if not groups:
            self.status_lbl.config(text="Сохранённых групп пока нет.")
            return
        if name is None:
            self._io_dialog = True
            try:
                name = simpledialog.askstring("Приказ группе", "Группа: " + ", ".join(groups),
                                              parent=self.root)
            finally:
                self._io_dialog = False
        if name in groups:
            self._group_target, self._rally_source = name, None
            self.status_lbl.config(text="Щёлкните свою клетку назначения для группы.")

    def choose_rally(self, source):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self._view().owner[source[0]][source[1]] != self.actor:
            return False
        self._clear_shot_mode()
        self._rally_source, self._group_target = source, None
        self.status_lbl.config(text="Точка сбора: щёлкните свою клетку назначения.")
        return True

    def cancel_rally(self, source):
        if not self.paused and not self.handoff_active and not self.saving_active and not self.ai_busy:
            return self._publish_order_result(self.orders.cancel_rally(self.actor, source))
        return None

    def choose_spy(self):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over or self.actor != self.viewer_id:
            return False
        cfg = self.state.settings
        if self.state.factions[self.viewer_id].gold < cfg.spy_cost:
            self.status_lbl.config(text=f"Для разведки нужно {cfg.spy_cost} монеты.")
            return False
        self._clear_shot_mode()
        self._spy_target_mode = True
        self._rally_source = self._group_target = None
        self.request_render("overlay")
        self.status_lbl.config(text=f"Разведка: {cfg.spy_cost} монеты за область "
                               f"{cfg.spy_radius * 2 + 1}×{cfg.spy_radius * 2 + 1};"
                               " до начала вашего следующего хода. Щёлкните центр; ПКМ отменяет.")
        return True

    def spy_at(self, cell):
        if self.paused or self.handoff_active or self.saving_active or self.ai_busy or self.game_over or self.actor != self.viewer_id:
            return None
        self._spy_target_mode = False
        self.request_render("overlay")
        return self._apply_action(Action("spy", self.actor, target=cell))

    def _start_orders(self):
        if self.paused:
            return
        self._orders_busy = bool(self.orders.active)
        if not self._orders_busy:
            return
        self.state.phase = "orders"
        self.end_turn_btn.config(state=tk.DISABLED)
        if self._orders_after is None:
            generation, state = self._generation, self.state
            self._orders_after = self.root.after(self._order_delay(), lambda: self._orders_tick(generation, state))

    def _orders_tick(self, generation, state):
        if generation != self._generation or state is not self.state:
            return
        self._orders_after = None
        if self.paused:
            return
        if self.game_over or self.state.winner is not None:
            self.check_winner()
            self._orders_busy = False
            return
        if self._setup_dialog is not None or self._io_dialog or self.saving_active:
            self._orders_after = self.root.after(70, lambda: self._orders_tick(generation, state))
            return
        if not self._orders_pending_ids:
            self._orders_pending_ids.extend(order["id"] for order in self.orders.active)
        chunk = [self._orders_pending_ids.popleft() for _ in range(min(32, len(self._orders_pending_ids)))]
        results = self.orders.step(order_ids=chunk)
        if self.check_winner():
            self.draw()
            self._refresh_panels()
            return
        self._orders_busy = bool(self.orders.active)
        self.state.phase = "orders" if self._orders_busy else ("bot" if self.ai_busy else "human")
        self.draw()
        self.request_render("orders")
        self._refresh_panels(results[-1] if results else None)
        self._flush_pending_saves(order_boundary=True)
        if self._orders_busy:
            delay = 1 if self._orders_pending_ids else self._order_delay()
            self._orders_after = self.root.after(delay, lambda: self._orders_tick(generation, state))
        else:
            self._orders_pending_ids.clear()
            self.end_turn_btn.config(state=tk.DISABLED if self.ai_busy else tk.NORMAL)
            if getattr(self, "_ai_waiting_for_orders", False):
                self._ai_waiting_for_orders = False
                self._resume_bot()

    def cancel_orders(self):
        if self.saving_active or self.handoff_active:
            return
        if self.game_over:
            self._cancel_after("_orders_after")
            self._orders_pending_ids.clear()
            self._orders_busy = False
            self.state.phase = "finished"
            self.end_turn_btn.config(state=tk.DISABLED)
            return
        if self.ai_busy or self.state.current_faction.controller != "human":
            self.status_lbl.config(text="Приказы ИИ выполняются автоматически.")
            return
        self._cancel_after("_orders_after")
        self._orders_pending_ids.clear()
        for order in tuple(self.orders.active):
            self.orders.cancel(order["id"], actor=self.actor)
        self._orders_busy = False
        self.state.phase = "human"
        self.end_turn_btn.config(state=tk.NORMAL)
        self.request_render("orders", "world")
        self._refresh_panels()
        self._flush_pending_saves()

    def _presentation(self):
        return {"camera": {"x": self.camera.x, "y": self.camera.y, "zoom": self.camera.zoom},
                "session_mode": self.presentation_mode,
                "viewer_id": getattr(self, "viewer_id", self.actor), "layers": dict(self.map_layers),
                "attack_mode": self._attack_mode_var.get(), "handoff": self._handoff_pending,
                "player_views": [{"viewer": viewer, "profile": profile}
                                 for viewer, profile in self._player_views.items()]}

    def _discard_pending_saves(self, reason):
        if self._pending_saves:
            self._pending_saves.clear()
            self.save_status.set(reason)

    def _has_active_orders(self):
        """Orders added in a later stage can share this save boundary."""
        return bool(getattr(self, "orders_busy", False) or getattr(self, "_orders_busy", False))

    def _select_save_path(self):
        self._clear_keys()
        self._io_dialog = True
        try:
            return filedialog.asksaveasfilename(parent=self.root, title="Сохранить партию",
                                                defaultextension=".json",
                                                filetypes=(("Партия JSON", "*.json"),),
                                                initialdir=str(self.save_dir),
                                                initialfile="party.json")
        finally:
            self._io_dialog = False

    def request_save(self, path=None):
        generation = self._generation
        if path is None:
            path = self._select_save_path()
        if generation != self._generation:
            self.save_status.set("Сохранение отменено: партия изменилась во время выбора файла.")
            return False
        if not path:
            return False
        path = Path(path).expanduser()
        if (self.saving_active or self._applying_action or
                (not self.paused and (self.ai_busy or self._has_active_orders()))):
            self._pending_saves.append((self._generation, path))
            self.save_status.set("Сохранение в очереди: после шага маршрута или завершения хода ИИ.")
            return True
        return self._write_manual_save(path)

    def _write_manual_save(self, path):
        self.save_status.set("Сохранение…")
        self.root.update_idletasks()
        try:
            saves.save_game(path, self.state, self._presentation())
        except (saves.SaveError, OSError) as error:
            self.save_status.set(f"Не удалось сохранить: {error}")
            return False
        self.save_status.set("" if self.handoff_active else f"Сохранено: {Path(path).name}")
        return True

    def _flush_pending_saves(self, *, turn_boundary=False, order_boundary=False):
        if (self.saving_active or self._applying_action or
                (not self.paused and ((self._has_active_orders() and not order_boundary)
                                      or (self.ai_busy and not turn_boundary)))):
            return
        pending, self._pending_saves = self._pending_saves, deque()
        for generation, path in pending:
            if generation == self._generation:
                self._write_manual_save(path)

    def _detach_autosave(self):
        """Cancel UI resumption, never retarget an old write to a new game."""
        self._cancel_after("_save_poll_after")
        self._save_serial += 1
        self._save_future = self._save_state = None
        self._pending_display_options.clear()
        self._handoff_ready_requested = False

    def _save_autosave(self):
        if not self.autosave_enabled:
            return False
        self._cancel_after("_ai_after")
        self._cancel_after("_orders_after")
        self._discard_planner("save_boundary")
        if self._save_executor is None:
            self._save_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="strategy-save")
        # Shared rules have finished this turn. Until completion all persistent
        # mutators are paused; camera/resize/hover use read-only projections.
        state, manager = self.state, self._autosaves
        presentation = copy.deepcopy(self._presentation())
        self._save_serial += 1
        serial, generation = self._save_serial, self._generation
        self._save_state = state
        self._save_future = self._save_executor.submit(manager.save, state, presentation)
        self.end_turn_btn.config(state=tk.DISABLED)
        if not self.handoff_active:
            self.save_status.set("Автосохранение… Камера и масштаб доступны.")
        self._save_poll_after = self.root.after(10, lambda: self._poll_autosave(generation, state, serial))
        return True

    def _poll_autosave(self, generation, state, serial):
        if generation != self._generation or state is not self.state or serial != self._save_serial:
            return
        self._save_poll_after = None
        future = self._save_future
        if future is None:
            return
        if not future.done():
            self._save_poll_after = self.root.after(10, lambda: self._poll_autosave(generation, state, serial))
            return
        self._save_future = self._save_state = None
        try:
            path = future.result()
        except (saves.SaveError, OSError) as error:
            self.save_status.set("" if self.handoff_active else f"Автосохранение не удалось: {error}")
        except Exception as error:
            self.save_status.set("" if self.handoff_active else "Ошибка автосохранения; партия остаётся открытой.")
            self.root.report_callback_exception(type(error), error, error.__traceback__)
        else:
            self._continue_available = True
            self.file_menu.entryconfigure(2, state=tk.NORMAL)
            if not self.handoff_active:
                self.save_status.set(f"Автосохранение: {path.name} · ход {self.state.turn_number}")
        pending, self._pending_display_options = self._pending_display_options, {}
        if pending:
            self.set_display_options(speed=pending.get("display_speed"), sound=pending.get("sound_enabled"))
        self._flush_pending_saves(turn_boundary=True)
        if not self.paused and self._handoff_ready_requested and self.handoff_active:
            self._handoff_ready_requested = False
            self.ready_handoff()
        else:
            self._begin_actor()

    def _refresh_continue(self):
        if self.application is not None:
            self._continue_available = self.application._save_exists()
            self.file_menu.entryconfigure(2, state=tk.NORMAL if self._continue_available else tk.DISABLED)
            return
        try:
            available = self._autosaves.load_latest() is not None
        except (saves.SaveError, OSError):
            available = False
        self._continue_available = available
        self.file_menu.entryconfigure(2, state=tk.NORMAL if available else tk.DISABLED)

    def continue_game(self):
        try:
            loaded = self._autosaves.load_latest()
        except (saves.SaveError, OSError) as error:
            self.save_status.set(f"Продолжение недоступно: {error}")
            return False
        if loaded is None:
            self._continue_available = False
            self.file_menu.entryconfigure(2, state=tk.DISABLED)
            self.save_status.set("Подходящих автосохранений нет.")
            return False
        if not self._install_loaded(loaded):
            return False
        skipped = getattr(self._autosaves, "skipped_paths", ())
        message = "Партия продолжена."
        if skipped:
            message += " Повреждённые автосохранения пропущены; выбран исправный слот."
        self.save_status.set(message)
        return True

    def load_game(self, path=None):
        if path is None:
            self._clear_keys()
            self._io_dialog = True
            try:
                path = filedialog.askopenfilename(parent=self.root, title="Загрузить партию",
                                                  filetypes=(("Партия JSON", "*.json"),),
                                                  initialdir=str(self.save_dir))
            finally:
                self._io_dialog = False
        if not path:
            return False
        try:
            loaded = saves.load_game(path)
        except (saves.SaveError, OSError) as error:
            self.save_status.set(f"Загрузка отменена: {error}")
            return False
        if not self._install_loaded(loaded):
            return False
        phase = {"human": "ход человека", "bot": "ход ИИ", "orders": "выполнение приказов",
                 "handoff": "передача хода", "finished": "партия завершена"}.get(loaded.phase, loaded.phase)
        if self.actor != self.viewer_id and self.state.current_faction.controller == "bot" and not self.game_over:
            phase = "ход ИИ"
        self.save_status.set(f"Загружено: {Path(path).name}; {phase}.")
        return True

    @classmethod
    def validate_loaded_presentation(cls, loaded, width=1, height=1, *, presentation_mode=None):
        camera = Camera(loaded.state.board.size, width, height)
        profiles = cls._decode_player_views(loaded.presentation.get("player_views", []), loaded.state)
        if loaded.phase == "handoff" and loaded.state.current_faction.controller != "human":
            raise ValueError("Передача хода возможна только игроку-человеку.")
        pending_commands(loaded.state)
        saved_mode = loaded.presentation.get("session_mode", "running")
        mode = saved_mode if presentation_mode is None else presentation_mode
        if saved_mode not in {"running", "paused", "menu"} or mode not in {"running", "paused", "menu"}:
            raise ValueError("Некорректный режим меню в сохранении.")
        for name in ("x", "y", "zoom"):
            value = loaded.camera.get(name, getattr(camera, name))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Некорректная камера в сохранении.")
            setattr(camera, name, float(value))
        camera.zoom = max(MIN_ZOOM, min(MAX_ZOOM, camera.zoom))
        camera.clamp()
        return camera, profiles, mode

    @staticmethod
    def prepare_loaded_candidate(loaded):
        if pending_turn_phases(loaded.state):
            result = Rules(loaded.state.settings).resume_begin_turn(loaded.state)
            if not result.ok or pending_turn_phases(loaded.state):
                raise ValueError(result.reason or "Не удалось завершить подготовку загруженного хода.")

    def _install_loaded(self, loaded, *, require_ready=True, presentation_mode=None):
        # Validate presentation before changing any live state or timer.
        try:
            camera, profiles, mode = self.validate_loaded_presentation(
                loaded, self.camera.width, self.camera.height, presentation_mode=presentation_mode)
            if loaded.state is self.state and pending_turn_phases(loaded.state):
                raise ValueError("Продолжение фаз требует отдельного кандидата сохранения.")
            self.prepare_loaded_candidate(loaded)
        except (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError) as error:
            self.save_status.set(f"Загрузка отменена: {error}")
            return False
        self._discard_planner("load")
        self._generation += 1
        self._detach_autosave()
        self._dismiss_handoff()
        self._discard_pending_saves("Отложенное сохранение отменено при загрузке.")
        for name in ("_render_after", "_float_after", "_ai_after", "_pan_after", "_orders_after", "_startup_after"):
            self._cancel_after(name)
        self._render_flags.clear()
        self._clear_keys()
        if self._setup_dialog is not None:
            self._setup_dialog.grab_release()
            self._setup_dialog.destroy()
            self._setup_dialog = None
        for item in self.float_texts:
            self.canvas.delete(item["id"])
        self.float_texts.clear()
        self.selected = self.hover_cell = self._pointer = None
        self.selected_cells.clear()
        self._attack_preview = self._rally_source = self._group_target = None
        self._clear_shot_mode()
        self._orders_busy = self._ai_waiting_for_orders = False
        self._orders_pending_ids.clear()
        self._ai_turn_token = None
        self._ai_controller = self._ai_controller_token = None
        self._planning_serial += 1
        self.state, self.camera = loaded.state, camera
        self.presentation_mode = mode
        self._player_views = profiles
        handoff = loaded.presentation.get("handoff")
        if (self.state.phase == "handoff" or
                require_ready and self.state.current_faction.controller == "human" and
                sum(f.controller == "human" for f in self.state.factions.values()) >= 2):
            self._handoff_pending = {"target": self.state.current_actor,
                                     "previous_viewer": loaded.presentation.get("viewer_id", self._default_viewer())}
            if (isinstance(handoff, dict) and type(handoff.get("target")) in (str, int)
                    and handoff.get("target") == self.state.current_actor):
                self._handoff_pending = dict(handoff)
            if self.state.phase == "handoff":
                self.state.phase = "human"  # Normalize a legacy UI phase before Ready, without income.
        mode = loaded.presentation.get("attack_mode", "annex")
        self.rules = Rules(self.state.settings)
        self.orders = OrdersEngine(self.state, self.rules)
        self._sync_display_options()
        layer_values = loaded.presentation.get("layers", {})
        if not isinstance(layer_values, dict):
            layer_values = {}
        for name, enabled in layer_values.items():
            if name in self.map_layers and isinstance(enabled, bool):
                self.map_layers[name] = enabled
                self._layer_vars[name].set(enabled)
        self.viewer_id = loaded.presentation.get("viewer_id", self._default_viewer())
        if (isinstance(self.viewer_id, bool) or not isinstance(self.viewer_id, (str, int))
                or self.viewer_id not in self.state.factions
                or (self.state.factions[self.viewer_id].controller != "human"
                    and any(f.controller == "human" for f in self.state.factions.values()))):
            self.viewer_id = self._default_viewer()
        ensure_intel(self.state)
        self.panels.reset_context()
        self.stats_panel.close()
        self._attack_mode_var.set(mode if mode in {"annex", "pillage"} else "annex")
        self._sync_world_controls()
        self.text_histories.clear()
        self.seed_var.set(self.format_seed(self.state.settings.seed))
        self._invalidate_projection()
        self.game_over = self.ai_busy = False
        if self.handoff_active:
            self._remember_player_view()
            self._show_handoff()
        else:
            self.request_render("view", "world", "overlay", "hud", "floats")
        # Income is already part of the saved state. Do not call end_turn here.
        self._begin_actor()
        return True

    def _cancel_after(self, name):
        callback = getattr(self, name)
        if callback is not None:
            self.root.after_cancel(callback)
            setattr(self, name, None)

    def reset_game(self, size=None, *, factions=None, settings=None):
        size = (settings.map_size if settings is not None else self.board.size) if size is None else size
        if size not in MAP_SIZES:
            raise ValueError(f"Доступные размеры: {MAP_SIZES}")
        if settings is None:
            settings = replace(self.state.settings, map_size=size, generator_version=GENERATOR_VERSION)
        elif settings.map_size != size:
            settings = replace(settings, map_size=size)
        if factions is None:
            factions = [Faction(f.id, f.name, controller=f.controller, difficulty=f.difficulty,
                                personality=f.personality, gold=settings.initial_gold)
                        for f in self.state.factions.values()]
        candidate = GameState.new_game(settings=settings, factions=factions)
        self._discard_planner("reset")
        self._generation += 1
        self._detach_autosave()
        self._dismiss_handoff()
        self._player_views = {}
        self._discard_pending_saves("Отложенное сохранение отменено при перезапуске.")
        for name in ("_ai_after", "_float_after", "_orders_after"):
            self._cancel_after(name)
        self._clear_keys()
        self._drag = self._left_press = None
        self.canvas.configure(cursor="")
        for item in self.float_texts:
            self.canvas.delete(item["id"])
        self.float_texts.clear()
        self.state = candidate
        self.presentation_mode = "running"
        self.viewer_id = self._default_viewer()
        ensure_intel(self.state)
        self.seed_var.set(self.format_seed(self.state.settings.seed))
        self.rules = Rules(self.state.settings)
        self.orders = OrdersEngine(self.state, self.rules)
        self.panels.reset_context()
        self.stats_panel.close()
        self._attack_mode_var.set("annex")
        self._orders_busy = self._ai_waiting_for_orders = False
        self._orders_pending_ids.clear()
        self._ai_turn_token = None
        self._ai_controller = self._ai_controller_token = None
        self._planning_serial += 1
        self._collapsed_events = 0
        self._sync_display_options()
        self._sync_world_controls()
        self.text_histories.clear()
        self.game_over = self.ai_busy = False
        self.selected = self.hover_cell = None
        self.selected_cells.clear()
        self._attack_preview = self._rally_source = self._group_target = None
        self._clear_shot_mode()
        self.camera.size, self.camera.zoom = size, 1.0
        self.camera.x = self.camera.y = 0.0
        self.camera.clamp()
        start = self.state.factions[self.viewer_id].start
        if start is not None:
            self.camera.center_on(start[1] + .5, start[0] + .5)
        self._invalidate_projection()
        self.end_turn_btn.config(state=tk.NORMAL)
        cfg = self.state.settings
        self.status_lbl.config(text=f"Захват: {cfg.capture_cost} мон. | Наём: {cfg.recruit_cost} мон."
                               f" | Шахта: доход {cfg.mine_income}, земля: {cfg.plain_income}.")
        self._update_hint()
        self.request_render("view", "world", "overlay", "hud", "floats")
        self._begin_actor()

    def screen_to_cell(self, x, y):
        # При implicit mouse grab Tk присылает release и за пределами Canvas.
        # Преобразование Camera остаётся общим; действия ограничены viewport.
        if not (0 <= x < self.camera.width and 0 <= y < self.camera.height):
            return None
        return self.camera.screen_to_cell(x, y)

    def cell_to_screen(self, r, c, *, center=False):
        return self.camera.cell_to_screen(r, c, center=center)

    def request_render(self, *flags):
        self._render_flags.update(flags)
        if self._render_after is None:
            self._render_after = self.root.after_idle(self._render)

    def draw(self):
        self.request_render("world", "overlay", "hud", "floats", "orders")

    def _render(self):
        self._render_after = None
        flags, self._render_flags = self._render_flags, set()
        if self.handoff_active or self.paused:
            return
        with self.renderer.canvas_batch():
            self._render_frame(flags)

    def _render_frame(self, flags):
        if "world" in flags and not self.state.settings.fog_enabled:
            refresh_intel(self.state)
        view = self._view()
        self.renderer.show_capital = self.state.settings.rules_version >= 2 and self.state.settings.supply_enabled
        if "view" in flags or "world" in flags:
            self.renderer.layers = dict(self.map_layers)
            self.renderer.viewer_id = getattr(self, "viewer_id", self.actor)
            self.renderer.render_map(view, self.camera, view_changed="view" in flags)
        if "view" in flags and self._pointer is not None:
            self.hover_cell = self.screen_to_cell(*self._pointer)
            self._update_hint()
        elif "world" in flags and self.hover_cell in view.dirty_cells:
            self._update_hint()
        if flags & {"view", "overlay", "world"}:
            self.renderer.render_overlays(view, self.camera, self.selected, self.hover_cell,
                                          actor=self.viewer_id)
            radius_cell = self.hover_cell if self._spy_target_mode else (
                self.selected if self.selected in view.towers and view.is_visible(self.selected)
                and view.owner[self.selected[0]][self.selected[1]] == self.viewer_id else None)
            radius = self.state.settings.spy_radius if self._spy_target_mode else self.state.settings.tower_radius
            self.renderer.render_vision_radius(self.camera, radius_cell, radius)
        if flags & {"view", "world", "orders"}:
            own_orders = tuple(order for order in self.state.orders
                               if order["actor"] == self.viewer_id and order["status"] == "active")
            selected = {cell for cell in self.selected_cells if view.is_visible(cell)
                        and view.owner[cell[0]][cell[1]] == self.viewer_id}
            self.renderer.render_orders(self.camera, own_orders,
                                         selected_cells=selected, target=self._attack_preview,
                                         visible=self.map_layers["routes"])
            network = self.panels.cache.logistics(self.state, self.viewer_id) if self.state.settings.rules_version >= 2 else ()
            self.renderer.render_network(self.camera, network, visible=self.map_layers["routes"])
        if flags & {"view", "world", "orders", "overlay"}:
            line_cells = self._attack_preview.get("line_cells", ()) if self._attack_preview else ()
            self.renderer.render_tactical(self.camera, targets=self._refresh_shot_targets(), line_cells=line_cells)
        if flags & {"view", "floats"}:
            self._position_floats()
        if "world" in flags:
            self._update_minimap_background()
        if flags & {"view", "world"}:
            self._update_minimap_frame()
            self.view_lbl.config(text=f"{self.board.size} × {self.board.size} | {self.camera.zoom:.0%}"
                                 f" | v{self.state.settings.generator_version}\n"
                                 f"Обзор: {self.state.settings.base_vision_radius} | Башня: {self.state.settings.tower_radius}")
        if "hud" in flags:
            self.turn_lbl.config(text=f"Раунд: {self.state.round_number} | Ход: {self.state.turn_number}")
            viewer = self.state.factions[self.viewer_id]
            self.gold_lbl.config(text=f"Монеты: {viewer.gold} | {viewer.name[:18]}")
            self.score_lbl.config(text=f"Земли: {view.count_cells(self.viewer_id)}"
                                  f" | Доход: {view.calc_income(self.viewer_id)}")
            can_undo = self.viewer_id == self.actor and not self.ai_busy and not self.game_over
            if can_undo:
                undo = self.rules.forecast(self.state, Action("undo_recruit", self.viewer_id))
                self.undo_hire_btn.state(["!disabled"] if undo.ok else ["disabled"])
                self.undo_reason.set(f"Возврат последнего найма: {undo.refund} монет." if undo.ok else undo.reason)
            else:
                self.undo_hire_btn.state(["disabled"])
                self.undo_reason.set("Отмена найма доступна в ваш ход.")
            if self.state.settings.upkeep_enabled:
                finance = self.panels.cache.economy(self.state, self.viewer_id)
                upkeep = finance.upkeep
                self.finance_text.set(f"Ваш следующий ход по текущей карте: доход +{finance.next_income}; "
                                      f"полевая армия {upkeep['field']}, бесплатно {upkeep['free']}; "
                                      f"содержание: {upkeep_cost_text(upkeep)}; остаток {finance.projected_gold}; "
                                      f"вынужденные потери {upkeep['demobilize']}.")
            else:
                self.finance_text.set("Содержание отключено в правилах этой партии.")

    def _update_minimap_background(self):
        view = self._view()
        supply = self.map_layers.get("supply", False)
        revision = (getattr(view, "epoch", id(view)), self.viewer_id, view.world_revision, supply)
        if revision == self._minimap_revision:
            return
        self._minimap_raster.sync(view, supply=supply, viewer=self.viewer_id)
        data = self._minimap_raster.ppm(self.mini_size, self.mini_size, 0, 0,
                                        self.mini_size / self.board.size)
        self._mini_photo = tk.PhotoImage(master=self.minimap, data=data, format="PPM")
        self.minimap.itemconfigure(self._mini_image, image=self._mini_photo)
        starts = list(view.starts.items())
        for index, item in enumerate(self._mini_starts):
            if index >= len(starts):
                self.minimap.itemconfigure(item, state=tk.HIDDEN)
                continue
            who, (r, c) = starts[index]
            x = self.mini_pad + (c + .5) / self.board.size * self.mini_size
            y = self.mini_pad + (r + .5) / self.board.size * self.mini_size
            self.minimap.coords(item, x - 2, y - 2, x + 2, y + 2)
            self.minimap.itemconfigure(item, state=tk.NORMAL, outline=faction_color(self.board, who))
        self._minimap_revision = revision
        self.minimap_background_updates += 1

    def _update_minimap_frame(self):
        cam, n = self.camera, self.board.size
        x1, y1 = max(0, cam.x), max(0, cam.y)
        x2 = min(n, cam.x + cam.width / cam.cell_size)
        y2 = min(n, cam.y + cam.height / cam.cell_size)
        factor, pad = self.mini_size / n, self.mini_pad
        self.minimap.coords(self._mini_view, pad + x1 * factor, pad + y1 * factor,
                            pad + x2 * factor, pad + y2 * factor)
        capital = getattr(self._view(), "capital", None) if self.state.settings.rules_version >= 2 and self.state.settings.supply_enabled else None
        if capital is None:
            self.minimap.itemconfigure(self._mini_capital, state=tk.HIDDEN)
        else:
            row, col = capital
            x, y = pad + (col + .5) * factor, pad + (row + .5) * factor
            self.minimap.coords(self._mini_capital, x, y - 4, x + 4, y, x, y + 4, x - 4, y)
            self.minimap.itemconfigure(self._mini_capital, state=tk.NORMAL)
            self.minimap.tag_raise(self._mini_capital)

    def on_minimap_click(self, event):
        if self.handoff_active:
            return
        wx = (event.x - self.mini_pad) / self.mini_size * self.board.size
        wy = (event.y - self.mini_pad) / self.mini_size * self.board.size
        previous = self._view_snapshot()
        self.camera.center_on(max(0, min(self.board.size, wx)),
                              max(0, min(self.board.size, wy)))
        if self._view_snapshot() != previous and not self.saving_active:
            self._bookmarks()["previous"] = previous
        self.canvas.focus_set()
        self.request_render("view")

    def focus_player(self):
        if self.handoff_active:
            return
        view = self._view()
        if view.territories.get(self.viewer_id):
            selected = self.selected
            if selected is None or view.owner[selected[0]][selected[1]] != self.viewer_id:
                selected = min(view.territories[self.viewer_id])
            self.focus_cell(selected)
            self.canvas.focus_set()

    def focus_capital(self):
        if self.handoff_active or self.paused:
            return
        if self.state.settings.rules_version < 2 or not self.state.settings.supply_enabled:
            self.status_lbl.config(text="В этой партии снабжение и столица не используются.")
            return
        capital = getattr(self._view(), "capital", None)
        if capital is not None:
            self.focus_cell(capital)
            self.canvas.focus_set()

    def _on_canvas_resize(self, event):
        if (event.width, event.height) == (self.camera.width, self.camera.height):
            return
        self.camera.width, self.camera.height = max(1, event.width), max(1, event.height)
        self.camera.clamp()
        self.request_render("view")

    def _keyboard_allowed(self, event):
        return (not self.handoff_active and not self.paused and event.widget in (self.root, self.canvas)
                and self.root.focus_get() in (self.root, self.canvas)
                and self.root.grab_current() is None)

    def _camera_key(self, event):
        key = event.keysym.lower()
        # На Windows keysym следует текущей раскладке. VK сохраняет физические
        # WASD в русской раскладке; на X11/macOS коды клавиш имеют другой смысл.
        if self.root.tk.call("tk", "windowingsystem") == "win32":
            key = {87: "w", 65: "a", 83: "s", 68: "d"}.get(
                getattr(event, "keycode", None), key)
        return key

    def _on_key_press(self, event):
        if not self._keyboard_allowed(event):
            return
        if getattr(event, "state", 0) & 0x4:
            return
        key = self._camera_key(event)
        if key == "space":
            self._space_down = True
            self.canvas.configure(cursor="fleur")
            return "break"
        if key in {"w", "a", "s", "d", "up", "left", "down", "right"}:
            self._keys.add(key)
            if self._pan_after is None:
                self._pan_tick()
            return "break"

    def _on_escape(self, _event=None):
        if self.application is not None and self.application._dialog is not None:
            return self.application._close_dialog()
        if self._setup_dialog is not None or self._io_dialog:
            return "break"
        if self._attack_preview or self._rally_source or self._group_target or self._spy_target_mode or self._shoot_target_mode or self._building_context or self._logistics_pick:
            self._attack_preview = self._rally_source = self._group_target = None
            self._spy_target_mode = False
            self._clear_shot_mode()
            self._building_context, self._build_kind = False, None
            self.request_render("overlay", "orders")
            return "break"
        if self._fullscreen:
            self.exit_fullscreen()
        if self.application is not None:
            return self.application.on_escape()
        return self.pause_game()

    def _on_key_release(self, event):
        key = self._camera_key(event)
        self._keys.discard(key)
        if key == "space":
            self._space_down = False
            if self._drag is None:
                self.canvas.configure(cursor="")

    def _on_focus_out(self, _event):
        # Переход фокуса с кнопки на Canvas не отменяет только что начатый клик.
        # Уход в поле, диалог или другое приложение отменяет весь жест.
        if self.root.focus_get() not in (self.root, self.canvas):
            self._clear_keys()

    def _clear_keys(self):
        self._keys.clear()
        self._space_down = False
        if self._pan_after is not None:
            self._cancel_after("_pan_after")
        self._drag = self._left_press = None
        self._left_moved = False
        self.canvas.configure(cursor="")

    def _pan_tick(self):
        self._pan_after = None
        dx = bool(self._keys & {"d", "right"}) - bool(self._keys & {"a", "left"})
        dy = bool(self._keys & {"s", "down"}) - bool(self._keys & {"w", "up"})
        if dx or dy:
            distance = 18 / (math.sqrt(2) if dx and dy else 1)
            self.camera.pan(dx * distance, dy * distance)
            self.request_render("view")
        if self._keys:
            self._pan_after = self.root.after(16, self._pan_tick)

    def _on_left_press(self, event):
        self.canvas.focus_set()
        self._left_press = (event.x, event.y)
        self._left_moved = self._drag is not None
        if self._space_down and self._drag is None:
            self._drag = (1, event.x, event.y)
            self.canvas.configure(cursor="fleur")

    def _on_left_release(self, event):
        if self._left_press is None:
            return
        x, y = self._left_press
        dragged = self._drag is not None or self._left_moved or math.hypot(event.x - x, event.y - y) > 5
        self._left_press = None
        if self._drag and self._drag[0] == 1:
            self._drag = None
        self.canvas.configure(cursor="fleur" if self._space_down else "")
        if not dragged and not self._space_down:
            self.on_left_click(event)

    def _on_middle_press(self, event):
        self.canvas.focus_set()
        if self._left_press is not None:
            self._left_moved = True
        self._drag = (2, event.x, event.y)
        self.canvas.configure(cursor="fleur")

    def _on_middle_release(self, _event):
        if self._drag and self._drag[0] == 2:
            self._drag = None
        self.canvas.configure(cursor="fleur" if self._space_down else "")

    def on_mouse_move(self, event):
        if self.handoff_active:
            return
        self._pointer = (event.x, event.y)
        if self._left_press:
            x, y = self._left_press
            if math.hypot(event.x - x, event.y - y) > 5:
                self._left_moved = True
            if self._space_down and self._drag is None:
                self._drag = (1, x, y)
                self._left_moved = True
        if self._drag:
            button, x, y = self._drag
            self.camera.pan(x - event.x, y - event.y)
            self._drag = (button, event.x, event.y)
            self.request_render("view")
        else:
            self._set_hover(self.screen_to_cell(event.x, event.y))

    def _on_leave(self, _event):
        self._pointer = None
        self._set_hover(None)

    def on_wheel(self, event):
        if self._drag or self.handoff_active or self.paused:
            return "break"
        number = getattr(event, "num", None)
        delta = getattr(event, "delta", 0)
        if number in (4, 5):
            steps = 1 if number == 4 else -1
        elif delta:
            steps = delta / 120 if abs(delta) >= 120 else (1 if delta > 0 else -1)
        else:
            return
        self._pointer = (event.x, event.y)
        self.camera.zoom_at(event.x, event.y, 1.15 ** max(-8, min(8, steps)))
        self.request_render("view")
        return "break"

    def toggle_fullscreen(self, _event=None):
        if self.root.grab_current() is not None:
            return
        if self._fullscreen:
            return self.exit_fullscreen()
        self._window_state, self._window_geometry = self.root.state(), self.root.geometry()
        try:
            self.root.attributes("-fullscreen", True)
            self._fullscreen = True
        except tk.TclError:
            self.status_lbl.config(text="Этот оконный менеджер не поддерживает полный экран.")
        return "break"

    def exit_fullscreen(self, _event=None):
        if self._fullscreen:
            try:
                self.root.attributes("-fullscreen", False)
                if self._window_state == "zoomed":
                    self._maximize_window()
                elif self._window_geometry:
                    self.root.geometry(self._window_geometry)
                self._fullscreen = False
            except tk.TclError:
                self.status_lbl.config(text="Оконный менеджер не смог отключить полный экран.")
        return "break"

    def _set_hover(self, cell):
        if self.handoff_active:
            return
        if cell == self.hover_cell:
            return
        self.hover_cell = cell
        self._update_hint()
        self.request_render("overlay")

    def _update_hint(self):
        if self.handoff_active:
            self.hint_lbl.config(text="")
            return
        cell = self.hover_cell
        if cell is None:
            self.hint_lbl.config(text="ЛКМ: выбор / захват / наём | ПКМ: переброска | Меню: инспектор / разведка")
            return
        r, c = cell
        info = self._view().cell(r, c)
        if info.status == UNKNOWN:
            text = "Неизвестная область. Разведка доступна через меню или инспектор."
        elif info.status != VISIBLE:
            terrain = TERRAIN_NAMES.get(info.terrain, "местность").lower()
            text = f"Последние данные: {terrain}; текущий гарнизон и доход неизвестны."
        elif info.terrain == MOUNTAIN:
            text = "Гора: непроходима"
        elif info.terrain == WATER:
            text = "Река: непроходима. Используйте видимую переправу."
        elif info.owner == self.viewer_id:
            text = f"Ваши воины: {info.power}. ЛКМ = выбор / наём, ПКМ = переброска"
        elif info.owner is NEUTRAL:
            text = f"Нейтральная клетка: захват стоит {capture_price(self.state.settings, info.terrain)} монеты"
        else:
            text = f"Воины противника: {info.power}. ЛКМ = прогноз и подтверждение атаки"
        objects = getattr(info, "objects", {})
        groups = getattr(info, "army", None) if info.status == VISIBLE else None
        if groups:
            counts = {kind: sum(group["count"] for group in groups if group["type"] == kind) for kind in UNIT_ABBREVIATIONS}
            veterans = sum(group["count"] for group in groups if group["xp"] >= self.state.settings.veteran_xp)
            ready = sum(group["count"] for group in groups if group["type"] in {"archer", "artillery"} and not group["shot_used"])
            text += " | " + ", ".join(f"{UNIT_ABBREVIATIONS[kind]}{count}" for kind, count in counts.items() if count)
            if veterans:
                text += f"; ветеранов {veterans}"
            if any(group["type"] in {"archer", "artillery"} for group in groups):
                text += f"; готовы к выстрелу {ready}"
        if info.status == VISIBLE and info.terrain in {FOREST, SWAMP, BRIDGE}:
            text = TERRAIN_NAMES[info.terrain] + " | " + text
        if info.owner == self.viewer_id and self.state.settings.supply_enabled:
            if getattr(info, "supplied", None) is False:
                text += " | Изоляция: доход 0"
            elif getattr(info, "capital", None):
                text += " | Ваша текущая столица"
        if objects.get("ruin"):
            text += " | Руины: " + ("исследованы" if objects["ruin"]["used"] else "награда доступна")
        if objects.get("pillage"):
            text += " | Следы грабежа"
        self.hint_lbl.config(text=f"({r + 1}, {c + 1}) {text}")

    def add_float_text(self, r, c, text, color="#ffffff"):
        x, y = self.cell_to_screen(r, c, center=True)
        size = self.camera.cell_size
        if (self.state.settings.display_speed == "fast" or len(self.float_texts) >= 40
                or not (-size <= x <= self.camera.width + size and -size <= y <= self.camera.height + size)):
            self._collapsed_events += 1
            return
        item = self.canvas.create_text(0, 0, text=text, fill=color, tags="float")
        self.float_texts.append(dict(r=r, c=c, text=text, id=item, rise=.12, life=14))
        self.request_render("floats")
        if self._float_after is None:
            self._float_after = self.root.after(45, self._animate_floats)
        return True

    def _animate_floats(self):
        self._float_after = None
        alive = []
        for item in self.float_texts:
            item["rise"] += .03
            item["life"] -= 1
            if item["life"] > 0:
                alive.append(item)
            else:
                self.canvas.delete(item["id"])
        self.float_texts = alive
        self.request_render("floats")
        if alive:
            self._float_after = self.root.after(45, self._animate_floats)

    def _position_floats(self):
        size = self.camera.cell_size
        for item in self.float_texts:
            x, y = self.cell_to_screen(item["r"], item["c"], center=True)
            self.renderer._coords(item["id"], x, y - item["rise"] * size)
            self.renderer._configure(item["id"], font=("Segoe UI", -max(8, round(size * 12 / 68)), "bold"),
                                      state=tk.NORMAL if size >= 24 else tk.HIDDEN)
        self.renderer._raise("float")

    def _apply_action(self, action, *, animate=True):
        """All mutations go through the same rules as bots and forecasts."""
        if self.paused:
            return ActionResult(False, "Партия на паузе.", [], code="paused")
        if self.saving_active:
            return ActionResult(False, "Автосохранение: дождитесь завершения записи.", [], code="saving")
        if self.handoff_active:
            return ActionResult(False, "Сначала передайте ход следующему игроку.", [], code="handoff")
        details_allowed = (action.actor == self.viewer_id and
                           (action.kind == "spy" or action.target is None or self._view().is_visible(action.target)))
        self._applying_action = True
        try:
            result = self.rules.apply(self.state, action)
        finally:
            self._applying_action = False
        return self._present_result(action, result, animate=animate, details_allowed=details_allowed)

    def _present_result(self, action, result, *, animate=True, details_allowed=False):
        permitted = [view for event in result.events
                     if (view := event.for_faction(self.viewer_id)) is not None and view.kind != "hidden"]
        own = action.actor == self.viewer_id
        if not result.ok:
            if own:
                self.status_lbl.config(text=result.reason if details_allowed else "Приказ не удалось выполнить.")
                self._sound("error")
                self._refresh_panels(result)
            self.request_render("overlay")
            return result
        if own:
            self.status_lbl.config(text=(result.reason or "Приказ выполнен.") if details_allowed else "Приказ выполнен.")
        elif any(view.kind == "attack" for view in permitted):
            self.status_lbl.config(text="Бой в известной области.")
        elif any(view.kind == "shoot" for view in permitted):
            self.status_lbl.config(text="Обстрел в известной области.")
        elif any(view.kind == "enemy_spotted" for view in permitted):
            self.status_lbl.config(text="Замечен противник.")
        visible_effect = False
        if animate:
            for view in permitted:
                if view.cell is None:
                    continue
                labels = {"capture": "Захват!", "recruit": "+1", "move": "Переброска",
                          "attack": "Бой", "shoot": "Обстрел", "build": "Постройка", "reward": "Награда", "spy": "Разведка"}
                text = labels.get(view.kind)
                if text:
                    visible_effect = self.add_float_text(*view.cell, text) or visible_effect
            if visible_effect or own:
                self._sound("attack" if action.kind == "attack" else "move")
        self._update_hint()
        self.request_render("world", "orders", *(('hud', 'floats') if own or permitted else ()))
        self.check_winner()
        if own or permitted:
            self._refresh_panels(result)
        self._start_orders()
        self._flush_pending_saves()
        return result

    def on_left_click(self, event):
        if self.paused:
            self.status_lbl.config(text="Партия на паузе.")
            return
        if self.saving_active:
            self.status_lbl.config(text="Автосохранение… Камерой и масштабом можно пользоваться.")
            return
        if self.handoff_active:
            return
        if self.game_over:
            self.status_lbl.config(text="Партия завершена. Можно перемещать камеру или начать новую партию.")
            return
        if self.ai_busy or self.state.current_faction.controller != "human":
            self.status_lbl.config(text=f"Сейчас ход {self.state.current_faction.name}; камерой можно перемещаться.")
            return
        cell = self.screen_to_cell(event.x, event.y)
        if cell is None:
            return
        r, c = cell
        view = self._view()
        info = view.cell(r, c)
        who = info.owner
        self.panels.select_cell(cell)
        if self._spy_target_mode:
            return self.spy_at(cell)
        if self._shoot_target_mode:
            try:
                amount, composition = self.panels.requested_amount(), self.panels.requested_composition()
            except ValueError as error:
                self.status_lbl.config(text=str(error))
                return
            return self.confirm_shot(self.selected, cell, amount, composition=composition)
        if self._building_context:
            if not view.is_visible(cell) or who != self.actor or not view.is_passable(cell):
                self.status_lbl.config(text="Выберите свою проходимую клетку для постройки.")
                return
            self.selected, self.selected_cells = cell, {cell}
            if self._build_kind is not None:
                result = self._apply_action(Action(self._build_kind, self.actor, target=cell))
                if result.ok:
                    self._building_context, self._build_kind = False, None
            else:
                self.status_lbl.config(text="Постройки: 1 — форт, 2 — казарма, 3 — рынок. Esc/ПКМ отменяет.")
            return
        if self._logistics_pick is not None:
            if not view.is_visible(cell) or who != self.actor or not view.is_passable(cell):
                self.status_lbl.config(text="Цель постоянного маршрута должна быть своей проходимой клеткой.")
                return
            data = self._logistics_pick
            result = self.apply_logistics_action(Action("set_logistics", self.actor, source=data["source"],
                target=cell, options={"reserve": data["reserve"], "enabled": True}))
            if result.ok:
                self._logistics_pick = None
            return
        if info.status == UNKNOWN:
            self.status_lbl.config(text="Область неизвестна. Выберите «Разведать область» в меню или инспекторе.")
            return
        if not view.is_passable(cell):
            self.status_lbl.config(text=f"{TERRAIN_NAMES.get(info.terrain, 'Местность')}: непроходимо.")
            return
        if self._rally_source is not None:
            if not view.is_visible(cell) or who != self.actor:
                self.status_lbl.config(text="Точка сбора требует свою клетку в текущем обзоре.")
                return
            source, self._rally_source = self._rally_source, None
            return self._publish_order_result(self.orders.set_rally(self.actor, source, cell))
        if self._group_target is not None:
            if not view.is_visible(cell) or who != self.actor:
                self.status_lbl.config(text="Назначение группы должно быть своей клеткой в текущем обзоре.")
                return
            name, self._group_target = self._group_target, None
            try:
                amount = self.panels.requested_amount()
                composition = self.panels.requested_composition()
            except ValueError as error:
                self.status_lbl.config(text=str(error))
                return
            return self._publish_order_result(self.orders.issue_group(self.actor, name, cell, amount, composition=composition))
        if getattr(event, "state", 0) & 0x4:
            if who == self.actor and info.status == VISIBLE:
                if cell in self.selected_cells:
                    self.selected_cells.remove(cell)
                    self.selected = min(self.selected_cells) if self.selected_cells else None
                else:
                    self.selected_cells.add(cell)
                    self.selected = cell
                self.request_render("overlay", "orders")
                self._refresh_panels()
            return
        if who == self.actor and info.status == VISIBLE:
            if self.selected == cell:
                unit = self.panels.requested_unit_type()
                self._apply_action(Action("recruit", self.actor, target=cell,
                                          options={"unit_type": unit} if unit != "infantry" else {}))
            else:
                self.selected = cell
                self.selected_cells = {cell}
                self.status_lbl.config(text="ЛКМ ещё раз: наём; ПКМ по своей клетке: переброска / маршрут.")
                self.request_render("overlay", "orders")
                self._refresh_panels()
            return
        source = self.selected
        if who is NEUTRAL:
            if info.status != VISIBLE:
                self.status_lbl.config(text="Для захвата нужны текущие сведения. Сначала разведайте область.")
                return
            self.selected = None
            self.selected_cells.clear()
            self.request_render("overlay", "orders")
            self._apply_action(Action("capture", self.actor, target=cell))
        else:
            if (source is not None and (source not in view.neighbors(r, c)
                    or view.owner[source[0]][source[1]] != self.actor
                    or view.power[source[0]][source[1]] is None
                    or view.power[source[0]][source[1]] <= self.state.settings.min_garrison)):
                source = None
            try:
                amount = self.panels.requested_amount()
                composition = self.panels.requested_composition()
            except ValueError as error:
                self.status_lbl.config(text=str(error))
                return
            self.confirm_attack(source, cell, amount, composition=composition)

    def on_right_click(self, event):
        if self.paused:
            return
        if self.saving_active:
            return
        if self.handoff_active:
            return
        if self._shoot_target_mode or self._building_context or self._logistics_pick:
            self._clear_shot_mode()
            self.status_lbl.config(text="Выбор цели выстрела отменён.")
            self.request_render("overlay", "orders")
            return
        if self._spy_target_mode:
            self._spy_target_mode = False
            self.status_lbl.config(text="Разведка отменена.")
            self.request_render("overlay")
            return
        if (self.game_over or self.ai_busy or not self.selected or self._drag
                or self._space_down or self._left_press
                or self.state.current_faction.controller != "human"):
            return
        cell = self.screen_to_cell(event.x, event.y)
        if cell is None:
            return
        try:
            amount = self.panels.requested_amount()
            composition = self.panels.requested_composition()
        except ValueError as error:
            self.status_lbl.config(text=str(error))
            return
        result = self.issue_selection_route(cell, amount, composition=composition)
        if result is not None and getattr(result, "ok", False) and not self._orders_busy:
            self.selected = cell
            self.selected_cells = {cell}
            self.request_render("overlay", "orders")
            self._refresh_panels()

    def _discard_planner(self, reason="stale"):
        planner, self._planner = getattr(self, "_planner", None), None
        if planner is not None:
            discard = getattr(planner, "discard", None)
            if discard is not None:
                discard(reason)
            else:
                planner.close()

    def _valid_ai_turn(self, generation, token):
        return (generation == self._generation and token is not None
                and token[0] is self.state and token[1] == self.actor
                and token[2] == self.state.turn_number and self.ai_busy and not self.game_over)

    def _turn_controller(self):
        token = (self.state, self.actor, self.state.turn_number)
        if token != self._ai_controller_token:
            self._ai_controller = AITurn(self.state, actor=self.actor)
            self._ai_controller_token = token
        return self._ai_controller

    def _schedule_ai_run(self, delay=None):
        self._cancel_after("_ai_after")
        generation, token = self._generation, self._ai_turn_token
        delay = self._ai_delay() if delay is None else delay
        self._ai_after = self.root.after(delay, lambda: self._run_ai_step(generation=generation, token=token))

    def _start_planner(self):
        self._discard_planner()
        self._planning_serial += 1
        self._planner_revision = self.state.revision
        self._planner = self._turn_controller().start_planning()
        self._schedule_plan_step()

    def _schedule_plan_step(self):
        self._cancel_after("_ai_after")
        generation, token, serial = self._generation, self._ai_turn_token, self._planning_serial
        self._ai_after = self.root.after(1, lambda: self._plan_ai_step(generation, token, serial))

    def _resume_bot(self):
        if self.paused or not self._valid_ai_turn(self._generation, self._ai_turn_token):
            return
        if self._setup_dialog is not None or self._io_dialog or self.saving_active:
            self._schedule_ai_run(80)
            return
        decision = self._turn_controller().next_decision()
        if decision == "orders":
            self._ai_waiting_for_orders = True
            self._start_orders()
        elif decision == "execute":
            self._schedule_ai_run(1)
        elif decision == "plan":
            self._start_planner()
        elif decision == "end":
            self._finish_actor()
        else:
            self.check_winner()

    def _begin_actor(self):
        if self.saving_active or self.paused:
            return
        self._cancel_after("_ai_after")
        self._cancel_after("_orders_after")
        if self.check_winner():
            return
        if self.handoff_active:
            self._show_handoff()
            return
        if self._prepare_handoff():
            return
        self.selected = self.hover_cell = None
        self.selected_cells.clear()
        self._attack_preview = self._rally_source = self._group_target = None
        self._spy_target_mode = False
        self._clear_shot_mode()
        self._update_hint()
        if self.check_winner():
            return
        faction = self.state.current_faction
        if faction.controller == "human":
            changed_viewer = self.viewer_id != self.actor
            self.viewer_id = self.actor
            if changed_viewer:
                self._attack_mode_var.set("annex")
        self.state.phase = "bot" if faction.controller == "bot" else "human"
        self.ai_busy = faction.controller == "bot"
        self._ai_turn_token = (self.state, self.actor, self.state.turn_number) if self.ai_busy else None
        if self.ai_busy:
            self._collapsed_events = 0
        self.end_turn_btn.config(state=tk.DISABLED if self.ai_busy else tk.NORMAL)
        summary = f" Событий без анимации: {self._collapsed_events}." if self._collapsed_events else ""
        self.status_lbl.config(text=f"Ход: {faction.name}." + (" ИИ думает..." if self.ai_busy else summary))
        self.draw()
        self._refresh_panels()
        if self.orders.active:
            self._start_orders()
            self._ai_waiting_for_orders = self.ai_busy
        elif self.ai_busy:
            self._resume_bot()

    def end_turn(self):
        if self.paused or self.handoff_active or self.saving_active or self.game_over or self.ai_busy:
            return
        if self.orders.active:
            self.status_lbl.config(text="Завершите или отмените активные маршруты.")
            return
        if self.state.settings.upkeep_enabled:
            finance = self.panels.cache.economy(self.state, self.viewer_id)
            upkeep = finance.upkeep
            if upkeep["demobilize"]:
                if not messagebox.askyesno("Прогноз следующего вашего хода",
                        f"По текущей карте: доход +{finance.next_income}; содержание: {upkeep_cost_text(upkeep)}; "
                        f"остаток {finance.projected_gold}.\nВынужденная демобилизация: {upkeep['demobilize']} воинов.\n"
                        "Обстановка может измениться до вашего хода. Завершить ход?", parent=self.root):
                    return
        self._finish_actor()

    def _finish_actor(self):
        if self.saving_active or self.paused:
            return
        if self.orders.active:
            self._ai_waiting_for_orders = self.ai_busy
            self._start_orders()
            return
        self._applying_action = True
        try:
            if self.state.current_faction.controller == "bot":
                result = self._turn_controller().finish(end_turn=True)
            else:
                clear_pending(self.state)
                result = self.rules.apply(self.state, Action("end_turn", self.actor))
        finally:
            self._applying_action = False
        if not result.ok:
            self.status_lbl.config(text=result.reason if self.actor == self.viewer_id else "Ход ИИ продолжается.")
            return
        self.state.phase = ("finished" if self.state.phase == "finished" or self.state.winner is not None else
                            "bot" if self.state.current_faction.controller == "bot" else "human")
        if self.state.phase != "finished":
            self._prepare_handoff()
        self._flush_pending_saves(turn_boundary=True)
        if not self._save_autosave():
            self._begin_actor()

    def _plan_ai_step(self, generation, token=None, serial=None):
        token = self._ai_turn_token if token is None else token
        serial = self._planning_serial if serial is None else serial
        if self.paused or not self._valid_ai_turn(generation, token) or serial != self._planning_serial:
            return
        if self._planner is None:
            return
        self._ai_after = None
        if self._setup_dialog is not None or self._io_dialog or self.saving_active:
            self._ai_after = self.root.after(80, lambda: self._plan_ai_step(generation, token, serial))
            return
        if self.state.revision != self._planner_revision:
            self._discard_planner("stale")
            self._resume_bot()
            return
        try:
            next(self._planner)
        except StopIteration as result:
            self._planner = None
            if (self._valid_ai_turn(generation, token) and self.state.revision == self._planner_revision
                    and self._turn_controller().accept(result.value)):
                self._schedule_ai_run(1)
            elif self._valid_ai_turn(generation, token):
                self._resume_bot()
            return
        self._schedule_plan_step()

    def _run_ai_step(self, actions=None, generation=None, token=None):
        # actions is retained only for old callers; accepted queues live in ai_memory.
        generation = self._generation if generation is None else generation
        token = self._ai_turn_token if token is None else token
        if self.paused or not self._valid_ai_turn(generation, token):
            return
        self._ai_after = None
        if self._setup_dialog is not None or self._io_dialog or self.saving_active:
            self._ai_after = self.root.after(80, lambda: self._run_ai_step(generation=generation, token=token))
            return
        if self.orders.active:
            self._ai_waiting_for_orders = True
            self._start_orders()
            return
        commands = pending_commands(self.state)
        if not commands:
            self._resume_bot()
            return
        command = commands[0]
        self._applying_action = True
        try:
            result = execute_command(self.state, command, rules=self.rules)
            advance_pending(self.state)
            self._turn_controller().command_done(command, result)
        finally:
            self._applying_action = False
        self._present_result(command, result)
        if not self._valid_ai_turn(generation, token):
            return
        if self.orders.active:
            self._ai_waiting_for_orders = True
            self._start_orders()
        else:
            self._schedule_ai_run()

    def check_winner(self):
        lesson = scenario_status(self.state)
        terminal_lesson = lesson is not None and lesson["status"] in {"won", "lost"}
        winner = self.state.winner
        if not terminal_lesson and winner is None:
            return False
        if not self.game_over:
            self._discard_planner("finished")
            self._clear_shot_mode()
            self.game_over = True
            self.state.phase = "finished"
            self.ai_busy = False
            self.end_turn_btn.config(state=tk.DISABLED)
            self._cancel_after("_ai_after")
            self._cancel_after("_orders_after")
            self._orders_pending_ids.clear()
            clear_pending(self.state)
            for order in tuple(self.orders.active):
                self.orders.cancel(order["id"], actor=self.actor)
            self._orders_busy = False
            finalize_game(self.state)
            try:
                RecordManager(self.records_path).record(self.state)
            except (RecordError, OSError) as error:
                self.save_status.set(f"Не удалось сохранить результат: {error}")
            self._update_scenario_label()
            self.stats_panel.show("results")
            if terminal_lesson:
                messagebox.showinfo("Урок завершён", lesson["message"], parent=self.root)
            else:
                name = self.state.factions[winner].name
                self._sound("win")
                messagebox.showinfo("Партия завершена", f"{name} побеждает! Раундов: {self.turn}.",
                                    parent=self.root)
        return True

    def close(self):
        self._discard_planner("closed")
        self._ai_controller = self._ai_controller_token = None
        self._detach_autosave()
        self._discard_pending_saves("Сохранение в очереди отменено при закрытии.")
        for name in ("_render_after", "_float_after", "_ai_after", "_pan_after", "_orders_after", "_startup_after"):
            self._cancel_after(name)
        self.panels.close()
        self.stats_panel.close()
        self.root.destroy()
        if self._save_executor is not None:
            self._save_executor.shutdown(wait=True)
            self._save_executor = None


def main():
    from .main_menu import GameApplication
    root = tk.Tk()
    GameApplication(root)
    root.mainloop()
