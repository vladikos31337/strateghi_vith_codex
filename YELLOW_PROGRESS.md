# YELLOW_PROGRESS — 15 механик, деятельный ИИ и главное меню

Обновлено:21.12.2026. Задание:YELLOW_SPEC.md. Прежняя база:GREEN_PROGRESS.md.
Исходная Git-база: main, origin vladikos31337/strateghi_vith_codex,
ea18e62bb70f779c3797fa72aa93dbd663c56dc3 (не текущий HEAD).
Рабочая копия первоначально чистая;fetchподтвердилтотжеremoteSHA,новыхAGENTS.mdнет.
ЭкспортдляOLDсравнения:.local/yellow_baseline_ea18(неоткатрабочейкопии,непубликуется).
Сохраненияsaves/неизменять/непубликовать. Важныеисторическиелогина18/19непереписывать.

Текущий этап:8 завершён — реализация, функциональные проверки и публикация подтверждены.
574/574 функциональных теста PASS (0 ошибок/пропусков), FINAL10cases370Own,
limited150×8/24Own и GEN5/18timed samples завершены. Отрисовка/камера/меню/
сохранения/приватность проверены в настоящем Tk. Root просмотрел6final PNG.
В I/Obenchmark функциональное восстановление точно, но отзывчивостьзагрузки
FAIL0.719>0.5 с; ручная запись блокирует15.328 с. Эти ограничения сохранены,
невыдаютсязаустранённые. Позднийпервыйпланвпартиидо65.821с.
Код и результаты опубликованы в main; local/remote SHA проверены после push.
Подтверждённый кодовый коммит: d804f3f74ec8202fa7f0eed6eb56bd3ca2863dd5.

| ID | Этап | Задача | Состояние | Реализация | Проверка |
|---|---|---|---|---|---|
| ИИ | 1,2,7 | Развитие/разведка/концентрация/новые правила | проверено в описанном функциональном scope | strategy/ai.py,ai_turn.py,settings.py,ui.py; tools/yellow_ai_behavior.py | 17+9semantic, naturalTk/rich64/150, FINAL10cases370Own370wallet/work/sourceExact |
| Главное меню | 3 | Нетскрытойпартии,config/pause/load/privacy | проверено в описанном функциональном scope | strategy/main_menu.py,new_game.py,configuration.py,placement.py,ui.py | domain9 + GEN4 independent63/5 + backend6 + UI20 actualTk |
| Размещение сторон | 3 | Реальныеclose/normal/far2–8 | проверено в описанном функциональном scope | strategy/main_menu.py,new_game.py,configuration.py,placement.py,ui.py | domain9 + GEN4 independent63/5 + backend6 + UI20 actualTk |
| 13 | 4 | Лес0доход/+25%def | проверено в описанном функциональном scope | strategy/model.py,settings.py,world economy helpers,rules.py,configuration.py,intel.py,ui.py | 13Rules/econ + GEN5matrix63 + actualTk16/16; см. gate4 |
| 14 | 4 | Болотоneutralcapture×2 | проверено в описанном функциональном scope | strategy/model.py,settings.py,world economy helpers,rules.py,configuration.py,intel.py,ui.py | 13Rules/econ + GEN5matrix63 + actualTk16/16; см. gate4 |
| 15 | 4 | Реки/проходимыепереправы | проверено в описанном функциональном scope | strategy/model.py,settings.py,world economy helpers,rules.py,configuration.py,intel.py,ui.py | 13Rules/econ + GEN5matrix63 + actualTk16/16; см. gate4 |
| 53 | 4 | Столица/снабжение/изоляция/attritionOFF | проверено в описанном функциональном scope | strategy/model.py,settings.py,world economy helpers,rules.py,configuration.py,intel.py,ui.py | 13Rules/econ + GEN5matrix63 + actualTk16/16; см. gate4 |
| 59 | 4 | Форт8/def25% | проверено в описанном функциональном scope | strategy/model.py,settings.py,world economy helpers,rules.py,configuration.py,intel.py,ui.py | 13Rules/econ + GEN5matrix63 + actualTk16/16; см. gate4 |
| 60 | 4 | Казарма8/discount1 | проверено в описанном функциональном scope | strategy/armies.py,model.py,settings.py,rules.py,orders.py,intel.py,persistence.py,reports.py,ui.py | Combat16 + Armies14 + actualTk8 + strict150/1000 PASS; см. gate5 |
| 62 | 4 | Рынок10/baseincome×2once | проверено в описанном функциональном scope | strategy/model.py,settings.py,world economy helpers,rules.py,configuration.py,intel.py,ui.py | 13Rules/econ + GEN5matrix63 + actualTk16/16; см. gate4 |
| 43 | 5 | Кавалерия4/натиск | проверено в описанном функциональном scope | strategy/armies.py,model.py,settings.py,rules.py,orders.py,intel.py,persistence.py,reports.py,ui.py | Combat16 + Armies14 + actualTk8 + strict150/1000 PASS; см. gate5 |
| 44 | 5 | Лучники4/артиллерия8/shots | проверено в описанном функциональном scope | strategy/armies.py,model.py,settings.py,rules.py,orders.py,intel.py,persistence.py,reports.py,ui.py | Combat16 + Armies14 + actualTk8 + strict150/1000 PASS; см. gate5 |
| 47 | 5 | XP/veteran3marks/10% | проверено в описанном функциональном scope | strategy/armies.py,model.py,settings.py,rules.py,orders.py,intel.py,persistence.py,reports.py,ui.py | Combat16 + Armies14 + actualTk8 + strict150/1000 PASS; см. gate5 |
| 49 | 5 | Триточныхфланга25% | проверено в описанном функциональном scope | strategy/armies.py,model.py,settings.py,rules.py,orders.py,intel.py,persistence.py,reports.py,ui.py | Combat16 + Armies14 + actualTk8 + strict150/1000 PASS; см. gate5 |
| 54 | 6 | Содержание/дефицит | проверено в описанном функциональном scope | strategy/settings.py,model.py,economy.py,rules.py,orders.py,reports.py,persistence.py,ui.py,panels.py | Logistics20+Upkeep10+stream7/37PASS; actualGUI44+reports18+old5/strict PASS; см. gate6 |
| 64 | 6 | Бесплатнаяпостояннаялогистика | проверено в описанном функциональном scope | strategy/settings.py,model.py,economy.py,rules.py,orders.py,reports.py,persistence.py,ui.py,panels.py | Logistics20+Upkeep10+stream7/37PASS; actualGUI44+reports18+old5/strict PASS; см. gate6 |
| 28 | 6 | Контекстныеклавиши | проверено в описанном функциональном scope | strategy/settings.py,model.py,economy.py,rules.py,orders.py,reports.py,persistence.py,ui.py,panels.py | Logistics20+Upkeep10+stream7/37PASS; actualGUI44+reports18+old5/strict PASS; см. gate6 |
| 29 | 6 | Точнаяотменанеприменённогонайма | проверено в описанном функциональном scope | strategy/settings.py,model.py,economy.py,rules.py,orders.py,reports.py,persistence.py,ui.py,panels.py | Logistics20+Upkeep10+stream7/37PASS; actualGUI44+reports18+old5/strict PASS; см. gate6 |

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

