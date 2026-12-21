"""Persisted incoming-turn phase receipts; no GUI and no implicit replay."""

from collections.abc import Mapping

PHASES = ("world", "income", "upkeep", "reconcile", "readiness", "ai_budget",
          "dispatch_prepared", "dispatch_issued", "complete")
RECORD_FIELDS = {"version", "actor", "turn_number", "completed", "receipts", "initial", "legacy"}


def _actor(state, actor):
    actor = state.current_actor if actor is None else actor
    if type(actor) not in (str, int) or actor not in state.factions:
        raise ValueError("Неизвестная сторона фаз хода.")
    return actor


def _native(value):
    if isinstance(value, Mapping):
        return {key: _native(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(_native(item) for item in value)
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise ValueError("Квитанция фазы содержит неподдерживаемые данные.")


def ensure_turn_phase(state, actor=None):
    actor = _actor(state, actor)
    if actor != state.current_actor:
        raise ValueError("Подготавливать можно только текущую сторону.")
    existing = state.turn_phases.get(actor)
    if existing is not None and existing.get("turn_number") == state.turn_number:
        return existing
    record = dict(version=1, actor=actor, turn_number=state.turn_number,
                  completed=[], receipts={}, initial=False, legacy=False)
    state.turn_phases[actor] = record
    return record


def initialize_turn_baseline(state, *, legacy=False):
    """A constructed/old loaded position is already inside its current turn."""
    record = ensure_turn_phase(state)
    record.update(completed=list(PHASES), initial=state.turn_number == 1,
                  legacy=legacy or state.turn_number > 1)
    return record


def pending_turn_phases(state, actor=None):
    actor = _actor(state, actor)
    record = state.turn_phases.get(actor)
    if record is None or record.get("turn_number") != state.turn_number:
        return ()
    return PHASES[len(record["completed"]):]


def mark_turn_phase(state, actor, phase, receipt=None):
    record = ensure_turn_phase(state, actor)
    if phase not in PHASES:
        raise ValueError("Неизвестная фаза хода.")
    if phase in record["completed"]:
        return record
    if PHASES[len(record["completed"])] != phase:
        raise ValueError("Нарушена последовательность фаз хода.")
    if receipt is not None:
        if not isinstance(receipt, Mapping):
            raise ValueError("Квитанция фазы должна быть словарём.")
        record["receipts"][phase] = _native(receipt)
    record["completed"].append(phase)
    return record


def validate_turn_extensions(state):
    for actor, record in state.turn_phases.items():
        _actor(state, actor)
        if (not isinstance(record, dict) or set(record) != RECORD_FIELDS
                or type(record["version"]) is not int or record["version"] != 1
                or type(record["actor"]) not in (str, int) or record["actor"] != actor
                or type(record["turn_number"]) is not int or not 1 <= record["turn_number"] <= state.turn_number
                or type(record["initial"]) is not bool or type(record["legacy"]) is not bool):
            raise ValueError("Некорректная запись фаз хода.")
        completed, receipts = record["completed"], record["receipts"]
        if not isinstance(completed, list) or completed != list(PHASES[:len(completed)]):
            raise ValueError("Фазы хода должны образовывать последовательный префикс.")
        if record["initial"] and record["turn_number"] != 1:
            raise ValueError("Начальная фаза допустима только на первом ходе.")
        if (record["initial"] or record["legacy"]) and completed != list(PHASES):
            raise ValueError("Начальная или неизвестная старая позиция должна быть уже внутри готового хода.")
        if not isinstance(receipts, dict) or set(receipts) - set(PHASES):
            raise ValueError("Неизвестная квитанция фазы хода.")
        if not record["initial"] and not record["legacy"]:
            if not set(completed) <= set(receipts):
                raise ValueError("Для завершённой фазы отсутствует квитанция.")
            allowed = set(completed)
            if len(completed) < len(PHASES):
                allowed.add(PHASES[len(completed)])
            if set(receipts) - allowed:
                raise ValueError("Квитанция относится к ещё не начатой фазе.")
        for phase, receipt in receipts.items():
            if not isinstance(receipt, dict):
                raise ValueError("Квитанция фазы должна быть словарём.")
            _native(receipt)
            if phase == "income":
                required = {"income", "eligible_base", "gold_before", "gold_after", "breakdown", "pillage_ticks"}
                if not required <= set(receipt) or not isinstance(receipt["breakdown"], dict) or not isinstance(receipt["pillage_ticks"], list):
                    raise ValueError("Неполная квитанция дохода.")
                for field in ("income", "eligible_base", "gold_before", "gold_after"):
                    if field in receipt and (type(receipt[field]) is not int or receipt[field] < 0):
                        raise ValueError("Некорректная квитанция дохода.")
                required = {"income", "eligible_base", "gold_before", "gold_after"}
                if required <= set(receipt) and receipt["gold_after"] != receipt["gold_before"] + receipt["income"]:
                    raise ValueError("Баланс квитанции дохода не совпадает.")
            if phase == "upkeep":
                required = {"enabled", "paid", "gold_before", "gold_after", "demobilize", "removed"}
                if not required <= set(receipt) or type(receipt["enabled"]) is not bool:
                    raise ValueError("Неполная квитанция содержания.")
                for field in ("paid", "gold_before", "gold_after", "demobilize"):
                    if field in receipt and (type(receipt[field]) is not int or receipt[field] < 0):
                        raise ValueError("Некорректная квитанция содержания.")
                if {"paid", "gold_before", "gold_after"} <= set(receipt) and receipt["gold_after"] != receipt["gold_before"] - receipt["paid"]:
                    raise ValueError("Баланс квитанции содержания не совпадает.")
                removed = receipt.get("removed", ())
                if not isinstance(removed, (tuple, list)):
                    raise ValueError("Некорректные данные демобилизации.")
                removed_count = 0
                for item in removed:
                    if not isinstance(item, dict) or set(item) != {"cell", "troops"} or not state.board.in_bounds(item["cell"]):
                        raise ValueError("Некорректный сектор демобилизации.")
                    from .armies import validate_identity_refs, count_troops
                    refs = validate_identity_refs(item["troops"])
                    removed_count += count_troops(refs)
                if "demobilize" in receipt and removed_count != receipt["demobilize"]:
                    raise ValueError("Число демобилизованных не совпадает с квитанцией.")
            if phase == "dispatch_prepared":
                _validate_prepared(state, actor, record["turn_number"], receipt)
            if phase == "world" and phase in completed:
                if (not {"losses", "cells", "turn", "previous"} <= set(receipt)
                        or type(receipt["losses"]) is not int or receipt["losses"] < 0
                        or not isinstance(receipt["cells"], (tuple, list))
                        or any(not state.board.in_bounds(cell) for cell in receipt["cells"])
                        or receipt["losses"] != len(receipt["cells"]) or receipt["turn"] != record["turn_number"]):
                    raise ValueError("Неполная квитанция начала хода.")
            if phase in {"income", "upkeep"}:
                needs_event = phase in completed and (phase == "income" or receipt["enabled"])
                index = receipt.get("event_index")
                if needs_event or index is not None:
                    if type(index) is not int or not 1 <= index <= len(state.events):
                        raise ValueError("Не сохранена отметка финансового события фазы.")
                    event = state.events[index - 1]
                    if event.actor != actor or event.kind != ("turn" if phase == "income" else "upkeep"):
                        raise ValueError("Финансовая фаза ссылается на другое событие.")
    from .armies import validate_identity_refs, count_troops
    from .settings import UNIT_TYPES
    for actor, receipt in state.last_recruits.items():
        _actor(state, actor)
        required = {"turn_number", "cell", "unit_type", "troops", "paid", "consumed"}
        if (not isinstance(receipt, dict) or not required <= set(receipt) or set(receipt) - required - {"reason"}
                or type(receipt["turn_number"]) is not int or not 1 <= receipt["turn_number"] <= state.turn_number
                or not state.board.in_bounds(receipt["cell"]) or receipt["unit_type"] not in UNIT_TYPES
                or type(receipt["paid"]) is not int or receipt["paid"] < 1
                or type(receipt["consumed"]) is not bool or not isinstance(receipt.get("reason", ""), str)):
            raise ValueError("Некорректная квитанция последнего найма.")
        refs = validate_identity_refs(receipt["troops"])
        if count_troops(refs) != 1 or any(ref["lot_id"][0] != actor or ref["lot_id"][1] >= state.board.next_lot_ids[actor]
                           or ref["type"] != receipt["unit_type"] for ref in refs):
            raise ValueError("Некорректные физические отряды последнего найма.")
        latest = next((event for event in reversed(state.events) if event.kind == "recruit" and event.actor == actor
                       and event.payload.get("turn") == receipt["turn_number"]), None)
        if latest is not None:
            if (latest.cell != tuple(receipt["cell"]) or latest.payload.get("cost") != receipt["paid"]
                    or latest.payload.get("unit_type", "infantry") != receipt["unit_type"]
                    or latest.payload.get("recruit_id") != refs[0]["lot_id"]
                    or refs[0]["offset"] != 0):
                raise ValueError("Квитанция найма не совпадает с последним успешным наймом.")
        else:
            raise ValueError("Для квитанции найма отсутствует подтверждённое событие.")
        used = any(state.recruit_usage.get(ref["lot_id"]) for ref in refs)
        if not receipt["consumed"] and not used and receipt["turn_number"] == state.turn_number:
            from .armies import resolve_troops
            current = resolve_troops(state.board, receipt["cell"], refs)
            if (state.board.owner[receipt["cell"][0]][receipt["cell"][1]] != actor
                    or any(item["recruit_id"] != tuple(item["lot_id"]) or item["xp"] != 0
                           or item["shot_used"] or item["charge_used"] for item in current)):
                raise ValueError("Квитанция не относится к неиспользованному новому пополнению.")
    _validate_logistics(state)


def _validate_logistics(state):
    from .settings import UNIT_TYPES
    if set(state.logistics_next_ids) != set(state.factions):
        raise ValueError("Счётчики постоянных маршрутов не совпадают со сторонами.")
    for actor, counter in state.logistics_next_ids.items():
        _actor(state, actor)
        if type(counter) is not int or counter < 1:
            raise ValueError("Некорректный счётчик постоянных маршрутов.")
    required = {"id", "target", "reserve", "enabled", "reason", "last_dispatch_turn"}
    for actor, directives in state.logistics.items():
        _actor(state, actor)
        if not isinstance(directives, dict) or state.settings.rules_version == 1 and directives:
            raise ValueError("Некорректные постоянные маршруты стороны.")
        identifiers, graph = set(), {}
        for source, item in directives.items():
            if (not state.board.in_bounds(source) or not isinstance(item, dict) or set(item) != required
                    or not state.board.in_bounds(item["target"]) or tuple(source) == tuple(item["target"])
                    or type(item["id"]) is not int or not 1 <= item["id"] < state.logistics_next_ids[actor]
                    or item["id"] in identifiers or type(item["enabled"]) is not bool
                    or not isinstance(item["reason"], str) or type(item["last_dispatch_turn"]) is not int
                    or not 0 <= item["last_dispatch_turn"] <= state.turn_number):
                raise ValueError("Некорректное назначение постоянного маршрута.")
            identifiers.add(item["id"])
            reserve = item["reserve"]
            if not isinstance(reserve, dict) or any(kind not in UNIT_TYPES or type(count) is not int or count < 0 for kind, count in reserve.items()):
                raise ValueError("Некорректный резерв постоянного маршрута.")
            if item["enabled"]:
                graph[tuple(source)] = tuple(item["target"])
        done = set()
        for source in graph:
            seen, cell = set(), source
            while cell in graph and cell not in done:
                if cell in seen:
                    raise ValueError("Цикл постоянных маршрутов запрещён.")
                seen.add(cell)
                cell = graph[cell]
            done.update(seen)


def _validate_prepared(state, actor, turn_number, receipt):
    from .armies import validate_identity_refs, count_troops
    if (set(receipt) != {"turn", "actor", "entries", "cursor"} or type(receipt["actor"]) not in (str, int)
            or receipt["actor"] != actor or type(receipt["turn"]) is not int or receipt["turn"] != turn_number
            or not isinstance(receipt["entries"], list) or type(receipt["cursor"]) is not int
            or not 0 <= receipt["cursor"] <= len(receipt["entries"])):
        raise ValueError("Некорректный начальный снимок постоянных маршрутов.")
    required = {"id", "source", "target", "amount", "troops", "path", "reason", "status", "order_id"}
    sources, identifiers, all_refs = set(), set(), []
    for index, item in enumerate(receipt["entries"]):
        if (not isinstance(item, dict) or set(item) != required or not state.board.in_bounds(item["source"])
                or not state.board.in_bounds(item["target"]) or tuple(item["source"]) == tuple(item["target"])
                or type(item["id"]) is not int or item["id"] < 1 or item["id"] in identifiers
                or tuple(item["source"]) in sources or type(item["amount"]) is not int or item["amount"] < 0
                or not isinstance(item["reason"], str) or item["status"] not in {"prepared", "blocked", "idle", "issued"}
                or item["order_id"] is not None and (type(item["order_id"]) is not int or item["order_id"] < 1)):
            raise ValueError("Некорректный элемент начального снимка отправки.")
        sources.add(tuple(item["source"]))
        identifiers.add(item["id"])
        refs = validate_identity_refs(item["troops"])
        if count_troops(refs) != item["amount"]:
            raise ValueError("Начальное число отправки не совпадает с физическими отрядами.")
        all_refs.extend(refs)
        path = item["path"]
        if (not isinstance(path, list) or len(path) > state.board.size ** 2
                or any(not state.board.in_bounds(cell) for cell in path)
                or len({tuple(cell) for cell in path}) != len(path)
                or any(abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1 for a, b in zip(path, path[1:]))
                or path and (tuple(path[0]) != tuple(item["source"]) or tuple(path[-1]) != tuple(item["target"]))):
            raise ValueError("Некорректный путь начальной отправки.")
        if item["status"] in {"prepared", "issued"} and item["amount"] and len(path) < 2:
            raise ValueError("Для начальной отправки отсутствует путь.")
        if item["status"] == "issued" and (item["order_id"] is None or index >= receipt["cursor"]):
            raise ValueError("Курсор начальной отправки не соответствует выданному приказу.")
    validate_identity_refs(all_refs)


def normalize_loaded_turn_fields(state):
    def coordinate(value):
        return tuple(value) if state.board.in_bounds(value) else value
    for directives in state.logistics.values():
        if isinstance(directives, dict):
            for item in directives.values():
                if isinstance(item, dict) and "target" in item:
                    item["target"] = coordinate(item["target"])
    for item in state.last_recruits.values():
        if isinstance(item, dict) and "cell" in item:
            item["cell"] = coordinate(item["cell"])
    for record in state.turn_phases.values():
        if not isinstance(record, dict) or not isinstance(record.get("receipts"), dict):
            continue
        prepared = record["receipts"].get("dispatch_prepared")
        if isinstance(prepared, dict) and isinstance(prepared.get("entries"), list):
            for item in prepared["entries"]:
                if not isinstance(item, dict):
                    continue
                for key in ("source", "target"):
                    if key in item:
                        item[key] = coordinate(item[key])
                if isinstance(item.get("path"), list):
                    item["path"] = [coordinate(cell) for cell in item["path"]]
