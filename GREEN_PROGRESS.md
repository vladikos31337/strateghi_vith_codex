# GREEN_PROGRESS — 51 выбранная функция

Обновлено: 18.12.2026. Основной запрос: GREEN_SPEC.md. Этапы идут последовательно.
Запуск сохраняется: `python neiroset.py`. Tkinter, Python 3.12.10 / Windows.
Исходник предыдущего большого окна и его тесты сохранены в `baseline_large_map/*.bak`.
Не начинать реализацию заново при продолжении: прочитать этот файл и актуальный код.

Текущий статус: **завершено — 9/9 этапов, 51/51 выбранных ID проверены**.
Официальный общий прогон:374/374PASS,0FAIL/ERROR/SKIP,196.480с.
Незавершённых или заблокированных ID нет. Игровой код зафиксирован после этого прогона.
Для продолжения разработки читать актуальные модули, README.md, INTEGRATION_AUDIT.md
и измерения BENCHMARKS.json/md; исторические промежуточные ошибки ниже сохранены
как журнал работ, а не как текущий статус.
Ручные физические устройства/другие DPI/WM/ОС отмечены в README отдельно.

| ID | Этап | Функция | Статус | Файлы | Проверка / результат |
|---|---|---|---|---|---|
| 86 | 1 | Модули | проверено | strategy/, neiroset.py | модель импортируется без tkinter; привычный запуск и GUI smoke |
| 87 | 1 | Общие правила | проверено | strategy/rules.py, tests/test_rules.py | 27/27 rules: tie, потери, расходы, min1, прогноз без мутаций |
| 91 | 1 | Настройки | проверено | strategy/settings.py, tests/test_foundation.py | валидаторы NaN/inf/bool, frozen настройки и версии |
| 92 | 1 | Журнал событий | проверено | strategy/events.py, tests/test_foundation.py | неизменные вложенные views; снимки на момент события |
| 76 | 1 | 2–8 фракций | проверено | strategy/model.py, rules.py, ui.py | 2–8 arbitrary IDs; очередь, выбывание, round/turn; реальные Tk bots |
| 95 | 1 | План выполнения | проверено | GREEN_PROGRESS.md, GREEN_SPEC.md | 51 уникальный ID; результаты этапа1 зафиксированы |
| 01 | 2 | Размер карты | проверено | strategy/model.py, ui.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 02 | 2 | Большое окно | проверено | strategy/ui.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 08 | 2 | Координаты | проверено | strategy/camera.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 03 | 2 | Камера | проверено | strategy/ui.py, camera.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 04 | 2 | Масштаб | проверено | strategy/camera.py, rendering.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 06 | 2 | Видимая область | проверено | strategy/rendering.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 07 | 2 | Обзор | проверено | strategy/rendering.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 05 | 2 | Миникарта | проверено | strategy/ui.py, rendering.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 09 | 2 | Плотности | проверено | strategy/model.py, settings.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 10 | 2 | Связность | проверено | strategy/model.py | 14/14 world/navigation + 12/12 GUI; все размеры и 2–8 сторон |
| 11 | 2 | Сид | проверено | strategy/model.py, settings.py, ui.py | seed int/str/auto, точное копирование, generator v2, отдельные RNG |
| 22 | 3 | Сохранение / загрузка | проверено | strategy/persistence.py, ui.py, tests/test_persistence.py | 23/23 независимых + 6 валидации + 10 GUI; atomic/rotation/no double income |
| 23 | 3 | Автосохранение | проверено | strategy/persistence.py, ui.py, tests/test_persistence.py | 23/23 независимых + 6 валидации + 10 GUI; atomic/rotation/no double income |
| 58 | 4 | Экономический отчёт | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 26 | 4 | Инспектор | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 37 | 4 | Прогноз боя | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 38 | 4 | Число войск | проверено | strategy/orders.py, rules.py, ui.py | 26/26 orders, fixedN/cross/save/blocked/cancel; 13 GUI targets |
| 27 | 4 | Стрелки | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 39 | 4 | Дальний маршрут | проверено | strategy/orders.py, rules.py, ui.py | 26/26 orders, fixedN/cross/save/blocked/cancel; 13 GUI targets |
| 40 | 4 | Группы | проверено | strategy/orders.py, rules.py, ui.py | 26/26 orders, fixedN/cross/save/blocked/cancel; 13 GUI targets |
| 41 | 4 | Точки сбора | проверено | strategy/orders.py, rules.py, ui.py | 26/26 orders, fixedN/cross/save/blocked/cancel; 13 GUI targets |
| 12 | 4 | Закладки | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 30 | 4 | Важные события | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 31 | 4 | Слои | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 32 | 4 | Обзор владений | проверено | strategy/panels.py, reports.py, ui.py, rendering.py | 18/18 panels + 13 GUI targets; viewer/paging/forecast/bookmarks/layers |
| 67 | 5 | Эффективный ИИ | проверено | strategy/ai.py, settings.py, ui.py, tests/test_ai.py | AI14/14 + queue6/6 + UI targets; profiles/fronts/reserves/finitework/display equality |
| 66 | 5 | Резервы | проверено | strategy/ai.py, settings.py, ui.py, tests/test_ai.py | AI14/14 + queue6/6 + UI targets; profiles/fronts/reserves/finitework/display equality |
| 68 | 5 | Новичок | проверено | strategy/ai.py, settings.py, ui.py, tests/test_ai.py | AI14/14 + queue6/6 + UI targets; profiles/fronts/reserves/finitework/display equality |
| 69 | 5 | Тактик | проверено | strategy/ai.py, settings.py, ui.py, tests/test_ai.py | AI14/14 + queue6/6 + UI targets; profiles/fronts/reserves/finitework/display equality |
| 72 | 5 | Планы фронтов | проверено | strategy/ai.py, tests/test_ai.py | независимый тест: SAMEboard/RNG + две retainedgoals -> разные команды/приобретённые клетки; invalidgoal удалён |
| 71 | 5 | Личности | проверено | strategy/ai.py, settings.py, ui.py, tests/test_ai.py | AI14/14 + queue6/6 + UI targets; profiles/fronts/reserves/finitework/display equality |
| 35 | 5 | Скорость / звук | проверено | strategy/ai.py, settings.py, ui.py, tests/test_ai.py | AI14/14 + queue6/6 + UI targets; profiles/fronts/reserves/finitework/display equality |
| 74 | 6 | Туман войны | проверено | strategy/intel.py, rules.py, ai.py, ui.py, rendering.py, reports.py, panels.py | privacy/cache14 + intelRules13 + privacyGUI9 + 30 GUI/report/render regressions |
| 73 | 6 | Знания ИИ | проверено | strategy/intel.py, rules.py, ai.py, ui.py, rendering.py, reports.py, panels.py | privacy/cache14 + intelRules13 + privacyGUI9 + 30 GUI/report/render regressions |
| 61 | 6 | Башни | проверено | strategy/intel.py, rules.py, ai.py, ui.py, rendering.py, reports.py, panels.py | privacy/cache14 + intelRules13 + privacyGUI9 + 30 GUI/report/render regressions |
| 75 | 6 | Шпионаж | проверено | strategy/intel.py, rules.py, ai.py, ui.py, rendering.py, reports.py, panels.py | privacy/cache14 + intelRules13 + privacyGUI9 + 30 GUI/report/render regressions |
| 42 | 7 | Пехота | проверено | strategy/model.py, settings.py, rules.py, intel.py, ai.py, reports.py, ui.py | generation12/12 + warRules16/16 + AI15 + persistence23 + UI4/5; infantry/district/oneuse/pillage3 |
| 20 | 7 | Стартовый район | проверено | strategy/model.py, settings.py, rules.py, intel.py, ai.py, reports.py, ui.py | generation12/12 + warRules16/16 + AI15 + persistence23 + UI4/5; infantry/district/oneuse/pillage3 |
| 16 | 7 | Руины | проверено | strategy/model.py, settings.py, rules.py, intel.py, ai.py, reports.py, ui.py | generation12/12 + warRules16/16 + AI15 + persistence23 + UI4/5; infantry/district/oneuse/pillage3 |
| 57 | 7 | Разграбление | проверено | strategy/model.py, settings.py, rules.py, intel.py, ai.py, reports.py, ui.py | generation12/12 + warRules16/16 + AI15 + persistence23 + UI4/5; infantry/district/oneuse/pillage3 |
| 33 | 8 | Статистика / рекорды | проверено | strategy/statistics.py, records.py, scenarios.py, ui.py, panels.py | Stats17/17 + scenarios15/15 + UI9/9; privacy/graphs/recordpaging/goals/restart/save |
| 80 | 8 | Hotseat | проверено | strategy/statistics.py, records.py, scenarios.py, ui.py, panels.py | Stats17/17 + scenarios15/15 + UI9/9; privacy/graphs/recordpaging/goals/restart/save |
| 84 | 8 | Учебные задачи | проверено | strategy/statistics.py, records.py, scenarios.py, ui.py, panels.py | Stats17/17 + scenarios15/15 + UI9/9; privacy/graphs/recordpaging/goals/restart/save |
| 90 | 9 | Проверки правил | проверено | run_green_tests.py, tests/, artifacts/FINAL_TESTS.log | 374/374, 0 ошибок/пропусков, 196.480с; fullGUI+model+integrated |
| 93 | 9 | Большие поздние партии | проверено | benchmark_green.py, BENCHMARKS.json/md, artifacts/gui_late_autosave_diagnostic.json | все3размера×8late; exactroundtrip; actualTk190.308ms; final374/374 |

