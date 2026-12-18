# Аудит 51 выбранного пункта

18.12.2026. Проверяются итоговые механики существующей Tkinter-игры.
Таблица связывает каждый ID с проверкой поведения, а не с наличием файла/кнопки.
Тесты с GUI запускаются явно через NEIROSET_GUI_TESTS=1; они используют настоящий
Tk. Физические устройства ввода и другие ОС не заменяются синтетическими событиями.

Официальный общий прогон18.12.2026 завершён: **374/374PASS,0ошибок/пропусков,
196.480с**, python run_green_tests.py --gui -v.
Лог: artifacts/FINAL_TESTS.log; первая неуспешная попытка хранится отдельно.
Измерения93 окончательного кодека находятся в BENCHMARKS.json/md.
Оба пункта90/93 проверены. FPS не заявляется.
Независимый межсистемный набор:11/11,0.247с; он также входит в общий прогон.

## Межсистемный контроль

tests/test_integrated_green.py проверяет один действительный checkpoint основного
режима с непустыми stats, pendingAI, activeorders, groups, rally, bookmarks,
tower, usedruin, pillage и intel. Загрузка не исполняет действия; исходный и
загруженный экземпляры продолжают одну очередь с одинаковыми миром, RNG,
деньгами и событиями. Взаимоисключающие режимы (учебный/hotseat/основной)
проверяются отдельными допустимыми checkpoint, без поддельной смеси режимов.

Дополнительные составные позиции покрывают tie→hire→ruinfinal, пересечение
резервов/частичный отказ/блокировку/отмену, пропуск ID0 после выбывания, истечение
разведки при гибели заказчика, честные решения ИИ, frozenhistory, legacy2,
handoff без повторного дохода, сценарный финал при двух живых и один record/game_id.
Формулы боя, дохода и перемещения не подменяются моками.

## Покрытие по ID

Имена ниже — имена фактических тестов; полный путь/метод находится через rg.
Для короткости общий префикс tests/ указан только в названиях файлов таблицы.