### Этап4 — production GO

Stage3закреплёнcommit07a79a2,entryсглавнымменюостаётсяработающим.
Текущаяработа:13/14/15/53/59/60/62. CONTRACTS_YELLOW_WORLD.mdопубликованпервым.
model_checks:settings/model/supply/terrain/buildingdata/intel/persistence(+newhelpers).
render_checks:Rules/reports/configurationfactory/rawvalidation+meaningfultests.
ui_checks:forms/ui/panels/rendering+realTk,читаемыеRussianlabelsвместоmachineenums.
Правила2/генератор5/формат2новыхparty;старые1/2–4/1сейвыпродолжаютsavedset,
безводы/снабжения/экономическихизмененийпосерединепартии.
УрoнпехотыбезмодификаторовR1сохранить,новыйR2forest+fort25+25=50,
oneMajorSlotфорт/казарма/рынок/башня. Cohorts/ranged/upkeep/undo/roadsyetнеbegin.

### Этап4 — промежуточный gate

Backend8/8 PASS47.26s: внутри63GEN5(size64/100/150 ×2–8сторон×3preset),
water-aware независимый BFS, water/bridge сохранены, density/ресурсы/симметрия,
экономика/visibility cache, attritiononce/private/load, detached snapshot.
Rules независимые13/13 PASS1.326s: лес+форт, болото, capital-largest,
markets-overlap/isolation/pillage, actual3income vsnext9, bridge fixedN/supply,
legacy1load→freshNEW2. СтарыйcodecheaderassertSAVE1 обновлённаSAVE_VERSION;
byteequality+явноеold1loadсохранены, codec7/7 PASS0.416s.
Combined137 выявилреальное расхождениеintelrevision послеload (5/6vs4/5),
состояние/effect/combat равны. Тест НЕослаблен; modelownerисправляетcachetoken.
UIstage4 ещёнепрошёлgate. Stage5productionпоканеbegin.

## Этап4 — завершён

GEN5/backend8+purepreview+oneslotvalidator проверки прошли; исправлен реальный
live/loadintelrevision doubleincrement безослабления snapshotassertions.
Render combined137found:130PASS/7GUIпропусков6.295s; новые13crosssystemPASS1.513s.
ActualTk test_yellow_world_gui6 + test_neiroset_render10:16/16PASS15.029s.
Realbuttons/costs/forecast forestfort50/barracks1/market10, futureincome/noinstantpay,
Swamp6/Waterblock/BridgefixedN/supply; capitalrelocate≠historicalbase/save;
hiddenbuilding/foreignsupply/capitalнеутекают; old1hide→freshNEW2;
3sizesoverview/cache/nohoverrebuild. callbackexceptions0/shutdownqueue0/ownworkers0.
Oldrenderpool≤1408,Canvas≤4231. Physicalmouse/touchpad/DPI/multimonitorsнепроверены.
Stage5contractsARMIES/COMBAT — только согласованный план, неimplementedproduction.

## Этап5 — production GO

ed30dd7 stage4commit. UI reports18/18PASS2.762s дополнительно (7actualTkPanel).
model_checks:armies/settings/model/intel/persistence/AIprojection+serialization+signature.
render_checks:Rules/reports/orders/exactreservations+combat/route regressions.
ui_checks:cohort/hire/composition/ranged/forecast/highlight+actualTk.
Root:оркестрация,документы,review/Git. Upkeep/logistics/hotkeys/undo ещёнеbegin.

### Предварительные риски следующих этапов (не реализация)

- Cohortselection default должен отправлять опытных/полезных, а не постоянно
  оставлятьлучшийотрядгарнизоном; casualty/demoborder отдельныйlowXP/type/typedlot.
- Stage6 beginlogistics создаётactiveorders ДО первогоAIcontext. Нынешний
  ai_turn._context считаетлюбыеactiveordersбезledger legacybudgetunknown0.
  Новыйbeginphase-token/contextinit долженотличатьсовременныеавтопоставки
  отдействительностаройочередибезисторическогоworkmeter. Иначеbotпропуститплан.
- Income/upkeepevents должнысохранятьреальныеgrossincome ирасход отдельно,
  ledgerневыдаётnetdeltaзаincome. Refundhire отражатьвозвратом, нефиктивнойнаградой.
- Всеавтологистическиеотправки выбираютIDrangesизINITIALsnapshot; прибытие
  впромежуток/sourceдругогомаршрутa нерасходуетсяповторновтойжефазе.

### Этап5 — review в процессе

Rootнезависимо проверил supercovergeometry:1681направление (reverse-set,
bounds,unique,start/end)+cornerwitness(3,3)→(4,4) PASS,безGUI.
Найденныеприreviewриски исправляютсядоgate:
- add_troops O(allworldgroups) perhire заменёнlot→cell/rangeindex;
- replace_traits сравниваетcoverageunion, неслучайнуюсегментацию послеXPmerge;
- shootvisibilityguard долженпредшествоватьскрытомуterrain/ownerread;
- собственныеиVISIBLEчужиесоставы идутвmeaningfulsignatureбезIDmetadata;
- oldRule1pureinf иfixedN A8/B4/C2→A3/B4/C7 остаютсяобязательнымиgate.
РучныечисловыесвидетелиотправленыRulesowner:3archermeleevsInf1→1survivor;
Arch1+Arty1firevsforestfort→1loss;10vetInf+flankvs6vetInf forestfort→14/10,
3attackersurvivors. Этоожиданиядляпроверок,неутверждениечтоproductionужеPASS.

### Этап5 — реальные результаты и найденный блокер

Backendmodel132/132PASS16.97s; rendercombined203found196PASS7GUIskip19.745s.
Latestcombat16/16PASS; armymodel14+Orders28+Combat16+Stream7=65/65PASS1.286s.
Rootindependentnumeric5/5PASS (sumrounding/vet+forest+fort+flank/charge),
actualmixed5route A8B4C2→3/4/7 сmiddlecheckpointindex1 иfullphysicaltraitsPASS.
Root нашёлvalidJSON list-coordinate alias→rendererunhashablelist. Candidate-only
normalization orders.source/target/path/lotids иgroups.cells исправлена;
headless17PASS1GUIskip0.354s; actualTkalias1/1PASS0.223s. NoWorldAction/loadpay.
ZeroLossapply0/helperneutral исправлен безослабленияemptygameactionguard;
malformedselection42неcrash. FrozenSelectionMappingProxyrecursivecopychecked.
ActualTknew7/7PASS5.078s; oldRender10+World6+Menu14=30/30PASS29.126s;
callbackexceptions/shutdownqueues/ownworkers0.