## Технические исправления

| Проблема | Состояние | Проверка |
|---|---|---|
| Повторное планирование захвата одной клетки ботом | исправлено: уникальные capture-цели, apply общими правилами | 280 комбинаций + Rules AI-plan regression |
| Конфликт палитры сторон и рельефа | сохранено, расширено на 8 arbitrary IDs | 30 GUI/render тестов |
| Старые таймеры после перезапуска | generation/cancel сохранены, stale callbacks не трогают новые | 374/374: new/reset/load/staleAI/staleIO/startupafter/shutdown0 |


Дополнительные технические исправления, подтверждённые итоговым прогоном:

- Сохранение с выбывшей текущей стороной отвергается до замены живой партии.
- Победа с активным маршрутом не возвращается старым таймером в human/orders.
- Скрытые power/treasury/terrain/source-after не появляются в карточках,
  прогнозах, статусе, анимациях, миникарте или поздно открытой истории.
- observed-dirty отделён от projection-dirty; idle/camera/hover не меняют знания
  всех восьми сторон и не вызывают пересчёт геометрии/полной статистики.
- Планы фронтов влияют на действия, а не только записываются; neutral-front
  доноры используют тот же желаемый гарнизон3, что пополнение, без pingpong.
  Минимальный гарнизон игровых правил остаётся1.