| ID | Проверяемое поведение | Фактическая проверка |
|---|---|---|
| 86 | Модель/правила работают без Tk и привычный запуск остаётся | test_foundation.py: test_headless_imports_do_not_load_tk; compile/fresh launch в GUI-прогоне |
| 87 | Capture/recruit/move/attack/tower имеют единый validate/forecast/apply | test_rules.py: test_combat_win_tie_loss_forecast_matches_application, test_invalid_capture_never_mutates_any_state |
| 91 | Цены/доходы/плотности/версии/ИИ валидируются централизованно | test_foundation.py: test_rejects_invalid_values_and_types; test_rules.py: test_custom_prices_and_mismatched_rules_use_state_configuration |
| 92 | Одно действие пишет события один раз; разрешённые views заморожены | test_intel_rules.py: test_enemy_spotted_once_and_old_hidden_history_does_not_upgrade_after_reveal; test_rules.py: test_recruit_once_costs_two_and_adds_one_without_implicit_selection |
| 76 | 2–8 arbitraryIDs, отдельные деньги, очередь/round/turn, выбывание0 | test_rules.py: test_two_to_eight_factions_receive_income_at_turn_start_only; test_integrated_green.py: test_eliminated_caster_loses_spy_forever_keeps_explored_memory_and_queue_skips_zero |
| 95 | Ровно51 выбранный ID отражён в спецификации, прогрессе и аудите | test_integrated_green.py: test_51_id_spec_progress_and_behavior_audit_have_exactly_the_same_ids |
| 01 | Мир64/100/150 и маленькие учебные карты независимы от окна | test_world_navigation.py: test_sizes_and_two_to_eight_factions_clear_starts_density_and_connectivity; test_neiroset_gui.py: test_sizes_restart_and_persistent_panels |
| 02 | Maximize/resizable/F11/Esc сохраняют доступ к панелям | test_neiroset_gui.py: test_resize_and_fullscreen_key_bindings, test_eight_slot_setup_with_seed_fits_screen |
| 08 | Общие преобразования используются в выборе, анимациях, миникарте | test_world_navigation.py: test_arbitrary_camera_positions_pick_exact_raster_pixel; test_neiroset_gui.py: test_actions_after_pan_and_zoom, test_floats_follow_world_and_do_not_redraw_map |
| 03 | WASD/arrows/MMB/Space+LMB не совершают игровых действий и не мешают полям | test_neiroset_gui.py: test_mouse_drag_never_performs_game_action, test_keyboard_arrows_wasd_and_text_field_focus |
| 04 | Зум держит точку под курсором, границы соблюдаются после resize | test_world_navigation.py: test_wheel_anchor_is_fixed_when_not_constrained_by_edges, test_camera_corners_resize_and_scale_do_not_change_world |
| 06 | Только visible+margin, пул и локальные hover обновления | test_world_navigation.py: test_detail_visible_pool_and_targeted_update_are_bounded; test_neiroset_gui.py: test_hover_coalesces_without_redrawing_or_recounting_world |
| 07 | Overview — один raster с ограниченными overlays, мелочь скрыта | test_world_navigation.py: test_fresh_overview_has_one_image_and_persistent_highlights; test_neiroset_render.py: test_pan_and_zoom_do_not_rebuild_world_and_pool_is_bounded |
| 05 | Минифон зависит от разрешённого мира, камера меняет только рамку | test_neiroset_gui.py: test_minimap_frame_click_and_background_cache, test_explored_hidden_power_change_does_not_update_projection_or_minimap |
| 09 | Area*density и сопоставимые ресурсы для2–8 стартов | test_world_navigation.py: test_comparable_start_resources_are_reachable_at_bounded_equal_distance; test_war_generation.py: test_all_production_sizes_modes_and_faction_counts_have_exclusive_connected_starts |
| 10 | Старты/шахты/руины проходимы, ремонт ограничен | test_foundation.py: test_dense_multifaction_repair_is_bounded_and_connects_all_mines; test_integrated_green.py: test_district_connectivity_and_resource_objects_work_before_faction_zero_elimination |
| 11 | Seed копируется без потери типа; world RNG отделён от AI RNG | test_world_navigation.py: test_ai_and_world_random_streams_do_not_influence_one_another; test_neiroset_gui.py: test_seed_entry_copy_and_repeat_preserves_type |
| 22 | Версионный JSON восстанавливает все реальные поля, без callback/действий/дохода | test_integrated_green.py: test_one_checkpoint_preserves_all_live_extensions_and_resumes_once; test_persistence.py: test_load_does_not_repeat_income_or_journal_and_next_turn_pays_once |
| 23 | Три атомарных autoslots; ошибка сохраняет старые, corrupt newest даёт fallback | test_persistence.py: test_failed_autosave_keeps_all_old_slots_and_existing_latest, test_corrupt_newest_autosave_falls_back_to_last_valid_and_all_corrupt_returns_none |
| 58 | Ownledger сходится с actualcash, расходы/награды не считаются дважды | test_war_rules.py: test_gold_ruin_plus_pillage_logs_disjoint_money_deltas, test_exact_three_income_opportunities_then_restored_fourth_income_and_ledger |
| 26 | Inspector показывает только разрешённые данные/объекты и реальные disabledreasons | test_war_rules.py: test_inspector_uses_only_permitted_ruin_pillage_and_effective_own_income; test_reports.py: test_inspector_actions_use_authoritative_validation_and_route_first_step |
| 37 | Beforeconfirm прогноз общий с боем; hiddendef без точных чисел, ruinfinal отдельно | test_intel_rules.py: test_authorized_forecast_hides_defender_until_observed_but_backend_combat_is_exact; test_integrated_green.py: test_tie_forecast_followed_by_recruit_ruin_capture_matches_actual_losses_and_ledger |
| 38 | One/part/all сохраняют min1 и число войск | test_orders.py: test_one_partial_all_direct_transfer_conserves_troops; test_neiroset_gui.py: test_partial_one_all_transfer_and_confirmed_attack_forecast |
| 27 | Source/route/attack arrows видимы в правильной области и очищаются | test_neiroset_gui.py: test_far_right_click_route_fixed_amount_arrows_and_cancel, test_map_layers_change_visible_and_overview_without_world_mutation |
| 39 | BFS по своим клеткам переносит фиксированное N без сбора промежуточного гарнизона | test_scenarios.py: test_reinforce_solution_uses_fixed_five_route_and_order_done; test_orders.py: test_blocked_future_cell_stops_at_last_reached_cell |
| 40 | Группы резервируются до шагов, crossing/duplicate/partialfailure не создают войск | test_integrated_green.py: test_cross_group_partial_failures_mid_save_then_block_cancel_preserve_actual_armies; test_orders.py: test_opposite_routes_preserve_both_reserves_and_base_garrisons |
| 41 | Rally отправляет только новый1, при блокировке сохраняет его у источника | test_orders.py: test_rally_only_sends_new_recruits_and_keeps_old_garrison, test_blocked_rally_retains_recruit_and_emits_notification |
| 12 | Ownbase/army/user/previous закладки сохраняются без чужого профиля | test_neiroset_gui.py: test_bookmarks_original_lost_base_and_saved_previous_view, test_human_viewer_keeps_economy_hud_and_base_during_bot_turn |
| 30 | Уведомления важные, frozen и кликают только разрешённое место | test_reports.py: test_notifications_use_only_frozen_view_location_and_event_terrain; test_neiroset_gui.py: test_notification_click_uses_frozen_permitted_location_only |
| 31 | Слои показывают настоящие owners/resources/routes/knownthreats без изменения мира | test_neiroset_gui.py: test_map_layers_change_visible_and_overview_without_world_mutation, test_unknown_enemy_cannot_leak_through_map_mini_hints_panels_or_routes |
| 32 | Ownoverview сортируется/фильтруется, totals истинные, Treeview постраничен | test_reports.py: test_owned_sorted_filters_totals_and_data_do_not_include_foreign_rows, test_owned_pagination_keeps_total_and_notification_click_respects_hidden_cell |
| 67 | План ограничен детерминированным workbudget, yields и уникальными покупками | test_ai.py: test_saturated_150_planning_yields_and_respects_deterministic_budget, test_rich_expansion_has_no_fixed_eighteen_purchase_ceiling_or_duplicate_captures |
| 66 | Резервы реально движутся к фронту без обратного пингпонга | test_ai.py: test_reserve_concentrates_forward_and_does_not_pingpong_back_next_turns |
| 68 | Новичок выбирает разные законные решения; тупиковый ход заканчивается | test_ai.py: test_novice_legal_random_decisions_and_no_action_position_terminate |
| 69 | Тактик предпочитает шахту/выгодный бой и защищает важную клетку | test_ai.py: test_tactician_prefers_available_mine_over_plain_expansion, test_tactician_attacks_favorable_target_and_avoids_losing_attack_without_budget, test_defender_reinforces_threatened_important_cell |
| 72 | Сохранённая цель меняет реальный прогресс, устаревшая удаляется; несколько фронтов | test_ai.py: test_retained_objective_changes_real_first_progress_and_owned_goal_is_refreshed, test_several_fronts_have_persistent_identities_without_territory_changes |
| 71 | Одна сложность с aggressor/economist/defender даёт разные приоритеты | test_ai.py: test_same_difficulty_personalities_change_first_priorities; test_neiroset_gui.py: test_bot_setup_difficulty_and_personality_are_independent |
| 35 | Normal/accelerated/fast и mute меняют показ, не WORLD/RNG/деньги | test_ai.py: test_normal_accelerated_fast_produce_identical_actions_world_rng_and_economy; test_neiroset_gui.py: test_display_toggle_and_muted_offcamera_effects_do_not_change_rng |
| 74 | Unknown/explored/visible сохраняют terrainmemory без текущей hiddenarmy на всех поверхностях | test_intel.py: test_unknown_explored_visible_remembers_terrain_owner_tower_but_never_army; test_neiroset_gui.py: test_unknown_enemy_cannot_leak_through_map_mini_hints_panels_or_routes |
| 73 | SAMEview+RNG при другой hiddenpower даёт те же непустые планы; история не раскрывается позднее | test_integrated_green.py: test_hidden_strength_does_not_change_real_ai_choices_and_later_reveal_does_not_rewrite_history; test_intel.py: test_hidden_enemy_power_changes_cannot_change_ai_snapshot_plan_or_rng |
| 61 | Башня стоит6, radius3; повтор не списывает, захват передаёт обзор | test_intel_rules.py: test_build_price_visibility_radius_and_repeated_build_never_recharges, test_captured_tower_transfers_sight_and_loser_keeps_only_terrain_memory |
| 75 | Spy4/3×3/next-own-begin/load/2–8; выбывание заказчика не делает эффект вечным | test_intel_rules.py: test_spies_expire_at_begin_of_requesters_next_turn_with_two_three_or_eight_sides; test_integrated_green.py: test_eliminated_caster_loses_spy_forever_keeps_explored_memory_and_queue_skips_zero |
| 42 | Infantry явная, старые строгий бой/tie/min1 без бонусов | test_war_rules.py: test_infantry_is_explicit_and_uses_original_battle_without_bonuses; test_war_generation.py: test_single_unit_type_is_explicit_and_saved_without_changing_power_semantics |
| 20 | Single/district и spacing валидны до замены, ownregions не пересекаются | test_war_generation.py: test_all_production_sizes_modes_and_faction_counts_have_exclusive_connected_starts, test_invalid_spacing_and_district_setup_leave_existing_board_arrays_untouched |
| 16 | Три фиксированные награды руин выдаются только один раз; reveal не меняет старую историю | test_war_rules.py: test_first_capture_all_three_fixed_rewards_preview_and_economic_sum, test_reload_and_recapture_do_not_repeat_any_ruin_reward, test_hidden_ruin_used_state_and_private_reward_history_do_not_leak_after_capture |
| 57 | Loot5 один раз/cell;3 пропуска входящего дохода, ownerchange/load не сбрасывают | test_war_rules.py: test_income_clock_counts_owner_opportunities_not_individual_other_side_turns, test_owner_change_preserves_remaining_and_old_claim_blocks_second_loot, test_reload_mid_suppression_keeps_income_clock_and_never_reissues_loot |
| 33 | Реальные ownframes/losses, oldunknownpast, финал и record/game_id один раз | test_statistics.py: test_tied_attack_counts_actual_losses_and_keeps_defender_minimum_one, test_old_saves_have_one_current_baseline_and_unknown_past_losses; test_integrated_green.py: test_scenario_with_two_alive_records_once_after_reload_and_main_stays_unlimited |
| 80 | Hotseat очищает прежние private поверхности и Ready не платит доход заново | test_neiroset_gui.py: test_hotseat_clears_all_private_surfaces_and_loads_handoff_to_integer_zero; test_integrated_green.py: test_handoff_load_is_inert_and_fresh_world_has_independent_identity |
| 84 | Три задачи решаются настоящими Rules/Orders/AI; realfailure/restart/ownlimit | test_scenarios.py: test_save_mine_solution_survives_real_bot_turn_then_wins_with_real_attack, test_reinforce_solution_uses_fixed_five_route_and_order_done, test_break_pass_first_turn_solution_is_two_real_successful_attacks |
| 90 | Межсистемный checkpoint и действительное продолжение без удвоений/утечек | test_integrated_green.py целиком; полный заключительный run_green_tests.py |
| 93 | Крупные поздние карты64/100/150×8, объекты/армии/IO/AI/Canvas измеряются реально | benchmark_green.py → BENCHMARKS.json/md;374/374final;actualGUI150×8 maxgap190.308ms;all3lateworlds/8factions/IOexactroundtrip |

