# Задание от 18.12.2026: ровно 51 зелёный пункт

Это задание на реализацию и проверку, не проектирование. Проходить этапы 1–9
последовательно, после каждого обновлять GREEN_PROGRESS.md и продолжать.
Код текущего проекта актуален. Tkinter, python neiroset.py, камера и результаты
предыдущего задания сохраняются. Нельзя откатывать чужие изменения/начинать заново.
Основной поток — оркестратор, работа через субагентов. Без вопросов пользователю.

## Границы

Основной режим — длительное завоевание, победа последней оставшейся стороны.
НЕТ лимита приказов, очков действий, обязательных победных очков, таймера партии.
Capture=3, recruit=2, минимальный гарнизон1, строгая победа atk>def;
при равенстве защитник остаётся минимум1. Базовые правила сохранять.
Не добавлять отложенные: снабжение, содержание армий, рынки/торговлю, леса,
города, столичную экономику/поражение, форты, казармы, кавалерию/артиллерию,
кампанию/редактор, реплеи. Единственная новая постройка — сторожевая башня.
Фиктивные отсутствующие системы в интерфейсе скрывать.
Исправления повторных захватов ИИ, палитры сторон/рельефа и старых таймеров обязательны.

## Этап 1 — основа

- 86: модули модели, правил, ИИ, интерфейса, настроек без лишней абстракции;
  модель/правила работают без GUI; привычный запуск сохраняется.
- 87: общие validate/apply capture,recruit,move,attack,build_tower для UI/ИИ/прогноза.
  Содержательные проверки tie,потерь,расходов,гарнизона.
- 91: валидируемые централизованные настройки цен/доходов/размеров/плотностей,
  новых параметров и ИИ. Состояние фиксирует настройки и версию правил.
- 92: журнал attack,capture,recruit,move,reward,build,turn; состояние отдельно
  от анимации, один apply — один результат. Представления события для каждой
  стороны фиксируются по сведениям В МОМЕНТ события, без позднейших утечек.
- 76: 2–8 фракций, arbitrary IDs, контроллер human/bot, отдельные деньги,
  очередь ходов, пропуск выбывших, последняя живая побеждает, round и turn отдельно;
  проверить выбывание посреди раунда. Палитры сторон/рельефа разделены.
- 95: GREEN_PROGRESS содержит все 51 ID, этап/статус/файлы/фактическую проверку;
  статусы не начато/в работе/реализовано/проверено/заблокировано. Техисправления отдельно.

## Этап 2 — мир и навигация

- 01: 64/100/150(default100), небольшая тестовая карта, size в модели и сохранении.
- 02: maximize/resizable/F11/Esc с WM fallback, панели и конец хода доступны.
- 08: общие screen/world transforms в clicks,hints,animations,minimap; world effects.
- 03: WASD/arrows,MMB drag,Space+LMB drag; RMB transfer; нет случайных действий;
  границы мира, защита диалогов/полей.
- 04: cursor-anchor wheel zoom, bounds,scaled fonts/outlines,resize viewport.
- 06: visible+margin,пул items,hover local,coalescing.
- 07: обзорный image/cache без десятков тысяч Canvas details; скрывать мелочь.
- 05: миникарта+viewport+click,world-only background revision; позже fog-aware.
- 09: area*density mountains/mines,clear starts,достаточные/сопоставимые ресурсы 2–8.
- 10: reachability starts/important objects,bounded generation+repair.
- 11: input/copy seed, отдельные RNG генерации и ИИ, versions/settings сохранены,
  identical seed+settings+generator_version => identical map.

## Этап 3 — сохранения

- 22: versioned JSON/structured no code execution: world/factions/controllers/armies/
  gold/phase/round/settings/RNG/camera/intel, позже groups/orders/rallies/towers/ruins/
  pillage/stats. Явно reject incompatible versions. Safe action boundaries,
  queued save request during AI/routes shown. No callbacks serialized.
  Load cancels old timers, no double income/rewards.
- 23: несколько rotated autosaves after completed turns; temp+atomic replace,
  failure preserves old file, continue option, handle corruption.

## Этап 4 — владения и приказы

- 58: реальный economic breakdown income/expenses/next income; later pillage loss,
  суммы сходятся с rules; чужая скрытая экономика не раскрывается.
- 26: inspector permitted owner/terrain/power/income/tower/actions;
  recruit/orders/tower controls with unavailable reasons.
- 37: before confirmation show attacker/amount/outcome/remnants via same battle function;
  no exact hidden defender prediction.