- Временный шпионаж снимается при выбывании заказчика, сохраняя только память.
- LegacyAIpreview не отвязывает живые кэши pillage/ruins/income.
- Hotseat-профили имеют типизированные ID; 0 и строка0 различны; malformed
  nestedcamera отвергается до установки состояния.
- Автосохранение: одна очередь worker без Tk, frozenboundarydata, generation
  guards; JSONchunks/GCrestore/metadata slotcache; CanvasTclbatch устраняет
  GIL-конвой. Atomic/reader/capchecks не ослаблены.
- Startupafter_idle отслеживается/отменяется; все собственные окна/executor
  закрыты; после shutdown нет отложенных callbacks.

## Решения по структуре

- Сохранён текущий код, не новая игра; классы камеры/растра извлекаются без изменения алгоритмов.
- strategy/settings.py, model.py, events.py, rules.py, ai.py, camera.py, rendering.py, ui.py.
- neiroset.py остаётся точкой запуска и совместимым фасадом прежних имён.
- Отсутствующие отложенные механики не добавляются.

## Проверки и измерения этапов

Проверка текущих файлов и инструкций завершена: AGENTS.md в проекте и родительских
папках не найден. Ранее выполненные 40 тестов зафиксированы в старом README;
после рефакторинга выполнен новый официальный общий прогон374/374. Прежний
результат40/40 не использовался как подтверждение нынешнего кода.