## Найденные содержательные расхождения и регрессии

- Планы72 первоначально сохранялись декоративно. Теперь две retainedgoals на
  одной board/RNG дают два разных захвата; ownedgoal удаляется.
- Шпионаж выбывшего заказчика не мог дожить до его следующего хода и становился
  вечным. Эффекты сняты при выбывании; exploredmemory остаётся, power=None.
- Промежуточный refresh награды intel поглощал enemy_spotted от расширения базы.
  Проверяется реальный capture, новый враг и один event в результате.
- Невалидные False/float0 alias к фракции0 закрыты typeguards статистики/разведки.
- Legacygenerator2 читается без регенерации; обычная новая партия использует3.

## Что проверяется вручную отдельно

- Нативные системные диалоги файлов, физическая мышь/тачпад/СКМ и ощущение
  перетаскивания/колеса; синтетические Tk-события проверяют маршруты обработки.
- Визуальный осмотр при Windows DPI125/150/200%, разных мониторах и разрешениях:
  подписи, панели, окно выбора8сторон, приватная шторка и графики.
- Реальное звучание системного сигнала при включённом звуке; toggle/mute и
  отсутствие влияния на RNG проверены автоматически.
- Linux/macOS и другие WM в этой среде не запускались. F11/Esc/maximize проверены
  доступным Windows WM; запасные ветки защищены обработкой TclError.

