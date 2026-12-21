"""Deterministic full-world starting layouts and measured path distances."""

from __future__ import annotations

import math
from collections import deque


def _span(size, count, preset, radius):
    if isinstance(size, bool) or not isinstance(size, int) or size < 4:
        raise ValueError("Некорректный размер карты.")
    if isinstance(count, bool) or not isinstance(count, int) or not 2 <= count <= 8:
        raise ValueError("Нужно от двух до восьми стартов.")
    if preset not in {"close", "normal", "far"}:
        raise ValueError("Неизвестная дистанция стартов.")
    margin = max(3, radius + 1)
    maximum = size - 1 - 2 * margin
    # An odd span centers even-sized maps exactly under central reflection.
    if maximum % 2 == 0:
        maximum -= 1
    close = math.ceil(14 * count / 4)
    if close % 2 == 0:
        close += 1
    if maximum < close:
        raise ValueError("Карта слишком мала для выбранной дистанции и свободных стартов.")
    span = close if preset == "close" else maximum
    if preset == "normal":
        span = (close + maximum) // 2
        if span % 2 == 0:
            span += 1
    return min(maximum, span)


def starting_positions(size, faction_ids, preset, radius=2):
    """One bounded layout: stations evenly spaced on a centered square ring."""
    ids = tuple(faction_ids)
    span = _span(size, len(ids), preset, radius)
    top = left = (size - 1 - span) // 2
    bottom, right = top + span, left + span
    perimeter = ([(top, c) for c in range(left, right + 1)]
                 + [(r, right) for r in range(top + 1, bottom + 1)]
                 + [(bottom, c) for c in range(right - 1, left - 1, -1)]
                 + [(r, left) for r in range(bottom - 1, top, -1)])
    return dict(zip(ids, (perimeter[i * len(perimeter) // len(ids)]
                          for i in range(len(ids)))))


def placement_distance_band(size, count, preset, start_mode="district", start_clear_radius=2):
    """Inclusive nearest-foreign-start-area path band, in orthogonal steps.

    Ring station rounding changes base distances by at most one. A compact
    default district changes the nearest-area distance by up to three steps.
    Terrain generation opens shortest corridors before the final BFS check.
    """
    span = _span(size, count, preset, start_clear_radius)
    nominal = 4 * span / count
    allowance = 4 if start_mode == "district" else 1
    return {"min": max(1, math.floor(nominal) - allowance),
            "max": math.ceil(nominal) + allowance,
            "nominal_base_distance": nominal,
            "metric": "nearest_foreign_start_area_orthogonal_path"}


def measure_start_distances(board):
    """Actual multi-source terrain BFS; ownership changes do not move starts."""
    regions = board.start_cells
    membership = {cell: who for who, cells in regions.items() for cell in cells}
    result = {}
    for who, cells in regions.items():
        seen = set(cells)
        queue = deque((cell, 0) for cell in cells)
        answer = None
        while queue:
            (r, c), distance = queue.popleft()
            if (r, c) in membership and membership[(r, c)] != who:
                answer = distance
                break
            for nxt in board.neighbors(r, c):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, distance + 1))
        if answer is None:
            raise ValueError("Между стартовыми районами нет проходимого пути.")
        result[who] = answer
    return result
