# OPTIMIZATION_PROGRESS — итог

Проверенный игровой код:77f1f2e81510bd269dfcbb113107e9ac87f9f4d3.
Все10этапов реализации/замеров выполнены;627/627actualTk PASS447.187s.
Исходникa6954e5; правила/баланс/50kпоиск/размеры/8сторон сохранены.
SourceпослеFULL4не менялся. Финальные JSON/README/OPTIMIZATION_REPORT завершены.
Публикация:main, обычныйpushбезforce, SHAremoteпроверяетсяrootпередfinalanswer.

| Этап | Итог |
| --- | --- |
|1 baseline A/B/C/D|точныеcheckpoints+симметричныеповторы выполнены |
|2 profile|cleanOLD/FINALmainthreadcProfile+JSONgraphs;безпрофилераtimeотдельно |
|3 AI|67.926→31.160cold/67.872→31.027warm;16exact/55commands50k/remaining0 |
|4 GUI I/O|save16.9–18.4→10.3–10.5;load11.5–12→6.5–6.8;revisedmax.303 |
|5 routes|1000orders9.39→5.21;104related;state/RNG/events/orderexact |
|6 raster|world10 1.756→.666;41related;Nav4×600all11checks |
|7 memory|before/after150actualIOlife3+3weak0;baremenu0worlds;64Pythontracepairedplateau |
|8 finalproof|627fullPASS;AI16+I/O12writers/6revisedloads+GUIA1/3+D18exact |
|9 docs|полныйотчёт/README/rawFAILs/исправляющиеквитанции сохранены |
|10 commits/push|содержательныекоммиты;последняяпубликационнаяпроверкауroot |

Оставшиесялимиты:AI≈31s,loadOPp95.14–.16>.1,GUI-Ap95.108–.110>.1,
warmAI RSSвыше;необещать3×/FPS/общееRAMснижение.
Manual:физическаямышь/тачпад/русскаяклавиатура/звук/nativeдиалоги/DPI/несколькомониторов/другиеОС.
ТрипервоначальныхuserSaveфайланеизменены(USER_SAVES_INTEGRITY.json).

Ниже — историческийжурналходаработы;временныеpending/RUNстрокиотносятсяктойдате,
не заменяют итоговуютаблицу и отчёт.

## История разработки

# OPTIMIZATION_PROGRESS

Исходный SHA: a6954e5bd1fd8aaacbdb075a79b7427006df57cd. На старте main/origin/main
совпадали и рабочая копия была чистой; AGENTS.md в проекте/родителях не обнаружен.
ТЗ: OPTIMIZATION_SPEC.md. Предыдущие GREEN/YELLOW документы/артефактыисторические,
необъявляютCURRENT optimization baseline. ПользовательзапретилурезатьAIwork/
возможности/баланс и проситфактическийкод+push. Вопросынерутинныенезадавать.

Текущий этап: 9–10, итоговый отчёт / коммиты и публикация. Все игровые изменения и проверки завершены.
Итоговый код77f1f2e81510bd269dfcbb113107e9ac87f9f4d3; полный627PASS447.187s.
Следующие обязательные шаги: насыщенный smoke I/O 150×8, legacy realTk regression,
after-A profile/compact memo, routes/render, lifecycle/memory, финальные повторы,
полный функциональный прогон, документы и подтверждённый push. Работа не завершена.
Baselineexport .local/optimization_baseline_a6954e5 (Gitarchive/marker/28py),
projectpathsвzipпроверены; oldarchives/UserSavesсохранены. PrivateSavehashreceipt
.local/optimization/user_save_hashes.json хранитSHA3исходныхsaves, неGit.