### Этап 1 — завершён

- tests/test_foundation.py: 17/17; test_neiroset_model.py: 14/14.
- tests/test_rules.py: 27/27; GUI+render: 30/30, 33.816с.
- Модель/правила не импортируют Tk. Цены3/2, строгий бой и min1 сохранены.
- NEUTRAL=None позволяет ID0; цвета владельцев и рельефа раздельны.
- Старый exact-AI тест заменён закономерно: пользователь потребовал исправить
  повторные захваты; вместо него 280 тестовых комбинаций законности/бюджета/seed.

### Этап 2 — завершён

- tests/test_world_navigation.py: 14/14, 16.465с, настоящий Tk withdraw.
- 12 целевых GUI-проверок: 12/12, 10.058с.
- 64/100/150 × 2–8: свободные старты, связность, равный доступ к шахтам.
- Seed int/string/auto воспроизводим; seed и версия2 сохранены в настройках.
- Обзор7 Canvasitems, локальный dirty power1tile, минифон стабилен при камере.
- Brief generation150, 3seed: 2стороны median222.26ms; 8сторон median208.07ms.
  Это время генерации, не FPS и не итоговый поздний benchmark этапа9.

### Этап 3 — завершён

- tests/test_persistence.py: 23/23, 2.187с; свои validation6/6.
- 10 целевых GUI: 10/10, 9.373с; ещё3 связанных регрессии, 4.666с.
- JSON v1: мир/стороны/очередь/фаза/настройки/RNG/замороженныеviews/камера.
- Atomic temp+fsync+replace; 3 autoslots с sequence, skipcorrupt и continue.
- Writer прогоняет snapshot валидатором loader до замены, лимит64MiB/100k events
  проверяется до записи. Загрузка никогда не исполняет код, действия или доход.
- Исправлен stuckturn: выбывшая currentactor при живыхсторонах отвергается.
- Rules выставляет finished при победе даже без UI; проверен roundtrip.
- Нативные диалоги файлов потребуют ручного выбора; callbacks проверены с path API.

### Контракты текущей параллельной работы (этап4)

- model_checks: orders.py/model.py/rules.py, резервации фиксированного N, rally.
- render_checks: reports.py/panels.py, inspector/forecast/economy/owned/notifications.
- ui_checks: ui.py/rendering.py, интеграция, arrows/layers/multi/groups/bookmarks.
- Сохранения: strategy/CONTRACTS_PERSISTENCE.md. Gameplay не добавляет supply/market.

### Этап 4 — завершён

- Orders26/26: fixedN3/4/7, crossing, частичные отказы, cancel/block, no stolen reserves,
  сохранение midroute/midchunk и продолжение. Обычный hire отправляет только новый1.
- Panels18/18, включая7Tk: realledger/forecasttie/ownonly/permissions/paging/incremental.
- UI/render13/13, 11.015с; прежние12 регрессий, 13.349с.
- 1000 двухшаговых routes:5.094с, max GUIheartbeat gap0.094с, conservation true.
- Visible route pool256near/64overview, aggregate selected>256, clipping.
- Safe manualsave после группы выполненных шагов; loadresumes безincome.
- viewer_id отделён от actor: человеческие деньги/события/база не заменяютсяботом.
- Исправлены lost-source rallycancel, invalidsourceNone и победа приактивномroute:
  старыйтаймернепереписываетfinished и не включаетEndTurn.

### Владельцы файлов (этап5)

- model_checks: ai.py/settings.py, AIPlan/snapshot/RNG/fronts/reserves/profiles.
- render_checks: tests/test_ai.py, независимые фиксированные позиции/инварианты.
- ui_checks: ui.py/rendering.py, controls/show speed/sound/safe planaccept/routequeue.

### Этап 5 — завершён

