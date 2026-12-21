# Поведение ИИ — исходные и итоговые проверки

Статус:исходнаядиагностика,AFTERещёНЕполучен.
Baselinecommit:ea18e62bb70f779c3797fa72aa93dbd663c56dc3.
Оригинальная рабочая копия не откатывалась;OLDсравниваетсяв.local/yellow_baseline_ea18.

## Точные сценарии до исправления

Plain/noRuins/no rewards,tactician,AI RNG17,workbudget50000.

| Сценарий | ФактическийOLDрезультат |
|---|---|
| A16,fogFalse,bot0,0power3/gold7 | balanced/aggressor/defender1capture+2recruit→gold0;economist2capture→gold1 |
| B32,economist90,fogR2,bot3,3power3 | 1snapshot24captures,gold18;2snapshotТОГОЖЕХОДАещё6→gold0 |
| C12,aggressor0gold,3свои×3vsadjacent5 | планпуст;sharedRuleswitnessреальнособирает7ивыигрывает6vs5 |

## Сравнительные партии (подготовка)

Матрица:seeds101/202/303/404/505,64/100,2симметричныхtactician/balancedбота,
20ownturnsнаside,greenrules/староеразмещениедляOLDиFIXED.
Рельеф:mountains6/64,mines4/64,ruins.01,fogTrue,singleStart,initialGold6.
Сначала собратьOLDнаimmutableexport,затемFIXEDсТЕМИЖЕseed/settings.
ОтдельноYELLOWиограниченный150/8сторонпослеинтеграции.

Метрики:territories/mines/base+effectiveincome/gold/total+fieldarmy/captures/
attacks/firstintelcontact/firstbattle/idles/stopreason+work,settingsиsourcefingerprint.
Пока никакого утверждения об улучшении партий или окончательном балансе нет.

## После исправления точных ошибок на GREEN rules1

A balanced/aggressor/defender/economist:двaбезопасныхзахвата,gold1,area3.
B:30захватоввТОМЖЕownturn1,gold0,триplanningpasses,work1219из50000.
C(явноpillage_loot0,noRuins):двереальныепереброскипо2сохраняютmin1,
attackcell7→отправлено6vs5→цельвзята,найманебыло,казна0.
ОтдельныйCdefaultloot5послебояполучаетлегальные5иодинcapture3—этоне
скрытаядотацияинеподменяетпервичныйnoBonusсценарий.

Headless4+14новыхпроверок;GUI15уникальных:actualqueue/discovery/concentration/
sharedbudget/pausediscard/load/RNGspeed. Полныеpairedcampaignрезультатыещёожидаются.
Исходнаяматрицанаea18:artifacts/yellow_ai_baseline_ea18.json иsummary.md.