| Этап | Состояние | Результат / следующий шаг |
| --- | --- | --- |
|1 baseline A/B/C/D|проверен|Aexactcheckpoint;B18;C6;D3,конечные пары выполнены |
|2 profile|проверен|ЧистыеOLD/FINALпрофили+portablegraphs;codec+RSS+Pythontraceотдельно |
|3 AIopt|проверен|Finalcold67.926→31.160/warm67.872→31.027;16exact/55commands50k |
|4 GUIIOopt|проверен|Savecold16.897→10.500;load11.453→6.777;allrevisedloadmax<=.304 |
|5 routes/econ|проверен|104relatedPASS;C6matchesallstate,9.39→5.21–5.26s,p95~.09;commit32e9f06 |
|6 rendering|проверен|41relatedPASS;World10 1.756→.666s/exacthash;Nav4modes×600 all11PASS |
|7 memory/lifecycle|проверен|Old/new150life3each naturalweak0;baremenu0worlds;Pythontrace64paired3cyclesplateau |
|8 afterproof/tests|проверен|627/627PASS447.187;AI16exact,IO12save+6revisedload,GUIA/D/trace завершены |
|9 docs|в работе|Реальные baseline/первые AFTER в отчёте; финальные ограничения обновить |
|10 commits/push|в работе|Код054d6378ce3777e79a438c0c22564b9c3f9592a1; push ещё не выполнен; root Git owner |

## Текущие владельцы и CPU (22 декабря)

Root — оркестрация, review, документы, Git/push. Первые агенты model_checks /
ui_checks / render_checks завершились при перерыве, новые имена:

- opt_ai: AI/armies, private compact memo и legacy test_neiroset_gui.py migration.
- opt_io: новые io-модули, UI/main_menu, меню/новые GUI tests, I/O benchmark.
- opt_routes: persistence backend и его tests; далее orders/render/nav/memory.

Тяжёлые измерения CPU/GUI строго последовательны. ALLCORE SOURCEFREEZE получен;
I/O-коммит324ef24, routes-коммит32e9f06. 105 Python файлов скомпилированы,
CRLF→LF нормализованы14 (CMD не менялся). Сейчас CPU ROOT FULL functional
`python run_green_tests.py --gui -v`, exec20157, Attempt3, завершён exit0; raw/json
`artifacts/optimization/FULL_TESTS_ATTEMPT3.*`. Нельзя запускать второй heavy.
После полногоPASS — финальный code commit/Git archive с точнымSHA, конечные
AI pairs / IO N18 / remaining memory/startup / actualTkA / D after поочередно.

## FINAL immutable source / текущая очередь

Full625PASS sourceblobs побайтово совпали с индексом Git. Игровой код зафиксирован
`054d6378ce3777e79a438c0c22564b9c3f9592a1`; неизменяемый Git export
`.local/optimization_final_054d6378ce37`, проверен против FULL3 hashes,
публичный receipt `artifacts/optimization/FINAL_TESTED_EXPORT.json`.
Не вносить новые source changes. Текущая очередь heavyCPU строго последовательно:

1. opt_ai, exec32048: FINAL_AI pairs16turns (12eligible), OLD/FINAL3coldpairs,
   initial+3warm/source,2cleanuniqueprofiles без OSmemorypoll. OutputA_FINAL_PAIRS.
2. opt_io: FINAL150N18 (3cold+3warm/manual/auto/load), затем2barestartupprocesses.
3. opt_routes: OLDfastTkA1/FINALfast3, Dafter3×6turns, optionalfinitePytrace64×8
   old/current3cycles (150RSS actualIOlife уже3old+3after).
4. root: реальные summary/README/report, userSavehashcheck, commitdocs,
   fetch/reconcile еслинужно, push безforce, SHAremoteverification+cleanstatus.

GitHub fetch/auth status22декабря успешны; origin/main=a695 ancestor, локально
новые коммиты. Непосредственно передpush выполнитьещёfetch/remotecheck.

## Полные прогоны — точное состояние

- Attempt1:625 tests /472.486s,5failures в4GUIcases,0errors/skips,
  source unchanged. Причины: immediate accepted-vs-written assumptions и close
  before accepted writes drain. Тесты исправлены только ожиданиями завершения,
  все игровые/keyboard/XP/route assertions и старые8s bounds сохранены.
  Четыре GUI-модуля затем24/24PASS26.985s, raw RETEST1 сохранён.
- Attempt2:625 /449.665s,1FAIL (planning serial241notgreater241),0errors/skips,
  code source unchanged. Ранее тот же тест проходил: ожидание4/40ms не
  гарантировало выполнение следующего Tk callback на Windows.
- Единственный тест усилен: настоящий owned Tcl callback на известном yield,
  snapshot+spent>0, revision discard/noRNGcommit/noRefund/stale-timer assertions.
  Никаких новых таймаутов/сокращений AIwork.5/5 actualTk repeatsPASS6.841s.
