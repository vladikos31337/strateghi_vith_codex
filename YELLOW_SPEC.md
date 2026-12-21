# Этап YELLOW — задача от 21.12.2026

Это задание на реализацию и публикацию, не на предложение плана.
Актуальная папка C:/Users/vlad/Desktop/Войно tkinter; GitHub
vladikos31337/strateghi_vith_codex. Сохранять текущий код/историю/сохранения.
Корень управляет процессом/Git/документами, работа через субагентов.
Не спрашивать разрешения на обычные решения. После каждого этапа запуск работает.

## Порядок (строго)

1. Изучение и воспроизведение старой пассивности.
2. Исправление ИИ на СТАРЫХ правилах, сравнение до/после.
3. Модель конфигурации, настоящее главное меню/пауза/новая партия.
4. Рельеф/снабжение/здания:13,14,15,53,59,60,62.
5. Составы/классы/опыт/окружение:43,44,47,49.
6. Содержание/постоянные маршруты/клавиши/отмена:54,64,28,29.
7. Полная интеграция ИИ/UI/сохранений.
8. Все проверки/замеры/docs/коммиты/push+SHAverification.

Нужно ровно15 жёлтых ID:13,14,15,28,29,43,44,47,49,53,54,59,60,62,64.
Дополнительные обязательные строки YELLOW_PROGRESS:ИИ,Главное меню,Размещение сторон.
Нужны BALANCE_NOTES.md,AI_BEHAVIOR_REPORT.md,README и памятка управления.
Статус по работающему результату, не наличию кнопки/класса/зеркального теста.
При compaction продолжать по YELLOW_PROGRESS и актуальным файлам.

## Сохраняемые возможности/границы

Python/Tkinter, CMD и python neiroset.py. Карты64/100/150(default100), камера,
зум, мини, savedata, туман, группы, fixedNroutes, обучение, hotseat.
Обычные приказы БЕЗ общего лимита/AP/правила1действиеотряда/ход.
Ограничения ТОЛЬКО специальных выстрелов/натиска ниже.
Никаких stationaryartillerytowers63/других будущих механик/четырёхлюдейNEWmode.
Старые4+humanсохранения не переписывать и людей в ботов не заменять.
Не менятьизвестныецены/чистуюпехоту в старом ruleset; новое включать NEWparty.
Неforcepush/неудалятьчужиеветки/файлы. No secrets/localsaves/cache/env вGit.

## Диагностика ИИ (ea18e62bb70f779c3797fa72aa93dbd663c56dc3)

Все3точныхrepro:plain,mountain/mine/ruin densities0,no bonusrewards,
tactician,AI RNG17,workbudget50000,координаты(r,c)0-based.

A:16×16,fogFalse;bot(0,0)3/gold7;enemy(15,15)3.
Old balanced/aggressor/defender:1capture+2recruit=gold0;economist2capture/gold1.
Нужно balanced/aggressor2safeplaincaptures,neutralborderнеобязуетgarrison3.
Настоящаяугрозаконтрпример:guarddefend оправдан.

B:32×32,economist,gold90,fogTrueR2;bot(3,3)3;enemy(31,31)3.
Old1snapshot24captures,gold18;2-йsnapshotбезendTurnещё6;fogFalse30сразу.
Нужно продолжать LEGALLYноворазведаннуюэкспансию вТОМЖЕownturn.

C:12×12,fogFalse,aggressor,gold0;own(3,1)(3,2)(3,3)each3;
enemy(3,4)5 + (11,11)3. Oldplanempty.
Разрешены2из(3,1)в(3,2),затем4из(3,2)в(3,3):attackcell7→взятьdef5.
Нужно реальнаяконцентрация+успешнаяатака сmin1 остатками.

До контакта:экспансия/доход/известныешахты/руины/разведка,неравномерныебесполезныегарнизоны.
После:конкретныенаправления/ударныеармии/тыловыерезервы/выгодныйбой+ответ/
защитаважныхmines/crossings/supply,недостатоксил→готовитьилименятьцель.
Guardзависит отнаблюдаемойугрозы/ценности/задачи. Накоплениеденегтолькосцельювmemory.
Безpingpong/unreachable-repeat/скачущихцелей/пустыхконцовиз-заoldSnapshot.
Aggressorраньшесобираетнаступление,Economistдоходфинансируетвойну,
Defenderважныегарнизоны+контратаки. ВСЕразвиваются,2реальныесложностиNovice/Tactician.
НИКАКИХскрытыхденег/войск/карты/состава/xp/столиц/снабжениявпланировании.
Same faction view+memory+RNG,hiddenchanges→same choice.
Все цены/правилаобщие. Новыйsnapshot после содержательнойпорции допустим.
Бюджет ОБЩИЙнаwholeOWNturn:replan/newSnapshot/accept/rejectНЕсбрасывает;
remaining сохраняется. revision/log/emptyPlanНЕпрогресс. Конечныецели/повторзащита,
Tk-yields; diagnosticsstopreason(no useful/savegoal/worklimit...). No RNGотанимаций.
Queues/cursors/callbackgeneration защитасохранена.

