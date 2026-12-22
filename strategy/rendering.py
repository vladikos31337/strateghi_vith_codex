"""Cached world raster and bounded visible Canvas tiles."""
import math
import tkinter as tk
from contextlib import contextmanager
from functools import wraps
from .settings import *
from .model import BoardModel


FACTION_PALETTE = FACTION_COLORS
_DIM_COLORS = {}
_BLEND_COLORS = {}
TERRAIN_NAMES = {PLAIN: "Земля", MINE: "Шахта", MOUNTAIN: "Гора", FOREST: "Лес",
                 SWAMP: "Болото", WATER: "Река", BRIDGE: "Переправа"}
BUILDING_NAMES = {"tower": "Сторожевая башня", "fort": "Форт", "barracks": "Казарма", "market": "Рынок"}
BUILDING_COLORS = {"tower": "#f9e2af", "fort": "#e6b07d", "barracks": "#f5c2e7", "market": "#94e2d5"}
TERRAIN_TINTS = {FOREST: "#286843", SWAMP: "#687347", BRIDGE: "#b68c58"}
UNIT_ABBREVIATIONS = {"infantry": "П", "cavalry": "К", "archer": "Л", "artillery": "А"}


def _army_label(board, cell, power, size):
    groups = getattr(board, "armies", {}).get(cell, ())
    counts = {}
    for group in groups:
        kind, count = group["type"], group["count"]
        counts[kind] = counts.get(kind, 0) + count
    types = [kind for kind in UNIT_ABBREVIATIONS if counts.get(kind)]
    if size < 50 or not types or types == ["infantry"]:
        return str(power)
    if size < 100:
        return f"{power}\n" + " ".join(UNIT_ABBREVIATIONS[kind] for kind in types)
    parts = [f"{UNIT_ABBREVIATIONS[kind]}{counts[kind]}" for kind in types]
    return f"{power}\n" + "\n".join(" ".join(parts[index:index + 2]) for index in range(0, len(parts), 2))


def _blend(color, tint, amount=.55):
    key = color, tint, amount
    if key not in _BLEND_COLORS:
        left, right = bytes.fromhex(color[1:]), bytes.fromhex(tint[1:])
        _BLEND_COLORS[key] = "#" + "".join(f"{round(a * (1 - amount) + b * amount):02x}"
                                            for a, b in zip(left, right))
    return _BLEND_COLORS[key]


def _known_building(board, cell, objects=None):
    known = getattr(board, "buildings", None)
    building = known.get(cell) if known is not None else None
    if building is None:
        building = (objects or {}).get("building")
    if hasattr(building, "get"):
        building = building.get("kind")
    if building is None and cell in getattr(board, "towers", ()):
        building = "tower"
    return building


def _terrain_fill(board, owner, terrain, *, mine=False):
    base = faction_color(board, owner)
    if terrain == MOUNTAIN:
        return MOUNTAIN_COLOR
    if terrain == WATER:
        return "#164668"
    tint = TERRAIN_TINTS.get(terrain)
    if tint is not None:
        return tint if owner is NEUTRAL else _blend(base, tint)
    return mine_color(board, owner) if mine and terrain == MINE else base


def _supply_fill(board, cell, who, color, enabled, viewer):
    supplied = getattr(board, "supplied", None)
    if enabled and who == viewer and supplied is not None:
        return _blend(color, "#43af72" if cell in supplied else "#cd5760", .6)
    return color


def _dim(color):
    if color not in _DIM_COLORS:
        _DIM_COLORS[color] = "#" + "".join(f"{round(channel * .42):02x}"
                                           for channel in bytes.fromhex(color[1:]))
    return _DIM_COLORS[color]


def _visibility(board, r, c):
    return board.visibility[r][c] if hasattr(board, "visibility") else 2


def _known_objects(board, r, c):
    objects = getattr(board, "objects", None)
    return objects.get((r, c), {}) if objects is not None else {}


def _canvas_frame(method):
    @wraps(method)
    def frame(self, *args, **kwargs):
        with self.canvas_batch():
            return method(self, *args, **kwargs)
    return frame


def faction_color(board, who):
    """IDs may be strings or zero; palette slots follow faction order."""
    if who is NEUTRAL:
        return "#313244"
    ids = tuple(board.faction_ids)
    if who not in ids:
        return "#64748b"
    return FACTION_PALETTE[ids.index(who) % len(FACTION_PALETTE)]