- Attempt3 завершён:625/625PASS447.253s (driver448.033),0errors/skips,
  source unchanged. Игровые исходники не менялись
  между тремя полными запусками; изменились только корректные async/scheduler tests.
Backend encoder заморожен, его batch128 codec: median2.912s, max Tk.044s,
samewire; whole-C .907s не выбран, поскольку max Tk.914s FAIL.

## Краткое состояние 22 декабря, около 19:09

- Backend final: 52/52 PASS; batch128 encoder median2.912s, range2.912–2.945,
  max Tk.044s, wire bytes/hash неизменны. Source заморожен для whole I/O AFTER.
- UI: 16 actualTk tests PASS и 12/12 entrypoint64×2 warm smoke PASS, callback0;
  maxgap по путям .075–.190, whole operations .13–1.39s. Это SMALL, не150.
- opt_io до большого smoke добавляет приватность нового auxstatus и независимость
  snapshot XP/readiness/budget. Не запускать повторно baseline.
- Legacy test_neiroset_gui.py: opt_ai подготовил migration, все84 имени/порядок
  и прежние timeout/threshold сохранены; runtime всего файла ещё не выполнен.
- Нужен отдельный AI v1 cProfile, чтобы проверить дальнейший compact memo,
  пока I/O готовит smoke. Оптимизация compact пока PRIVATE, production не менялась.

## Насыщенный I/O AFTER single v1 завершён

`artifacts/optimization/io_representative_AFTER150_single_v1.json`, exec22954,
exit0, все три пути функционально точны, callback/shutdown0. Это по одному
cold-запуску, не финальная серия медиан.

| Операция | Время | Max Tk gap | Блокировка игровых изменений |
| --- | ---: | ---: | ---: |
| manual |14.465s|.204s|capture5.121s |
| auto |14.170s|.233s|capture4.995s |
| load |7.505s|.268s|пауза/transactional install |

Порог maxgap .5 пройден, но ускорение полного сохранения пока небольшое:
не объявлять «save в несколько раз быстрее». На manual capture5.121,
workerfinalize.372, preflight2.827, encode3.123, pack/other2.773, serialize8.724,
atomic.181. Tk163frame/GCgen2max.166. Нужна оптимизация реального capture throughput,
а не снятие барьера с живой модели. Private fastcapture reuse только неизменяемых
двух-int coord keys и новые record/objects dictionaries подготовлен opt_io.

Расширенное доказательство использует настоящее cooperativecapture и writer:
после отделения законный наём, source RNG и QA XP/shot/charge менялись, а snapshot
и записанное состояние оставались точны. Исходная фикстура не изменена.
Privacy4actualTk tests тоже PASS: новый auxstatus не раскрывает чужой filename/error.

CPU возвращён и A_after_profile_v1 запущен opt_ai в95517. По профилю решается
активация private compact memo. Full N18 I/O AFTER пока HOLD до capture/pack
улучшений; не переписывать существующие raw single/FAIL baseline результаты.
Modelhelper tools/optimization_replay.py ГО, .local checkpoints NEVERGit.
UI tools/optimization_io.py ГОprep, seedrich='yellow-rich-io-v1'/150×8/fullmemory.
Render tools/optimization_routes.py ГОprep. Sharedhelpersсогласоватьнеoverwrite.

## Уже установлено чтением

A target case64seed202 actor1economist/defender OWN20/global39/round20;
referencefirst65.820598/whole65.937314,55acceptedcommandswork50k. ReferenceJSON
не содержитполныйcommand/RNGtrace. Новыйcheckpoint: replaycase.settings/factions
(НЕrunneronlyseeds202: ordinalсменитперсональности), compareeachrowmetrics,
initial/finalworld+RNGhash, boundarybefore39save/load, continue39–40verifyfinal.
БудетНОВЫЙCURRENTgoldentrace отдельноотисторическоговремени.
Read-onlyguard/attainablecurrentcacheключlen(globalintel_deltas), broadinvalidation
потенциал.БезлокальногоdependencyproofрезультатыНЕreuse.
I/Oread-only: CtrlS/menu/pausemanualmainthreadsave_game; autosaveworkerчитает
живуюself.stateиsaving_activeвесьwrite; snapshot_for_saveUIнеиспользует;
mainmenu_cancel_backgroundTkafteronly/nofuturequeuebound; catalog/Continuefullreads.
Этоauditкандидаты,неужеоптимизированные/измеренныеисточники.