- AI14/14 независимых + Rules27/27; queue/snapshot6/6, Orders28/28.
- Старые14 modeltests/280combos:14/14,27.1с; теперьsequentialsimulationплана,
  т.к.план можетcapture→recruitнановойсвоейклетке. Немутацияliveиunique цели проверены.
- UI8новыхtargeted:5.040с; winningcursor+settings5:4.132с;4регрессии6.401с.
- Normal/accelerated/fast дают одинаковые commands/world/events/gold/RNG/revision/phase.
- Backendcrowded150:50000work,385yields,3commands,961.59ms.
- Тот жеклассrealGUIplanning150:2.266с,heartbeat max0.094с. Это времяплана,неFPS.
- Rich32экономист240gold:80уникальныхзахватов,21446work; fixed18удалён.
- Исправлен резервнаneutralborder: безопасныйsurplusнеблокируетсяобщимfrontierflag.
- Snapshotread-only/localRNG; acceptтольконатекущейrevision/actor/turn/settings,onecommit.
- Persistentpendingcursorпродолжаетсяпослеroute/load; malformedqueues/frontmemoryreject.

### Владельцы файлов (этап6)

- model_checks:intel.py/model.py/events.py/settings.py/ai.py,knowledge+frozenviews.
- render_checks:rules.py иtests/test_intel_rules.py,Tower/Spy/hooks/TTL.
- ui_checks:ui.py/rendering.py/reports.py/panels.py,allviewerprojections+GUItests.

### Этап 6 — завершён

- Modelprivacy/cache14/14; IntelRules13/13; foundation17/17; persistence23/23; oldmodel14/14.
- PrivacyGUI9/9,5.099с;30report/panel/render/navigation regressions15.115с.
- unknown/explored/visible,terrain/lastowner/towermemory,powerNoneoutsidevision.
- ВсеdisplayповерхностиFactionView,ownviewerHUDeconomyonly;event-timeviewsimmutable.
- Towercost6/radius3,Spy4/3x3/nextrequesterbeginturn для2/3/8+load+deadslot.
- AISAMEview+RNG hiddenenemy900000 неизменные commands/memory/work/RNG.
- Geometryincrementalcounts+observed/projectiondirtyразделены;100view1нетизменений
  данныхintelВСЕХ8сторон,hoverpowerнеперестраиваетgeometry/minibg.
- Modelblindattackневыдаётненаблюдаемыеdefenderarmy/terrain/sourceafter;RawActionResult
  данныеоппонентовнепопадаютвstatus/animations/notifications.
- ИсправленuserclickUX:actualdefaultStart→LMB3selection→LMBpower4gold4/errors[].
  UNKNOWN/AI/gameoverclickобъясняетstatus. ЯрлыкиPrototypeGame—другойпроект.
  ДобавленвнутрипроектаЗапуститьстратегию.cmd(py-3, pauseerror),neiroset.pyсохранён.

### Владельцы файлов (этап7)

- model_checks:model/settings/intel/ai,infantry/startdistrict/generation/ruins/pillagecache.
- render_checks:rules.py/reports.py,oneuserewards/pillageincome/economicreports.
- ui_checks:ui.py/rendering.py/panels.py,setup/infantry/objects/modechoice/GUItests.

### Повторная проверка72 во время этапа7

Аудит обнаружил, что сохранённые fronts/objectives обеспечивали стабильные ID,
но не использовались в оценке кандидатов. Статус72 возвращён в работе.
Modelagent добавляет реальное влияние целей на прогресс/маршруты; независимый
тест сравнит одинаковую позицию/RNG с разной валидной сохранённой целью.
Остальные работы этапа7 продолжаются; это исправление выбранной функции, не новая механика.

### Аудит72 — закрыт реальным результатом

Добавлены реальные strategic-goal progress/site-priority bonuses. Независимый
15/15 AIпрогон4.250с: две разные сохранённые цели на одной позиции/RNG приводят
к разным первым захватам и разным новым владениям; ставшая своей цель удаляется.
Статус72 вновь проверено. Это исправление декларативного поведения, не новая механика.

### Этап 7 — завершён