СтарыйstrictGUIbatch намеренно выявил ПРОИЗВОДИТЕЛЬНОСТЬ:
150planningmaxheartbeat1.406s при лимите0.5s, test_neiroset_gui.py:1578;
1000routes(source2001→throughoneintermediate→destination) timed_out при15000ms,
стр1069/1076. Первое сообщениеagent8sбылоошибкойотчёта, исходникНЕменялся.
Третьяпроверкаactionsafterpanzoom3sizesPASS; batch28.741s. Exactelapsedfailedroute
непечатался, assertпредшествуетprint. ЭтоНЕзасчитыватьпройденным.
model_checks профилирует150snapshot/signature/simulation/endturnreadinessbeforeyield;
render_checks послеCPUrelease профилирует1000reserved_refs/Orders hotpath.
UIзапускиостановленыдлячистыхtimings. Stage6productionНЕначат, толькоLOGISTICScontract.

### Этап5 — профиль и исправление150, ещё ждёт strictGUI

Beforeheadlessprofile: end_turn493.7ms,controller_context345.1ms,
start_planning124.0ms; firstnext(cProfile)1051.5ms; внутри_simulation1040ms:
recursive_thaw376ms,3economyrefresh426ms, scalar_migration172ms.
Actualprofiles artifacts/yellow/profile_armies_stage5_before.json и_after.json.
After: end_turn15.6ms,controller0.019ms,start0.010ms,firstnext0.006ms;
fullplan452slices/1.551s/maxslice343.9ms,6usefulcommands/work50kcharged50k,
acceptedTrue. Fastskipreadyreset/singleeconomybind/flatcopyknownsegments/
cooperativeclone+lazycontroller/signature. Prepcoarsework≈54, непо1наworldcell.
SemanticAIturn/repro/armies32/32PASS0.809s. ЭтоНЕGUIheartbeatclaim.
UIполучилчистоеCPUокнототже150strict;renderlightedits1000hotpathпараллельнобезheavy.
1000BEFOREheadlesscProfile execution2000moves25.442s,34.35M calls,
select_troops15.674s/reserved_refs7.955/_subtract4.693/reserved_troops3.577/
reconcile4.843/authorized_order1.141. Prepare1000orders3.056s внеGUItimer.
ВсеэтоПОДпрофилировщиком,невыдаватьзаGUIвремя/финальныйresult.

## Этап5 — завершён

Содержательныечисловые/physicalID/XP/readiness/barracks/charge/flank/shot/
unknownline/hiddenhire/readonlyforecast/oldRule1/serializedpendingcasespassed.
Aliasorders/groupscandidate-нормализацияподтвержденареальнымTk1/1PASS0.223s.
Model14/Orders28/Combat16/Stream7 gate65/65PASS1.286s; большойbackend132/13216.97s;
rendercombined203found196PASS7GUIпропусков19.745s (перекрывающиесянаборы,несуммировать).
Currentcombatcasesдополнялись,16/16PASS; OLDrepropinnedRULE1 явно,5/5PASS0.116s.
НовыеactualTk8functionalcasesPASS, oldRender10+World6+Menu14=30/30PASS29.126s,
Reports18/18PASS2.978s втомчисле7actualTkPanel.
SAME strict150 AFTER:2.610s/work50000/maxTkheartbeatgap0.375<0.5;
SAME strict1000 AFTER:8.047s/maxgap0.157<0.7/unchanged15sdeadline;
final1001/1/1001 conserved. Ниwaitthreshold,ниfixtureнеослабленынеизменены.
callbackexceptions0/shutdownqueue0/ownwindows-workers0.
Headless1000cProfile25.442→9.548s/calls34.35M→11.64M, prepare3.056→0.796s,
select_troops15.674→0.664s; profilingtimesнеявляютсяGUIFPS.
ContractsARMIES/COMBAT отражаютреализацию, LOGISTICS покаТОЛЬКОproposal6.

## Этап6 — production GO

ca209b9 stage5commit, previoused30dd7/07a79a2/70c5901сохранены, pushбудетнафинале.
model_checks:centralsettings/econupkeepquote+settlement/modelphaseledger/
persistence/intel/ownlogisticsAIprojection+freshcontextinit.
render_checks:Rulesbeginorchestration/undoHire+receipts+dependencyguards,
Ordersnetworkdirectives/INITIALdispatch+issuecursor, reports/refundledger,
NEWconfigurationupkeepTrue. ui_checks:Controls/Entryundo/privateclear,
UIupkeepforecast/logisticsmapcontrols/undoHire/reasons/closedprefixresume+actualTk.
Root:orchestration/docs/review/Git. FullAIyellowbehavior7ещёненачат.
ОбязательныйTODOsettings: cavalry_fort_penalty отдельныйfinite0..1guard,
общий0..10bonusboundнеподходит. Default.25valid, task6должензакрытьcustom2reject.
Undo dependent_garrison: hirefreshguardenablesOLDmove/reserve/flanksupport,
позднеевозвращениеOLDилиcancelrouteнеразрешаетrefund. Viewpreviewнеблокирует.
Entryundo historyобязательночиститьприhandoff/reset/load, иначеCtrlZвернёт
предыдущиеprivatecompositionnumbersпослесбросаполя0.

### Этап6 — текущие реальные проверки, GUI ещё ожидается

Rootnumeric3quote +cavalrypenalty2reject PASS. RootFULLRulesbegin12×12:
10connectedowncells(5mine+5plain),troops200,gold0; incomingincome20/BASE20,
Free50/quoted28/demob40/paid20→troops160,gold0,min1each. dumps/load+
resumecomplete не меняютtroops/gold/events/RNG PASS.
RenderactualStage6 independent17/17PASS0.443s (initial150.365s): exactpaidundo
послеbarracks/failedaction, refundledger/saveonce, dependentgarrison/moveOLDreturn/
reserveCancel/flankguard, cleanup; prePillageTickBASE17→demob61/paid17/nextcost16;
prefixloadinert/resumeonce; INITIALcrossA8B4C2 sends5+3→3/6/5 thennextturn3/1/10;
mixedreserveflags/IDs, partialissuecursorTOTALissued2,cycle/pause/edit/delete/block,
cachepathnoBFSonarmychange,R1noUpkeep/NEWfirst6noIncome.
Combinedheadless233found225PASS8GUIskip21.326s (перекрывающиесянаборы).
Corruptprefix missingworldreceipt/fakeinitiallegacyprefix →SaveError исправлено;
pureincomequoteondirtysupply/capitalне меняетsource. Financialevent_index proofs
позволяютпродолжитьоплаченнуюreceiptbeforemarkбезповторногоденежногособытия.
UIEntryhistoryactualWin32Tk: nativeentryeditundoотсутствует; ownHWND WM_CHARA/B
+physicalCtrlZrestoretextPASS, destroyedEntryнеunsetoriginalStringVar,
privacyclearhistoryне возвращаетстарыеvalues. ОбщийGUI6/strictperfещёНЕпройден.
Policy: pausednetworkmetadataeditowncurrenthumanonly, noIO/handoff/AI;
futurephasechanges, in-flightpacket отдельныйordinaryorderwithcancel.
Readyrevealonly, alreadyqueuedroute startsseparate guardedafter (неinsideReady).