def mine_color(board, who):
    color = faction_color(board, who)
    if who is NEUTRAL:
        return "#b9a16f"
    rgb = bytes.fromhex(color[1:])
    return "#" + "".join(f"{round(channel * .55 + 255 * .45):02x}" for channel in rgb)


class WorldRaster:
    """Кэш цветов мира. Фото видимой области состоит из горизонтальных полос.

    Нужны только стандартные Python и Tk: ни Pillow, ни объект Canvas на клетку.
    При прокрутке повторно используются цвета; миникарта не пересчитывается.
    """
    def __init__(self):
        self.revision = None
        self.board = None
        self.rows = []
        self.build_count = 0
        self.full_build_count = 0
        self.cell_updates = 0

    @staticmethod
    def _changed_view_cells(previous, current, *, threats, supply):
        # Raw BoardModel arrays are mutable: their old object is not a snapshot.
        # Only actual immutable authorized projections can be diffed safely.
        from .intel import FactionView
        if (type(previous) is not FactionView or type(current) is not FactionView
                or previous.size != current.size or previous.faction_ids != current.faction_ids):
            return None
        changed, n = set(), current.size
        for field in ("owner", "terrain", "visibility") + (("power",) if threats else ()):
            before, after = getattr(previous, field), getattr(current, field)
            if type(before) is not tuple or type(after) is not tuple or len(before) != n or len(after) != n:
                return None
            for row, (left, right) in enumerate(zip(before, after)):
                if type(left) is not tuple or type(right) is not tuple or len(left) != n or len(right) != n:
                    return None
                if left is right or left == right:
                    continue
                changed.update((row, col) for col, (a, b) in enumerate(zip(left, right)) if a != b)
        # Compare actual old/new values, not just the newest dirty_cells hint:
        # panels may have consumed several intermediate projections already.
        for field in ("objects", "buildings"):
            before, after = getattr(previous, field), getattr(current, field)
            if before is not after:
                changed.update(cell for cell in before.keys() | after.keys()
                               if before.get(cell) != after.get(cell))
        changed.update(previous.towers ^ current.towers)
        if supply:
            changed.update(previous.supplied ^ current.supplied)
        if any(not current.in_bounds(cell) for cell in changed):
            return None
        return changed

    def sync(self, board: BoardModel, *, owners=True, resources=True,
             threats=False, supply=False, viewer=None, power_revision=0) -> bool:
        identity = (getattr(board, "epoch", id(board)), board.viewer_id) if hasattr(board, "viewer_id") else id(board)
        revision = (identity, board.world_revision, owners, resources, threats, supply,
                    viewer if threats or supply else None, power_revision if threats else 0)
        if revision == self.revision:
            return False
        faction_ids = (NEUTRAL, *board.faction_ids)
        land_colors = {who: faction_color(board, who) for who in faction_ids}
        mine_colors = {who: mine_color(board, who) for who in faction_ids}
        terrain_colors = {(who, terrain): _terrain_fill(board, who, terrain, mine=resources)
                          for who in faction_ids for terrain in TERRAIN_TYPES}
        palette = {}
        for color in (*land_colors.values(), *mine_colors.values(), MOUNTAIN_COLOR, BACKGROUND, "#c66d3f"):
            palette[color] = bytes.fromhex(color[1:])
        compatible = (self.revision is not None and self.revision[0] == identity
                      and self.revision[2:7] == revision[2:7] and len(self.rows) == board.size)
        changed = (self._changed_view_cells(self.board, board, threats=threats, supply=supply)
                   if compatible else None)

        def pixel(r, c):
            who, terrain = board.owner[r][c], board.terrain[r][c]
            displayed_owner = who if owners else NEUTRAL
            color = terrain_colors.get((displayed_owner, terrain), land_colors[displayed_owner])
            power = board.power[r][c]
            objects = _known_objects(board, r, c)
            color = _supply_fill(board, (r, c), who, color, supply, viewer)
            if threats and terrain not in {MOUNTAIN, WATER} and who is not NEUTRAL and who != viewer and power is not None and power > 1:
                color = "#c66d3f"
            else:
                building = _known_building(board, (r, c), objects)
                if building in BUILDING_COLORS:
                    color = _supply_fill(board, (r, c), who, BUILDING_COLORS[building], supply, viewer)
            if resources and objects.get("ruin"):
                color = "#6c7086" if objects["ruin"]["used"] else "#a6e3a1"
            if objects.get("pillage", {}).get("remaining", 0) > 0:
                color = "#f38ba8"
            visibility = _visibility(board, r, c)
            color = "#000000" if visibility == 0 else _dim(color) if visibility == 1 else color
            if color not in palette:
                palette[color] = bytes.fromhex(color[1:])
            return palette[color]

        if changed is None:
            self.rows = [[pixel(r, c) for c in range(board.size)] for r in range(board.size)]
            self.full_build_count += 1
            self.cell_updates += board.size * board.size
        else:
            for r, c in changed:
                self.rows[r][c] = pixel(r, c)
            self.cell_updates += len(changed)
        self.revision = revision
        # Удерживаем текущую модель: новый мир не может случайно получить
        # тот же id и номер ревизии после освобождения предыдущего.
        self.board = board
        self.build_count += 1
        return True

    def ppm(self, width: int, height: int, x: float, y: float, cell: float) -> bytes:
        n = len(self.rows)
        bg = bytes.fromhex(BACKGROUND[1:])

        def pixel_edge(index, origin, extent):
            edge = max(0, min(extent, math.ceil((index - origin) * cell)))
            # Согласуем погрешность float с обратным преобразованием камеры.
            # Например 68 / (68 * .04) чуть меньше 25, хотя произведение
            # 25 * (68 * .04) округляется ровно до 68.
            if edge > 0 and origin + (edge - 1) / cell >= index:
                edge -= 1
            if edge < extent and origin + edge / cell < index:
                edge += 1
            return edge

        first_c, last_c = max(0, math.floor(x)), min(n, math.ceil(x + width / cell))
        first_r, last_r = max(0, math.floor(y)), min(n, math.ceil(y + height / cell))
        spans = []
        for c in range(first_c, last_c):
            # Пиксель с целым x принадлежит новой клетке, только когда
            # x >= её дробной экранной границы. floor сдвигал цвет на
            # один пиксель относительно screen_to_cell после зума.
            left = pixel_edge(c, x, width)
            right = pixel_edge(c + 1, x, width)
            spans.append((c, left, right))
        blank = bg * width
        rows, previous = [], 0
        for r in range(first_r, last_r):
            top = pixel_edge(r, y, height)
            bottom = pixel_edge(r + 1, y, height)
            if top > previous:
                rows.append(blank * (top - previous))
            parts, edge = [], 0
            for c, left, right in spans:
                if left > edge:
                    parts.append(bg * (left - edge))
                parts.append(self.rows[r][c] * (right - left))
                edge = right
            parts.append(bg * (width - edge))
            rows.append(b"".join(parts) * (bottom - top))
            previous = bottom
        rows.append(blank * (height - previous))
        return f"P6\n{width} {height}\n255\n".encode("ascii") + b"".join(rows)