## Блокеры / продолжение

Реальныхблокеровсредынет. НепроверенныеGUI/hardwareневыдаватьзаPASS.
ПослеmodelreplayCPUrelease назначитьB/C/Dbaselineокна, неcodeoptдоbaseline.
Неоканчиватьзадачупланом/профилем: нужноизменитькод, измеритьAFTERиpush.

## Stage1 replay CURRENT ongoing

Modeltools/optimization_replay.pyсоздан/compiled.Attempt1 сравнениеtuple/list
startingpositionsошибочнопадалоприMATCH4initialhash; исправленТОЛЬКОtoolcanonical
wirecomparison, attempt1ERRORartifactсохранён. ATTEMPT2 productionreplay60931:
initialworld/full/AIrng/worldrng+startsMATCH, global1..19exactnon-timingmetrics/
work/ledger/stop/counts. Profilesвзятыизrawcase(economist/defender), неseedordinal0.
Publicreport artifacts/optimization/replay_late64_202_ATTEMPT2.json,
privatebefore39checkpoint.local/optimization/late64_202, continue39..40finalhashpending.
CorealgorithmsUNCHANGED. UIbaselineB/RenderC,Dharnesscompiled-onlyawaitCPUrelease.
Currenthardware artifacts/optimization/starting_environment.json:
Win11Pro22631x64,i5-3330@3GHz4/4, total16461792KiB, free7569752KiBattimestamp;
Python3.12.10/Tcl8.6.15. Windowscreen/Tk/window/runtimesettingslaterperGUIharness.

## Этап 1: поздняя контрольная точка восстановлена

Восстановлены все 40 собственных ходов случая 64×64, seed 202. Все нетайминговые
строки исходного отчёта, расходы, вычислительный бюджет и конечный хеш игрового
состояния (включая оба RNG) совпали. Перед ходом 39 сохранена точка:
`.local/optimization/late64_202/before_global_39.json` (actor 1, economist,
round 20). Запись → загрузка → повторная запись побайтово совпадают.
SHA-256 файла: `045082c6f6a053c3bc77d888c0b7260a2a42c673edad27b5aee5d7f18e1dece1`.
Публичный диагностический отчёт:
`artifacts/optimization/replay_late64_202_ATTEMPT2.json`.

Это новый CURRENT checkpoint с тем же игровым состоянием и решениями, а не
утверждение о восстановлении исторического случайного UUID статистики: его
исходный отчёт не сохранял. Именно этот один файл используется ДО и ПОСЛЕ.
607,782 с реконструкции и 83,953 с инструментированного хода 39 не являются
чистыми измерениями скорости. В ходе 39 исполнены 55 команд, израсходовано
50000 единиц работы; остаток 0. Принцип учёта работы не меняется.

Инструменты B/C/D подготовлены и скомпилированы; тяжёлые проверки ещё не запущены.
Общий хешер проверен на 14 типах данных и трёх различиях типизированных ключей.
Исходный seed B: `yellow-rich-io-v1`, 150×150, восемь сторон, полная историческая
память разведки; текущая сторона — человек, без фонового хода бота.

Исправлены только ошибки измерительного инструмента: сравнение tuple/list
стартов и независимое копирование метаданных контекста. Неудачный первый отчёт
сохранён; второй успешный отчёт не переписывается. Код игры ещё не изменялся.

## Этап 1: baseline C/D завершён

`tools/optimization_routes.py`, неизменяемый экспорт a6954e5:

- C: три новых и три повторно используемых сеанса настоящего Tk. Создание
  1000 приказов измерено отдельно; медиана исполнения 9,385 с (9,315–9,695)
  и 9,395 с (9,067–9,857). Итоговые точные гарнизоны 1001/1/1001.
- D: обычная ранняя текущая партия 100×100, seed 101, по три собственных хода
  двух ботов. Три одинаковых прогона; суммарные шесть переходов: медиана
  0,463 с (0,435–0,509). Это время шести переходов, не одного хода.

Полные исходные данные и закрытые checkpoint находятся в `.local/optimization/`;
sanitized результаты публикуются агентом в `artifacts/optimization/`. Подготовка,
первичная отрисовка и доказательства состояния исключены из времени исполнения.
A helper готов; B запускается по 12 пользовательским путям и на насыщенной
150×150 / 8 сторон. Алгоритмы игры всё ещё не изменялись.

