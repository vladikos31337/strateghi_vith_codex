"""Camera math independent of Tk and game rules."""
import math
from .settings import CELL_SIZE, MIN_ZOOM, MAX_ZOOM


class Camera:
    """Координаты камеры хранятся в клетках, а размеры окна — в пикселях."""
    def __init__(self, size: int, width=1000, height=700):
        self.size, self.width, self.height = size, width, height
        self.x = self.y = 0.0
        self.zoom = 1.0
        self.clamp()

    @property
    def cell_size(self) -> float:
        return CELL_SIZE * self.zoom

    def clamp(self) -> None:
        def clamp_axis(value, pixels):
            visible = pixels / self.cell_size
            if visible >= self.size:
                return (self.size - visible) / 2
            return max(0.0, min(value, self.size - visible))
        self.x = clamp_axis(self.x, self.width)
        self.y = clamp_axis(self.y, self.height)

    def screen_to_world(self, x, y) -> tuple[float, float]:
        return self.x + x / self.cell_size, self.y + y / self.cell_size

    def screen_to_cell(self, x, y) -> tuple[int, int] | None:
        wx, wy = self.screen_to_world(x, y)
        r, c = math.floor(wy), math.floor(wx)
        return (r, c) if 0 <= r < self.size and 0 <= c < self.size else None

    def cell_to_screen(self, r, c, *, center=False) -> tuple[float, float]:
        offset = 0.5 if center else 0
        return ((c + offset - self.x) * self.cell_size,
                (r + offset - self.y) * self.cell_size)

    def pan(self, dx, dy) -> None:
        self.x += dx / self.cell_size
        self.y += dy / self.cell_size
        self.clamp()

    def center_on(self, world_x, world_y) -> None:
        self.x = world_x - self.width / self.cell_size / 2
        self.y = world_y - self.height / self.cell_size / 2
        self.clamp()

    def zoom_at(self, x, y, factor) -> None:
        wx, wy = self.screen_to_world(x, y)
        self.zoom = max(MIN_ZOOM, min(MAX_ZOOM, self.zoom * factor))
        self.x, self.y = wx - x / self.cell_size, wy - y / self.cell_size
        self.clamp()

    def visible_bounds(self, margin=1) -> tuple[int, int, int, int]:
        return (max(0, math.floor(self.y) - margin),
                min(self.size, math.ceil(self.y + self.height / self.cell_size) + margin),
                max(0, math.floor(self.x) - margin),
                min(self.size, math.ceil(self.x + self.width / self.cell_size) + margin))