- Modelwar_generation12/12,7.19с:64/100/150 ×single/district×2..8.
- Infantryединственныйкласс,старыйбойбезбонусов;district4:3+1+1+1,ownedregionsнепересекаются.
- Generator3:ruins.01,seedfixed3rewardtypes/remoteintel;readgen2/resave2безрегенерации,
  NEWpartyвсегда3. ОбщиеНЕЙТРАЛЬНЫЕclearbuffersмогутпересекаться (small8×8сохранён).
- WarRules16/16:costs/partialforecast+reward/annex/pillagefail/oneuse/clock2/3/8/hiddenobjects.
- Ledgerattack40→40/ruingold40→45/pillageloot45→50,adjustments0.
- Pillage5lootONCEPERCELL;remaining3→2→1→0наINCOMINGCURRENTOWNERincome,
  первый3income0,четвёртыйвосстановлен;ownerchange/reloadНЕсбрасываетclaimed/remaining.
- UI4newtests13.240с+5regressions14.374с;freshStartclicks/callbackerrors[]/compile.
- ИсправленlegacyAIpreviewalias:clonedBoardнеперевязываетживыеpillage/ruin/incomecaches.
- PERSIST23/23,AI15/15;72functionalretainedgoalдействительнонаправляетзахват.

### Владельцы файлов (этап8)

- model_checks:statistics.py/records.py/model.py/settings.py/rules.py,stats+scenariohooks.
- render_checks:scenarios.py/tests/test_scenarios.py,3позиции/goals/solutions/failure/restart.
- ui_checks:ui.py/panels.py/rendering.py,statsgraphs/records/privacyhandoff/scenariocontrols.

### Для заключительной проверки90/93

- Полныйcombinedsuiteпослевсехfeatures,largecrowded8factions/objectsamries/saves.
- Проверитьcasting-sideeliminationво времяtemporaryspy;явнаяполитикапроexpired/inactive.
- CheckedphysicalGUIinputs/DPI/otherWMsостаютсяотдельно,нонастоящийTkдоступен.
- Финальныефактическиеbenchmarks+READMEконтрольполноты51строкобязательны.

### Этап 8 — завершён

- Stats17/17:actualcombatloss/tie/ownhistory/oldbaselineNone/recordsatomic/id0/typeguards.
- Scenarios15/15:реальныеRules/Orders/AIрешения,deadline3/4/5OWNturns,можнораньше;
  success2aliveНЕзаменяетmainlastFactionwinner;restart/loadidempotent;main20turnsnoLimit.
- GUI9/9,7.570с:fullprivateSceneClear+handoffto0+0/str0profilesroundtrip,
  Readyнеповторяетincome,oldprivategraph/labels/maps/menuscleared;skipdead/1human.
- ТрипобедыуроковчерезобщиеRules/Orders,midrouteSaveLoad/failure/restart/mainDefault100FogTrueRuins.01.
- OwnGraphactualLoss/legacyUnknown;36realcompletedrecords30/6paging+categories;
  normal/fastlogicalStatsFrame/loss/income/troopsEqual(exceptsessionid/recordedI/Ometa).
- FreshmainStartclickselect/hire+Statswindow,callbackerrors[];compileall.
- Профиликамерыpresentationтеперьtypedlistentries,неintdictkeysJSON/strcoercion;
  nested10**400cameraотвергаетсяДОустановкиstate.
- TestRecordsвременные:нетподставныхтестовыхрекордоввживомпроекте.

### Владельцы файлов (этап9)

- model_checks:backendfinalfixes/headlesssuite/benchmark_green.py/BENCHMARKS.*.
- render_checks:tests/test_integrated_green.py/INTEGRATION_AUDIT.md, независимый51audit.
- ui_checks:fullGUIprelim+ownfixes/densewindow/visualsnapshot, затемOFFICIALfinalcombined
  ТОЛЬКОпослестабилизацииbackend+integrationпоотмашкеprimary.
- HeavybenchmarkпослеGUIprelimдляизолированныхреальныхзамеров.

### Этап9 — промежуточный фактический прогон

