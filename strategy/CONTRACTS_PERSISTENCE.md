# Stage 3 persistence contract

Module strategy.persistence has no GUI imports and never changes a live game.

- dumps_game(state, presentation=None) -> UTF-8 JSON string.
- loads_game(text) -> LoadedGame(state, presentation).
- save_game(path, state, presentation=None) -> pathlib.Path.
- load_game(path) -> LoadedGame.
- Aliases dumps and loads have the same signatures.
- LoadedGame.state is a newly reconstructed GameState.
- LoadedGame.presentation is an independent plain dict.
- LoadedGame.camera aliases presentation.get("camera", {}).
- LoadedGame.phase aliases state.phase.
- SaveError(ValueError) covers corrupt, incompatible and invalid data.
  Filesystem errors during writing remain OSError; the existing target survives.

Presentation example: {"camera": {"x": 1.5, "y": 2.0, "zoom": 0.73}}.
Camera width/height may also be included. No Tk objects or callbacks are accepted.
GameState.phase defaults to human/bot from the current faction. Accepted safe
phases: human, bot, handoff, orders, finished. Loading never grants income or
performs a turn, event, move, recruitment, reward or AI callback.

All writes use a same-directory temporary file, flush/fsync and os.replace.
An autosave ring has exactly three physical slots, autosave-0.json through
autosave-2.json (or a validated optional prefix).

- AutoSaveManager(directory, *, slots=3, prefix="autosave").
- manager.save(state, presentation=None) -> Path.
- manager.load_latest() -> LoadedGame | None (skips corrupt slots).
- manager.paths -> tuple[Path,...].
- autosave(directory, state, presentation=None) -> Path convenience API.
- load_latest_autosave(directory) -> LoadedGame | None.

The ring chooses an unused/oldest slot and atomic-replaces only that slot.
Each file records a monotonically increasing autosave_sequence, so selection
does not depend on coarse filesystem timestamps. Failed writes preserve all
previous slots. UI calls save only at completed action/turn boundaries; queued
requests and visual timers belong to UI, never to the saved schema.

Versioned schema format="tk-strategy-save", save_version=1; supported rules and
generator versions are checked against runtime constants, not silently upgraded.
Board dimensions/owners/power/terrain/towers/starts, all factions and their IDs,
settings, phase, complete queue/counters/revision, world/AI RNG states, and frozen
event views are explicit fields. String/int IDs remain distinct.

Future state fields are explicit named empty containers:
orders(list), groups(dict), rallies(dict), bookmarks(dict), intel(dict),
ruins(dict), pillage(dict), stats(dict), ai_memory(dict), scenario(dict).
Only those extension names are allowed. JSON-safe tagged containers preserve
tuple coordinate keys, integer faction keys and frozen event containers.
There is no arbitrary object import, pickle, eval or execution on load.

Limits: maximum input 64 MiB, nested extension/event data depth32,
maximum100000 events, finite numeric values, supported map bounds from settings.
Invalid input fails before a new state is returned and never mutates an existing
game or triggers callbacks.
