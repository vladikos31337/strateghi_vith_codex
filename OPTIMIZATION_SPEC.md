# OPTIMIZATION — спецификация текущего этапа

Задача пользователя: полноценная оптимизация существующего Python/Tkinter проекта
с измерениями до/после, проверкой поведения, документацией, commit и push.
Папка C:/Users/vlad/Desktop/Войно tkinter; remote vladikos31337/strateghi_vith_codex.
Начальная рабочая копия clean, main/a6954e5bd1fd8aaacbdb075a79b7427006df57cd;
fetch подтвердил отсутствие более свежих remote-коммитов. Ничего не откатывать.
Root — оркестратор/Git/документы, работа всегда через существующих субагентов.
Рутинные решения автономно; вопросов о повторном разрешении не задавать.

## Неизменные условия

Сохранить GREEN/YELLOW, карты64/100/150, до8 сторон, все классы/XP/shots/charge,
разведку и честность, supply/upkeep/buildings/ruins/pillage, fixed-N+groups+rally+
permanent snapshot-dispatch, saves/compat/menu/hotseat/полный экран/камеру/мини.
Никаких общих AP/лимитов обычных приказов/ходов. Не менять баланс и формулы боя.
НЕ снижать ai_work_budget/attention/fronts/donors/доступные действия/объём поиска/
необходимые перепланирования. Число50000 само по себе не доказательство:
логический work одинаков при cache cold/warm, порциях, pause/reject/replan/load.
Кандидаты/равные пути/оценки/случайные вызовы и RNG/решения сохраняются.
Попадание в кэш не должно позволять бесплатно рассмотреть больше возможностей.
Время лишь для возврата Tk, не для окончания логических решений.
Нет скрытой информации через общий кэш. Worker не меняет живую модель/Tk.

## Последовательность

1. CURRENT baseline/reconstruction до изменений алгоритмов.
2. Раздельные профили cProfile/pstats/perf_counter/tracemalloc/RSS.
3. AI: устранить доказанные повторения/копирования/неверные broad invalidations.
4. Все GUI save/load entrypoints отзывчивые, согласованное отделение снимка.
5. Routes/supply/economy: существующие индексы/кэши, локальные обновления.
6. Rendering: только доказанные raster/mini/PPM/PhotoImage/lines/motion расходы.
7. Memory/lifecycle/caches/futures/oldstates/callbacks, без потери истории.
8. BEFORE/AFTER + регрессии + полный CURRENT functional/realTk run.
9. OPTIMIZATION_REPORT.md/README/machine artifacts/progress.
10. Содержательные commits, fetch/reconcile history, push безforce, verifySHA.
После каждого существенного изменения запуск остаётся рабочим.

## Четыре обязательных исходных сценария

A. РЕАЛЬНЫЙ поздний64×64/seed202 checkpoint перед slow global39/round20,
actor1/economist OWN20. Reference f690 report: first65.820598s/action65.833/
whole65.937314s. Полное восстановление исходных case.settings/factions/RNG,
38 предыдущих production ownturns; каждая non-timing row/fingerprint exact,
затем checkpoint+roundtrip и39–40 final physical/RNG hashproof. Одного seed202
вrunnerнедостаточно: исходнаяротацияordinal1 даётeconomist/defender.
B. AUTHORED CURRENT150×8/full_memory, seed 'yellow-rich-io-v1', уже существующие
mixed armies/buildings/forts/XP/spent readiness/supply/network/intel. ЭтоQA,
неразыграннаяcampaign. User saves никогда не читать для benchmark.
C. Existing1000routes: A2001/B1/C1,1000 exact packetsN1 поA→B→C,
итог1001/1/1001. Отдельноconstruction/reservations иexecution/GUI.
D. Реальная обычная ранняя/current партия; не ухудшить простой случай.

Исторические YELLOW65.821/15.328/16.062/.234/8.953/.719/1000routes8.328
— ориентиры, НЕCURRENT baseline. GREEN-тайминги не подменяют YELLOW.

## Измерения

Фиксировать sourceSHA/manifest/OS/Python/TclTk/CPU/RAM/window/seed/settings/
faction count/position/RNG/animations. Одинаковые позиции/действия/режимы до/после.
Время setup/observer/report/filechooser отдельно. Profiler overhead отдельно
от итогового perf. Несколько повторов, median/min-max; cold vswarm отдельно.
Heartbeat p95 достаточно длинной серии, count/max/p95/duration;3loadopsне
объявлятьнадёжнымp95. RSS/PrivateBytes/Tk images != Python tracemalloc.
Отдельно turnprep/view/snapshot/signature/firstplan/firstACTUALaction/wholeturn/
routes; savesnapshot/blockedgameplay/validate/serialize/write; read/parse/verify/
candidate/install/firstdraw. UI responsiveness и operationtime разные.