## Этап 1: проверка пользовательских входов I/O

Настоящий Tk, диагностическая позиция 64×64 / 2 стороны: все 12 путей
функционально корректны. Пять нарушают порог отзывчивости 0,5 с; это исходные
сбои, не успех оптимизации: Ctrl+S, меню сохранения, сохранение на паузе,
старые обработчики загрузки и «Продолжить». Максимальные интервалы Tk у трёх
ручных сохранений 1,361 / 1,402 / 1,506 с. У старого «Продолжить» — 4,035 с.
Файл: `artifacts/optimization/io_entrypoints_BEFORE_smoke64.json`.
Проверены полное состояние/RNG/камера/геометрия и отсутствие ошибок callbacks.

Перед насыщенной серией B ускорен только внеизмерительный хешер доказательств:
bounded LRU 4096 токенов, побайтово тот же хеш; 14 обычных и 9 граничных типов
совпали с прежним алгоритмом, включая типизированные ключи и знаковый ноль.
Код игры не изменён. Версия helper и его SHA фиксируются в каждом отчёте.
UI владеет CPU до окончания B; модель держит готовый `optimization_ai.py`
(три холодных процесса и отдельная серия initial + три повторных измерения).

## Этап 1: насыщенная позиция B, стоимость снимка

Первый cold-процесс на неизменяемом a6954e5, 150×150 / 8 сторон: существующий
`snapshot_for_save` 1,3876 с, полная операция 1,4142 с, максимальный интервал
Tk 1,3969 с — исходный FAIL порога 0,5 с. Снимок, источник и RNG точны;
после закрытия ошибок callbacks нет. RSS 223,2 → 265,9 MB, private commit
207,7 → 251,3 MB. Это отдельная проверка backend helper, а не утверждение,
что старый GUI уже его использует. Файл `io_capture_BEFORE150.json`.

Фикстура готовилась 15,398 с, полный внешний fingerprint — 7,590 с; оба времени
исключены из операции. Для следующих повторов разрешено полное типизированное
структурное сравнение тех же полей вместо повторного JSON-хеша: один полный
hash-oracle в начале/конце процесса, каждый выбранный файл полностью проверяется
reader и сравнивается. Это ускорение измерительного инструмента, не игры.

Пока готовится этот helper, UI подтвердил отсутствие процессов и передал CPU
модели на ОДИН cold-A (session 36999). После него B немедленно продолжится.
Алгоритмы игры по-прежнему не изменялись.

## Этап 1: первый чистый cold-A завершён

`artifacts/optimization/A_before_cold_1.json`, process exit 0. На точном
checkpoint: первый план 79,2947 с, первое исполненное действие после принятия
плана 79,3121 с, весь собственный ход 79,4485 с. Это пока ОДИН замер, не
медиана. Исторические 65,821 с вместо него не используются.

Все 55 команд, результаты каждой команды, RNG, память ИИ, курсоры и 1664 точки
учёта работы точно совпали с восстановленным golden. Work 50000, remaining 0,
stop `work_limit`. Существующий автоматический маршрут сделал движение уже
через 0,023 с; оно не подменяет 79,312 с ожидания нового решения.

Загрузка 0,921 с исключена из turn timing. Подготовка signature 0,034 с,
snapshot 0,003 с, simulation 0,017 с — основная задержка находится в тактическом
цикле. Максимальный headless generator slice 0,699 с — это НЕ Tk heartbeat.
Модель вернула CPU; B продолжается в session 74568. Следующее окно A:
отдельный cProfile, остальные cold/warm повторы, затем профильные изменения.

## Этап 1–2: источник задержки сохранения установлен

Первое ручное насыщенное CURRENT сохранение: 16,897 с, Tk gap 16,901 с,
полная функциональная проверка успешна. Из них сериализация 16,702 с:
кооперативное Python-кодирование JSON 10,406 с, повторное восстановление
GameState для preflight 4,328 с, упаковка/прочее 1,968 с. Атомарная запись
0,182 с (write 0,112, fsync 0,068). Диск не является главным расходом.
Файл 30 791 355 байт. Повторы продолжаются, эти числа пока не медиана.

B использует common v3: строгий полный typed structural equality вместо
многократного JSON fingerprint между повторами; scalar/container/key types и
порядок-независимые mappings проверены. Начальный/конечный hash-oracle остаются.
Это только ускорение внешнего доказательства; операции и игровой код прежние.

