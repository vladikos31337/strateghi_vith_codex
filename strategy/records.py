"""Validated, atomic end-result records; no GUI imports."""
from __future__ import annotations

import json
from pathlib import Path
from .events import freeze
from .persistence import _atomic_write
from .statistics import finalize_game

FORMAT = "tk-strategy-records"
VERSION = 1
MAX_BYTES = 16 * 1024 * 1024


class RecordError(ValueError):
    pass


def _plain(value):
    if hasattr(value, "items"):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise RecordError("Недопустимый объект в рекорде.")


def _validate(record):
    if (not isinstance(record, dict) or not isinstance(record.get("game_id"), str)
            or not record["game_id"] or len(record["game_id"]) > 100):
        raise RecordError("Некорректный ID рекорда.")
    if record.get("outcome") not in {"victory", "scenario_win", "scenario_loss"}:
        raise RecordError("Некорректный исход рекорда.")
    for key in ("turns", "rounds"):
        if type(record.get(key)) is not int or record[key] < 1:
            raise RecordError("Некорректные счётчики рекорда.")
    category = record.get("category")
    if (not isinstance(category, dict) or type(category.get("map_size")) is not int
            or not 4 <= category["map_size"] <= 512 or category.get("start_mode") not in {"single", "district"}
            or category.get("mode") not in {"conquest", "hotseat", "scenario"}
            or type(category.get("factions")) is not int or not 2 <= category["factions"] <= 8
            or not isinstance(category.get("difficulties"), list)
            or any(item not in {"easy", "normal", "hard", "novice", "tactician"} for item in category["difficulties"])
            or len(category["difficulties"]) > category["factions"]
            or not isinstance(category.get("scenario_id"), str)
            or bool(category["scenario_id"]) != (category["mode"] == "scenario")):
        raise RecordError("Некорректная категория рекорда.")
    results = record.get("results")
    if not isinstance(results, list) or len(results) != category["factions"]:
        raise RecordError("Некорректные стороны результата.")
    ids = set()
    for item in results:
        if (not isinstance(item, dict) or isinstance(item.get("actor"), bool)
                or not isinstance(item.get("actor"), (str, int)) or item["actor"] in ids):
            raise RecordError("Некорректный ID стороны результата.")
        ids.add(item["actor"])
        if (item["actor"] == "" or not isinstance(item.get("name"), str)
                or not item["name"].strip() or item.get("controller") not in {"human", "bot"}
                or item.get("difficulty") not in {"easy", "normal", "hard", "novice", "tactician"}
                or item.get("personality") not in {"balanced", "aggressor", "economist", "defender"}
                or item.get("kind") != "end"):
            raise RecordError("Некорректное описание стороны результата.")
        for key in ("territories", "income", "troops", "losses_since_origin"):
            if type(item.get(key)) is not int or item[key] < 0:
                raise RecordError("Некорректные величины результата.")
        if item["territories"] > category["map_size"] ** 2:
            raise RecordError("Некорректная площадь результата.")
        for field in ("turn", "round"):
            bound = record["turns"] if field == "turn" else record["rounds"]
            if type(item.get(field)) is not int or not 1 <= item[field] <= bound:
                raise RecordError("Некорректное время итогового снимка.")
        if type(item.get("turn_losses")) is not int or not 0 <= item["turn_losses"] <= item["losses_since_origin"]:
            raise RecordError("Некорректные потери итогового снимка.")
        if item.get("combat_losses") is not None and (type(item["combat_losses"]) is not int or item["combat_losses"] < 0):
            raise RecordError("Некорректные потери результата.")
    if record.get("winner") is not None and (isinstance(record["winner"], bool) or record["winner"] not in ids):
        raise RecordError("Неизвестный победитель рекорда.")
    if (record["outcome"] == "scenario_loss") != (record.get("winner") is None):
        raise RecordError("Победитель не соответствует исходу рекорда.")
    if not isinstance(record.get("history_complete"), bool):
        raise RecordError("Некорректный признак полноты истории.")
    if any(item["combat_losses"] != (item["losses_since_origin"] if record["history_complete"] else None)
           for item in results):
        raise RecordError("Итог приписывает неизвестные потери.")
    actual_difficulties = sorted(item["difficulty"] for item in results if item["controller"] == "bot")
    if actual_difficulties != category["difficulties"]:
        raise RecordError("Категория сложности не соответствует сторонам.")
    if category["mode"] != "scenario":
        humans = sum(item["controller"] == "human" for item in results)
        if category["mode"] != ("hotseat" if humans >= 2 else "conquest"):
            raise RecordError("Категория режима не соответствует контроллерам.")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RecordError("Повторяющийся ключ рекорда.")
        result[key] = value
    return result


def _bad_constant(value):
    raise RecordError(f"Недопустимое число {value} в рекорде.")


class RecordManager:
    def __init__(self, path, *, max_records=10000):
        if type(max_records) is not int or not 1 <= max_records <= 100000:
            raise RecordError("Некорректный предел файла рекордов.")
        self.path, self.max_records = Path(path), max_records

    def _read(self):
        if not self.path.exists():
            return []
        if self.path.stat().st_size > MAX_BYTES:
            raise RecordError("Файл рекордов слишком велик.")
        try:
            with self.path.open("rb") as handle:
                raw = handle.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise RecordError("Файл рекордов слишком велик.")
            data = json.loads(raw, object_pairs_hook=_pairs,
                              parse_constant=_bad_constant)
            if (not isinstance(data, dict) or data.get("format") != FORMAT
                    or type(data.get("version")) is not int or data["version"] != VERSION
                    or not isinstance(data.get("records"), list) or len(data["records"]) > self.max_records):
                raise RecordError("Несовместимый файл рекордов.")
            ids = set()
            for record in data["records"]:
                _validate(record)
                if record["game_id"] in ids:
                    raise RecordError("Повторяющийся ID результата.")
                ids.add(record["game_id"])
            return data["records"]
        except RecordError:
            raise
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, AttributeError, OverflowError) as error:
            raise RecordError(f"Повреждённые рекорды: {error}") from error

    def load(self):
        return tuple(freeze(record) for record in self._read())

    def list_records(self, category=None):
        return tuple(record for record in self.load()
                     if category is None or all(_plain(record["category"].get(key)) == _plain(value)
                                                for key, value in category.items()))

    def record(self, state):
        final = finalize_game(state)
        if final is None:
            return False
        existing = self._read()
        if any(item["game_id"] == final["game_id"] for item in existing):
            if not state.stats["recorded"]:
                state.stats["recorded"] = True
                state.touch()
            return False
        if len(existing) >= self.max_records:
            raise RecordError("Достигнут предел файла рекордов; предыдущие результаты сохранены.")
        item = _plain(final)
        _validate(item)
        document = {"format": FORMAT, "version": VERSION, "records": existing + [item]}
        text = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise RecordError("Файл рекордов превышает допустимый размер.")
        _atomic_write(self.path, text)
        state.stats["recorded"] = True
        state.touch()
        return True

    record_game = record