- Полныйheadlessdiscover:343total,252pass,91GUIskip,44.922с.
- GUIpreliminary4modules:115total,112pass,3fail,152.849с. ЭтоНЕфинальнаяпобеда.
- Найденыреальныеblockingautosave1.344s/.593s:singleworkerserializes/writes
  frozenboundaryState;UI/datachangespaused,камера/WM/hoverread-onlyresponsive.
- Isolatedповтор3failGREEN;actualAI+autosavesmaxheartbeat0.297s,rich150plan1.578s,
  work50000,maxheartbeat0.094s. Hovercacheбольшенеcallscount_cells.
- AsyncI/O4новыхtestsgreen:consistentbytes/noTk/stalegeneration/erroroldslot.
- Integrated11/11,0.247с:общийcheckpointвсехfeaturesidenticalпослеload/resume.
- Найденипоправленdeadcasterspy:eliminationснимаетвременныйобзор,
  памятьexplored/powerNoneостаётся;reload+4skipturnsподтверждены.
- INTEGRATION_AUDIT.md:51ID/111существующихASTmethodrefs,93pendingmeasurements.
- HeavybenchmarkразрешёнПОСЛЕзавершенияGUIprelim,официальныйfullcombinedещёвпереди.

### Этап9 — новаяинформация,93ещёНЕпройден

- Backendisolated3sizesofficialbeforeIOcodecfix:genmedians29.344/98.818/225.455ms;
  fullAI2751.503/2129.595/1627.579ms,all50000work,commands125/68/49.
- save1958.633/3369.247/7373.548ms,load1699.194/2986.793/5934.396ms;
  MiB7.78/13.13/26.36,allpersistentfields+RNG+events roundtrip/conservationTRUE.
  Это ДОследующегоизмененияserializer,save/loadнадоперемерить.
- Исправленещёодинреальный67bug:neutral-onlyA3/B1reserveтуда-обратно;
  AI-onlydonorguard3наfrontсогласовансrecruitdesired3,4turntestpass;Rulemin1НЕменялся.
- ActualWindowsPrintWindowONLYownHwnd/PID:artifacts/game_window_review.png,
  environment.json:Win11build22631,Python3.12.10,Tk8.6.15,1680x1050,96DPI,
  client1280x820,585Canvasitems/176visibletiles,callbacks0,ownedwindowclosed.
- ActualworstGUI150×8/180000pastcells/27636967bytes:worker6.920s,
  maxheartbeat6.383sFAIL. БылнайденCJSON/GCblockingнесмотрянаthread.
- Сохранёнbackendprofile:pack4s/decode2.2s/Cjson0.798sGIL+GC2.197s.
- НовыйpurePython64KiBchunks+OSyield+GCguard:backendsave12.768s,max81.53msPASS,
  ноACTUALTk12.578s,max3.465sFAIL(artifacts/gui_late_autosave.json).
- СейчасразрешёнТОЛЬКОcleanUI diagnosticgc.callbacks+thread+render/poll/begin/plan;
  modelнепишетencoderдоотчёта,renderтолькоревью/малыеtestsпослеразрешения.
- run_green_tests.pydiscoveryисправлен2TestLoader:374/374UNIQUE,duplicates[].
- README_GREEN_DRAFT.mdпроверен;нефинальный,README.mdпокаold;послеPASSзаменить.

### Этап9 — критическийблокерзакрыт,ожидаетсяофициальныйфинал

- Main-threadTcl/GILconvoy:176tiles×6bridgecalls→3.756sfirst_render/0.5snext.
  GCвпоследнейдиагностикенепричина(1.7ms):эточастыеNativeTkGILhandoffs.
- FixedconstantTclapplyсimmutableTupleWordsбатчитсозданиеID/coords/config/hide/raise.
  Никакойсклейкиисполняемогоusertext;прежниеids/видимаяобласть/pool/правиласохранены.
- ONEactual1508PASS:12.963sautosave,maxgap0.190308s,325heartbeats/81camera/hoversteps;
  Source/RNG/bookmarks/conservation/geometryunchanged,errors0,afterclose0pending.
- artifacts/gui_late_autosave_diagnostic.json — последнийPASS;ранниеfailартефакты
  оставленыдляаудита,ихНЕиспользоватькакcurrentresults.
