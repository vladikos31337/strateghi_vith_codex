# YELLOW_PROGRESS — 15 механик, деятельный ИИ и главное меню

Обновлено:21.12.2026. Задание:YELLOW_SPEC.md. Прежняя база:GREEN_PROGRESS.md.
Git:main,origin vladikos31337/strateghi_vith_codex,ea18e62bb70f779c3797fa72aa93dbd663c56dc3.
Рабочая копия первоначально чистая;fetchподтвердилтотжеremoteSHA,новыхAGENTS.mdнет.
ЭкспортдляOLDсравнения:.local/yellow_baseline_ea18(неоткатрабочейкопии,непубликуется).
Сохраненияsaves/неизменять/непубликовать. Важныеисторическиелогина18/19непереписывать.

Текущий этап:4,рельеф/снабжение/здания13/14/15/53/59/60/62.
Этапы1–3проверены;послеsourcefreeze3коммитаRootразрешитproductionstage4.
Менюужеentrydefaultбезмира,конфигурацияcurrentGREENпокаYellowнеimplemented.
Следующий шаг:CONTRACTS_YELLOW_WORLD→model/settings/supply/terrain/data→Rules/econ→UI.
Незавершённое:7механикэтапа4,потомсоставы/классы/содержание/логистика/undo/клавиши.

| ID | Этап | Задача | Состояние | Реализация | Проверка |
|---|---|---|---|---|---|
| ИИ | 1,2,7 | Развитие/разведка/концентрация/новые правила | старые правила проверены; интеграция жёлтых правил не начата | strategy/ai.py,ai_turn.py,ui.py | A/B/C+threat/budget+15GUI+paired10cases/400own пройдены |
| Главное меню | 3 | Нетскрытойпартии,config/pause/load/privacy | проверено; жёлтые опции добавляются в следующих этапах | strategy/main_menu.py,new_game.py,configuration.py,placement.py,ui.py | domain9 + GEN4 independent63/5 + backend6 + UI20 actualTk |
| Размещение сторон | 3 | Реальныеclose/normal/far2–8 | проверено; жёлтые опции добавляются в следующих этапах | strategy/main_menu.py,new_game.py,configuration.py,placement.py,ui.py | domain9 + GEN4 independent63/5 + backend6 + UI20 actualTk |
| 13 | 4 | Лес0доход/+25%def | не начато | — | ожидается |
| 14 | 4 | Болотоneutralcapture×2 | не начато | — | ожидается |
| 15 | 4 | Реки/проходимыепереправы | не начато | — | ожидается |
| 53 | 4 | Столица/снабжение/изоляция/attritionOFF | не начато | — | ожидается |
| 59 | 4 | Форт8/def25% | не начато | — | ожидается |
| 60 | 4 | Казарма8/discount1 | не начато | — | ожидается |
| 62 | 4 | Рынок10/baseincome×2once | не начато | — | ожидается |
| 43 | 5 | Кавалерия4/натиск | не начато | — | ожидается |
| 44 | 5 | Лучники4/артиллерия8/shots | не начато | — | ожидается |
| 47 | 5 | XP/veteran3marks/10% | не начато | — | ожидается |
| 49 | 5 | Триточныхфланга25% | не начато | — | ожидается |
| 54 | 6 | Содержание/дефицит | не начато | — | ожидается |
| 64 | 6 | Бесплатнаяпостояннаялогистика | не начато | — | ожидается |
| 28 | 6 | Контекстныеклавиши | не начато | — | ожидается |
| 29 | 6 | Точнаяотменанеприменённогонайма | не начато | — | ожидается |

## Последовательность

1. ИсследованиеиOLDrepro.
2. ФиксAIстарыхправил,триAFTER+контрпримеругрозы+OLDvsFIXEDcampaign.
3. Config/menu/placement/pausedsessionprivacy.
4. Terrain/supply/buildings13/14/15/53/59/60/62.
5. Cohorts/classes/XP/flank43/44/47/49.
6. Upkeep/logistics/hotkeys/undo54/64/28/29.
7. AllsystemsAI/UI/persistence.
8. Полныесодержательныепроверки/measurements/docs/commitpush+SHA.

## Исходные реальные воспроизведения (без изменения production)

A:16plain,noRuins,fogFalse,rng17,budget50k,gold7,bot0,0=3enemy15,15=3.
balanced/aggressor/defender:1capture+2recruit,2territories,gold0,гарнизоны3/3.
economist:2captures+route2,3territories,gold1,total5.