Ручные пункты не выдаются за выполненные. Игра остаётся Tkinter, запускается
через neiroset.py. В основной партии нет лимита приказов, очков действий,
обязательных очков победы, таймера, снабжения или содержания армий.

## Уточнение заключительной реализации автосохранения

В ui.py _save_autosave отправляет AutoSaveManager.save в настоящий одиночный
ThreadPoolExecutor. Это не просто изменение текста или перенос вызова в after.
Передаётся состояние на завершённой границе: пока worker его читает,
постоянные изменения модели, ИИ и Ready приостановлены. Presentation копируется
перед отправкой; камера/resize/hover используют разрешённые read-only проекции.
Изменение скорости/звука откладывается до завершения записи, а перемещение камеры
в этот период не записывает новые bookmarks в сериализуемое состояние.

Tk-поток опрашивает Future через _poll_autosave. Проверяются generation, state
identity и serial: старое завершение не возобновляет новую партию после load/reset.
Ошибка записи оставляет прежний slot и возвращает управление игре. Ручная запись
сохраняет отдельную безопасную границу и не объявляется фоновой только потому,
что autosave выполняется в worker.

Проверки поведения, добавленные к официальному GUI-набору:

- test_async_autosave_freezes_persistent_state_and_defers_handoff_ready_and_settings;
- test_async_autosave_failure_preserves_previous_slot_and_playability;
- test_async_autosave_keeps_camera_resize_hover_active_without_mutating_snapshot.