## Этап6 — завершён

Последняяfreshprocessпроверка:20logistics+10upkeep_model+7stream=37/37PASS1.263s;
предыдущийcombined242found234PASS8GUIskip18.516s (перекрывающиесянаборы).
ВСЕ10phaseprefix0..9save/loadINERT→resume ==uninterrupted authority/events/RNG/stats.
FreshAUTOorders имеютownbudget50000(неlegacy0), pause/loadнепополняетбюджет;
последнийpillageincome0/BASE0/free10/demob180, marketcash40/free50/pay28/g12;
OWNonlydirectives/receipt/provenance, invalidphasefinancialproofreject.
ForgedlastHire retarget oldvet/earlierunused →SaveError BEFOREinstall, runtimeXP0/
provenance/readinesschecks; actualevent.recruit_id связываетименноновыйlot,
ценаrefundзафиксированаисторически. Нормальныеbarracks/save/refundoncePASS.
NetworkBFS cache onlyOWN_path_version+bulkepoch/source/target, not foreigncapture,
pillage/build/army/camerametadata/reserve/pause. Векторыloadedcoords нормализованы.
TechnicalfixturelegacyAdapter:neutralpower был>0, теперь0 приТЕХЖЕRNGdraws и
остальныхpositions/powers/сильныхconservationassertions;3seedPASS2.124s.

ActualGUI6:44/44consumer/renderPASS42.874s (6controls,14menu,6world,8armies,10render),
Reports18/18PASS3.469s (7actualTkPanel); oldGUI5/5PASS9.298s (3sizepanzoom,
WASDfocus/F11resize/deephotseat/nohoverrebuild). SAMEstrict1502.641s/maxgap0.407<0.5;
SAME1000routes8.406s/maxgap0.172<0.7/unchanged15sdeadline, batch15.497s.
Physical-own-HWND WM_CHAR/textCtrlZ/SpaceEntry, focusedENDbuttonSpaceNOEND,
CtrlEnterONCE/CtrlS/Opositive+typingblocked, Esccontext/full/pause/curtain,
exactrefund/dependentguard/reserveCancel, pausednetwork/initialsnapshot/inflightcancel,
prefixcandidateResumeBEFOREReady проверены. Readyне меняетphase/queue/income.
callbackexceptions0/shutdownqueue0/ownwindows-workers0; ничего проphysicalmouse/
touchpad/DPI/audio/otherOS этими checksнеутверждается.
Stage7productionвыданпослеcommit9fd0ace.

## Этап7 — production GO

9fd0ace сохраняетвсе15вRules/UI/save (commit6). Model AIbrain/settings/memoryschemas,
Renderindependentbehaviorfixtures+explicitlegacy/CURRENTpresetrunner+reports,
UIAIqueue/newactions/privacy/speeddeterminism/currentcallbacks. Rootorchestration/docs/Git.
Oldimmutableea18/70c59010pairs400turnreportНЕперезаписывать, currentYellowсновым
размещением/правиламипрогонятьОТДЕЛЬНОнеприписыватьcausalityодномуAIweight.
PlannercanuseONLYAISnapshotpermittedworld. Auto-filledSIMenemycapital/supply
неявляютсяobservedtruth, точноеforeignfinanceunknown. Currenttargetbench5fixedseeds
101/202/303/404/505×64/100≤20own/side +limited150×8 later. Доsourcefreeze7
fullcampaignнепускать; heavyGUI/perf/campaignстрогопоследовательныеCPUокна.
Ещёнепроверено: all-yellow meaningfulbotbehavior/campaign, fullsuite/latebench,
finaldocs/finalcommit/push/remoteSHA. ДоихвыполненияитоговыйуспехНЕзаявлять.

### Этап7 — первые проверки интерфейса (НЕ доказательство brain)

ActualTk scriptedacceptedqueue2/2PASS2.762s: botbuild/hire/logistics/exactroute/
shoot/market; normal/fast physics+RNG/events/cursors equal; pausedmidroute save/
reset/stalecallback/load completesONCE. Humanviewerне получилprivatebankmarker98765/
foreign543210treasury/sourcebuilding/foreignroute. Этоconsumerharness scriptedplan,
неприписыватьегоAIdecisions. Old_rules_bot_fixture explicitlyRULE1/supplyFalse/
upkeepFalse/newterrains0, originalexpectedcommandsнеослаблены; yellowbrainтестыотдельно.
Root повторилprivateSHAreceipt:3actualusersaves неизменны. Fullbrain/campaignещёнеRUN.

### Этап7 — независимые fixture и docs

RichQA tools/yellow_fixtures.py small64×2/fullpastmemory smoke1.171s,
4096memorycells/side, четыререальныхbuildings/side, ownnetworkactual37excess,
foreignarmiesoutsidecurrentFoVabsent, fullsave/loadPASS. AuthoredQApositionнеplayed,
clock10*factioncount+1/round11; 150×8этимпокаНЕbenchmarked.
CURRENTdefenderG24Mine1vsEnemy12 oldfirstrecruitassert заменёнболееСИЛЬНЫМ
outcome/ledger/forecasttest: Barracks8+11discountInf+chargeCav3=22монеты,
sharedfavorablecountercapture enemy12, minekept1/frontcaptured1/gold2.
RULE1A/B/C expectationsunchanged. Newcase1/1PASS0.197s. Этооднапозиция,
неполноедоказательствоповеденияallcharacters/campaign.
README/CONTROLS.md обновленыUIownerпо1–6, links/fences/historyPASS/missinglinks0;
YELLOWfullpendingexplicit. RootownershipREADMEвозвращён, минимальныйPython3.10+
отдельноотtested3.12.10. HistoricalGreenmeasurements18/19сохраненыкакhistory.

### Этап7 — первые реальные modernAI прогоны, НЕ полныйREADY

model prototypeai_yellow.py отдельнаяветкаRULE2, legacyrawBoardtuple/RULE1old5repro
неизменны. IndependentactualproductionAITurn9/10PASS0.30s: shot→fortmelee,
marketROI/supplybridge/rear/3profilesno3idle/upkeep/fairhidden/speed.
FAILsavedownerfeedback: AggressorG3 выбираетInf2наhopelessisolatedoutpost3
противEnemy20fort вместоединственнойsafeMINE3 унеугрожаемойстолицы;остаётсяG1
иbankgoalтойжеMine3. Mountaindisconnect не позволяетдоставитькапитальныйрезерв,
новыйguard4всёравноумираетотenemy19. ОжиданиеНЕослабляется. Требуетсяреальная
viability/retainedbankinput, нескрытаядотацияилипростойboostвесаattack.
Staticreviewтожеотмечал: specialhireне долженalwaysloseInfcostefficiency,
archerBUNDLEfirstunitlookahead, fort/logisticscreation, hugeRearMinesнеисключают
threatenedplainfrontизboundedattention, offensiveNeedотsharedD/Aнеrawcounts.
Этиобластиmodelдорабатывает, fullcampaignещёнеRUN. Тестычестности/scoreодноseed
сами по себе НЕподтверждаютглавныйкритерийобычнойпартии.

