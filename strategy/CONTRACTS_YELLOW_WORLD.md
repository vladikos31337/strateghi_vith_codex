# YELLOW stage 4 world API

Versions: CURRENT_RULES_VERSION/RULES_VERSION2, GENERATOR_VERSION5, SAVE_VERSION2.
Readers accept rules1/2, generators2..5, saves1/2. Loading never regenerates.
Legacy missing supply/attrition/terrain settings default disabled, infantry stays
unchanged. NEW configuration explicitly uses supply and GEN5 terrain densities.

Terrain integers: PLAIN0 MINE1 MOUNTAIN2 FOREST3 SWAMP4 WATER5 BRIDGE6.
board.is_passable(cell) is the common authority: mountain/water block; bridge
passes. board.neighbors uses it. board.set_terrain(r,c,kind) invalidates terrain,
supply/economy and projected knowledge; direct array edits require rebuild_statistics.
Forest base income0; swamp default1; bridge uses plain income. River repair
changes necessary WATER to visible BRIDGE, never silently to PLAIN. Forest and
swamp densities are area based; start clear zones remain plain.

Data: state.buildings[cell] -> tower|fort|barracks|market, one slot. Ownership is
the cell's current owner. board.buildings aliases it; board.towers is kept in
sync for old rendering/vision code. state.set_building(cell,kind_or_None) validates
data and invalidates caches; Rules validates owner/current actor/price/ruin policy.
Settings tower_cost6, fort_cost8, barracks_cost8, market_cost10,
forest_defense_bonus.25, fort_defense_bonus.25, swamp_capture_multiplier2.
Rules1 accepts historical towers but no new fort/barracks/market actions.

state.capitals[actor] -> CURRENT cell or None. board.starts is historical.
Initial capital is its owned starting base. If lost/impassable, choose largest
own passable component, then highest SUM BASE income, then least coordinate.
Inside it choose highest BASE-income cell, then least coordinate. No manual
teleport. No territories means None.

state.refresh_economy() refreshes invalidated supply/capital/income only.
state.supplied_cells(actor) -> frozenset of own passable cells reached from the
current capital; legacy disabled supply returns all own passable cells.
board.supply_base_income(actor) -> supplied, not-pillaged BASE income, no market.
board.calc_income(actor) and board.cell_income(r,c) -> actual effective income.
state.income_breakdown(actor) returns BASE category amounts land/mine/forest/swamp,
base_income, supply_lost, pillage_lost, market_bonus, supplied_base_income,total.
total=base_income−supply_lost−pillage_lost+market_bonus; pillage_lost counts only
supplied cells, so losses do not overlap. Market source must be supplied; each
receiver must be own, supplied and not pillaged. Source pillage does not disable
its neighboring bonus. Multiple markets give exactly one doubling.
state.preview_building_income(actor,cell,kind), also economy.preview_building_income,
returns {before,after,delta,receivers:[{cell,before,after,delta,eligible}]} without
mutating live caches, world, gold, events or RNG. Receiver computation is local
to the market cross after obtaining current shared supply/base cache data.

Ownership/passability/building changes invalidate actor caches; hover and camera
never rescan geometry. Rules calls refresh_economy after mutation and before
refresh_after_action/emit. Existing direct board mutations work before binding;
bulk/manual edits finish with rebuild_statistics/bind_economy.

settings.supply_enabled is false for raw legacy/test compatibility; NEW factory
sets true. settings.isolation_attrition defaults false. state.world_turns maps
actor to the last incoming global turn token. state.begin_world_turn(actor)
refreshes supply and, if enabled, removes ONE troop above minimum per isolated
cell; returns {losses:int,cells:tuple,turn:int}. It emits nothing and is idempotent
for actor+globalturn, persisted across load. Rules invokes it BEFORE income and
emits a private attrition event when losses occur. Upkeep/cohorts are later stages.

FactionView gains buildings (observed/last-known), own capital, own supplied,
own per-cell effective incomes. Enemy capital/supply stays None/unknown even
when its cell is visible. Object memory stores building kind, never hidden live
foreign supply or a capital marker. AI snapshot receives only these view fields.
attrition/world economic details are actor-private event data.

New persisted explicit fields: buildings, capitals, world_turns. Readers validate
IDs, cells, kinds/one-slot, passability/ownership, tokens and legacy tower sync;
load binds/rebuilds caches without income, attrition, events or RNG consumption.