Эти тесты выполнены в официальном прогоне374/374. Изолированные реальные времена
и heartbeat большой позиции опубликованы в BENCHMARKS.json/md и artifacts/.
Предварительные debug64 не используются вместо окончательных измерений.

### Подтверждённая критическая позиция 150×150 / 8 сторон

После пакетной передачи команд Canvas выполнена настоящая GUI-проверка с полной
памятью всех восьми сторон: автосохранение 12,963 с, максимальный heartbeat-gap
190,308 мс, 325 замеров, 81 шаг камеры. Состояние, RNG и счётчики геометрии совпали;
ошибок callback — 0, после завершения worker/shutdown ошибок — 0.

Вместо сотен отдельных Python→Tcl вызовов для одного кадра renderer передаёт
пакет неизменяемых tuple-команд. Каждая команда является Tcl-списком слов;
значения не склеиваются в исполняемый script. Выполняется одна постоянная
Tcl-процедура над этими списками. Это уменьшает GIL-конвой между worker и GUI,
не меняя координаты, состояние мира или правила.

Приведённое время — отдельный подтверждённый UI-кейс, не FPS.
Окончательная backend-таблица: сохранение3.502/6.044/12.147с,
загрузка1.703/2.835/5.896с, полный ходИИ2.850/2.242/1.651с;
warm-auto15012.212с. Генерация29/99/225мс — предыдущие три измерения
неизменённого генератора с явной пометкой в отчёте. Общий прогон374/374 прошёл;
пункт93 закрыт по измеренному поведению, а не по наличию файла.

Смысл статистического income также уточнён: frame хранит эффективную ставку на
границе завершённого хода, а не сумму монет, уже начисленных за ход. При pillage
remaining1→0 третья возможность ещё даёт0, а ставка становится обычной для
четвёртой. Фактические выплаты остаются в экономическом ledger/turn-event.
