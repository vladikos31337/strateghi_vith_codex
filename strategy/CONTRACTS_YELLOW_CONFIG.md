# Stage 3 NEW-party configuration (no Tk)

strategy.configuration owns only NEW-party validation and construction.
It is NEVER a validator/converter for loaded old GameState/controller data.

Public API:

- ConfigurationError(ValueError).
- BotConfig(name="ИИ",difficulty="tactician",personality="aggressor"), frozen.
  New difficulties novice/tactician; profiles aggressor/economist/defender.
  Legacy balanced remains valid only in old Model/Faction/saves, not new drafts.
- NewGameConfig, frozen, validates on construction and .validate()->self.
  mode single/hotseat; human_names tuple[str]; bots tuple[BotConfig].
  map_size100; seedNone; start_mode district; placement_mode close;
  mountain_density6/64,mine_density4/64,ruin_density.01;
  forest_density.08,swamp_density.04,river_density.015;
  isolation_attritionFalse; fog_enabledTrue;
  display_speed normal; sound_enabledTrue.
- default_new_config() -> fresh defaults. No hidden game/generation.
- NewGameConfig.from_form(...) / config_from_form(...): accepts same named fields
  and optional human_count/bot_count raw widget text; parse/validate counts in
  domain, not only in Tk. Reject bool/float/empty/invalid count text.
- NewGameConfig.from_mapping(dict) -> exact domain object; reject unknown keys.
- config.settings() -> FRESH GameSettings using CURRENT_RULES_VERSION when
  present (else RULES_VERSION), CURRENT/GENERATOR_VERSION, current defaults.
  Never starts with settings from an old loaded session. Display is explicit.
  NEW settings always enable supply; optional isolation attrition is explicit.
- config.factions() -> tuple of new Faction with IDs1..N, humans first; preserves
  each bot name/difficulty/personality and configured starting money.
- config.prepare() / prepare_new_game(config_or_mapping) -> validated candidate
  GameState. Does NOT receive/mutate/swap an old session or Tk object.
- validate_new_config(config_or_mapping) -> validated NewGameConfig.
- apply_all_bots(config,difficulty=None,personality=None) -> NEW validated config,
  changing only bots' selected traits. Does not change mode/count/human names.
- parse_seed(text): blank->None, plain integer->int, quoted JSON string->str
  (123 differs from "123"), other unquoted text->str. No eval/code loading.

New modes: single EXACTLY1 human and1..7bots; hotseat EXACTLY2 humans and0..6bots.
Total2..8. Reject0/3/4humans, no-opponent single, wrong raw count/mismatched
names/slots. Toggling mode/apply-all never bypasses prepare/validation.
Old loaded4+human states stay unchanged, owned by Model/load compatibility.

Stage3 changes no combat/economy formulas and enables no unimplemented controls.
Settings model owner provides placement_mode and current generator. The factory
tracks runtime CURRENT constants, so YELLOW rules2/GEN5 are used by NEW parties
even after a legacy load. No upkeep or mixed-unit controls exist at stage4.

Placement API/model owner: prepared state.board.start_cells is each actual
initial own area. strategy.model.placement_distance_band(size,count,preset,
start_mode="district",start_clear_radius=2) -> dict(min,max,
nominal_base_distance,metric). measure_start_distances(board) -> dict[actor,int].
Presets must change reachable orthogonal distance between nearest foreign areas
while retaining the requested world dimensions, density/resource/connectivity
guarantees. Raw GameSettings defaults remain legacy/single; new factory uses
close/district. Generator5 adds terrain; readers retain generators2–5 unchanged.