## Главное меню/конфигурация

StartupТОЛЬКОmenu,неhiddenparty/ботов. Continuecurrentpausedsessionelsevalidsave;
Newgame/Load/Tutorial/Settings/Controls/Exit. Читаемыетабы/отступы/scroll/selectedstate.
Newgame tabs:

Players:1human+1..7bots ИЛИ2human+0..6bots,total2..8. Именаhuman;
каждыйbotname/difficulty/personality,ApplyAllBots,summaryчисла/цвета/значки.
DomainvalidationВНЕwidgets:reject0human,3/4humanNEW,0opponent,total>8,
invalidcounttext/modeswitch/applyallнеобходитvalidation. Модельостаетсяarbitrary2..8IDs.

Map:64/100/150;seedgenerate/copytyped123vs"123";single/district;
implementedterrainsettings; REALclose/normal/far placements.
ActualreachableorthogonaldistanceмеждуnearestforeignSTARTAREASвдиапазоне,
nooverlap/path/resources/space2..8;bigworldсблизкимибазамиостаётсяbigworld.
Старыйmin_start_distanceтолькопроверялминимум,НЕновыйэффект.
Separate measurementsdistance/firstintelcontact/firstbattle,необещатьномерхода.
NEWdefaults:100,1human+1bot,tactician,district,CLOSE,fogTrue,YELLOWrules;
extraisolationattritionFalse. Seed/placement/generatorversionpersist.
Generationfailure сохраняетoldsessionиform,заменатолькопослеvalidcandidate.

Rules tab onlyworkingmechanics/options. FuturepartyoptionsНЕтекущая;
loadGREEN→NewGameиспользуетCURRENTYELLOWнеунаследованныйoldruleset.
Сводка иStart/Backвсегдавидимы. Cancelвозвращаетoldpausedsession.

Pause:Resume/Save/Load/Settings/Mainmenu/Exit; agreedboundarystopnextsteps,
сохраняетpendingqueues;resumeнеgrantincome/skipturn. Mainmenu сохраняетсессию.
Loadlistdate/mapsize/sidecomposition/turn+nativefilechoice+corruptionerror.
SavePAUSEDнеждётконцаостановленнойочереди:снимокмеждудействиями.
Hotseatprivacy menus/pause/load/F11НЕобходятcurtain. ANYloaded2humanhumanphase
readyScreenBEFOREprivatefirstdraw. ReadyНЕменяетauthorityphase/queue/income.
Displaysettingssound/speed/window/fullscreen/controlsНЕgameRNG/economy.

## Единые формулы/составы

Rules/sharedbalancetableдляaction/forecast/AI/execute. Числаinitialнастраиваемые,
объяснятьизменениявBALANCE_NOTES,неclaimedbalancedбезpartyruns.
Компактныеоднородныегруппыcount/type/XP/shots/charge илиэквивалент.
Split/merge/move/loadсохраняетчислоКАЖДОГОtype,XP,spentshots/charge.
ФормулаДЕТЕРМИНИРОВАННАЯ,порядокпотерьфиксирован,округлениепослеSUM,
одинаковоеpreview/execute. Pureoldinfantrynomodifiersсохраняетoldruleoutcome.

13 FOREST:passable,income0,+25%EFFECTIVEDEFENSE. НЕдобавитьещёincomingdamage-25.
Densityarea-based,starts/resourcesгарантии. Forest+fortADDITIVE25+25=50%;
veteranнаselfcontribution,flankнаattack;наглядноcard/forecast.

14 SWAMP:ONLYneutralcapturecostmultiplier2→6(coins),income1.
Ownmoves/enemyattackНЕполучаетhidden6fee,NOmovementpoints.
SharedcostGUI/rules/econ/AI.

15 RIVER:WATERimpassable;visiblegeneratedbridges/fordsPASSABLE.
Crossingnumber/locationmaparea+factions,connectstarts/keyresourcesafterwater/mountains.
Allmove/path/supply/AI samepassability. RepairНЕстираетрекивdecorative.
Нетbridgebuild/destroyнужно.