Подготовлены только закрытые `.local` проекты изменений: AI local dependency
cache и тесты; aggregate reservation certificate и тесты; I/O coordinator.
Ни один production алгоритм ещё не менялся. Реальный A GUI harness
`tools/optimization_ai_gui.py` скомпилирован, но не запускался; требуется final
headless oracle из следующего profile-run. Root даёт production GO после A profile.

Контракт Save/AI: на время capture парковать и затем продолжать тот же живой
PlanningPass, не discard. Загрузка незаконченного provisional pass сохраняет
точный remaining и использует прежнюю политику перепланирования остатка;
полной эквивалентности непрерванному поиску для такого случая не обещаем.
Accepted queue/cursor сохраняются точно. Таймеры и генераторы в файл не входят.

Оговорка baseline I/O: диагностический harness, как прежний YELLOW harness,
держит strong reference на original/before state ради identity proof. Поэтому
load timing не доказывает стоимость освобождения старой живой партии. Отдельно
обязателен lifecycle-профиль с weakref/id и отделённым oracle, без этих удержаний.
Не скрывать возможный финальный пик deallocation/GC; не менять GC вслепую.
Render получил read-only аудит всех validator side effects для общего preflight:
`dumps_game` обязан оставаться чистым и проверять те же ошибки без второй партии.

## Продолжение 22 декабря 2026

Пользователь подтвердил продолжение. HEAD по-прежнему a6954e5; production код
не изменён, прежние отчёты и закрытые drafts сохранены. Старые агенты и процессы
завершены; прежний незаконченный profile-run не создал отчёт, его время не
используется. Новый полный A cProfile: opt_ai, exec session 56760. Все остальные
тяжёлые процессы запрещены до освобождения этого окна.

Текущие владельцы:

- opt_ai: AI cache / AI regressions / точный A, применяет draft после подтверждения
  профилем, затем проверяет неизменность команд/RNG/work. Production GO дан.
- opt_io: cooperative snapshot / coordinator / UI/main_menu / GUI tests.
- opt_routes: persistence backend и backend tests на текущем I/O-этапе;
  затем orders/render/nav/memory. UI-owner не редактирует persistence.py.
- root: оркестрация, документы, review, Git и публикация.

B завершён: 18/18 полных функциональных проверок, callback/shutdown errors 0;
исходный performance exit 1 сохранён. Итоги и caveats:
`artifacts/optimization/io_BEFORE_summary.md`. JSON/медианы/диапазоны перенесены
в OPTIMIZATION_REPORT.md. Никаких игровых настроек, бюджета или механик не урезано.
I/O production GO — после проверенного AI patch; до этого подготовка private code.

## Этап 3: первое ускорение ИИ проверено, I/O production GO

Baseline/tools зафиксированы отдельным коммитом `8cbf86f` без изменения механик.
Текущий cProfile A завершён (335,472 с, 252 096 586 вызовов) и golden exact;
это не чистый timing. Главные вложенные расходы: attack/forecast, selection,
mixed-combat и army freeze; guard один объясняет только часть задержки.

opt_ai применил planning-only локальный guard/donor/attack cache и immutable
army read memo. 16 focused, 45 прежних AI и объединённые 116 разных cases
проверены; один opt-in Tk case из объединённого запуска отдельно выполнен с
GUI-флагом и прошёл. Первый полный AFTER A: 34,613 / 34,626 / 34,732 с
plan / planned action / whole. Все полные hashes, RNG, 55 команд, 1664 точки
учёта, 50000/0/stop совпали. Это пока single-run, не итоговая медиана/ratio.
Public summary: `artifacts/optimization/AI_candidate_v1.md`.

CPU освобождён AI после combined suite. I/O production GO дан: backend APIs
сначала opt_routes (persistence.py), затем новые io-модули и UI/main_menu последними
от opt_io. Код backend уже применён/скомпилирован, runtime tests ещё ожидаются.
CPU сначала opt_io для кратких unit/realTk integration checks, затем opt_routes
для backend tests и отдельного codec profile. Не запускать одновременно.
AI source 4 files временно заморожены для коммита, дальнейший compact memo —
только private draft до нового окна. Финальные paired cold/warm A ещё нужны.