## AI зависимости/цели

Профиль ai/ai_yellow/ai_turn/armies/rules/intel/economy. Уже есть кэши:
не добавлять второй механизм вслепую. Проверить guard/attainable и len(global
intel_deltas) epoch: удалённая клетка не должна инвалидировать всё.
Корректные зависимости: viewer/knowledge/owner/passability/armytype-count/XP/
readiness/reservations/buildings/supply/rules. Номерturnнедостаточен.
Reuseimmutable/cached distance/goals/donors/mixedforecasts/compactformations,
localupdateпослеactions. Сохранить finitebudget/sharedledger иактивность:
expansion/newlawfulintel/concentration/profitableattack.

## GUI I/O и сохранения

Проверить CtrlS/O, менюигры/mainmenu/pause/autosave/Continue/loadcatalog.
Чистые syncfunctions остаются допустимы только вне GUI handlers.
На safe boundary получить ОТДЕЛЁННОЕ состояние нужной revision, передатьworker,
разрешить live mutations ПОСЛЕ отделения, reportsuccessтолькопосле фактической
atomicwrite. НЕсниматьfreezeеслиworkerчитаетживуюstate. Snapshotcopyне должен
заменить15sserializeна15scopy. Измерить copy/blockedperiod отдельно.
Сохранить world/cohorts/IDs/RNG/intel/events/queue/reserves/XP/specials/workbudget.
Сократить serialize→decodeFullGameState→encode повторную reconstruction при
ТОЙЖЕ строгости валидации. Неудалятьвалидаторы/formatcapsрадицифр.
Lightcatalogmetadata/cache неfullrestoreallbigfiles; выбранныйcandidateFULLvalidate.
AutoContinue skipscorruptnewest, безповторныхполныхзагрузок.
Boundedsavequeue/manualrequestsнепотерять, serialwrite/pathversions/generationguards.
Oldworkerнеперезаписываетnewer/невозобновляетnewparty/неcloseчужойstatus/
неcallbackdestroyedwidgets. Atomicreplace/errorpreservepreviousfile.
Pause-saveнеждётостановленнуюочередь. Loadcandidateвнеlive, install/drawmainTk.
Format/compressionтолькопоизмерениям; version+migrations+alloldreads/capsеслименять.

## Routes/render/memory

Не терять exactN/type/XP/flags/UIDreservations/execution order/min1; arrivalsне
пересылаютсяagain вsamephase. Existingindicesincremental, archivedordershistory
сохранить, boundedcaches/deterministicsharedBFS еслиподходит. Hoverнеfullstats.
Raster/mini/cache onlychangeddata, camera geometry/content/selection/layer/viewer
отдельно, coalescingнепотеряетrealclicks/order. Fog/viewer caches безprivacyleaks.
Memorystartup/rich/planning/save/load/repeatednew-load, retentionстарыхstates/
snapshots/windows/PhotoImages/callbacks/donefutures/index/caches. Пределыформата,
события/intel/history неурезать. GCтолькоеслиprofileдокажетпричину.

## Приёмка/регрессии

Цели НЕрезультатызаранее: убратьmanualTkfull-durationblock; loadmaxgap<=.5;
стремитьсяp95<=.1 надлиннойфон/navсерии; ускоритьAIwhole+firstactionвразы
натомжеcheckpoint; снизитьsave/loadtime/gameplayfreeze; boundedmemory/noearlyregress.
Еслинедостигнуто—число+источникзатрат, неповышатьthreshold/неskiptests.
Comparecommands/fullstate/RNG/gold/readiness/queues/stopreason/work coldwarm,
speeds; midAIphase save/load remainderbudget; hiddendata invariance;
crossroutes/supplychanges/hotseat/mainmenu/oldworkers/newparty/callbacks/retention.
Во времяработысвязанныепроверки; финалfullfunctionalrealTkеслиavailable.
Physicalmouse/touchpad/DPI/multimonitors/audio/otherOS отдельно ручные.

## Отчёт и публикация

OPTIMIZATION_REPORT.md: initial/finalSHA,environment,scenario+commands,profiles,
changes,BEFORE/AFTERtable,firstACTION+wholeAI,snapshot/write/load/gameplayfreeze/
Tk max+p95+N,memory,tests,limits. Сохранитьmachine artifacts, старыенепереписывать.
READMEактуальный. Gitисторию/чужиеизменениясохранить; no saves/secrets/env/cache/
tempincommit. RootединственныйGitowner. Pushбезforce+remoteSHAproof.