28 KEYS:WASD/arrows,cursorwheel,MMB,SpaceLMBпан;CtrlEnterEND+button;
SPACEaloneNEVERend. F11toggle. Escdialogclose→cancelmode/preview→gamepause;
fullscreenexitpriorityявноописать. CtrlSsave/CtrlOload/CtrlZundoHIRE;
textfieldsCtrlZтекст,никогдаgameactionswhiletyping. Buildingcontext1/2/3fort/barracks/market+hint.
RussianphysicalWASDпамятка.

29 UNDOHIRE:lastnotUSEDrecruitcurrentactor/currentturn,EXACTactualpaidrefund.
Удаляетименнототtype/XP/readiness,нестаруюармию. Movement/shot/combat/support/
dependentaction/reservation/auto-rallyзапрещаетundo;camera/select/panels/previewнеблокирует.
Laterbarracksнепересчитываетoldpaidamount. Save/loadоднократно/refundeligibilitypersist;
endownturn resets.

43 CAVALRY:price4beforebarracks;meleeatk/def1perhorse.
CHARGE+25%ONLYcavattackcontributionfirstOWNmeleevsNOFORT;markparticipatingwarriors,
cancelpreviewнеuses. VsfortNOchargeANDattackcav-25%(DEFsame).
Movement/split/merge/saveНЕrestore;resetONCEbeginnextOWNturn.
Необъявлятьtwo-cellmovementпреимуществомприunlimitedmoves.

44 ARCHERS+FIELDARTILLERY:mobile,prices4/8beforebarracks,rangesorthdist2/3,
oneSHOTperparticipatingcohortwarriorsperOWNturn. VisibleENEMYonly,unseenнеprobe.
MountainsblockLoF EXACTrule inhighlight/forecast/apply. Shootnevercapture,targetmin1.
Meleeatk/defcontribution0.5each(sumTHENround),defineinitialshotdamageintable,
artilleryworthpriceagainstforts. Shotusedonlyperformed,identitycarriessplit/merge/move/
save/resetonlybeginown. No stationarytowers63.

47 XP:survivingACTUALbattleparticipants+oneexperience;noCasualtiesBOTH→noXPfarm;
max1mark/combatincludinginternals. Veteranat3,bonus10%ownatk/def,capnogrowth.
XPbelongsSURVIVORS:10vetsplit4/6=10;4vet+6newmergepreservesheterogeneous.
Losses/upkeepdeficit/undo updateexactwarriors. UI+save+forecast+ranged/routes.

49 FLANK:meleeatk+25%ONCEif3orthPASSABLEneighborcells haveATTACKERwarriors.
Sourcecounts;supportneedsFREEsurplusovermin1. No diagonal/nootherfactions/noimpassable.
AttackingselectedwarriorscountatsourceDESPITEownreservation;otherorders'reservesEXCLUDE.
Otherneighborsactualfree. Norangedbonus. BeforeCASUALTIESsamecontextpreview/apply.
Supportdoesnotmove,butrecenthiresUSEDdependentaction. Highlightdirections.

53 SUPPLY:CURRENTcapital≠historicalstart. Initialonbase. Supplyownorthpassable
pathfromcapitalinclcrossings,roadsNOTrequired. Enemy/neutralbreaks. Isolatedincome0;
marketdoesn'tfix,pillage0alsosuppresses. Layer/cardreason/econreal.
Cachedrecomputeownership/passability/capital. Losecapital→chooseLARGESTownconnectedcomponent:
cells,thenSUMBASEincome,thenstablecoords;choosecellinsideDETERMINISTIC.
No manualcapitalteleport. Nolands→eliminated.
AttritionseparateOFFdefault;ifONisolatedcelllosesONEabovegarrisononceBEGINOWNturn,
documentstabletype/XPcasualtyselection,no loadrepeat/neutralization.

54 UPKEEP:countWARRIORSnotgroups. Field=allwarriors−ownedcells.
Free=10+2*BASEincomeSUPPLIEDANDNOTPILLAGEDcells(BEFOREmarket).
Cost=ceil(max(0,Field−Free)/5). Notflat15. Startown:attrition→income→pay.
Insufficientgold→demobilizeEXCESSreinforcementsstableSAMEhuman/botorder,min1each;
recomputefinalcost,no unpaidinfinitearmy/negativegold/loadrepeat.
Forecastbeforehire/endturnincome/cost/balance/deficitloss;AIshares.

59 FORT:cost8,+25%EFFECTIVEDEFonlyhere.Forest+fort=+50%,veteransselfweight.
UIvalidbuildsites,sharedcombatcav/ranged/flank. No doublecharge/bonus.
CapturePRESERVESfort,olddefenderusesoldfortduringcurrentbattle.

60 BARRACKS:cost8,discount−1PEREACHhire,min1price,nostackrepeat.
Infantryeveryowncellnormal;other3classesONLYbarracks.
Paybuildseparate,updatehireprices/availability+UPKEEPforecast.
RallysendsONLYnewcohortactualtype/XP/readiness,nodup/refundexploit.