B:32plain,noRuins,economist90,fogR2,rng17,bot3,3=3enemy31,31=3.
1plan24captures/work1079→25territories,gold18;2planБЕЗendturnещё6/work427
→31territories,gold0;обанаownturn1,0failed. Дефектстарогоснимкаподтверждён.

C:12plain,noRuins,aggressor0gold,fogFalse,rng17,own3,1/3,2/3,3each3,
enemy3,4=5+11,11=3. OLDplanEMPTY/work17. ЗаконныйсвидетельчерезобщиеRules:
route2из3,1в3,3(промежуток3,2неприхватывать),ещё2из3,2в3,3,
attack6vs5→4owncellsпо1,враг11,11жив. Значитконцентрациядостижима.

## Технические границы

- Сохранятьoldrulesetsдлясовместимыхсейвов;NEWYELLOWверсионированотдельно.
- NoAP/generalorderlimit;specialshots/chargeonlyownturnresetonce.
- Tkmainthreadonly,oldcallbacks/sessiontokensгардить.
- AtomicIO/schema/slots/privateeventviews/CameraBatchсохранить.
- OldtimingFAIL19.12на4/8scompletionнеудалять/небесконечноувеличиватьожидания.
- FirstgameбезextraIncome. FutureNewConfigНЕнаследуетlegacyloadedrules.

## Владельцы на этапе1/2

- model_checks:точныеAI3repro/будущиеai.pyfix+headlesstests.
- render_checks:OLDimmutablecampaignrunner+сравнительныеотчёты,безGUI.
- ui_checks:reviewUI+budget/replanhookscontracts;позжеUIintegration.
- Root:оркестрация,документы,scope,Git/коммиты/push.

## Замеры и проверки

Новые результаты отмечать только по фактическому выполнению. 51старыйgreenпункт
не является доказательством15новыхyellow. Полныйпрежнийпрогон374/37418.12,
публикационный372/374+2/2isolated19.12зафиксированывREADME/старыхартефактах.

## Этап1 — завершён

Родительские/projectAGENTSне найдены,README/GREEN_PROGRESS/settings/model/rules/AI/
UI/orders/intel/persistence/contracts/соответствующиетестыпрочитаны.
Gitfetch19/21mainподтвердилremoteea18;новыхчужихcommits/рабочихизмененийнет.
A/B/C подтвержденыбезизмененияproduction,baseline3метрикивыше.
OLDcampaignrunner используетстрогоизолированныйэкспортea18,неподмешиваетFIXED.

## Этап2 — выполняется

model_checksвладелецai.py+headlesssessionAPI+tests;
ui_checksвладелецui.pyAIloop/replanningintegration+GUItests;
render_checksвладелецtools/yellow_ai_behavior.py+OLD/FIXEDравнонастроенныхcampaignreports.
Бюджетобщийнаownturn,NoAP/min1/capture3/recruit2/oldvisionсохраняются.
Меню/новыемеханикипоканеначаты. ЗавершениеэтапапотребуетAFTER3repro+
угрозы/pingpong/remainingbudget/решенияпоразрешённымзнаниямиcampaignсравнения.

### Этап2 — код исправлен, до завершения ожидается сравнение партий

Headless gate:4exactreprotests+14wholeturntests прошли;регрессииAI15/queue7/
orders28/intel14прошли. Aallprofiles2captures/g1;B30same-turncaptures/g0,
passes3/work1219(remaining48781);Cloot0donor2+2→7/attack6vs5,nohire/g0.
ОтдельноCсdefaultGreenloot5законнополучает5послеуспехаипродолжаетэкспансию.
OldimmutableNoBonus0reproснят отдельно,неподменяетOriginalJSONloot5.
ActualthreatMineGuard,4turnnoneutralpingpong,3turnnoidle,sharedbudget/load,
partialpause/rejectcharged/noRNGcommit/metaNoProgress/legacyQueuebudgetUnknown
проверены. GameRules3/2/min1/бойНЕизменены.

GUI15uniquechecksпрошли;последнийtimer-racefix5/5,5.209с.
B/CчерезреальнуюTkочередь,midturncheckpointfullstate,RNG/speed/frozenIOguards;
150planning1.516s,maxheartbeat0.110s. УдаляютсястарыеblockedAI/ordercallbackIDs
приIOresume,нетвторойочереди. SourcefreezeдляimmutableFIXEDэкспорта.