- Backendsmallfinals:stream7/7(cache/UTF8cap/ByteExact/semanticreader/GCrestore),
  slotcache4/4(corruption/failure/cap),detachedsnapshot3/3.
- ColdslotcacheотпускаетвалидированныеoldLoadedStatesдоnewencode;sequenceprefix
  исключаетparse/reencode,ноfullreader/fallbackсохранены.
- FINALbenchrefreshизолированновпроцессе,старые7.374s цифрыпосленовогокодекаустарели.

## Окончательный результат этапа9

- OFFICIAL2: python run_green_tests.py --gui -v,374/374,0FAIL/ERROR/SKIP,196.480с.
  artifacts/FINAL_TESTS.log. Attempt1(371/374) сохранён отдельно.
- Три оставшихся ошибки Attempt1 были гонками scriptedtestfixtures после async I/O:
  сравнивался livebotgold4 вместо SAVED7; естественный AI успевал до testinjection.
  Исправлены только fixtures: first-resume savedgold/RNG/events и controlled
  sharedendturn/cancelplannedbeforeTkloop. Ни пороги, ни правила не менялись.
- Finalfullmetrics: AI+autosaves0.063s gap;150plan1.672s/50000work/0.110s gap;
  1000routes4.984s/0.094s gap;pool<=1408cells/4231items.
- Isolatedbackend: genmedians29.344/98.818/225.455ms(retainedunchangedgenerator);
  fullAI2849.771/2242.256/1650.829ms;
  save3501.753/6043.708/12147.188ms;load1703.025/2835.365/5896.434ms;
  MiB7.78/13.13/26.36;allfield/RNG/eventroundtrip+conservationtrue.
- Warm150auto:3валидныхслота→4-й12.212313s,0fullrereadsunchangedslots,seq4exact.
- CriticalactualTk1508:27.64MB,12.963sworker,190.308msmaxgap,325samples81camsteps,
  state/RNG/geometrysame,errors0,shutdown0;main-threadTclbatchсбезопаснымиlistwords.
- Manualнеподмененыавтоматикой:physicalwheel/MMB/touchpad,DPI125–200%,
  несколько мониторов, нативныеfiledialogs/системныйзвук, Linux/macOS/прочиеWM.
- Лимиты JSON64MiB/100000events и synchronousmanualSave/Load отмечены в README.
- Код после официального прогона не менялся; финализировались только документы.

### Сохранность существовавшей пользовательской партии

Текущим loader выполнена только read-only проверка3существовавшихGEN2autoslots:
3/3успешно. Не вызывались actions/advance/save/RNGsampling/GUI;файлы не изменены,
не перемещены и не удалены. Новые функции доступны после перезапуска окна;
«Продолжить» загружает прежний сериализованный мир без регенерации.

## Публикационная проверка 19.12.2026

Подготовлен Git в корне проекта игры, ветка main; история до инициализации
отсутствовала. Существовавшие игровые файлы и сохранения не удалялись.
Добавлены .gitignore и .gitattributes; необходимые JSON и оригинальный .bak
для теста сохраняются, локальные saves/venv/cache/env/credentials исключаются.
Прежняя отметка374/374 выше относится к завершению разработки18.12.2026.

Свежий полный запуск перед публикацией:374теста,372прошли,2сбоя ожидания
завершенияИИ(8с/4с для150×150),0ошибок/пропусков,261.610с.
Один изолированный повтор этих двух:2/2прошли,19.250с,heartbeat max0.109с.
Код игры и пороги не менялись; устранена только лишняя пустая строкаEOF с
проверкой неизменности AST. Нестабильность времени ожидания отмечена явно,
результат372/374не выдаётся за новый полностью успешный запуск.

Логи и отчёт:artifacts/PUBLISH_TESTS_2026-12-19.log,
artifacts/PUBLISH_ISOLATED_2026-12-19.log,
artifacts/PUBLISH_VALIDATION_2026-12-19.json.
README уточнён; прежние отчёты/измерения сохранены и отделены от актуального запуска.
