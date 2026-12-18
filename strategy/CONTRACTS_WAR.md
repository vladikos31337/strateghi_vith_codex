# Stage 7 infantry, starts, ruins and pillage

INFANTRY="infantry", UNIT_TYPES=(INFANTRY,). GameSettings.unit_type and
BoardModel.unit_type are infantry; power remains the integer infantry count.
There are no bonuses or additional unit types.

Settings additions: start_mode="single"|"district", district_size=4,
ruin_density=.01, ruin_gold=5, ruin_reinforcements=2, ruin_intel_radius=1,
pillage_loot=5, pillage_turns=3. Generator version becomes3.
District means a deterministic contiguous set of district_size own cells within
the protected start area: base gets initial_power3, every extra cell gets min1.
Owned faction districts and bases must not overlap; neutral passable clear
buffers MAY overlap, especially on small fixtures. Invalid settings/starts
fail before changing existing board arrays.

state.ruins[cell] has EXACT plain fields:
kind: "gold"|"reinforcement"|"intel", amount:int, center:cell|None, radius:int,
used:bool. Non-intel uses center=None/radius0; gold/reinforcement amount is the
fixed configured reward. Intel uses amount0, fixed seeded REMOTE center and
ruin_intel_radius. Reward is selected at generation, not on capture or load.
State.ruins is initialized from board.generated_ruins when creating a game.
All ruin cells are neutral passable cells outside protected start areas.

Rules first successful capture of an unused ruin sets used=True once and emits
one separate reward event. Gold and infantry changes each have their own
before/after fields. Intel reward calls
strategy.intel.grant_ruin_intel(state,actor,ruin_cell), yielding an own temporary
area until the requester's next begin_turn. The record center was generated
outside the ruin's ordinary base sight, so it actually explores a remote area.
Already used ruins retain fixed reward metadata and never grant again.

state.pillage[cell] has EXACT fields claimed:True,remaining:int0..pillage_turns.
No historical claimant ID is stored or projected. Presence with remaining0 is
the persistent scar preventing any second loot for that cell during the game.
Owner changes do not reset remaining or claimed.

Model API:
- board.base_cell_income(r,c) -> unsuppressed terrain income.
- board.cell_income(r,c) -> effective income, zero while remaining>0.
- state.set_pillage(cell,remaining,claimed=True) updates the record and adjusts
  the CURRENT owner's cached income, dirty cell/object knowledge and revision.
- state.tick_pillage(actor) decrements each active record currently owned by
  actor, once AFTER that actor's incoming income has been computed and paid.
  Returns a list of {cell,before,after}; it does not pay money or emit events.
- state.mark_object_changed(cell) marks changed ruin metadata for visibility and
  rendering after Rules marks its used flag.
- state.bind_economy() binds board suppression to state.pillage and recomputes
  cached incomes without paying income, advancing a turn or emitting anything.
  validate_extensions calls this after loading validated pillage/ruins data.

Rules success enemy attack options={"pillage":True} claims loot only when
cell not already in state.pillage (or not claimed). New record remaining3 starts
immediately, loot5 belongs to the attacker once. Annex is the default.
Subsequent owner incoming-income opportunities receive0, then remaining goes
3→2→1→0 AFTER each payment, regardless of which faction owns it at the time.
The fourth opportunity restores ordinary income. Recapture never resets this.

Intel memory objects uses {ruin:{kind,amount,center,radius,used},
pillage:{claimed,remaining}} only for CURRENTLY VISIBLE cells. Explored cells
retain LAST observed objects, never read hidden live ruin-used or pillage ticks.
FactionView.ruins and .pillage expose only this permitted memory. No claimant
identity or hidden historical captor is exposed.

AI uses only known unused ruins as additional objective value. It may choose
options.pillage based on personality; it never consults hidden live objects.
Pending commands and all new fields remain ordinary validated save data.