### Этап7 — финишные semanticcases и найденная задержкаfirstplan

Model5/5finish0.261s: bankG1→2→3→safeMine; SAMEview/RNG+разнаяsavedgoal
действительноменяетпокупку(разнаяMEMORYразрешена); mixedvetsenderguardреальноsafe;
rearproductionstopsatneededpacket/delivers/keepsgold/reusesID; acceptedpending/newgoals
save-roundtrip/corruptreject. Independent17/17strategy0.656s +runner4/4GREEN.
StartingNOspecialcases: Archersпокупаются3+3истреляют; Arty7fort/WATER/range3,
реальнаязащитаотcavalry/counter; rearBarсетевойA→C+реальныйнайм/доставкабезallG10spend.

AI7headless150beforeprofile artifacts/yellow/profile_ai7_150.json:
endturn34.724ms, firstplan17.388s/1256slices/max349.238ms,work50000/charged50000,
40commands(13attack27recruit), acceptedTrue. ЭтоНЕGUI/PASS:
originalstrict150 имеет8000msdeadlineнаfirstaccept, такчтокодпередfreeze
ещёоптимизируется. Порог/fixtureНЕ менять. Marketall-owned repeatedsort→localheap;
largeempirepartialPLANbatch8 then SAMEOWNreplan+remainingbudget (НЕturn/order/APcap),
modernownscancoarse4cells/work чтобынепотерятьlateactionsнаповторнойподготовке.
ОжидаетсяAFTERprofile<8s затемactualGUI, commit7+immutablearchive→400OWNmatrix.
CurrentfullcampaignещёнеRUN. User saves3SHAreceiptunchanged.

### Этап7 — semanticREADY и sourcefreeze, actualnaturalGUIещёидёт

ModelREADY7: oldAI15+AIturn14+RULE1legacy5=34/34PASS15.857s;
ind17/17+model5/5semanticGREEN/tuple3seedGREEN. AFTERfirstacceptprofile
artifacts/yellow/profile_ai7_150_after.json3.276792s/maxnext345.186ms/312slices,
8commands/work12410charged12410/remaining37590/acceptedTrue/stopbatch_ready.
Original1508000msdeadline/0.5gapостаютсянеизменными. Totalbudgetнепополняется,
largeempirepartialplanboundary8 НЕgameordercap/AP/one-unit-actionlimit.
Source7FROZEN; UIполучилCPUокноsameactualstrict150+smallNATURALbrain+saturated
CURRENT150×8(snapshot/dispatch/firstplan/camera/overviewcount/heartbeat/cleanup).
ЭтоещёНЕPASSдоотчётаUI. ПослеgatesRootcommit7+immutablearchive→RenderRUN400maxOWN.
Полнуюmatrix/last150×8campaign/fullsuite/finalbench/pushвсёещёНЕзасчитыватьвыполненным.

### Этап7 — actualnaturalGUI и конкретный RICHblocker

ActualSAMEstrict150 PASS4.172s/work12410/maxTkheartbeat0.406<0.5;
smallNATURAL2casesPASS (actualnewbrain route→shoot→attack, normal/fastsamephysics/RNG,
actualacceptedqueue/save/pause/reset/loadexact). Wrongtest'survivorsmustremainmixed'
исправленнаmixedINPUT+actualshoot/attack+consistentphysicalcounts: законныепотери
могутоставитьодинтип,неослабленownership/count/RNG assertions.

CURRENT RICH150×8 FIRSTFAIL artifacts/yellow/rich_ui_stage7.json:
setup12.813soutside, timed20.031s/accepted0, gap0.375s/483samples,camera39,
overviewCanvas9/noTiles/noPool, cb/shutdown0. Second SAME20 trace
artifacts/yellow/rich_ui_stage7_trace.json: dispatch9callbacksTOTAL0.032s/MAX0.016,
послетогоactiveorders0/ordersbusyfalse/waitingfalse. 1planpass started1finished0,
510planningcallbacksTOTAL16.521s/MAX0.203, spent18965/remaining31035 из50k;
125rendercalls1.920s, UImaxgap0.391, camera39, Canvas9, cb/shutdown0.
ТакчтоCAUSEplanning, НЕanimation/route(firstpacket37WARRIORS,не37ORDERS).
ModelCPUокноEXACTsameRichprofile/fixдано, менятьтолькообоснованныйperf,
threshold20/.5fixed, firstUSEFULqueueнеempty/metadatafake. Corefreezeсняттолькодляэтого.
UIinstrumentationдобавилruntimeactualspeedfast/dispatchPlanseparatetimeline/environment;
2FAILartifactsНЕпереписывать, AFTERвновыйfile. Campaign/archiveждутнастоящийrichPASS.

### Этап7 — RICH perfREADY2, повторactualTkещёидёт

artifacts/yellow/profile_ai7_rich_before.json: cProfilecut22.07s/work10789,
6usefulsimcommands; _attainable537calls11.4s,21kselect/20kpick,compact99k;
_goal_fields31calls—resumptionsОДНОГОgenerator(не31повторнаяBFS),4.55s.
Targetedfix donorfree/safesurpluscache +trait-equivalent syntheticgroups ONLY
captureBoolestimates черезSHAREDformula, actualcommandsUID/forecastunchanged;
flatvalidatedPERMITTEDterrainarrays дляDijkstra. Aftercache за20s50usefulcommands,
work44660/maxslice133.9ms, first6identical. Ноarea925<old1024batchthreshold
мешалаfirstaccept; criteriaрасширенаmemory/visiblecomplexity приsize>=100,
неигровойлимитприказов. Small32rich80actionsодинplanсохраняются.
FINALheadlessEXACTsameRich20:3.588sfirst8accepted/dispatch.012,
maxslice104.892ms/work11732left38268/batch_ready. First6точносходятсяbefore.
READY2semantic58/58PASS12.609s: old15+ledger14+RULE1legacy5+ind17+model7;
50variedmixed traitsummaryexactsharedstrength/capture/losscounts иlarge100wholeOwn
>8actualcommands/multiplepasses/nobudgetrefillchecked.
Source7FROZEN2; UICPUокноEXACTSAME20/.5rich→rich_ui_stage7_AFTER.json+
originalstrict1508s/.5. AFTERещёНЕPASSдоотчётаUI, дваFAILartifactпомнить.
Commit7/archive/CURRENT400OWNпо-прежнемуждутactualAFTERGREEN.

### Этап7 — actualREADY2 GUI GREEN, codefreezeпередcampaign

