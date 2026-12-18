"""Immutable event-time views. Later visibility filtering belongs at emit time."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from collections.abc import Mapping


def freeze(value):
    """Copy JSON-like values into recursively immutable containers."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(freeze(item) for item in value)
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError(f"Unsupported event value: {type(value).__name__}")


@dataclass(frozen=True)
class EventView:
    kind: str
    actor: str | int | None = None
    cell: tuple[int, int] | None = None
    payload: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "payload", freeze(self.payload))
        if self.cell is not None:
            object.__setattr__(self, "cell", tuple(self.cell))

    hidden = property(lambda self: self.kind == "hidden")


@dataclass(frozen=True)
class GameEvent:
    kind: str
    actor: str | int | None = None
    cell: tuple[int, int] | None = None
    payload: Mapping = field(default_factory=dict)
    views: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "payload", freeze(self.payload))
        if self.cell is not None:
            object.__setattr__(self, "cell", tuple(self.cell))
        copied = {}
        for faction_id, view in self.views.items():
            if not isinstance(view, EventView):
                raise TypeError("Event views must be frozen EventView instances.")
            # Each faction owns a separate snapshot, even during full visibility.
            copied[faction_id] = EventView(view.kind, view.actor, view.cell, view.payload)
        object.__setattr__(self, "views", MappingProxyType(copied))

    def for_faction(self, faction_id):
        return self.views.get(faction_id)
