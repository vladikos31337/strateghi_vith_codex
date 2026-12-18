"""Проекции экономики/владений/инспектора и рабочие Tk-панели."""

import os
import unittest
from unittest.mock import patch

from strategy.events import EventView, GameEvent
from strategy.model import BoardModel, Faction, GameState
from strategy.reports import (
    ReportCache, economic_report, forecast_attack, inspector_report,
    notifications, owned_overview,
)
from strategy.rules import Action, Rules
from strategy.settings import GameSettings, MINE


def position(size=8):
    settings = GameSettings(map_size=size, initial_gold=40, plain_income=2, mine_income=5)
    board = BoardModel(settings=settings, faction_ids=(0, "red"))
    for who, cell, power in ((0, (0, 0), 8), (0, (0, 1), 2),
                             (0, (0, 2), 1), ("red", (size - 1, size - 1), 4)):
        board.set_owner(*cell, who)
        board.set_power(*cell, power)
    board.terrain[0][1] = MINE
    board.towers.add((0, 0))
    board.rebuild_statistics()
    factions = [Faction(0, "Вы", gold=40), Faction("red", "Красные", "bot", gold=40)]
    return GameState(board, factions=factions)


class ReportTests(unittest.TestCase):
    def test_income_expenses_and_balance_match_actual_rules(self):
        state, rules = position(), Rules()
        for action in (Action("recruit", 0, target=(0, 0)),
                       Action("capture", 0, target=(1, 0)),
                       Action("build_tower", 0, target=(0, 1)),
                       Action("end_turn", 0), Action("end_turn", "red")):
            result = rules.apply(state, action)
            self.assertTrue(result.ok, result.reason)
        report = economic_report(state, 0)
        self.assertEqual((report.land_income, report.mine_income, report.next_income), (6, 5, 11))
        self.assertEqual(report.next_income, state.board.calc_income(0))
        self.assertEqual(report.expenses, {"recruit": 2, "capture": 3, "build_tower": 6})
        self.assertEqual(report.spent_total, 11)
        self.assertEqual(report.income_received, 11)
        self.assertEqual(report.gold, 40)
        self.assertEqual(report.accounted_balance, state.factions[0].gold)
        self.assertEqual(report.projected_gold, 51)
        self.assertEqual(report.adjustments, 0)

    def test_foreign_economy_and_full_territory_lists_are_rejected(self):
        state = position()
        for function in (economic_report, owned_overview):
            with self.assertRaises(PermissionError):
                function(state, 0, owner_id="red")
            with self.assertRaises(ValueError):
                function(state, False)
        class GuardedFactions(dict):
            def __getitem__(self, key):
                if key == "red":
                    raise AssertionError("foreign economy read")
                return super().__getitem__(key)
        state.factions = GuardedFactions(state.factions)
        self.assertEqual(economic_report(state, 0).gold, 40)
        self.assertEqual(owned_overview(state, 0).territories, 3)

    def test_owned_sorted_filters_totals_and_data_do_not_include_foreign_rows(self):
        state = position()
        report = owned_overview(state, 0, sort_by="power", reverse=True)
        self.assertEqual([row.power for row in report.rows], [8, 2, 1])
        self.assertEqual((report.territories, report.mines, report.troops, report.towers, report.income),
                         (3, 1, 11, 1, 9))
        self.assertEqual([row.cell for row in owned_overview(state, 0, kind="mines").rows], [(0, 1)])
        self.assertEqual([row.cell for row in owned_overview(state, 0, kind="towers").rows], [(0, 0)])
        self.assertEqual(len(owned_overview(state, 0, kind="armies").rows), 2)
        self.assertNotIn((7, 7), {row.cell for row in report.rows})

    def test_own_reports_use_indexed_owned_cells_instead_of_scanning_world(self):
        state = position(64)
        class IndexedOnly(list):
            def __iter__(self):
                raise AssertionError("full world traversal")
        for name in ("owner", "power", "terrain"):
            setattr(state.board, name, IndexedOnly(getattr(state.board, name)))
        self.assertEqual(economic_report(state, 0).next_income, 9)
        self.assertEqual(owned_overview(state, 0).troops, 11)
        self.assertEqual(inspector_report(state, 0, (0, 1), source=(0, 0)).power, 2)

    def test_inspector_actions_use_authoritative_validation_and_route_first_step(self):
        state, rules = position(), Rules()
        result = inspector_report(state, 0, (0, 2), source=(0, 0), amount=3, rules=rules)
        self.assertEqual(result.terrain, "Земля")
        self.assertTrue(result.owned_by_viewer)
        self.assertEqual(result.actions["move"].path, ((0, 0), (0, 1), (0, 2)))
        for kind, availability in result.actions.items():
            validated = rules.validate(state, availability.action)
            self.assertEqual((availability.ok, availability.reason, availability.cost),
                             (validated.ok, validated.reason, validated.cost))
        mine = inspector_report(state, 0, (0, 1), source=(0, 0))
        self.assertEqual((mine.income, mine.power, mine.tower), (5, 2, False))
        tower = inspector_report(state, 0, (0, 0))
        self.assertFalse(tower.actions["build_tower"].ok)
        self.assertIn("башня", tower.actions["build_tower"].reason)
        rules.end_turn(state)
        after = inspector_report(state, 0, (0, 1))
        self.assertFalse(after.actions["recruit"].ok)
        self.assertIn("другой", after.actions["recruit"].reason)

    def test_forecast_does_not_change_position_and_matches_tie_application(self):
        state, rules = position(), Rules()
        state.board.set_owner(0, 1, "red")
        state.board.set_power(0, 1, 7)
        before = (state.board.power[0][:], state.factions[0].gold, len(state.events), state.revision)
        preview = forecast_attack(state, 0, (0, 1), source=(0, 0), rules=rules)
        self.assertTrue(preview.ok)
        self.assertFalse(preview.combat.captured)
        self.assertEqual((preview.combat.committed, preview.combat.source_remaining,
                          preview.combat.target_remaining), (7, 1, 1))
        self.assertEqual((state.board.power[0][:], state.factions[0].gold, len(state.events), state.revision), before)
        actual = rules.apply(state, Action("attack", 0, (0, 0), (0, 1)))
        self.assertEqual(actual.combat, preview.combat)

    def test_cached_reads_do_not_iterate_owned_cells_again(self):
        state, cache = position(), ReportCache()
        first = cache.owned(state, 0)
        economy = cache.economy(state, 0)
        class NoIteration(set):
            def __iter__(self):
                raise AssertionError("cached report re-counted territory")
        state.board.territories[0] = NoIteration(state.board.territories[0])
        self.assertIs(cache.owned(state, 0), first)
        self.assertIs(cache.economy(state, 0), economy)

    def test_economic_ledger_reads_only_new_events_and_handles_external_adjustments(self):
        state, cache = position(), ReportCache()
        rules = Rules()
        rules.apply(state, Action("recruit", 0, target=(0, 0)))
        self.assertEqual(cache.economy(state, 0).spent_total, 2)
        with patch.object(cache._ledger, "consume", wraps=cache._ledger.consume) as consume:
            rules.apply(state, Action("recruit", 0, target=(0, 0)))
            self.assertEqual(cache.economy(state, 0).spent_total, 4)
            self.assertEqual(consume.call_count, 1)
            cache.economy(state, 0)
            self.assertEqual(consume.call_count, 1)
        state.factions[0].gold += 7
        state.touch()
        report = cache.economy(state, 0)
        self.assertEqual(report.adjustments, 7)
        self.assertEqual(report.accounted_balance, state.factions[0].gold)

    def test_notifications_use_only_frozen_view_location_and_event_terrain(self):
        state = position()
        state.events.append(GameEvent(
            "attack", "red", (5, 5),
            {"defender": 0, "terrain": MINE, "owner_before": 0, "owner_after": "red"},
            {0: EventView("attack", "red", None, {
                "defender": 0, "terrain": MINE, "owner_before": 0, "owner_after": "red",
                "target": (5, 5)}),
             "red": EventView("attack", "red", (5, 5), {"captured": True})}))
        state.board.terrain[5][5] = 0  # Позднейшее состояние не изменяет уведомление.
        state.events.append(GameEvent("reward", "red", (7, 7), {"secret": 999},
                                      {0: EventView("reward", None, None, {})}))
        result = notifications(state, 0)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].text, "Потеряна шахта")
        self.assertIsNone(result[0].cell)  # Нет fallback к секретному payload.target.
        self.assertNotIn("999", repr(result))

    def test_notification_cache_processes_only_new_events_and_retains_latest_200(self):
        import strategy.reports as reports
        state, cache = position(), ReportCache()
        for index in range(500):
            state.emit("move", 0, (0, 1), {"amount": 1})
        self.assertEqual(cache.notifications(state, 0), ())
        with patch("strategy.reports._notification", wraps=reports._notification) as convert:
            state.emit("order_done", 0, (0, 1), {})
            state.emit("move", 0, (0, 1), {"amount": 1})
            state.emit("order_stopped", 0, (0, 2), {"reason": "blocked"})
            result = cache.notifications(state, 0)
            self.assertEqual(convert.call_count, 3)
            self.assertEqual(len(result), 2)
            cache.notifications(state, 0)
            self.assertEqual(convert.call_count, 3)
        for _ in range(220):
            state.emit("order_done", 0, (0, 1), {})
        self.assertEqual(len(cache.notifications(state, 0)), 200)

    def test_human_viewer_reports_stay_own_during_bot_turn_and_cache_keys_include_viewer(self):
        state, cache = position(), ReportCache()
        human_before = cache.economy(state, 0)
        Rules().end_turn(state)
        self.assertEqual(state.current_actor, "red")
        state.factions["red"].gold = 987654
        state.touch()
        human = cache.economy(state, 0)
        self.assertEqual((human.owner_id, human.gold, human.next_income), (0, 40, 9))
        self.assertEqual(cache.owned(state, 0).territories, 3)
        state.emit("build", "red", (7, 7), {})
        self.assertEqual(cache.notifications(state, 0), ())
        self.assertEqual(len(cache.notifications(state, "red")), 1)
        self.assertEqual(cache.notifications(state, 0), ())
        self.assertEqual(cache.economy(state, 0).gold, human_before.gold)


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1",
                     "Hidden panel tests require NEIROSET_GUI_TESTS=1")
class PanelTkTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from strategy.orders import OrdersEngine
        from strategy.panels import PanelController
        self.root = tk.Tk()
        self.root.withdraw()
        state = position()
        class App:
            def __init__(app):
                app.root, app.state, app.rules = self.root, state, Rules()
                app.viewer_id, app.selected, app.selected_cells = 0, (0, 0), {(0, 0)}
                app.ai_busy = app.game_over = False
                app.calls = []
                app.orders = OrdersEngine(state, app.rules)
            @property
            def actor(app):
                return app.state.current_actor
            def _apply_action(app, action):
                app.calls.append(("apply", action))
                return app.rules.apply(app.state, action)
            def confirm_attack(app, source, target, amount):
                app.calls.append(("confirm", source, target, amount))
                return app.rules.forecast(app.state, Action("attack", app.actor, source, target, amount))
            def issue_route(app, source, target, amount):
                app.calls.append(("route", source, target, amount))
                return app.orders.queue_route(app.actor, source, target, amount)
            def select_source(app, cell):
                app.selected, app.selected_cells = cell, {cell}
            def focus_cell(app, cell):
                app.calls.append(("focus", cell))
            def request_render(app, *flags):
                app.calls.append(("render", flags))
            def choose_rally(app, source):
                app.calls.append(("rally", source))
            def cancel_rally(app, source):
                app.calls.append(("cancel_rally", source))
        self.app = App()
        self.panels = PanelController(self.app)
        self.panels._ensure_window()
        self.panels.window.withdraw()
        self.root.update_idletasks()

    def tearDown(self):
        self.panels.close()
        self.root.destroy()

    def test_widgets_render_owned_economy_and_local_inspector_values(self):
        self.panels.cell = (0, 1)
        self.panels._render_inspector()
        self.assertIn("Шахта", self.panels.inspector_text.get())
        self.assertIn("Доход: 5", self.panels.inspector_text.get())
        self.assertFalse(self.panels.buttons["recruit"].instate(["disabled"]))
        self.assertTrue(self.panels.buttons["attack"].instate(["disabled"]))
        self.panels._render_economy()
        self.assertIn("Следующий доход: +9", self.panels.economy_text.get())
        self.panels._render_owned()
        self.assertEqual(len(self.panels.owned_tree.get_children()), 3)
        self.assertIn("Пехота: 11", self.panels.owned_text.get())

    def test_one_partial_all_route_and_invalid_input_use_real_validation(self):
        self.panels.amount_mode.set("all")
        self.assertIsNone(self.panels.requested_amount())
        self.panels.amount_mode.set("one")
        self.assertEqual(self.panels.requested_amount(), 1)
        self.panels.cell = (0, 2)
        self.panels._render_inspector()
        self.panels.buttons["move"].invoke()
        self.assertIn(("route", (0, 0), (0, 2), 1), self.app.calls)
        self.assertEqual(self.app.orders.active[0]["amount"], 1)
        self.panels.amount_mode.set("part")
        self.panels.amount_value.set("3")
        self.assertEqual(self.panels.requested_amount(), 3)
        self.panels.amount_value.set("0")
        self.panels._render_inspector()
        self.assertTrue(self.panels.buttons["move"].instate(["disabled"]))
        self.assertIn("положительное", self.panels.reasons["move"].get())
        self.assertFalse(self.panels.buttons["recruit"].instate(["disabled"]))

    def test_attack_shows_exact_common_forecast_before_calling_confirmation(self):
        self.app.state.board.set_owner(0, 1, "red")
        self.app.state.board.set_power(0, 1, 7)
        self.panels.cell = (0, 1)
        self.panels._render_inspector()
        text = self.panels.forecast_text.get()
        self.assertIn("отправить 7", text)
        self.assertIn("Защитник удержит", text)
        self.assertIn("источнике: 1", text)
        before = self.app.state.board.power[0][:]
        self.panels.buttons["attack"].invoke()
        self.assertIn(("confirm", (0, 0), (0, 1), None), self.app.calls)
        self.assertEqual(self.app.state.board.power[0][:], before)

    def test_closed_refresh_and_select_do_not_rebuild_any_panel(self):
        with patch.object(self.panels, "_render_current", side_effect=AssertionError("closed refresh")), \
             patch.object(self.panels, "_render_inspector", side_effect=AssertionError("closed selection")):
            self.panels.refresh()
            self.panels.select_cell((0, 1))
        self.assertEqual(self.panels.cell, (0, 1))

    def test_bot_turn_disables_buttons_and_source_selection_remains_single(self):
        self.panels.cell = (0, 1)
        self.panels._choose_source()
        self.assertEqual(self.app.selected, (0, 1))
        self.assertEqual(self.app.selected_cells, {(0, 1)})
        Rules().end_turn(self.app.state)
        self.app.ai_busy = True
        self.panels._render_inspector()
        self.assertTrue(all(button.instate(["disabled"]) for button in self.panels.buttons.values()))

    def test_open_panel_keeps_human_economy_and_lists_while_bot_is_current_actor(self):
        Rules().end_turn(self.app.state)
        self.app.ai_busy = True
        self.app.state.factions["red"].gold = 987654
        self.app.state.touch()
        self.assertEqual((self.app.actor, self.panels.viewer), ("red", 0))
        self.panels._render_economy()
        text = self.panels.economy_text.get()
        self.assertIn("Ваши монеты: 40", text)
        self.assertIn("Следующий доход: +9", text)
        self.assertNotIn("987654", text)
        self.panels._render_owned()
        self.assertEqual({row.cell for row in self.panels._rows}, {(0, 0), (0, 1), (0, 2)})
        self.panels.cell = (0, 1)
        self.panels._render_inspector()
        self.assertTrue(all(button.instate(["disabled"]) for button in self.panels.buttons.values()))

    def test_owned_pagination_keeps_total_and_notification_click_respects_hidden_cell(self):
        state = position(64)
        for r in range(30):
            for c in range(30):
                state.board.set_owner(r, c, 0)
                state.board.set_power(r, c, 2)
        self.app.state = state
        self.panels._render_owned()
        self.assertEqual(len(self.panels.owned_tree.get_children()), 200)
        self.assertIn("Территорий: 900", self.panels.owned_text.get())
        self.panels._change_page(1)
        self.assertEqual(len(self.panels.owned_tree.get_children()), 200)
        self.assertIn("201–400", self.panels.owned_text.get())
        state.events.append(GameEvent("order_done", 0, None, {},
                                      {0: EventView("order_done", 0, None, {"target": (5, 5)})}))
        state.touch()
        self.panels._render_notifications()
        self.panels.notice_tree.selection_set("0")
        self.panels._focus_notice()
        self.assertFalse(any(call[0] == "focus" for call in self.app.calls))
        self.assertIn("не раскрыто", self.panels.feedback.get())


if __name__ == "__main__":
    unittest.main()