OLDcampaign:10cases/400ownturns42.46s,0attacks/0orthfrontcontactв20turnsample;
64meanarea152.8/income187/field166,100area124.2/income147.8/field129.5.
Этоbaselineнеотсутствиеexpansionвообще,адолгийконтакт+неэффективностьраннегобюджета.
FIXEDматрицасТЕМИЖЕseed/settings/placementзапускаетсяизпоследующегокоммита,
толькоdomaincontrollerreplan,безharness-ownedдопприказов.

## Этап2 — завершён сравнением партий

Immutablefixedcommit70c5901340c08bfb634ad36f861e5cdab71ca379.
Строгаясверка10/10settings/factions/world/RNG/startsOLDvsFIXEDexact.
400ownturns/400endonce,wallet400exact,0rejected,sourceunchanged,129.29s.
64meanarea152.8→1194.1,mines17.1→85,income187→1364.1,fieldarmy166→7.3;
100area124.2→1123.7,mines11.8→73.8,income147.8→1271.3,field129.5→12.8.
Меньшаяfieldarmy—НЕдоказательствоухудшения/роста:ботменьшетратитнасейфгарнизоны,
ноoffensivethreatдолженподтвердитьсядругимипоказателями.
64battles4/5cases31attacksvs0,firstbattleslate global39–40;
100battles0/5вобеихверсияхпристарыхдалёкихуглах—неприписыватьулучшениеконтактов.
336stop_save_goal/64work_limit,небесконечныеметадатныециклы;каждыйspent≤50000.

## Владельцы этапа3

model_checks:configuration/settings/modelGEN4placement+tests.
ui_checks:startup/menu/newgame/pause/load/privacy+GUItests.
render_checks:pairedreports,independentconfig/placementtests.
Root:YELLOW_PROGRESS/Git/scope;неделатьunittestperfподпараллельнымCPUheavy.

### Этап3 — разделение и первые проверки

ПослеразблокировкиDomainconfigпринадлежитrender_checks(configuration.py+contract),
model_checksтолькoGEN4settings/model/placement.py,ui_checksGameApplication/main_menu.py.
NewGameConfigготоввнеTk:строгие1/2humanmodes,3botprofiles,typedseed,ApplyAllbots,
freshCURRENTfactory,подготовкаcandidateнепринимаетoldsession.
ПерваяматрицаGEN4seed17:63/63(64/100/150×2..8×3presets)13.6с,
resourcequota2/side,BFSвbands. Close12–14orthstepsнаразныхразмерах;
8sides64close12–13/normal19–20/far26–27;150close12–13/normal41–42/far69–70.
ЭтоДИСТАНЦИИнеобещанныйномерcontact/battle. НезависимыеBFS/configtestsиGUIещёидут.
Defaultentryпокане switched,bigpartysavedontouched,менюнепубликуетсяпокане запуск.

## Этап3 — завершён

GEN4:63cases +6backendregressions;typedseeds/replay/rollback/oldgen2–4inertload.
Configuration9casesреальнаяподготовка4допустимыхсоставов+2полныхраунданакаждый;
strictcounts/applyall/loaded4humanpreserved. Independentplacement5cases19.261s,
внутри63terrainBFSкомбинации+6repeatseeds:quota/connectivity/nooverlap/samefullsize.
2sidesdistances64close12/normal64/far112;100close12/normal100/far184;
150close12/normal148/far284. Для8:64(12–13)/(19–20)/(26–27),
100(12–13)/(28–29)/(44–45),150(12–13)/(41–42)/(69–70).
ЭтоorthDISTANCES,contact/battleturnнеобещаются.

ActualGUI20/20targeted26.250s,newmenu14+4legacyReadysemanticcases+2deepprivacy;
предыдущийполный94cases138.479s90pass/4Readyexpectationsисправленыпозаданнойсемантике.
Defaultmain.subprocess0Board/Session;4modesrealStart;newformcancel/failpreservesold;
pausedpartialplanning+routes.saveimmediate/remaining/RNG,IOconsultresumeintention;
humanloadcurtainBEFOREprivate.Map,noauthorityphase/index/turn/gold/RNG/orderchangesReady.
Сохранёнtop-levelviewerprofileпередprivatesceneclearдляcamera/layers/attackmode.
СтарыйGREENloaded4humansостался4humans,NEWmax2валидируетсяdomain.
Mainloopодин,ownworkers/windows0.Снимкисвоихоконartifacts/yellow_*pngпросмотреныRoot.
ProductionlegacyBoardtupleAIadaptercompatfix:partialamountтеряласьприtuple3,
теперьlegacyветкасимулируетfullattack,modernAIPlanpartialunchanged;
new+legacy280+AITurn/repro19/19PASS15.2s.