artifacts/yellow/rich_ui_stage7_AFTER.json EXACTSAMEfixture/20sdeadline/.5gap:
setupoutsideфиксируется; totalTimed5.734s, dispatch/startplanning0.656s,
firstplanelapsed5.078s(planningcallbackCPU3.577s/max.125),8actualcommands
(shoot3/buildbarracks/buildfort/recruit3), work11732remaining38268;
UImaxgap.437s,39actualcamera changes,overviewCanvas9/0tiles/0pool,
callbackexceptions0/shutdownqueue0/ownwindows-workers0. RuntimeFAST,
Windows11/Python3.12.10/Tk8.6.15/win32/screen1680×1050/Tkscaling1.331835/
window1100×760. ДваFAILartifactнепереписаны. Этоfirstusefulplan, НЕполныйrichturn.
SAMEoriginal150strictAFTER PASS3.266s/work12414/maxgap.391<.5,test6.109s;
порог8000msнеизменён. Smallnatural2/Scripted2/oldlegacy3 отдельныеgatesпрошли.
Source7FROZEN передRootcommit/archive, всеCPUосвобожденыдляRenderCURRENT400maxOWN.
Полнуюmatrix/огранич1508/fullsuite/finalbench/pushещёНЕзасчитыватьDONE.

### Этап7 — immutableCURRENTmatrix RUN

Sourcecommit69732ae3ffbc07c08430f257f3717ff888bc47e2 (main).
Gitarchive .local/yellow_current_69732ae, markerполныйSHA/28strategyfiles,
всеarchivepathsпроверенывнутридиректории.Никакогооткатарабочейкопии.
RenderполучилCPUэксклюзивно: explicitYELLOW/domain5seeds101/202/303/404/505 ×
64/100 ×≤20own/side/2bots/work50000, output artifacts/yellow_ai_current_69732ae.json.
РежимdiagnosticALLbotsнеявляетсяновымпользовательскимменю/турниром.
Core/model/UI/sourceFROZEN; heavysuite/GUI/latebench НЕзапускатьпараллельно.
ПрогонещёнеDONE; доsuccess+statsнеобъявлятьвсе400turns/первыйконтакт/бой/баланс.
Послеcurrentmatrix — limited1508/fullsuite/gen/save-loadlateperf/docs/finalcommit/pushSHA.

### Этап7 — matrixещёвпроцессе, postmatrixfixобязателен

Первый64/101 COMPLETEvictory:Aggressor19own/Economist18own=37turns,
288meleeattacks+4shots,walletallrowsExact,case88.092s включаяobserver/JSON.
64/202к17own/sideпоздниеходы17–31s; реальныеrecruit/routes/build/shots,
work50k/Exactwallet,неhung. ЭтоДОзавершения10cases, неагрегированныйбаланс.

Read-onlymodelmicroнаIMMUTABLE69732ae0.0487sподтвердилdefectDUPFRONT:
map8PLAINown0 capital(3,1)1+isolatedMINE(3,3)1,red(7,7)1,gold0,supplyTrue/fogFalse;
validmemoryfront[{id11,anchor(3,1),target(3,3),since1,kindrestore}]/objectivefront11.
BeforevalidatePASS; plancommands0→fronts[(11,restore),(11,attack)],acceptTRUE;
AFTERvalidateAIrejectduplicateIDs. _front_memory переиспользовалrestoreIDдляregular,
_memory prependoldrestoreID. Сохранениетакойпамятиможетотклоняться. CoreFROZEN
доmatrixDONE; ПОСЛЕсразуисправить+micro/save/invariance+нужныедальнейшиеchecks.
Userслышитчестныйblocker, ане'всёdone'. Smallproofисходникине менял/heavyнет.
UIподготовливаетONLYtestdriver ioChecktempdirдля8, heavybenchawaitCPUrelease.

### Этап7 — prototype остановлен, FINALmatrixещёобязателен

RenderостановилТОЛЬКОсвойsampler61110, Pythonfinallyнеуспелиз-заWindowsconsole
interrupt. Raw69732ae.json НЕпереписан (rawSHA29dffab3...вsidecar), отдельный
artifacts/yellow_ai_current_69732ae_INTERRUPTED.json помеченinterrupted+Rootreason,
source_unchangedTRUE. Успели2complete(64/10137own;64/20240own) +partial64/30316own,
всего93строки. ЭтоНЕ10case400sampleDONE.

Причиныстопа:savecriticalduplicatefrontID иДОКАЗАННЫЙlate64firstSINGLEpass57–64
commands31–42s изsize>=100batchgate. Modelпоказалminimalfixcomplexityна64с
темижепорогамиown512/known4096/visible2048,small32rich80непопадает; noAP/noOwncap.
84/91affordablefrontНЕавтоматическаяошибка:priorityтребуетknownthreat/actualbenefit,
слепойboostнейтралейНЕразрешён. RootNOWдалCPUmodeltолько2узкихfix+regressions,
затемUIaffected64+saveproof, новыйcommit/archive→ПОЛНАЯ5×2≤400ownmatrixЗАНОВО.
Предыдущие93/partialrowsнельзявыдаватьзаокончательныйsample.
UIlateI/Ohelperподготовлен/compiledonly,HELDдоCPUокна8,actualsavesTO_TEMPONLY.

### Этап7 — READY3fixes ПРОВЕРЕНЫ, новыйfinalRUNещёненачат

CorefixТОЛЬКОstrategy/ai_yellow.py: restoreIDstable/regularcollisionfresh+objective
links; complexitybatchsize>=64 (own512/known4096/visible2048 прежние), noAPcap.
9modelcasesGREEN1.657s, affected61/61PASS15.246s(old15/ledger14/RULE1legacy5/
ind17/model9/tuple1). Current64richheadlessfirst8=2.560s/max.115/work5392left44608.
ActualTkREADY3 NEWartifact rich_ui_stage7_READY3_64x8_AFTER.json:
64×8/known4096/fixed20/.5:firstqueue3.797s, dispatch/startplanning.359,
firstplan3.438(CPU2.613,maxslice.110),8commands(shoot6/buildbar2),
work5392remaining44608; UImaxgap.110,38realcamera changes,OV9Canvas/0tiles0pool,
actualFAST/runtimeenvrecorded, callback/shutdown0/ownwindows-workers0.
Exactrestore/save/replan+complex64wholeOwn>8/multipass/speed backend2/2PASS.721s.
150неповторялся (тотжепредикатTrueбылраньше), currentIObenchHELDnotRUN.
Runnerv5passivetimingdelegates confirmedSAMEworld/RNG/commands/work+methodsrestore
1/1PASS.033s; добавляетwholeOwn vsfirstPlanAccepted/firstPlannedCommand/maxslice.
Rootcommit/archiveсейчас; full10casefinalsampleдолженновыйsource/report, старый
93rowdiagnostic неcriterion. Веса/priority/формулынеизмененыэтимfix.

### Этап7 — FINALALL10RUN START