- 38: one/part/all transfer,source remainder,min1,conservation.
- 27: world arrows route/source/attack target,zoom/visibility,clear afteraction.
- 39: long route BFS ownterritory,old unlimited moves, FIXED N each step.
  A8 B4 C2 send5 A→B→C => A3 B4 C7. Block/stop retains troops at last reached cell.
- 40: multi-select/saved groups,validate each action,partial failures;
  simultaneous crossing routes reserve/coordinate troops, no double-send or creation.
- 41: rally for ordinary recruitment,valid own route,change/cancel,
  blocked retains troops+notification; no new barracks.
- 12: bookmarks base=original start,selected army,userpos,previousview; persisted.
- 30: notifications attacks/lost mine/enemy spotted/order done or blocked;
  click only authorized event location, no foreign secrets.
- 31: owner/resources/routes/known threats layers,only real systems, no supply.
- 32: sortable own territories/mines/armies/buildings overview+camera,
  model-consistent stats,hover no full recount.

## Этап 5 — ИИ

- 67: sensible frontier goals/budget instead of fixed18loops; no repeatedcapture;
  finite deterministic planning work and termination,GUI yields or snapshot worker,
  results accepted only current generation/revision; no reserve pingpong.
- 66: reserve concentration/reinforcement/important defense/captured positions;
  shared rules/routes.
- 68: novice random legal decisions,termination/noactions.
- 69: tactician mines/borders/favorable attacks/reserves, fixed-position tests.
- 72: persistent several fronts/offense objectives/reserve sites,refresh significant changes.
- 71: independent difficulty and personality aggressor/economist/defender,
  existing mines/development/garrisons, no markets/forts.
- 35: normal/accelerated/fast display,soundtoggle,offcamera collapsed events;
  animations no RNG/nonblocking,display speed does not alter game state.

## Этап 6 — разведка

- 74: unknown/explored/visible,terrain memory,current hidden armies not exposed;
  configurable shown base radius,EVERY UI surface/minimap/forecast/enemy stats respects it.
- 73: AI plans ONLY faction view+memory,full model only validates/applies;
  hidden enemy power change alone cannot change decision for sameview+RNG.
  Event views frozen at event-time, later discovery doesn't expose old secrets.
- 61: tower on valid ownedcell,configprice,vision radius(default3),show radius;
  build/loss/capture update visibility,no repeatcharge.
- 75: paid temporary spy4gold,3×3,expires BEGIN next turn of requester,
  area/price/expiry displayed,persisted,test with multiple factions.

## Этап 7 — война

- 42: infantry explicit model/UI/recruit/battle/saves/AI,old base rules, no new bonuses.
- 20: choose singlecell or small district starts,config spacing,
  no overlaps,equivalent resourceaccess,connected2–8.
- 16: ruins density,ONE firstcapture reward gold/reinforcement/intel,
  fixed reward/used persisted,no reload/recapture duplication.
- 57: choose annex or pillage BEFORE successful enemy attack (no mandatory popup aftereach).
  Default5loot+3turns noincome; unambiguous turnclock across ownerchange,
  no repeatedloot/expiryreset exploit onrecapture/reload.
  Integrate economy/AI/inspector/events/gen/saves.

## Этап 8 — итоги/hotseat/учебные

- 33: perturn own territory,income,troops,losses history+graphs+endresults;
  records separated size/mode/factions/difficulty; no hidden enemy stats live.
- 80: twohuman hotseat,compatible bots; privacy curtain onhandoff;
  clear previous selection,hints,mini,forecast,events before nextview.
- 84: prepared3–5turn scenarios save mine/reinforce/break pass;
  goal/win/fail/restart,existing systems only,no supply/campaign/editor.

## Этап 9 — проверка

- 90: meaningful tests ongoing+integrated: forecast vscombat tie,cost/income/reload,
  partial/fixedN/crossgroups/block/cancel/conservation,starts/connectivity/
  elimination/queue,ruins/pillage ownership+reload,vision/spy/towers/honestAI/
  no UI/history leaks,hotseat/new/reset duringAI,save-load ALL features.
- 93:64/100/150 and crowded late positions withmany factions/units/objects;
  measured generation/AI/save/load; camera/zoom/mini/fullscreen/items;
  record real environment/numbers,no unmeasured FPS promises.

## Завершение

Все51 verified фактическим поведением, не наличием кнопок. При настоящемблокере
continue independent tasks and mark exact state/ID/nextstep. После compaction
читать GREEN_PROGRESS и текущийкод. Итог: launch,controls,IDs,tests,metrics,
specific limitations и ручные GUI checks. Непроверенное не объявлять готовым.