class MapRenderer:
    MAX_ORDER_LINES = 256
    MAX_OVERVIEW_LINES = 64

    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.tiles = {}
        self.pool = []
        self.raster = WorldRaster()
        self.overview_photo = None
        self.overview_revision = None
        self.overview_item = canvas.create_image(0, 0, anchor=tk.NW, state=tk.HIDDEN)
        self.mode = None
        self.board = None
        self.layers = {"owners": True, "resources": True, "routes": True, "threats": False, "supply": False}
        self.viewer_id = PLAYER
        self._power_revision = 0
        self.order_lines = []
        self.selection_rects = []
        self._route_bounds = {}
        self.order_summary = None
        self.vision_item = None
        self.capital_item = None
        self.show_capital = True
        self.tactical_rects = []
        self.network_lines = []
        self._network_bounds = {}
        self._batch_commands = None
        self.tile_updates = 0
        self.overview_updates = 0
        self.overlay_items = [canvas.create_rectangle(0, 0, 0, 0, state=tk.HIDDEN,
                                                       tags="overlay") for _ in range(6)]

    def _new_tile(self):
        return (self.canvas.create_rectangle(0, 0, 0, 0, tags="terrain"),
                self.canvas.create_polygon(0, 0, 0, 0, 0, 0, tags="terrain"),
                self.canvas.create_text(0, 0, tags="terrain"))

    @contextmanager
    def canvas_batch(self):
        owner = self._batch_commands is None
        if owner:
            self._batch_commands = []
        try:
            yield
        finally:
            if owner:
                commands, self._batch_commands = self._batch_commands, None
                if commands:
                    # Every command is a Tcl list, never a concatenated script.
                    self.canvas.tk.call("apply", (("commands",),
                                        "foreach command $commands {{*}$command}"), tuple(commands))

    def _command(self, operation, *words):
        command = (self.canvas._w, operation, *words)
        if self._batch_commands is not None:
            self._batch_commands.append(command)
            return None
        return self.canvas.tk.call(*command)

    def _coords(self, item, *coordinates):
        return self._command("coords", item, *coordinates)

    def _configure(self, item, **options):
        words = tuple(word for key, value in options.items() for word in ("-" + key, value))
        return self._command("itemconfigure", item, *words)

    def _raise(self, tag):
        return self._command("raise", tag)

    def _lower(self, tag):
        return self._command("lower", tag)

    def _allocate_tiles(self, count):
        commands = []
        for _ in range(count):
            commands.extend(((self.canvas._w, "create", "rectangle", 0, 0, 0, 0, "-tags", "terrain"),
                             (self.canvas._w, "create", "polygon", 0, 0, 0, 0, 0, 0, "-tags", "terrain"),
                             (self.canvas._w, "create", "text", 0, 0, "-tags", "terrain")))
        if commands:
            result = self.canvas.tk.call("apply", (("commands",),
                                         "set ids {}; foreach command $commands {lappend ids [{*}$command]}; return $ids"),
                                         tuple(commands))
            items = tuple(map(int, result))
            self.pool.extend(tuple(items[index:index + 3]) for index in range(0, len(items), 3))

    def _update_tile(self, cell, ids, board, camera):
        r, c = cell
        x, y = camera.cell_to_screen(r, c)
        size = camera.cell_size
        gap = min(2, max(0.7, size * 0.03))
        who, terrain = board.owner[r][c], board.terrain[r][c]
        visibility = _visibility(board, r, c)
        power = board.power[r][c]
        objects = _known_objects(board, r, c)
        ruin, pillage = objects.get("ruin"), objects.get("pillage")
        rect, icon, number = ids
        self._coords(rect, x + gap, y + gap, x + size - gap, y + size - gap)
        fill_owner = who if self.layers.get("owners", True) else NEUTRAL
        threat = (self.layers.get("threats", False) and who is not NEUTRAL
                  and who != self.viewer_id and power is not None and power > 1)
        fill = _terrain_fill(board, fill_owner, terrain)
        fill = _supply_fill(board, cell, who, fill, self.layers.get("supply", False), self.viewer_id)
        fill = "#000000" if visibility == 0 else _dim(fill) if visibility == 1 else fill
        building = _known_building(board, cell, objects)
        supplied = getattr(board, "supplied", None)
        isolated = (self.layers.get("supply", False) and who == self.viewer_id and
                    supplied is not None and cell not in supplied)
        border = ("#fb923c" if threat else "#f38ba8" if pillage and pillage["remaining"] > 0 else
                  "#cd5760" if isolated else BUILDING_COLORS[building] if building in BUILDING_COLORS and visibility else
                  "#6c7086" if pillage else "#181825")
        self._configure(rect, fill=fill,
                                  outline=_dim(border) if visibility == 1 else border,
                                  width=max(1, size / (34 if threat else 68)), state=tk.NORMAL)
        if terrain == MOUNTAIN and visibility:
            self._coords(icon, x + size * .5, y + size * .25,
                               x + size * .25, y + size * .7,
                               x + size * .75, y + size * .7)
            self._configure(icon, fill="#6c7086", outline="", state=tk.NORMAL)
        elif building in BUILDING_COLORS and visibility:
            shapes = {
                "tower": (.75, .08, .92, .4, .58, .4),
                "fort": (.56, .12, .65, .12, .65, .2, .73, .2, .73, .12, .82, .12,
                         .82, .2, .90, .2, .90, .12, .96, .12, .96, .4, .56, .4),
                "barracks": (.6, .08, .9, .08, .9, .26, .68, .26, .68, .42, .6, .42),
                "market": (.75, .08, .94, .25, .75, .42, .56, .25),
            }
            points = shapes[building]
            self._coords(icon, *(origin + (.78 + (value - .56) * .42 if index % 2 == 0 else
                                           .08 + (value - .08) * .42) * size
                                 for index, (origin, value) in enumerate(zip((x, y) * (len(points) // 2), points))))
            color = BUILDING_COLORS[building]
            self._configure(icon, fill=_dim(color) if visibility == 1 else color, outline="", state=tk.NORMAL)
        elif ruin and visibility and self.layers.get("resources", True):
            self._coords(icon, x + size * .72, y + size * .12,
                               x + size * .90, y + size * .31,
                               x + size * .72, y + size * .38,
                               x + size * .56, y + size * .31)
            color = "#6c7086" if ruin["used"] else "#a6e3a1"
            self._configure(icon, fill=_dim(color) if visibility == 1 else color,
                                      outline="", state=tk.NORMAL)
        elif terrain == MINE and visibility and self.layers.get("resources", True):
            self._coords(icon, x + size * .2, y + size * .10,
                               x + size * .30, y + size * .2,
                               x + size * .2, y + size * .30,
                               x + size * .10, y + size * .2)
            self._configure(icon, fill="#f9e2af", outline="", state=tk.NORMAL)
        elif terrain == FOREST and visibility:
            self._coords(icon, x + size * .24, y + size * .08, x + size * .08, y + size * .34,
                         x + size * .19, y + size * .34, x + size * .19, y + size * .43,
                         x + size * .29, y + size * .43, x + size * .29, y + size * .34,
                         x + size * .4, y + size * .34)
            self._configure(icon, fill=_dim("#7bd88f") if visibility == 1 else "#7bd88f", outline="", state=tk.NORMAL)
        elif terrain == SWAMP and visibility:
            self._coords(icon, x + size * .12, y + size * .74, x + size * .3, y + size * .68,
                         x + size * .5, y + size * .76, x + size * .7, y + size * .68,
                         x + size * .88, y + size * .74, x + size * .88, y + size * .83,
                         x + size * .12, y + size * .83)
            self._configure(icon, fill=_dim("#b3c58a") if visibility == 1 else "#b3c58a", outline="", state=tk.NORMAL)
        elif terrain == BRIDGE and visibility:
            self._coords(icon, x + size * .12, y + size * .35, x + size * .88, y + size * .35,
                         x + size * .88, y + size * .65, x + size * .12, y + size * .65)
            self._configure(icon, fill=_dim("#e8c78b") if visibility == 1 else "#e8c78b", outline="", state=tk.NORMAL)
        else:
            self._configure(icon, state=tk.HIDDEN)
        label = _army_label(board, cell, power, size) if power is not None and visibility == 2 else ""
        self._coords(number, *camera.cell_to_screen(r, c, center=True))
        self._configure(number, text=label, fill="white",
                                  font=("Segoe UI", -max(8, round(size * (12 if "\n" in label else 16) / 68)), "bold"),
                                  state=tk.NORMAL if power is not None and power > 0 and visibility == 2 and size >= 30
                                  and terrain not in {MOUNTAIN, WATER} else tk.HIDDEN)
        self.tile_updates += 1

    @_canvas_frame
    def render_map(self, board, camera, *, view_changed=False):
        projected = hasattr(board, "visibility")
        revision = ((getattr(board, "epoch", id(board)), board.viewer_id, board.revision)
                    if projected else (id(board), board.world_revision))
        dirty_cells = (board.dirty_cells if not projected or
                       getattr(self, "_last_map_revision", None) != revision else ())
        if dirty_cells:
            previous = self.board
            same_view = (projected and previous is not None and
                         getattr(previous, "viewer_id", None) == board.viewer_id and
                         getattr(previous, "epoch", None) == getattr(board, "epoch", None))
            if not same_view or any(board.power[r][c] != previous.power[r][c] for r, c in dirty_cells):
                self._power_revision += 1
        if board is not self.board:
            compatible_projection = (hasattr(board, "viewer_id") and self.board is not None
                                     and getattr(self.board, "viewer_id", None) == board.viewer_id
                                     and getattr(self.board, "epoch", None) == getattr(board, "epoch", None)
                                     and self.board.size == board.size)
            self.board = board
            if not compatible_projection:
                self.mode = None
                self._route_bounds.clear()
        r0, r1, c0, c1 = camera.visible_bounds()
        mode = ("detail" if camera.cell_size >= DETAIL_CELL_SIZE
                and (r1 - r0) * (c1 - c0) <= MAX_DETAIL_CELLS else "overview")
        switched = mode != self.mode
        self.mode = mode
        if mode == "overview":
            # Пул не хранит скрытую полную карту: только максимум видимых плиток.
            for ids in self.tiles.values():
                for item in ids:
                    self._configure(item, state=tk.HIDDEN)
                self._configure(ids[2], text="")
                self.pool.append(ids)
            self.tiles.clear()
            self.raster.sync(board, owners=self.layers.get("owners", True),
                             resources=self.layers.get("resources", True),
                             threats=self.layers.get("threats", False), supply=self.layers.get("supply", False), viewer=self.viewer_id,
                             power_revision=self._power_revision)
            # Миникарта тоже использует raster. Её синхронизация не означает,
            # что основное фото уже обновлено до той же версии мира.
            if view_changed or switched or self.overview_revision != self.raster.revision:
                data = self.raster.ppm(camera.width, camera.height, camera.x, camera.y,
                                       camera.cell_size)
                self.overview_photo = tk.PhotoImage(master=self.canvas, data=data, format="PPM")
                self._configure(self.overview_item, image=self.overview_photo, state=tk.NORMAL)
                self._lower(self.overview_item)
                self.overview_revision = self.raster.revision
                self.overview_updates += 1
        else:
            self._configure(self.overview_item, state=tk.HIDDEN)
            if view_changed or switched:
                visible = {(r, c) for r in range(r0, r1) for c in range(c0, c1)}
                for cell in self.tiles.keys() - visible:
                    ids = self.tiles.pop(cell)
                    for item in ids:
                        self._configure(item, state=tk.HIDDEN)
                    self._configure(ids[2], text="")
                    self.pool.append(ids)
                self._allocate_tiles(max(0, len(visible - self.tiles.keys()) - len(self.pool)))
                for cell in visible:
                    if cell not in self.tiles:
                        self.tiles[cell] = self.pool.pop()
                    self._update_tile(cell, self.tiles[cell], board, camera)
            else:
                for cell in set(dirty_cells) & self.tiles.keys():
                    self._update_tile(cell, self.tiles[cell], board, camera)
        self._render_capital(board, camera)
        self._raise("overlay")
        self._raise("orders")
        self._raise("float")
        self._raise("float")
        self._last_map_revision = revision
        if isinstance(board.dirty_cells, set):
            board.dirty_cells.clear()

    def _render_capital(self, board, camera):
        cell = getattr(board, "capital", None)
        if not self.show_capital or cell is None or not _visibility(board, *cell):
            if self.capital_item is not None:
                self._configure(self.capital_item, state=tk.HIDDEN)
            return
        x, y = camera.cell_to_screen(*cell, center=True)
        if not (-24 <= x <= camera.width + 24 and -24 <= y <= camera.height + 24):
            if self.capital_item is not None:
                self._configure(self.capital_item, state=tk.HIDDEN)
            return
        if self.capital_item is None:
            self.capital_item = self.canvas.create_polygon(0, 0, 0, 0, fill="#ffe08a", outline="#11111b", tags="capital")
        radius = max(4, min(12, camera.cell_size * .10))
        if camera.cell_size >= 24:
            left, top = camera.cell_to_screen(*cell)
            x, y = left + radius + 2, top + camera.cell_size - radius - 2
        points = []
        for index in range(10):
            angle, extent = -math.pi / 2 + index * math.pi / 5, radius * (1 if index % 2 == 0 else .44)
            points.extend((x + math.cos(angle) * extent, y + math.sin(angle) * extent))
        self._coords(self.capital_item, *points)
        self._configure(self.capital_item, state=tk.NORMAL, width=max(1, min(3, camera.cell_size * .02)))
        self._raise(self.capital_item)

    @_canvas_frame
    def render_vision_radius(self, camera, cell=None, radius=0):
        if cell is None:
            if self.vision_item is not None:
                self._configure(self.vision_item, state=tk.HIDDEN)
            return
        if self.vision_item is None:
            self.vision_item = self.canvas.create_rectangle(0, 0, 0, 0, fill="",
                                                            outline="#f9e2af", dash=(5, 3), tags="vision")
        r, c = cell
        x1, y1 = camera.cell_to_screen(r - radius, c - radius)
        x2, y2 = camera.cell_to_screen(r + radius + 1, c + radius + 1)
        self._coords(self.vision_item, x1, y1, x2, y2)
        self._configure(self.vision_item, state=tk.NORMAL,
                                  width=max(1, min(4, camera.cell_size * .03)))
        self._raise("vision")

    @_canvas_frame
    def render_overlays(self, board, camera, selected, hover, actor=PLAYER):
        cells = []
        if selected:
            cells.append((selected, "#f9e2af"))
            cells.extend((pos, "#89b4fa") for pos in board.neighbors(*selected)
                         if board.owner[pos[0]][pos[1]] == actor)
        if hover and hover != selected and board.terrain[hover[0]][hover[1]] not in {MOUNTAIN, WATER}:
            cells.append((hover, "#cdd6f4"))
        for index, item in enumerate(self.overlay_items):
            if index >= len(cells):
                self._configure(item, state=tk.HIDDEN)
                continue
            (r, c), color = cells[index]
            x, y = camera.cell_to_screen(r, c)
            size = camera.cell_size
            gap = min(2, size * .03)
            self._coords(item, x + gap, y + gap, x + size - gap, y + size - gap)
            self._configure(item, outline=color, fill="",
                                      width=max(1, min(5, size * 3 / 68)), state=tk.NORMAL)
        self._raise("overlay")

    @_canvas_frame
    def render_orders(self, camera, orders, *, selected_cells=(), target=None, visible=True):
        """Persistent world lines and visible selection rectangles; no map rebuild."""
        lines = []
        selected_cells = set(selected_cells)
        limit = self.MAX_OVERVIEW_LINES if camera.cell_size < 24 else self.MAX_ORDER_LINES

        def clip_segment(a, b):
            x1, y1 = camera.cell_to_screen(*a, center=True)
            x2, y2 = camera.cell_to_screen(*b, center=True)
            dx, dy = x2 - x1, y2 - y1
            low, high = 0.0, 1.0
            for p, q in ((-dx, x1), (dx, camera.width - x1),
                         (-dy, y1), (dy, camera.height - y1)):
                if p == 0:
                    if q < 0:
                        return None
                    continue
                ratio = q / p
                if p < 0:
                    low = max(low, ratio)
                else:
                    high = min(high, ratio)
                if low > high:
                    return None
            return (x1 + low * dx, y1 + low * dy, x1 + high * dx, y1 + high * dy)

        def append_path(path, color):
            run = []
            for a, b in zip(path, path[1:]):
                segment = clip_segment(a, b)
                if segment is None:
                    if run:
                        lines.append((run, color))
                        run = []
                    if len(lines) >= limit:
                        return
                    continue
                if run and tuple(run[-2:]) != segment[:2]:
                    lines.append((run, color))
                    run = []
                if len(lines) >= limit:
                    return
                if not run:
                    run.extend(segment[:2])
                run.extend(segment[2:])
            if run and len(lines) < limit:
                lines.append((run, color))

        if target:
            append_path((target["source"], target["target"]), "#fab387" if target.get("kind") == "shoot" else "#f38ba8")
            for supporter in target.get("support_cells", ()):
                if tuple(supporter) != tuple(target["source"]):
                    append_path((supporter, target["target"]), "#a6e3a1")
        if visible:
            active_ids = {id(order) for order in orders}
            self._route_bounds = {key: value for key, value in self._route_bounds.items() if key in active_ids}
            prioritized = sorted(orders, key=lambda order:
                                 order["source"] not in selected_cells
                                 and order["path"][order["index"]] not in selected_cells)
            for order in prioritized:
                if len(lines) >= limit:
                    break
                path = order["path"]
                cached = self._route_bounds.get(id(order))
                if cached is None or cached[0] is not order or cached[1] is not path:
                    bounds = (min(cell[0] for cell in path), max(cell[0] for cell in path),
                              min(cell[1] for cell in path), max(cell[1] for cell in path))
                    self._route_bounds[id(order)] = (order, path, bounds)
                else:
                    bounds = cached[2]
                min_r, max_r, min_c, max_c = bounds
                if (max_c + .5 < camera.x or min_c + .5 > camera.x + camera.width / camera.cell_size
                        or max_r + .5 < camera.y or min_r + .5 > camera.y + camera.height / camera.cell_size):
                    continue
                append_path(path[order["index"]:], "#94e2d5")
        if visible and len(orders) > limit:
            if self.order_summary is None:
                self.order_summary = self.canvas.create_text(10, 10, anchor=tk.NW, fill="#94e2d5",
                                                             font=("Segoe UI", 10), tags="orders")
            self._configure(self.order_summary, text=f"Маршрутов: {len(orders)}",
                                      state=tk.NORMAL)
        elif self.order_summary is not None:
            self._configure(self.order_summary, state=tk.HIDDEN)
        while len(self.order_lines) < len(lines):
            self.order_lines.append(self.canvas.create_line(0, 0, 0, 0, arrow=tk.LAST, tags="orders"))
        for index, item in enumerate(self.order_lines):
            if index >= len(lines):
                self._configure(item, state=tk.HIDDEN)
                continue
            points, color = lines[index]
            self._coords(item, *points)
            width = max(1.5, min(5, camera.cell_size * .045))
            self._configure(item, state=tk.NORMAL, fill=color, width=width,
                                      arrowshape=(width * 3, width * 4, width * 1.8))
        r0, r1, c0, c1 = camera.visible_bounds()
        cells = [cell for cell in selected_cells if r0 <= cell[0] < r1 and c0 <= cell[1] < c1]
        boxes = [(r, c, 1, 1) for r, c in cells]
        if len(boxes) > 256:
            min_r, max_r = min(cell[0] for cell in cells), max(cell[0] for cell in cells)
            min_c, max_c = min(cell[1] for cell in cells), max(cell[1] for cell in cells)
            boxes = [(min_r, min_c, max_r - min_r + 1, max_c - min_c + 1)]
        while len(self.selection_rects) < len(boxes):
            self.selection_rects.append(self.canvas.create_rectangle(0, 0, 0, 0, fill="",
                                                                     outline="#f9e2af", tags="orders"))
        for index, item in enumerate(self.selection_rects):
            if index >= len(boxes):
                self._configure(item, state=tk.HIDDEN)
                continue
            r, c, height, width = boxes[index]
            x, y = camera.cell_to_screen(r, c)
            size = camera.cell_size
            self._coords(item, x + 1, y + 1, x + size * width - 1, y + size * height - 1)
            self._configure(item, state=tk.NORMAL, width=max(1, min(4, size * .04)))
        self._raise("orders")

    @_canvas_frame
    def render_tactical(self, camera, *, targets=(), line_cells=()):
        cells = [(cell, "#a6e3a1") for cell in targets]
        cells.extend((cell, "#fab387") for cell in line_cells if cell not in targets)
        cells = cells[:32]
        while len(self.tactical_rects) < len(cells):
            self.tactical_rects.append(self.canvas.create_rectangle(0, 0, 0, 0, fill="", tags="tactical"))
        for index, item in enumerate(self.tactical_rects):
            if index >= len(cells):
                self._configure(item, state=tk.HIDDEN)
                continue
            cell, color = cells[index]
            x, y = camera.cell_to_screen(*cell)
            size = camera.cell_size
            if x + size < 0 or y + size < 0 or x > camera.width or y > camera.height:
                self._configure(item, state=tk.HIDDEN)
                continue
            gap = min(2, size * .05)
            self._coords(item, x + gap, y + gap, x + size - gap, y + size - gap)
            self._configure(item, fill="", outline=color, width=max(1, min(4, size * .035)), state=tk.NORMAL)
        self._raise("tactical")
        self._raise("float")

    @_canvas_frame
    def render_network(self, camera, rows, *, visible=True):
        maximum = 64 if camera.cell_size < 24 else 128
        paths = []
        active = set()
        if visible:
            for row in rows:
                path = row.get("path") or ()
                key = tuple(row["source"]), row["id"]
                active.add(key)
                if len(path) < 2:
                    continue
                cached = self._network_bounds.get(key)
                if cached is None or cached[0] is not path:
                    bounds = (min(cell[0] for cell in path), max(cell[0] for cell in path),
                              min(cell[1] for cell in path), max(cell[1] for cell in path))
                    self._network_bounds[key] = (path, bounds)
                else:
                    bounds = cached[1]
                min_r, max_r, min_c, max_c = bounds
                if (max_c + .5 < camera.x or min_c + .5 > camera.x + camera.width / camera.cell_size or
                        max_r + .5 < camera.y or min_r + .5 > camera.y + camera.height / camera.cell_size):
                    continue
                points = [coordinate for cell in path for coordinate in camera.cell_to_screen(*cell, center=True)]
                paths.append((points, "#89b4fa" if row["enabled"] else "#6c7086"))
                if len(paths) >= maximum:
                    break
        self._network_bounds = {key: value for key, value in self._network_bounds.items() if key in active}
        while len(self.network_lines) < len(paths):
            self.network_lines.append(self.canvas.create_line(0, 0, 0, 0, arrow=tk.LAST, dash=(5, 4), tags="network"))
        for index, item in enumerate(self.network_lines):
            if index >= len(paths):
                self._configure(item, state=tk.HIDDEN)
                continue
            points, color = paths[index]
            self._coords(item, *points)
            self._configure(item, fill=color, dash=(5, 4), width=max(1, min(3, camera.cell_size * .025)), state=tk.NORMAL)
        self._raise("network")
        self._raise("orders")
        self._raise("tactical")
        self._raise("float")