Commitf69031ffdfadb9222aef3730608e4bfb11c92b60/main;
Gitarchive .local/yellow_current_f69031f, exactmarker/28strategyfiles,
внутренниеarchivepaths проверены, старыеархивы/историясохранены.
RenderCPUэксклюзивно: explicitYELLOW/domain5seeds101/202/303/404/505×64/100,
≤20own/side/2bots/work50000, passivev5timings, NEWoutput
artifacts/yellow_ai_current_f69031f.json. Измененияcore/тяжёлыеGUI/IObenchHELD.
ALL10критерийобязателен. ДолгийwholeOwnсампосебенесбойеслиfirstqueuequick,
UIresponsive,workmeterfinite/usefulactions; неувеличиватьtestsdeadlines.
Completed400максимум(earlyvictoryменьше), everywalletexact/sourceunchanged
проверяетсяпослефинала. Ниnewmatrix,ни8suite,ниpushпокаНЕDONE.

### FINALf69031fmatrix — промежуточныефакты, НЕDONE

64/101 COMPLETEvictory35ownrows(Aggro18/Econ17),case76.611s;
maxwhole9.20s/maxfirst8.44s/maxslice.135s/walletallExact.
64/202 COMPLETE40ownhorizonбезпобедителя,case485.332s. Maximumwhole65.94s,
first65.82s/maxslice.408s на20Ownside1; earlierfirst24.279s/slice.090.
Naturalowned≈250–300/known<4096 нижеcomplexitythreshold,поэтомуодинbigpass;
этоФАКТИЧЕСКАЯlatencyLIMITATION, некраш/денежнаяпорча. Rootexplicitрешил
FINALALL10неостанавливатьснова/неподниматьthresholds/необещатьвездеquickresponse.
КороткиеgeneratorсрезыотделеныотWHOLE/firstmetrics. В202 zero idle-noActions/physical,
Defender5ownбезcapture/battle,носреальнымarmydevelopment (неприсваиватьnastuplenie).
64/303 COMPLETEvictory30ownrows/case42.281s;64/404 COMPLETEAggrovictory;
64/505впроцессе/realattacksboth. Пока4/10DONE, исключений/walletfailнет.
Немаркироватьsamplefinishedилибалансcharactersподтвержденнымпоэтоймалойвыборке.

## Этап7 — FINALALL10 COMPLETE / этап8 START

RenderprocessEXIT0/CPUreleased. Frozenf69031ffdfadb9222aef3730608e4bfb11c92b60:
10/10complete/370actualOwn/4victory+6horizon;366endcalls (4winningterminalOwnне
вызываютend/noextracash). All370walletExact/allwork+remaining50000/rejected0/
sourceUnchangedTRUE. CaseelapsedSUM1834.079s inclobserver/reportJSON,
maximumwhole65.937s/firstaccepted65.821s/generatorslice.408s. НеSLAнеFPS.
RootотдалCPUModelFULLexistingunittestdiscoverсNEIROSET_GUI_TESTS1+UTF8,
новыйлогartifacts/YELLOW_FULL_TESTS_2026-12-21.txt. СтарыеGreenлогиНЕпереписывать.
Renderlightsummary/AI_BEHAVIOR_REPORT; UII/OtoolHELD. ПотомотдельныеCPUокна:
CURRENTlimited1508(нетпокаRUN),genall3/save-loadlateactual/IObench,
finaldocs/commit/fetchmergeifneeded/push/remoteSHA. ДоихвыполнениянеDONEtask.

### Этап8 — полныйCURRENTsuite1 COMPLETE/нужны6узкихисправлений

Commandpython run_green_tests.py --gui -v/NEIROSET_GUI_TESTS1/UTF8,
artifacts/YELLOW_FULL_TESTS_2026-12-21.txt. 574tests/498.545s wrapper499.344,
568successfulmethods/6failedmethods=13failureentries(subcases),0ERROR/0skip,
exit1. OldofficialGreenнепереписаны. Ownprocess56306closed/noownedwindows.
SAME150strict3.422s/gap.406,1000routes8.359/gap.172,AIautosavegap.078PASS.
Known6(traceconfirmed):
- blindGUI broadspy запрещалOWNundo forecastизpendingHUD, неhiddenattack;
- denseGENroot6sub+generation_limits3sub:shuffle2GEN5vsoldassert1;
- MenuPausedB fixture inheritedRules2, actual27territoryvsold31 (markets),
  всеpause/budget/RNG/incomeasserts ДОhardcountпрошли;
- foundationexpectedversion1/save1vsCURRENT2/2;
- baselineSaveMine lesson inheritednewYELLOWbrain/actions[] пристаромучебномконтракте.
RootGOfileowners: UItestsblindspyownUndoallowed/hiddentargetstillforbidden+
legacyBexplicitRULE1; Model3testoracles constants/layers+allstronggenerationproofs;
RenderpreparedBASICLESSONSexplicitRULE1/disablednewsystems (реальныйбот/расход/
настоящийбой/цели/сейвобязательны), невымышленныйscript. CoreAI/prices/GEN5RNG
неизменять.Толькоtargetedfixchecksпараллельнолёгкие, затемFULL574сновавчистомокне.
ПервыйFULLлогНЕзатирать, новыйпослеправокдругойимя. I/O/1508ещёHELD.

### Этап8 — 6fix-targetsGREEN / полныйATTEMPT2RUN

UI TESTONLY2files: hiddenattack/shoottargetspyforbids(ownUndoRealallowed),
No50000/19/source7/YESreal49994/hints/cardsNoLeak+ADDEDserializedcancelunchanged;
pausedBexplicitRULE1/allnewdisabled,31/ledger/RNG/remaining/statusassertsunchanged.
TargetactualTk5/5PASS6.452s/cb-shutdown-owned0.
Model3oraclefiles: currentRULES_VERSION/SAVE_VERSIONcentralconstants;
dense2filesseparatebaseShuffle1/softCalls1/softShuffle1/repairCalls1/total2,
connectivity/symmetry/resources/boundedremovalallretained;7targetPASS2.073s.
ProductionGEN5/RNG/AIsettingsUNCHANGED.
Renderlessonproduction7lines preparedclassicalrules1/costs3/2/income1/3/noYellow,
all3realobjectives/paidbot/realbattles/restart/deadline/save15/15PASS.221s.
SavegameLoadedsettingsнепереписывать; NEWfactoryCURRENT2/supply/upkeepTruechecked.
RootreviewedDiff/whitespace; all6uniquefailingmethodsзакрытыпоtargetрезультатам.
NOWModelCPUFULLpython run_green_tests.py --gui -v/UTF8,
NEWartifacts/YELLOW_FULL_TESTS_2026-12-21_ATTEMPT2.txt; oldFAIL1preserved.
ДосводкиATTEMPT2НЕобъявлять574green. UIIO/limited1508HELD, Corefrozenagain.

### Этап8 — полныйATTEMPT2 PASS574/574