62 MARKET:cost10,doubleallowedBASEincomeowncell+4orthOWNneighborsONCE;
overlapsNOTx4. MarketcellSUPPLIED;receiverSUPPLIED+notPILLAGED.
Forest0remains0,noforeignbonus. Build/captureforecastimmediate,NOcashgrantuntilnextincome.
Econsourcearticlesmatch;AIpayback/defend,notspamvsarmy.

64 FREELOGISTICS:"Дороги и снабжение фронта":source/dest+RESERVEbyCOMPOSITION,
visibleOWNpassablepathpersist. ONCEfixedOWNturnphase sendFREEsurplusoverreserve.
enable/pause/editreserve/delete,blockedreasonandpause;rerouteONLYown.
Rallynewhiresvspermanentsurplus shareexactreservationsno double.
ALLdispatchesfromINITIALPHASEsnapshot,newARRIVALSneverredispatchedTHISphase.
Reject/pausecyclesdeterministically. No harvestingintermediategarrisons.
types/XP/shots/chargepreserved. Humanmanualmovesstillfree.
No paiddecorativelines/fake3tilemoves. AIusesfrontsupplies.

## Здания/началoхода

OneMAJORslotpercell:fort/barracks/market/oldwatchtower. Preserveoldtowers.
Road/crossingseparatelayer;explicitruinbuildrule. Payonce,capturedkeeps,
no freepriceRefund/no immediateincomeonbuild.
EXACTownbeginpipeline(savecompletedsubphasetokens):
1ownership+supply;2optionalattrition;3income;4upkeep+deficit;
5armies/reservations/ordersreconcile;6ONCEresetshotscharge;
7permanentlogisticsINITIALsnapshot;8opencontrol.
InvalidordersPAUSEreason,no silentlyreplacinglostreservedwarriors.
Resume/loadNOrepeatcompletedphases. FirstpartystartNOextra initialincome.
HotseatcoverBEFOREincomingplayeractionsrender.

## Совместимость

Versionrules/generator/save. OldcompatiblecontinuesSAVEDruleset,oldcountsinfantryXP0;
no regen/riverinjection/supplyupkeepautoswitch. NewpartyfreshcurrentYELLOWafteroldload.
Persistbuildings/capitals/compositions/XP/specialreadiness/logistics/settings/AIqueue/
wholeturnremainingbudget/undohire/subphaseprogress.
Atomic/ring/stalecallbackguards;fullyvalidatecandidateTHENswap.Erroroldsessionavailable.
No multipleloopsfrommenus. ManualIOstatevisible+noconcurrentmutations;no unmeasuredpauseclaims.

## Проверки/отчёт

ThreeAIreproA/B/C+actualthreatcounterexample;no3OWNturnidlewithresources/safeoptions;
reasonablebankgoalexplicit. SAMEseed/modelOLDvsFIXEDoldrulesplacementFIRST,
thennewYellow. MIN5fixedseeds64+100,UPTO20OWNturns/side;bounded150/8extra.
Reportareas/mines/baseeffectiveincome/gold/fieldarmy/captureattack/contact/battle/idle/
stopreason,seed/settings. NotournamentUSERmode,notjustmoreunittests.
Allnewclasses/buildings/supply+upkeep/ranged/charge/flank/roadsactuallyusedbyAI,
honestviewofenemydata,nocheats.Rangedbeforemelee,restorevaluablecutoffsifprofitable.
Interactionsforest+fort+flank/swampAI/waterbridgepath+supply/capitalrelocate/markets/
pillage/discountEXACTundo/deficitreserved/splitshots/movecharge/saveXP/crosslogistics/
intermediate-phasecheckpoint. OldfixedN8/4/2send5→3/4/7muststay.
GUImodes1+1/1+7/2+0/2+6;reject0/3/4human/noenemy/>8;
menustart/nohiddenparty/cancel/pauseAIroute/savepaused/resume/badload/mainreturn/
fullscreen/textinputprivacy/loadedhumanreadybeforefirstdraw.
Realclose/normal/fardistancesreportNOTpromisedturns. RealTkonlyclaimifrun.
No wholeCanvasrebuildhover;overviewaggregation. MeasureAI/UI/saveIOslices,
no FPSclaimswithoutmeasuring. Don'tdeletefails/raisewaitsforever.
Physicalwheel/MMB/touchpad,DPI/multimonitors/audio/otherOSmanualexplicit.
EndreportbehaviorA/B/C+campaignstats,menus,all15status,realchecks+limits,launch,
quickmanualpartychecks,branch/SHA/publishedlink. VerifylocalSHA=remoteSHAafterpush.
