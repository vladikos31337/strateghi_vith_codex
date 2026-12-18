"""Short-lived, isolated game window for the stage9 visual review."""
import ctypes
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import tkinter as tk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from strategy.ui import StrategyGame
from strategy.settings import GameSettings, MINE, MOUNTAIN
from strategy.intel import refresh_intel

folder = Path(__file__).resolve().parent
done = folder / "window_capture.done"
if done.exists():
    raise SystemExit("Remove the old completion marker before starting another capture.")
root = tk.Tk()
root.title("Пошаговая стратегия — проверка интерфейса")
temp = tempfile.TemporaryDirectory()
game = StrategyGame(root, prompt_new_game=False, maximize=False, save_dir=temp.name)
root.title("Пошаговая стратегия — проверка интерфейса")
root.geometry("1280x820+40+40")
root.attributes("-topmost", True)
errors = []
root.report_callback_exception = lambda *error: errors.append(str(error[1]))
settings = GameSettings(map_size=100, seed="interface-review", mountain_density=0,
                        mine_density=0, ruin_density=0, sound_enabled=False)
game.reset_game(settings=settings)
for r in range(6):
    for c in range(6):
        game.board.set_owner(r, c, 1)
        game.board.set_power(r, c, 1 + (r * 2 + c) % 7)
for r in (1, 2, 4, 5):
    game.board.set_owner(r, 7, 2)
    game.board.set_power(r, 7, r + 2)
game.board.terrain[1][2] = MINE
game.board.terrain[4][5] = MINE
game.board.terrain[3][7] = MOUNTAIN
game.board.power[3][7] = 0
game.board.towers.add((3, 3))
game.state.ruins[(6, 5)] = dict(kind="gold", amount=5, center=None, radius=0, used=False)
game.state.ruins[(1, 4)] = dict(kind="reinforcement", amount=2, center=None, radius=0, used=True)
game.board.rebuild_statistics()
game.state.bind_economy()
game.state.set_pillage((4, 5), 2)
for cell in ((6, 5), (1, 4)):
    game.state.mark_object_changed(cell)
game.state.factions[1].gold = 24
refresh_intel(game.state)
game.select_source((3, 3))
game.camera.x = game.camera.y = 0
game.camera.clamp()
game.request_render("view", "world", "overlay", "hud")
game.status_lbl.config(text="Демонстрационная позиция: пехота, шахты, башня, руины и следы грабежа.")
root.update()
root.lift()
root.focus_force()
root.update()

user32 = ctypes.windll.user32
user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetAncestor.restype = ctypes.c_void_p
hwnd = user32.GetAncestor(root.winfo_id(), 2)
try:
    user32.GetDpiForWindow.argtypes = [ctypes.c_void_p]
    user32.GetDpiForWindow.restype = ctypes.c_uint
    dpi = user32.GetDpiForWindow(hwnd)
except AttributeError:
    dpi = None
metadata = {
    "pid": os.getpid(), "hwnd": int(hwnd), "python": platform.python_version(),
    "platform": platform.platform(), "tk": root.tk.call("info", "patchlevel"),
    "windowing_system": root.tk.call("tk", "windowingsystem"),
    "screen": [root.winfo_screenwidth(), root.winfo_screenheight()],
    "client_size": [root.winfo_width(), root.winfo_height()],
    "tk_scaling": root.tk.call("tk", "scaling"), "tk_reported_dpi": root.winfo_fpixels("1i"),
    "window_reported_dpi": dpi, "window_state": root.state(),
    "canvas_items": len(game.canvas.find_all()), "visible_tiles": len(game.renderer.tiles),
    "minimap_updates": game.minimap_background_updates, "callback_errors": errors,
    "position": "isolated prepared demonstration; no user game loaded or saved",
}
(folder / "window_environment.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

def poll():
    if done.exists():
        game.close()
        return
    root.after(100, poll)

root.after(100, poll)
root.after(60000, game.close)
root.mainloop()
metadata["shutdown"] = "root destroyed; game callbacks cancelled"
metadata["callback_errors"] = errors
(folder / "window_environment.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
temp.cleanup()
print(json.dumps(metadata, ensure_ascii=True))