Currentpython run_green_tests.py --gui -v/NEIROSET_GUI_TESTS1/UTF8:
574/574PASS494.912s(wrapper495.597)/0fail0ERROR0skip/exit0.
UTF8 artifacts/YELLOW_FULL_TESTS_2026-12-21_ATTEMPT2.txt +machine.summary.json;
первыйFAIL1+summaryНЕзатёрты/GreenofficialлогиНЕпереписаны.
SAME1503.282/gap.407;SAME10008.328/gap.172; allcallback/shutdown/ownedcleanupPASS,
process12753closed/Get-Cimrun_green_testsPython0/ownwindows0, sourceunchangedRUN.

RootвыдалCPUwindowRenderNOW:limitedCURRENT150×8/seed606/≤3ownperSide
explicitYELLOW/domain/f690immutable,NEWartifacts/yellow_ai_150x8_f69031f.json;
затемGEN5freshNEW3trialsper(64/100/150×2/8sides), scopegenerationотдельноот
observerBFS,actualenv/hash/bands/resources,никакихреальныхplayersaves.
UIlateIObenchHELDследом, RootдастCPU. Limited/gen/IO/finaldocs/finalpush
ещёНЕDONEдоихфактическихотчётов. Fullsuiteдоповторятьбезизмененийне надо.

## Этап8 — измерения/GUI/документация завершены

Limited150×8/seed606:24/24Own+end, allwallet/workexact, rejected0/sourceunchanged;
area12/15/11/15/14/15/14/11, боёвза3Ownнет. Maxwhole/first/slice.120/.062/.013s,
НЕпоздняявойна. artifacts/yellow_ai_150x8_f69031f.json +summary.md.
GEN5actualfreshNEW18/18timedsamples(3seeds×64/100/150×2/8), независимыеBFS/
ресурсы/симметрия/старт/плотностьPASS. MedianNEWfactory2/8sides:
64=.091189/.116306s,100=.309227/.364414s,150=.688671/.801233s.
artifacts/yellow_gen5_f69031f.json/.md содержатscope/env/hash/bands.

ACTUALCURRENTauthoredrich150×8tempIObenchmark:
manualSYNC15.328s/30,791,339B/maxTkGap15.328s (knownblockinglimitation),
background16.062s/30,791,361B/maxgap.234s/107camera changes/PASS.5,
asyncLOAD8.953s/maxgap.719> .5 FAIL responsiveness. Artifact
artifacts/yellow/rich_io_CURRENT_stage8.json PRESERVEDpassedfalse/exit1;
functionalworld/RNG/camera/geometryexact, persistentmutationsblocked,
cb-shutdown-owned0, всефайлыTO_TEMPONLY. ProductionIOнепереписывался,
порогнеповышался, 'allIOresponsive'неутверждается. Userexplicitknownsyncpause
необъявляетсяустраненной. BENCHMARKS_YELLOW.md даётметрикииограничения.

6finalscreenshotsиз3OWN HWND/PID-проверкаbeforePrintWindow:
final_main_menu/new_map/new_rules/game_map/mixed_inspector/network.png
+final_screenshots.json. Rootвсе6просмотрел: footerStartBack/EndTurn/HUD/мини,
читабельныеRussianlabels/mixedXP-ready/networkreserve/scroll; чужойдесктопнеcaptured.
Manualphysicalmouse/touchpad/keylayout/DPI/multimonitors/audio/otherOSещёнужны.

## Необходимые технические исправления

- СтарыйAIповторныйзахват: spenttargets/commonRules+freshhonestsnapshot; earlyguard1
  безneutral3, finiteconcentration/cycle/bank/currentremainingbudget.
- Владельцы/terrainпалитрыотдельны; boundCanvaspool/raster/traitlocalupdate.
- Старыеcallbacks/plan/IOstate послеnew/load/reset generation+serialguards;
  hotseatReadyrevealonly+privateclear/textUndoHistoryclear.
- Cachelive/loadintelrevision doublebump исправленбезослабленияsnapshotproof.
- Exactcohortcoverage/casualty/readymerge: неperwarrior; lotindexвместоworldscan;
  exactorderscached/indexed, missingIDstopбезreplacement.
- Candidate-onlyJSONcoordinatealiases canonical, malformedphase/receipt/fakehire
  rejectsBEFOREinstall; actualeventbirthID/paid/refundonce.
- Retainedrestorefront duplicateIDs corrected+objectiveslinks; complex64batch
  responseboundaryсsameOwnremaining, безgameorder/APcaps.
- СтарыеtestoraclesприведеныкCURRENTversions/GEN5layers, oldBexplicitrules1;
  базовыеlessons сохраненыclassical1снастоящимиботами/боями.

## Осталось до закрытия пользовательской задачи

Finalreview/ignore/secrets, commit, directremotefetch/reconcileifneeded,
pushWITHOUTforce, fullSHAremoteMAIN==localverification. Доэтогопубликациюнеобъявлять.

### Финальный light audit перед Git

Root+modelread-only сверили Markdownlinks/fences0missing; 574/494.912/exit0,
GEN18/6medians, campaign10/sourceunchanged370+limited24, IOactualnumbers/falseflag
совпадают сJSON. Rootпросмотрелвсе6own-windowPNG. 3originalusersavesfinalSHA
receiptunchanged. Changed/newprojectfiles121 перечисленыYELLOW_CHANGED_FILES.md;
Token/keypatternscan новыхфайлов0matches(valuesнепечатались), gitignore excludes
saves/.env/venv/cache/.local, resources/settings.json+tests/fixture.jsonнеигнорируются.
ЛокальныеJSONпартии/секреты/кэшинеподготовленыккоммиту. Finalcommit/push/remoteSHA
остаётсяпоследнимшагом; доегоtoolproofпубликацияНЕзаявлена.

## Публикация подтверждена

2026-12-21T09:02:21.403788+00:00

Repository: https://github.com/vladikos31337/strateghi_vith_codex
Branch: main → origin/main. Передpushfetchподтвердилremoteea18; чужихновых
commitsнет, историяпродолженаобычнымfastforward.Безforce/deletedbranches.
Кодовыйcommit: `d804f3f74ec8202fa7f0eed6eb56bd3ca2863dd5`
Message: `Verify yellow campaigns, preserve classic lessons and document measured limits`.
`git push -u origin main` EXIT0; последующий `git ls-remote origin refs/heads/main`
далТОТЖЕполныйSHAчтоlocalHEAD. Workingtreeпослепроверкиclean.
Этотзакрывающийmetadataдокументфиксируетужефактическуюпроверкукодовогоcommit,
неподменяетmeasurement/sourceversionsизотчётов. Егоотдельныйcommitтакжепроверяется
наremoteRootпередфинальнымответом.

Итог: все15selectedID/меню/AIimplemented+functionaltested; CURRENTsample10/370,
574/574tests, limited1508/24, GEN18. Exactmeasurementlimitations MANUALSYNC15.328s,
ASYNCLOADpeak.719>.5FAIL иlatefirstplan65.821s НЕ'исправлены'словами; rawFAIL
иисторическиелогисохранены. PhysicalmanualchecksперечисленывBENCHMARKS_YELLOW.md.
3userSavesSHAunchanged, excludedfromGit. No outstanding implementationID.
