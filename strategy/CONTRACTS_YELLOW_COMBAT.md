# Stage 5 shared combat contract

Rules implements mixed units, shots, XP and flank through these shared formulas.
The initial numbers are not a claim of measured full-party balance. Backend
actual-Rules tests are separate from the UI/integration gate.
Physical identities/selection/reservations are in CONTRACTS_YELLOW_ARMIES.md.

## Shared melee calculation

All contributions use Fraction. Sum before rounding; never round each cohort.
Class melee weights: infantry1, cavalry1, archer1/2, artillery1/2. Veteran XP3
multiplies only that cohort's own contribution by11/10. XP never exceeds3.

Cavalry eligible first own-turn charge multiplies its attack contribution by5/4.
Against a fort cavalry receives no charge and its attack contribution is3/4.
Attacking a fort does not spend charge: only an actual eligible non-fort melee
does. Defense contribution remains unchanged. Flank multiplies the summed attack by5/4
once when at least3 orthogonal passable neighboring sectors provide the attacker's
free warriors. Source counts the actually committed warriors despite its own
reservation; other sources require surplus over minimum1 and other reservations.
Each other participating support direction selects exactly1 deterministic free
warrior for dependency tracking. All committed source participants are already
used by the attack. Passive supporters do not gain XP.

Defense terrain/fort factor is `1 + forest_bonus + fort_bonus`, applied to the
sum of class/veteran defense contributions. Default forest+fort is3/2, not25%
twice and not another damage reduction.

Let Araw/Draw be these exact summed strengths, A=ceil(Araw), D=ceil(Draw), and
Na/Nd the selected attacking and defending warrior counts. Capture iff A>D.
On capture attacker loses floor(Na*D/Araw), capped to leave at least1 selected
warrior; defender loses all. On failed attack attacker loses all selected
warriors; defender loses floor(Nd*A/Draw), capped to leave at least1.
The source's uncommitted garrison is separate. Empty defense needs no division.

These count losses are assigned to physical identities in the shared deterministic
order XP ascending, class infantry/cavalry/archer/artillery, typed lot ID, offset.
Mixed integer/string actor IDs must never be directly compared. Forecast uses
the same pure loss splitter as execution, including the resulting composition.
Pure infantry without modifiers preserves rules1 outcomes/losses exactly.
Pure infantry with forest/fort preserves the stage4 rule2 formula.

## Shooting

Archer range is orthogonal Manhattan distance2, artillery3. Only a currently
visible enemy may be targeted; unseen/explored targets cannot probe live data.
Mountains block the exact integer supercover of the source-center/target-center
segment, including cells touched at a corner. Water and units do not block it.
One common line-of-fire helper serves validation, forecast, highlighting and AI.
That helper consumes permitted FactionView/AISnapshot knowledge through shared
intel.action_view(state,actor). Live and planning views both expose status(cell),
permitted terrain and bounds; a planning state's immutable knowledge source is
its snapshot. Compute the geometric path first, then read ALL intermediate
statuses BEFORE reading ANY intermediate terrain. Any unknown intermediate
rejects with "Нет данных о линии огня";
never inspect a secret mountain to decide a forecast/highlight/availability.
Known explored terrain is permitted; unknown target remains forbidden. Returned
line_cells/known_line/blocked_reason are shared with UI. Exact damage/composition
is absent when the path or enemy intelligence is insufficient.

Initial damage contribution is archer1/2, artillery1 per participating warrior.
Veteran increases only its own contribution by11/10. Let Rarcher/Rartillery be
the respective summed exact damage, F forest bonus, B fort bonus, V the defending
veteran count and N all defending warriors. Compute
`floor((Rarcher/(1+F+B) + Rartillery/(1+F)) / (1 + V/(10*N)))` once after summing.
Thus artillery ignores fort, forest still protects, veteran resistance reflects
only actual veterans. Archer/artillery half-strength defense is ONLY a melee
weight, not extra vulnerability to shooting. Damage never captures and leaves
targetmin1. These are initial numbers, not a claim of measured party balance.

Only performed participating warriors spend their shot. Preview/cancel does not.
The selector excludes other orders' reservations and already-spent shooters, and
filters types by range. It uses leave_garrison=False: a single garrison archer
may shoot because it remains in its sector. Movement, splitting, merging and load
never restore readiness. Reset occurs once at the next beginning of its own turn.

## Experience and dependency tracking

Only surviving actual fighters receive one XP per real combat token, only when
either side suffered actual casualties. No repeated internal grant and no XP from
zero-casualty exchanges. Eligible fighters are committed attackers, defenders and
shooters; passive flank support is excluded. Exact split/merge identities preserve each survivor's XP.
Recent hires used in movement, shooting, melee, flank support, reservation or
rally become ineligible for the later stage6 undo; no undo is implemented here.

Charge and exact supporter dependencies follow the choices above; neither may
be changed by UI or disagree between preview and execution.

## Public action/forecast shape

Existing move/attack amount remains a total warrior cap. options.composition maps
class to exact counts; options.selection may name exact physical ranges. A given
composition and amount must agree. Auto and explicit selection apply identical
readiness/range/reservation constraints, with no silent substitution of lost lots.
Automatic partial melee selects the strongest permitted own contributions;
its cavalry choice consults only known target buildings, never a hidden fort.
Recruit options.unit_type chooses an implemented class; infantry is available on
every owned sector, other classes only at local barracks. Prices4/4/8 for cavalry/
archer/artillery use the same local barracks discount1/min1 as infantry.

Forecast preserves existing total-count fields and adds exact strengths,
participant/loss/survivor compositions, modifier notes, permitted support/line
cells and final XP/readiness where relevant. GUI consumes these fields rather
than recomputing combat. Unknown enemy composition, XP, readiness and allocators
remain unavailable through FactionView/history and AISnapshot.
