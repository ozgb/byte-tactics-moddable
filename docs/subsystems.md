# Subsystems

This file is the draft interface of each subsystem, from the coupling map of #128 (part of #6). For the nine subsystems that have a module issue (#9 and #11 to #18) it gives the entry points, the imports (calls out to other subsystems) and the sim read and write sets, so each issue starts from a draft rather than from the source. The issue's own text wins where the two differ, and each section ends with open questions where the data shows a coupling the issue did not expect.

Nothing here is typed by hand except the prose. Every list and count comes from the tool:

```sh
uv run tools/coupling.py                      # regenerate data/subsystems.csv (keeping override) and data/coupling.csv
uv run tools/coupling.py --check              # fail if either file differs from what the tool regenerates (CI runs this)
uv run tools/coupling.py --summary [NAME ...] # print entry points, imports and sim items per subsystem
```

To browse the same data with the source beside it (the subsystem map, a flow chart and call graph for each function, and who reads and writes each global and field), run `uv run tools/codemap.py`: it serves an interactive view on 127.0.0.1 and opens it in a browser.

The inputs are `data/rwsets.csv`, `data/hazard_edges.csv` and `data/state_classes.csv` (see `docs/state.md`); the tool's docstring has the rules that assign a function to a subsystem. The 7282 functions of `data/rwsets.csv` are in 22 subsystems, and the sim items are the rows of `data/state_classes.csv` of class `sim` or `mixed`, plus the struct fields classified the same way. A call or a shared item counts functions of the calling subsystem, not call sites.

The subsystems and the issue each maps to:

| subsystem | functions | issue |
|---|---|---|
| [wind_meteors](#wind_meteors) | 16 | #9 |
| [economy](#economy) | 53 | #11 |
| [features](#features) | 57 | #12 |
| [ai](#ai) | 138 | #13 |
| [pathfinding](#pathfinding) | 149 | #14 |
| [weapons](#weapons) | 120 | #15 |
| [targeting](#targeting) | 15 | #16 |
| [los_radar](#los_radar) | 115 | #17 |
| [orders](#orders) | 253 | #18 |
| [units](#the-remaining-subsystems) | 151 | none yet |
| [players](#the-remaining-subsystems) | 153 | none yet |
| [map](#the-remaining-subsystems) | 82 | none yet |
| [mission](#the-remaining-subsystems) | 48 | none yet |
| [scripts](#the-remaining-subsystems) | 93 | none yet |
| [movement](#the-remaining-subsystems) | 173 | none yet |
| [network](#the-remaining-subsystems) | 342 | none yet |
| [game](#the-remaining-subsystems) | 451 | none yet |
| [harness](#the-remaining-subsystems) | 1499 | none yet |
| [presentation](#the-remaining-subsystems) | 1432 | none yet |
| [platform](#the-remaining-subsystems) | 1546 | none yet |
| [seams](#the-remaining-subsystems) | 227 | none yet |
| [files](#the-remaining-subsystems) | 169 | none yet |

The eleven subsystems without a module issue are described briefly [below](#the-remaining-subsystems). #10 (per-module replay tests) uses all of them.

How to read a section. **Entry points** are the phase roots the subsystem holds and the functions other subsystems call, with the callers. The main loop and the frame handlers (`MainLoopTick`, `RunGameSteps`, `UpdateFramePacing`, `BattleFrame`, `EndGameFrame`, `MainFrameTick`) are in `game` by `override`, although most are in presentation folders (`src/ingame/`), so a phase root has callers in `game`, not in `presentation`. **Imports** are the functions it calls in other subsystems, by target. **Sim writes** and **sim reads** list items with their class from `data/state_classes.csv`. Lists are cut to the twelve most used named items. "Named" leaves out the shared value types (`Vec3`, `Point`, `Point16`, `Fixed`) and the per-file copies of a struct that the source declares several times (a name ending in an address, such as `Proj_0049c740`).


## wind_meteors

Issue #9. 16 functions. `UpdateWind`, `UpdateMeteors`, `Apply` (the inbox of the meteor set-up and console events), the meteor parameters and their save and load (`src/map/meteors.cpp`, plus `UpdateWindOnStream` in `src/game/game_state.cpp`).

Coverage: 100.0% of functions (16 of 16), 98.0% of lines, 75.0% of branches; 0 live function no scenario enters, and 0 more are dead (data/coverage.csv).

**Live functions no scenario enters** (0 of 16 after `combat-deaths`, `meteors-earthquake` and `meteors-hailstorm` (#419) and `save-midgame` (#422), and `load-midgame` (#442), and the six `console-` scenarios (#445); 16 are entered, 100.0%), by reason:

- Entered by the native modules: all 16, `UpdateMeteors`, `UpdateWindOnStream` and `WindMeteorsApply` among them. The coverage run plays the modules as native code (`BT_NATIVE_MODULES=1`, #1411), because a module in WASM counts nothing in the exe's profile, so every scenario enters the native copies. The console's `meteor` commands are events since #970: `CmdMeteor` is game code that publishes them, and `console-features` (#445) enters it and, through `WindMeteorsApply`, `StartMeteorShower` (`meteor` and `meteor 1`).

**Entry points.** Phase roots: `UpdateWindOnStream` (the `UpdateWind` slot) and `UpdateMeteors`, both called through the scheduler (`SchedWindPhase`, `SchedMeteorsPhase`), which delivers the inbox through `Apply` first. `UpdateWindOnStream` is also called from `LoadBattleAssets` (game).

8 functions are called from other subsystems. The most called, with their callers:

- `EmptyShutdownPreCleanup` (1 from game)
- `InitMeteors` (1 from game)
- `LoadMeteorDefaults` (1 from mission)
- `LoadMeteors` (1 from game)
- `SaveMeteors` (1 from game)
- `UpdateMeteors` (1 from game)
- `UpdateWindOnStream` (2 from game)
- `WindMeteorsApply` (1 from seams)
- By calling subsystem (functions called): game 6, mission 1, seams 1

**Imports.** 17 functions of 5 subsystems, by target, each with the number of functions it calls there:

- platform (10): `BuildDataPath`, `FatalError`, `RandomInt`, `TdfFile::LoadFile`, and 6 more
- files (3): `HapiBank::OpenAccount`, `HapiBank::GetIntegerItem`, `HapiBank::SetIntegerItem`
- game (2): `EmitFrom`, `GameRand`
- seams (1): `FindWeaponByNameNative`
- weapons (1): `FindWeaponByName`

**Sim writes.** 36 items in all, 31 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`g_meteorActive` (sim); `g_meteorNextHitTime` (sim); `g_meteorNextStrikeTime` (sim); `g_meteorOrigin` (sim); `g_meteorStrikeEndTime` (sim); `g_meteorTarget` (sim); `g_meteorsEnabled` (sim); `Game::windCounter` (sim); `Game::windDirection` (sim); `Game::windEnabled` (sim); `Game::windSpeed` (sim); `Game::windStrength` (sim)

**Sim reads.** 14 items only read, 14 named. The most used (`g_game`, the root pointer, left out):

`Game::ticks` (mixed); `Game::height` (sim); `Game::width` (sim); `Seams::weapons` (sim); `g_meteorWeaponName` (sim); `g_emptyText` (sim); `Game::weapons` (sim); `MeteorShowerParams::weapon` (sim); `WindMeteorsParams::params` (sim); `WindMeteorsSpawn::h` (sim)

**Draft interface.**

- Exports: 8 functions (the two phase roots, `InitMeteors`, `LoadMeteors` and `SaveMeteors` for game, `WindMeteorsApply` for the scheduler, which delivers the map's set-up and the console's `meteor` commands as events, and `LoadMeteorDefaults` for map).
- Needs from seams: 17 functions in platform, files, weapons, game, seams.
- Owns: 26 named sim items that only this subsystem writes, for example `g_meteorActive`, `g_meteorNextStrikeTime`, `g_meteorNextHitTime`, `g_meteorOrigin`, `g_meteorStrikeEndTime`.
- Shares: 5 named sim item that other subsystems also write, for example `Game::windCounter`.
- Pilot fit (#9): Most of its imports are platform (TDF parsing, `RandomInt`, `FatalError`, the `HapiBank` account store). The only sim seam is weapons (`FindWeaponByName`); a meteor that falls reaches weapons as a SPAWN effect through the scheduler (`WindMeteorsEmit`, its own wrapper of `EmitFrom`).
- The wind output is in `Game` fields (`windSpeed`, `windDirection`, `windFraction`, `windVelX`, `windZ`) that only this module writes but units, economy, features and presentation read. The meteor schedule is in `g_meteor*` statics, which must move into the state block (#7).

**Open questions.**

- A meteor reaches `SpawnProjectile` through the scheduler's SPAWN effect, not a call; the weapons subscriber of that effect is the one place where wind_meteors' output enters another sim subsystem.
- `RandomInt` is counted as a platform import but draws from a game-logic stream (#3). Should the random streams be an engine service in the seam list instead?

## economy

Issue #11. 53 functions. Economy is on interface 5.0 behind the scheduler (#937, #1009): the per-unit resource accounts are private to the module, in a region the engine allocates at the size `RegionSize` asks for and hands to `Init`, and every write another subsystem makes to economy's state is an event (an `EconomyEventHeader` and its kind's payload) that the scheduler (`src/game/scheduler.cpp`) applies through `Apply`. Economy reaches the rest of the game through a world view (`src/seams/economy_world.cpp`) and hands its effects (cloak, extractor speed, sharing) back through `Emit`. The module holds the income step `EconomyUpdatePlayer`, metal extraction, resource sharing and the share console commands (`src/game/economy*.cpp`, `share_commands.cpp`).

Coverage: 96.4% of functions (53 of 55), 92.2% of lines, 74.2% of branches; 2 live functions no scenario enters, and 3 more are dead (data/coverage.csv).

**Live functions no scenario enters** (2 of 55 after `conditions-dark-side` and `conditions-shore-to-shore` (#420) and `save-midgame` (#422), and `load-midgame` (#442), and the six `console-` scenarios (#445), and `share-metal`, `share-energy` and `share-all` (#953); 53 are entered, 96.4%), by reason:

- Test only (1): `EconomyWriteState`. The seam's `WriteState` writes economy's report (record 34, `economyState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- No caller in the game (1): `RequestMetalOn`. `Apply` grants a REQUEST for metal alone through it, but the game requests only energy, or energy and metal together.
- Entered by the console: `CmdNoEnergy`, `CmdNoMetal`, `CmdSetShareEnergy`, `CmdSetShareMetal`, `CmdShareAll`, `CmdShareEnergy`, `CmdShareMetal` and `UnitResources::SpendMetal` (through `TransferMetal`, console `Give`). `console-economy` (#445) types them; the share commands do nothing without a network game (`netGameFlags & 1`), so they change no hashed field.
- Entered by the shutdown: `EconomyShutdown` (the seam's `Shutdown`, called from `ShutdownIngameSystems`), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: `EconomyUpdateResourceSharing`, called from `RunGameSteps` only when `showStats` is set and the packet manager is in use, and it returns at once unless `netGameFlags & 1` (a network game). A test-mode run with a remote slot (`player<N>.remote`, the `share-` scenarios of #953) takes both branches too. The per-tick income step `EconomyUpdatePlayer` is not a root: the scheduler's players phase (`SchedPlayersPhase`) calls it, so most of the economy runs inside the players phase.

20 functions are called from other subsystems. The most called, with their callers:

- `EconomyRequestGranted` (2 from units, 1 from orders, 1 from seams)
- `EconomyUnitAccount` (1 from presentation, 2 from units)
- `EconomyRegionSize` (1 from game)
- `CmdNoEnergy` (1 from platform)
- `CmdNoMetal` (1 from platform)
- `CmdSetShareEnergy` (1 from platform)
- `CmdSetShareMetal` (1 from platform)
- By calling subsystem (functions called): platform 9, game 5, seams 4, units 2, ai 1, harness 1, orders 1, presentation 1

**Imports.** 24 functions of 4 subsystems, by target, each with the number of functions it calls there:

- seams (15): `WorldAllied`, `WorldCellMetal`, `WorldDifficulty`, `WorldEmit`, `WorldFirstUnit`, `WorldLastUnit`, `WorldNextUnit`, `WorldPlayerInfo`, `WorldSharingEnabled`, `WorldTick`, `WorldTide`, `WorldTypeInfo`, `WorldUnitInfo`, `WorldUnitSlot`, `WorldWind` (the world view)
- game (6): `IsPlaying`, `LosRadarPublishShareMapping`, `LosRadarPublishShareRadar`, `PlayersPublishSetStore`, `RecordMessage`, `SimBlockTrack`
- network (2): `BroadcastPlayerInfo`, `SendShareMapInfo`
- platform (1): `CommandArgs::GetIntArg`

**Sim writes.** 41 items in all, 41 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`Player::energy` (mixed); `Player::metal` (mixed); `Player::energyCapacity` (sim); `Player::energyIncome` (sim); `Player::energyUsage` (sim); `Player::energyWasted` (sim); `Player::metalCapacity` (sim); `Player::metalIncome` (sim); `Player::metalUsage` (sim)

**Sim reads.** 75 items only read, 75 named. The most used (`g_game`, the root pointer, left out):

`Player::active` (mixed); `Player::type` (mixed); `Game::players` (sim); `Game::localPlayer` (mixed); `Game::netGameFlags` (mixed); `Player::index` (mixed); `Player::info` (mixed)

**Draft interface.**

- Exports: 20 functions (`UpdatePlayerEconomy`, `UpdateResourceSharing`, the spend and request calls (`UnitResources::SpendEnergy`, `SpendMetal`, `RequestEnergy`, `RequestEnergyAndMetal`), `GetEnergyUse` (ai) and `UpdateMetalExtraction` (units)).
- Needs from seams: 24 functions in seams, game, network, platform.
- Owns: 17 named sim items that only this subsystem writes, for example `UnitResources::energyUse`, `UnitResources::player`, `UnitResources::metalUse`, `PlayerInfo::shareMetal`, `UnitResources::energyUsePaid`.
- Shares: 24 named sim items that other subsystems also write, for example `Player::energy`, `Player::metal`, `Player::energyCapacity`, `Player::metalCapacity`, `Player::shareEnergy`.
- `Player::energy` and `Player::metal` are written by four subsystems (economy, game, players, presentation; class `mixed`), so the economy module cannot own them alone. The statistics (`energyWasted`, `totalMetalProduced` and the rest) are also written by network and players.
- Economy sends packets (`SendPacketToPlayer`, `BroadcastPlayerInfo`, `AddMessage`) and starts COB scripts (its EXTRACTOR effect, which scripts' inbox turns into a script start); the packets are candidates for events instead of imports.

**Open questions.**

- Which subsystem owns the per-player account fields? A state-block struct for the accounts that economy writes and players and network only read would match the data better than the `Player` struct.
- Resolved by #965: the sharing of vision is los_radar's. `ShareAll` publishes SHARE_MAPPING and SHARE_RADAR to los_radar's inbox, and economy imports nothing from los_radar (`docs/los-radar-interface.md`).

## features

Issue #12. 57 functions. `UpdateFeatures` and feature loading, spreading, burning, reclaim and wreckage (`src/map/features*.cpp`).

Coverage: 100.0% of functions (55 of 55), 90.7% of lines, 77.8% of branches; 0 live functions no scenario enters, and 4 more are dead (data/coverage.csv).

**Live functions no scenario enters** (0 of 55 after `combat-deaths`, `meteors-earthquake` and `meteors-hailstorm` (#419) and `save-midgame` (#422), and `load-midgame` (#442), and `mission-defeat`, `mission-victory` and `mission-radius` (#444), and the six `console-` scenarios (#445); 55 are entered, 100.0%), by reason:

- Entered by the console: `CmdBurnAll`, `CmdBurnOne`, `CmdFeature` and `RemoveAllFeatures`, by `console-features` (#445).
- Entered by the shutdown: `FreeFeaturePool` (called from the line-of-sight teardown), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: `UpdateFeatures`, called from `RunGameSteps`.

28 functions are called from other subsystems. The most called, with their callers:

- `GetCellFeature` (1 from game, 1 from map, 1 from orders)
- `DamageFeature` (1 from network)
- `CmdBurnAll` (1 from platform)
- `CmdBurnOne` (1 from platform)
- `CmdFeature` (1 from platform)
- By calling subsystem (functions called): game 13, los_radar 4, network 3, platform 3, seams 3, orders 2, map 1, players 1, units 1

**Imports.** 59 functions of 10 subsystems, by target, each with the number of functions it calls there:

- game (20): `EconHandleOf`, `EconPublish`, `FeaturesHeaderOf`, `FeaturesPublishPlaceAt`, `FeaturesPublishRemoveAll`, `FeaturesPublishRemoveAt`, `GameRand`, `LoadAddress`, `LoadDataStoreByte`, `LoadGetGafSequenceFrame`, `LoadInitGafSequence`, `LoadNative`, `LoadStepGafSequence`, `RecordSoundAtName`, `RecordTimedSubParticles`, `RecordWhiteSmoke`, `SchedFeaturesPhase`, `SchedPublish`, `SimAllocTagged`, `SimRealloc`
- platform (15): `TdfRecord::GetFieldString`, `RandomInt`, `TdfFile::~TdfFile`, `operator delete`, and 11 more
- files (9): `HapiBank::GetBoxSize`, `HapiBank::OpenAccount`, `HapiBank::OpenNamedBox`, `HapiBank::SeekBox`, and 5 more
- seams (5): `GetGameTypeNative`, `GetCellMeanHeightNative`, `FindWeaponByNameNative`, `CountMissionFeaturesNative`, `GetMissionFeatureNative`
- network (4): `NetSendFeatureHit`, `NetSendFeatureKilled`, `NetSendFeatureBurning`, `NetSendFeatureReclaimed`
- presentation (2): `FindGafEntry`, `LoadGaf`
- harness (1): `HarnessFeaturesEvent`
- los_radar (1): `GetMapCell`
- map (1): `GetGroundHeight`
- scripts (1): `ObjectStateSize`

**Sim writes.** 106 items in all, 100 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`Cell::spot` (mixed); `Cell::flags` (mixed); `Spot::damage` (mixed); `Spot::feature` (mixed); `Spot::used` (mixed); `Cell::feature` (mixed); `Coord::value` (sim); `Feature::object` (mixed)

**Sim reads.** 88 items only read, 88 named. The most used (`g_game`, the root pointer, left out):

`LosRadarSeam::GetMapCell` (sim); `Seams::los_radar` (sim); `Game::width` (sim); `Game::cells` (mixed); `g_emptyText` (sim); `Feature::name` (sim); `Game::height` (sim); `Game::spots` (sim); `Seams::map` (sim); `Feature::flags` (sim); `Feature::footprint` (sim); `Spot::anim` (sim)

**Draft interface.**

- Exports: 28 functions (`UpdateFeatures`, the cell accessor `GetCellFeature`, `PlaceFeature` (los_radar, units), `DamageFeature` (weapons, network), `ReclaimFeature` (orders), and the load, save, pool and file-list calls from game and los_radar).
- Needs from seams: 59 functions in platform, game, files, network, presentation, seams, harness, los_radar, map, scripts.
- Owns: 95 named sim items that only this subsystem writes, for example `Game::features`, `Game::featureCount`, `Pool::entries`, `Cell::spot`, `Spot::feature`.
- Shares: 5 named sim items that other subsystems also write, for example `Cell::feature`, `Cell::flags`.
- It imports from presentation (`EmitWhiteSmoke`, `PlaySoundAtByName`, the GAF loaders). Sim code that draws or plays sound has to raise events instead (#22).
- Features and weapons call each other: features calls `ApplyAreaDamageAt`, weapons calls `DamageFeature`. `Cell::feature` is also written by los_radar (`ClearFeature` is in `line_of_sight.cpp`, so it is los_radar by file).

**Open questions.**

- `ClearFeature` is a feature operation in a LOS file. Should it move to features, which would remove the second writer of `Cell::feature`?
- `Cell::spot`, `Cell::offsetX` and `Cell::offsetY` are written here and read by los_radar, map, orders and weapons. Are they feature state or part of the cell record that map owns?

## ai

Issue #13. 138 functions. The computer player: `UpdatePlayerAI`, build ratings, weight scripts and squads (`src/ai/ai_player*.cpp`, `player_ai.cpp`, `ai_profile.cpp`, most of `src/units/squads.cpp`).

Coverage: 87.7% of functions (107 of 122), 84.3% of lines, 79.2% of branches; 15 live functions no scenario enters, and 31 more are dead (data/coverage.csv).

**Live functions no scenario enters** (15 of 122 after #420 and `console-sight` (#445); 107 are entered, 87.7%), by reason:

- WASM modules only (1): `ResetAIPlayers` (the ai seam's load-class slot, `wasm/modules.json`). Only the WASM module's mode enters it, and the coverage run plays the modules as native code (#1411). `console-sight` (#445) enters `ResetAIUnitTables`, which it calls, through the event RELOAD_PROFILES (console `ReloadAIProfiles`), and `ai-react` enters `DumpPlayerAI` (console `PrintWeights`).
- Network only (2): `ProtectUnitDefsReadOnly` and `ProtectUnitDefsReadWrite`. Only `UnitSync::ApplyToUnitTypes` calls them.
- Test only (11): `AiWriteState`, `??$AiWriteRawVector@E@@YGXPBUStateWriter@@PBD1AAV?$BlockVector@E@@I@Z`, `??$AiWriteRawVector@F@@YGXPBUStateWriter@@PBD1AAV?$BlockVector@F@@I@Z`, `??$AiWriteRawVector@UBuildRatingWeights@@@@YGXPBUStateWriter@@PBD1AAV?$BlockVector@UBuildRatingWeights@@@@I@Z`, `??$AiWriteRawVector@UKeyedCell@@@@YGXPBUStateWriter@@PBD1AAV?$BlockVector@UKeyedCell@@@@I@Z`, `??$AiWriteRawVector@UPercentByte@@@@YGXPBUStateWriter@@PBD1AAV?$BlockVector@UPercentByte@@@@I@Z`, `??$AiWriteRawVector@UUnitTypeInt@@@@YGXPBUStateWriter@@PBD1AAV?$BlockVector@UUnitTypeInt@@@@I@Z`, `AiPlayerSlotOf`, `AiWritePlayerAI`, `AiWriteTimer` and `WriteAiRecords`. The seam's `WriteState` and its helpers write ai's report (record 43, `aiState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- Needs a case no scenario sets up yet (1): `IsExplored` (a static in `ai_player.cpp` that only `SpatialTimer::OnTimer` calls). It is not an inlined copy of a function that is entered elsewhere: the other `IsExplored` statics in the tree take other argument types and are other functions, and coverage counts an inlined body at its source. `OnTimer` returns before it when the spatial group (group 9) holds no unit, so a scenario needs an AI whose script gives that group units.
- Entered by the shutdown: `DestroyPlayerAI`, `FreeSquads`, `SquadManager::DeleteTimers` and `SquadTimer::~SquadTimer`, all four called from `FreePlayers`, which `ShutdownIngameSystems` calls, by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: none. `UpdatePlayerAI` and `UpdateSquads` (3.1c's `SquadManager::TickIfActive`) are run by the scheduler's players phase (`SchedPlayersPhase`), in each player's turn, after ai's inbox is delivered (#968, `docs/ai-interface.md`).

21 functions are called from other subsystems. The most called, with their callers:

- `AiApply` (1 from seams)
- `CopyDwordPair` (1 from platform)
- `CopyOneByte` (1 from platform)
- `UpdatePlayerAI` (1 from game)
- By calling subsystem (functions called): players 6, game 4, seams 4, network 2, platform 2, presentation 2, harness 1

**Imports.** 39 functions of 8 subsystems, by target, each with the number of functions it calls there:

- platform (20): `RandomInt`, `operator new`, `CommandArgs::InitArgs`, `ExecuteCommandText`, and 16 more
- seams (7): `ScheduleTargetingTargetUnit`, `ScheduleTargetingFind`, `GetGameTypeNative`, `GetNameSlotNative`, `ScheduleMapCanBuildAt`, `ScheduleMapCanPlaceUnitFootprint`, `UnitTypeSetAddTypeOrCategoryNative`
- game (4): `AiEventSize`, `Game::SlotOf`, `RecordBuildQueueSound`, `SimAllocTagged`
- los_radar (4): `GetMapCell`, `GetSeenUnitsInRadius`, `IsPointVisible`, `IsUnitVisibleToPlayer`
- economy (1): `GetEnergyUse`
- files (1): `HAPI_LoadFile`
- orders (1): `GetOrderFlags`
- 1 smaller target: weapons (1)

**Sim writes.** 33 items in all, 28 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`SquadTimer::next` (sim); `PlayerAI::lastTick` (sim); `SquadManager::countdown` (sim); `Player::groups` (mixed); `SquadManager::cursor` (sim); `SquadManager::nextAction` (mixed); `g_aiCommandsEnabled` (sim); `PlayerAI::builders` (sim); `PlayerAI::centre` (sim); `Squad::index` (sim); `Squad::spare8` (sim); `Squad::spareC` (sim)

**Sim reads.** 128 items only read, 127 named. The most used (`g_game`, the root pointer, left out):

`Game::defs` (mixed); `Game::ticks` (mixed); `Game::unitDefCount` (mixed); `Unit::def` (mixed); `UnitDef::flags1` (mixed); `MissionParams::surfaceMetal` (sim); `Player::index` (mixed); `Player::type` (mixed); `Seams::mission` (sim); `Unit::player` (sim); `Player::active` (mixed); `Player::unitsBegin` (mixed)

**Draft interface.**

- Exports: 21 functions (`UpdatePlayerAI`, `SquadManager::TickIfActive`, the create, reset and destroy calls from game, `Apply` for the events of weapons, units and the engine (`docs/ai-interface.md`); since #991 it exports no query another subsystem calls: the unit index and its queries are los_radar's and the factory list units').
- Needs from seams: 39 functions in platform, seams, game, los_radar, economy, files, orders, weapons.
- Owns: 21 named sim items that only this subsystem writes, for example `g_playerAI`, `SquadManager::timers`, `SquadTimer::next`, `SquadManager::player`, `g_aiCommandsEnabled`.
- Shares: 7 named sim items that other subsystems also write, for example `Unit::group`.
- It acts through other modules: effects to orders (ADD_ORDER, QUEUE_BUILD, ATTACK, STOP, HIT) and units (NOTIFY_REFS, ACTIVATE, SET_STATES), and intents to targeting. Its own sim writes are few.
- Its read set is wide (items of `Unit`, `UnitDef`, `Player` and `Game`). A read-only view of the state block fits it better than a getter per field.

**Open questions.**

- The AI calls the pathfinder's open-list heap (`MakeHeap`, `PopHeapFirst`). Is that heap a pathfinding export or shared library code?
- `operator-` is used by orders. Does it belong in a shared maths seam instead of ai? (`GetFactoriesInRadius` moved to units in #991.)

## pathfinding

Issue #14. 149 functions. The search in `src/ai/pathfind*.cpp`: per-player cost tables, the node budget, the open heap and the grid.

Coverage: 91.1% of functions (72 of 79), 83.3% of lines, 69.1% of branches; 7 live functions no scenario enters, and 10 more are dead (data/coverage.csv).

The HPA* demo of `src/ai/pathfind_hpa.cpp` (#930) is counted apart, with the reason `demo: hpa` in `data/coverage.csv` (see Coverage): its 60 live functions are in none of these counts. The idle ai demo of `src/ai/ai_idle.cpp` (#968) is counted apart in the same way, with the reason `demo: idle ai`.

**Live functions no scenario enters** (7 of 79 after #421; 72 are entered, 91.1%), by reason:

- Unreachable (2): `Pathfinder::RemoveNode` and `OpenHeap::SiftDownInline`. `RunSearches` is the only caller of `RemoveNode`, and it zeroes `topPopped` just before the `if (!topPopped)` that guards the call, so the call is dead code in 3.1c. `SiftDownInline` is called only by `RemoveNode`.
- Test only (5): `PathfindingWriteState`, `WriteNodes`, `WriteCells`, `OwnNodeIndex` and `NodeIsLive`. The seam's `WriteState` and its helpers write the pathfinder's report (sections 16 and 17), which the harness dumps but does not hash, and only at the tick `-testdump` names: `tools/tracediff.py` passes it at a divergence, and the coverage run does not. A run of `conditions-shore-to-shore` with `-testdump 60` enters all five.
- Entered by the shutdown: `PathfindingShutdown` (the seam's `Shutdown`, called from `ShutdownIngameSystems`), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: none. `PathfindingStep` and `PathfindingPoll` are called by `UpdatePlayers` (players).

18 functions are called from other subsystems. The most called, with their callers:

- `PathfindingOnMapCellsChanged` (2 from game)
- `AdjustHeap` (2 from platform)
- `PathfindingCancel` (2 from movement)
- `PathfindingDebugCell` (1 from presentation)
- By calling subsystem (functions called): game 11, movement 4, harness 1, platform 1, presentation 1

**Imports.** 22 functions of 3 subsystems, by target, each with the number of functions it calls there:

- seams (17): `WorldBeginSearch`, `WorldEndSearch`, `WorldFirstUnit`, `WorldInBounds`, and 13 more
- platform (4): `PathGoalCells`, `PathGoalContains`, `PathGoalDistance`, `operator new`
- game (1): `SimSetSearchSteps`

**Sim writes.** 254 items in all, 252 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`Node::index` (sim); `PathCell::flags` (sim); `OpenHeap::count` (sim); `OpenHeap::freeHead` (sim); `OpenHeap::topPopped` (sim); `Pathfinder::object` (mixed); `Pathfinder::owner` (mixed); `OpenHeap::used` (sim); `PathCell::dir` (sim); `Pathfinder::steps` (sim); `NodeData::f` (sim); `NodeData::g` (sim)

**Sim reads.** 50 items only read, 50 named. The most used (`g_game`, the root pointer, left out):

`Pathfinder::grid` (sim); `PathWorldView::Pass` (sim); `PathWorldView::InBounds` (sim); `PathWorldView::Seen` (sim); `PathWorldView::PlayerCount` (sim); `PathWorldView::UnitState` (sim); `Game::height` (sim); `Game::width` (sim); `NodeData::pos` (sim); `PathUnitState::footprintX` (sim); `PathRequest::goal` (sim); `PathWorldView::Tick` (sim)

**Draft interface.**

- Exports: 18 functions (`PathfindingStep` and `PathfindingPoll` (players), `PathfindingSubmit` and `PathfindingCancel` (orders), `PathfindingOnMapCellsChanged`, the route of map's CELLS_CHANGED (game's scheduler)).
- Needs from seams: 22 functions in seams, platform, game.
- Owns: 250 named sim items that only this subsystem writes, for example `OpenHeap::items`, `OpenHeap::pool`, `Node::index`, `OpenHeap::count`, `Grid::dirty`.
- Shares: 2 named sim items that other subsystems also write, for example `Grid::cells`, `Grid::width`, `Grid::count`, `Grid::height`.
- Few functions are called from outside, so the entry side is small. The import side is the world view (`PathWorldView`, filled in `src/seams/pathfinding_world.cpp`) and the goal geometry (`PathGoalContains`, `PathGoalDistance` and `PathGoalCells`, which orders and the search share). The search calls nothing in orders: a request carries its goal as data and the results come back as events that orders applies.
- The budget (`Pathfinder::budget` and the per-player counters in the region) is state this module writes alone; the trace hashes the events it delivers (section 32) and only dumps this state, through `PathfindingWriteState`.

**Open questions.**

- `Grid::cells`, `width` and `height` show as written by pathfinding, los_radar and map. Either `Grid` is one name for unrelated structs (type-wide evidence) or there is a real shared grid; a clang layout run would tell.

## weapons

Issue #15. 120 functions. `UpdateProjectiles`, `UpdateExplosions`, `UpdateUnitWeapons`, ballistics, damage and the weapon definitions (`src/weapons/*.cpp`).

Coverage: 91.5% of functions (107 of 117), 91.5% of lines, 75.9% of branches; 10 live functions no scenario enters, and 19 more are dead (data/coverage.csv).

**weapons, functions no scenario enters** (10 of 117 after the scenarios of `reference/scenarios/`; 107 are entered, 91.5%), by reason:

- Shutdown only (1): `DebrisCache::FreeBuffer`. It is called from `FreeMemoryCache`, the `atexit` handler `InitMemoryCache` registers. The profile is written by the `atexit` handler `HarnessInit` registers, so an `atexit` handler registered before it (by an initialiser that runs before `WinMain`) runs after the profile is written and is never counted.
- Network only (5): `ApplyProjectileHitPacket`, `ApplyWeaponFirePacket`, `FindRemoteProjectileForPacket`, `SamePos` and `SameTargetPos`. `ApplyProjectileHitPacket` and `ApplyWeaponFirePacket` are the handlers of the projectile packets of `net_game.cpp`, and the other three are statics only they call. Test mode runs every player on one machine.
- Needs a case no scenario sets up yet (2): `??8@YG_NABVStringRef@@0@Z` and `Ne` (the `StringRef` comparison and its caller in the weapon loader, reached only when the damage table of a weapon already holds a key that sorts at or after the new one).
- WASM modules only (1): `RestoreDamageNames` (a static in `weapon_types.cpp` that turns the damage table names back into native text before a merge and before the table is freed). It runs only while the load data is attached, which happens only when the modules load as WASM (#564); the coverage run plays the modules as native code (#1411).
- Slot no code calls (1): `AimCobStub` (slot 1 of `g_weaponAimCobVtable`). It returns 0; not explained further.
- Entered by the shutdown: `FreeExplosions`, `FreeWeaponArray` and `FreeWeaponTypes`, which `ShutdownIngameSystems` calls, by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: `UpdateProjectiles` and `UpdateExplosions`, which the scheduler calls (`SchedProjectilesPhase` and `SchedExplosionsPhase`, game). `UpdateUnitWeapons` is not a root: the scheduler's units phase (`SchedUnitsPhase`, game) calls it between `UpdateUnitHead` and `UpdateUnitBody` (units).

20 functions are called from other subsystems. The most called, with their callers:

- `WeaponCanReachUnit` (6 from orders, 1 from seams, 1 from targeting)
- `FindWeaponByName` (1 from seams, 1 from wind_meteors)
- `Release` (6 from platform)
- `AllocWeaponArray` (1 from game)
- By calling subsystem (functions called): game 9, seams 4, network 2, presentation 2, ai 1, harness 1, orders 1, platform 1, targeting 1, wind_meteors 1

**Imports.** 84 functions of 8 subsystems, by target, each with the number of functions it calls there:

- game (34): `EconHandleOf`, `EconSpend`, `FeaturesPublishDamage`, `GameRand`, `LoadAddress`, `LoadDataAttached`, `LoadDataCopyText`, `LoadDataFreeText`, `LoadDataRegisterFrame`, `LoadDataRegisterTable`, `LoadDataStoreByte`, `LoadGetGafFrame`, `LoadInitGafSequence`, `LoadNative`, `LoadNativeIfLoadData`, `LoadStepGafSequence`, `ReadStateWord`, `RecordBuildMenuUpdate`, `RecordCdActivity`, `RecordScreenShake`, `RecordSmoke`, `RecordSoundAt`, `RecordWeaponSmoke`, `RecordWhiteSmoke`, `SimAllocTagged`, `SimBlockBase`, `WeaponsAimScript`, `WeaponsEventSize`, `WeaponsFireScript`, `WeaponsPublishDamageRecord`, `WeaponsPublishHealth`, `WeaponsPublishMarkDamaged`, `WeaponsPublishParalyze`, `WriteStateFields`
- platform (27): `RandomInt`, `GameFreeThunk`, `operator new`, `operator-`, and 23 more
- seams (8): `GetCellMeanHeightNative`, `GetPiecePositionNative`, `QueryScriptNative`, `ScheduleTargetingTargetPos`, and 4 more
- presentation (6): `AllocFrame`, `BuildLensFrame`, `FindGafEntry`, `Load3do`, `MirrorObject`, `StringRef::ReleaseRef`
- network (5): `NetSendWeaponFire`, `NetSendUnitDamage`, `NetSendProjectileDetonated`, `NetSendWeaponFireAt`, `SendScriptCallByName`
- los_radar (2): `GetMapCellAtPosition`, `GetMapCell`
- 2 smaller targets: files (1), map (1)

**Sim writes.** 175 items in all, 171 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`Projectile::flags` (mixed); `Projectile::targetUnit` (mixed); `Game::projectileCount` (mixed); `Angles16::heading` (mixed); `Projectile::speed` (sim); `Angles16::pitch` (mixed); `Game::tracked` (mixed); `Game::trackedPos` (mixed)

**Sim reads.** 168 items only read, 167 named. The most used (`g_game`, the root pointer, left out):

`Unit::def` (mixed); `Unit::heading` (sim); `Game::ticks` (mixed); `Unit::player` (sim); `Game::seaLevel` (mixed); `Seams::scripts` (sim); `ScriptsSeam::QueryScript` (sim); `Game::gravity` (sim); `Unit::playerIndex` (sim); `MissionParams::noSeaLevelTrigger` (sim); `Unit::id` (sim)

**Draft interface.**

- Exports: 20 functions (the two roots, `UpdateUnitWeapons`, `WeaponsApply` and `WeaponsWriteState`, `WeaponCanReachUnit`, `FindWeaponByName`, `FindTargetableProjectile`, `GetWeaponRange` and the set-up and net packet handlers `ApplyWeaponFirePacket` and `ApplyProjectileHitPacket`).
- Needs from seams: 84 functions in platform, game, seams, presentation, network, los_radar, files, map.
- Owns: 146 named sim items that only this subsystem writes, for example `Game::projectiles`, `WeaponDef::index`, `Game::projectileCount`, `WeaponDef::speed`, `WeaponFirePacket::aimOrVel`.
- Shares: 25 named sim items that other subsystems also write, for example `Game::cameraSnapTicks`, `Unit::flags`, `g_explodedPieces`, `Game::count`, `Game::cameraFollowTrackObj`.
- A long import list: presentation (smoke, sound, screen shake, GAF and model loading) and scripts (piece positions) are among its targets.
- Most of its writes are not shared state: many `WeaponDef::*` fields written when the TDFs load, packet buffers (`WeaponFirePacket`, `UnitDamagePacketOut`) and per-file struct copies. The shared state is `Game::projectiles`, `Game::projectileCount`, `Unit::health`, `Unit::flags` and the weapon slot fields.
- It also writes view state: `Game::cameraSnapPos` and `cameraSnapTicks` (from `DetonateProjectile` and `CheckProjectileCollision`).

**Open questions.**

- `DamageUnit` writes `Unit::health`, which game, orders, players and units also write. Is damage a weapons export or a units operation that weapons requests? #15 already asks which machine applies damage in multiplayer.
- `Unit::ClaimWeapons` is called for orders only, through a seam. It is a lifecycle call, not a per-tick one; does it belong to a unit lifecycle seam?

## targeting

Issue #16. 15 functions. Target choice and the weapon target setters and getters (`FindWeaponTarget`, `FindBestTargetIfFireAtWill`, `SetWeaponTargetUnit`). It is small because the file rules put the order goal objects in orders; see the notes.

Coverage: 100.0% of functions (21 of 21), 96.2% of lines, 79.1% of branches; 0 live functions no scenario enters, and 1 more is dead (data/coverage.csv).

**Entry points.** Phase roots: none. Order handlers (orders) and the AI call it.

7 functions are called from other subsystems. The most called, with their callers:

- `ApplyTargetingEvent` (1 from seams)
- `GetWeaponTargetUnit` (1 from seams)
- `FindBestTargetIfFireAtWill` (1 from seams)
- `FindWeaponTarget` (1 from seams)
- `GetWeaponTargetPos` (1 from seams)
- `Unit::ChooseWeapon` (1 from seams)
- By calling subsystem (functions called): seams 6, units 1

**Imports.** 12 functions of 6 subsystems, by target, each with the number of functions it calls there:

- seams (6): `GetSweetSpotNative`, `GetWeaponRangeNative`, `UnitQueryBuffer::Capacity`, `UnitQueryBuffer::Data`, `UnitQueryBuffer::Grow`, `UnitQueryBuffer::Written`
- platform (2): `RandomInt`, `UnitTypeSet::Contains`
- game (1): `EmitFrom`
- los_radar (1): `GetVisibleEnemiesInRadius`
- map (1): `GetGroundHeight`
- weapons (1): `WeaponCanReachUnit`

**Sim writes.** 12 items in all, 9 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`UnitWeaponSlot::aimTargetXOrUnitId` (sim); `UnitWeaponSlot::aimTargetZOrUnitSentinel` (sim)

**Sim reads.** 38 items only read, 38 named. The most used (`g_game`, the root pointer, left out):

`Unit::weapons` (sim); `Game::units` (mixed); `Seams::map` (sim); `Unit::pos` (mixed); `Unit::unitDefIndex` (mixed); `UnitWeaponSlot::flags` (mixed); `UnitDef::range` (mixed); `MapSeam::GetGroundHeight` (sim); `LosRadarSeam::GetVisibleEnemiesInRadius` (sim); `Game::matchFlags` (sim); `Game::seaLevel` (mixed); `Player::active` (mixed)

**Draft interface.**

- Exports: 7 functions (all of them are target setters, getters and searches; `ClearWeaponTarget` and `GetWeaponTargetUnit` are the busiest).
- Needs from seams: 12 functions in seams, platform, game, los_radar, map, weapons.
- Owns: 7 named sim items that only this subsystem writes, for example `UnitWeaponSlot::aimTargetXOrUnitId`, `UnitWeaponSlot::aimTargetZOrUnitSentinel`.
- Shares: 2 named sim items that other subsystems also write.
- It writes the target position of the weapon slot (`UnitWeaponSlot`) and no other named sim item; its other written items are `Vec3` and `Point` value types. The setters probably write the rest of the target through a pointer, which counts as a read.
- It reaches units through seams (COB script calls, `GetGroundHeightNative` and `GetSweetSpotNative`) and imports the range check from weapons (`WeaponCanReachUnit`) and `RandomInt` and `Bits::Test` from platform.

**Open questions.**

- With no state of its own, is targeting a set of functions over the weapon slot, and so part of weapons, as #16 allows?
- `unit_targets.cpp` is one file in 3.1c, split here by name between units, targeting, orders and weapons. The split is the rule's guess and needs a decision in #16.

## los_radar

Issue #17. 115 functions. Line of sight, radar and sonar, the LOS tables, the map cell accessor and the TNT loader (`src/map/line_of_sight*.cpp`, `los_tables*.cpp`, `radar.cpp`, and two `src/game/players_46*.cpp` files).

Coverage: 98.0% of functions (97 of 99), 93.0% of lines, 77.0% of branches; 2 live functions no scenario enters, and 22 more are dead (data/coverage.csv).

**Live functions no scenario enters** (2 of 99 after `sensors-los-off`, `los-off-mapped-ai` and `hailstorm-los-off` (#421), `sensors-sonar-jam` and `orders-tier2-core` (#426) and `sensors-floating-teeth` and `sensors-floating-teeth-los-off` (#437), and the six `console-` scenarios (#445); 97 are entered, 98.0%), by reason:

- Network only (2): `CmdShareMapping` and `CmdShareRadar` (the share commands, which los_radar runs from its share events since #978 and which check `netGameFlags & 1`, a network game). Test mode runs a skirmish.
- Entered by the console: `CmdLOS`, `CmdLOSType` and `CmdRadar`, by `console-sight` (#445).
- Entered by the shutdown: `FreeMapResources`, `FreeUnitIndex` and the static it calls, `ReleaseUnits`, and `LosRadarShutdown` (`FreeMapResources` and `LosRadarShutdown` from `ShutdownIngameSystems`, `FreeUnitIndex` from `FreePlayers`), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: none. `UpdatePlayers` (players) calls `RecalculateLineOfSight`, `UpdateUnitLineOfSight` and `UpdateSensorRadarAndCloak`, so LOS runs inside the players phase.

31 functions are called from other subsystems. The most called, with their callers:

- `GetMapCell` (14 from features, 1 from ai, 1 from map, 1 from network, 1 from presentation, 1 from seams, 1 from units, 1 from weapons)
- `GetMapCellAtPosition` (3 from weapons, 2 from orders, 1 from game, 1 from map, 1 from presentation)
- `IsUnitVisibleToPlayer` (4 from presentation, 1 from ai, 1 from scripts)
- `RecalculateLineOfSight` (1 from presentation)
- `UpdateUnitLineOfSight` (1 from game)
- By calling subsystem (functions called): game 15, presentation 7, ai 4, players 4, orders 3, platform 3, map 2, seams 2, units 2, weapons 2, features 1, network 1, scripts 1, targeting 1

**Imports.** 48 functions of 8 subsystems, by target, each with the number of functions it calls there:

- platform (16): `GameFreeThunk`, `StringRef::Assign`, `operator delete`, `GameAllocIgnoreTag`, and 12 more
- game (13): `FeaturesPublishPlace`, `Game::Current`, `Game::SlotOf`, `LoadNative`, `LosRadarEventSize`, `PlayersPublishSetCheats`, `PublishWindMeteorsLimits`, `RecordMessage`, `RecordSimEvent`, `SimAlloc`, `SimAllocTagged`, `SimBlockTrack`, `SimCaptureAlloc`
- files (5): `HapiBank::GetBoxSize`, `HapiBank::OpenAccount`, `HapiBank::OpenNamedBox`, `HapiBank::ReadBox`, `HapiBank::WriteBox`
- features (4): `FreeFeaturePool`, `InitFeatureAnimPool`, `PlaceMissionFeatures`, `StampFeatureMetal`
- map (4): `GetGroundHeight`, `MapAllocateBuckets`, `MapFreeBuckets`, `UnitsInRange`
- presentation (3): `BuildTedRadarFrame`, `GetGafFrame`, `StringRef::ReleaseRef`
- seams (2): `GetNameSlotNative`, `GetMissionParamsNative`
- network (1): `BroadcastPlayerInfo`

**Sim writes.** 118 items in all, 113 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`Game::count_14277` (mixed); `SightQuery::cacheCell` (mixed); `SightQuery::eyeHeight` (mixed); `SightQuery::frameIdx` (mixed); `SightQuery::player` (mixed); `SightQuery::pos` (mixed); `SightQuery::sightDistance` (mixed); `Unit::flags` (mixed); `Eye::expires` (mixed); `Eye::flagA` (mixed); `Eye::flagPtr` (mixed); `Eye::player` (mixed)

**Sim reads.** 133 items only read, 133 named. The most used (`g_game`, the root pointer, left out):

`Game::width` (sim); `Game::height` (sim); `Game::playerIndex` (mixed); `Game::seaLevel` (mixed); `Game::losTable` (sim); `Player::exploredWidth` (sim); `Unit::def` (mixed); `Player::explored` (sim); `FrameTable::count` (sim); `Unit::player` (sim); `Game::grid1` (sim)

**Draft interface.**

- Exports: 31 functions (the three players-phase calls, `GetMapCell` and `GetMapCellAtPosition`, `IsUnitVisibleToPlayer`, `RevealNewUnit`, `ShareMapping` and `ShareRadar` (economy), and the load, free and console calls).
- Needs from seams: 48 functions in platform, game, files, features, map, presentation, seams, network.
- Owns: 102 named sim items that only this subsystem writes, for example `SightQuery::sightDistance`, `Game::heightMap`, `SightQuery::cacheCell`, `SightQuery::frameIdx`, `Game::visibilityMask`.
- Shares: 11 named sim items that other subsystems also write, for example `Grid::height`, `Grid::width`, `GafFrame::xOffset`, `GafFrame::yOffset`, `Grid::cells`.
- Its presentation imports are the GAF frame reader and the TED radar frame builder (`BuildTedRadarFrame`); the radar picture and minimap drawing (`DrawRadarUnits`, `UpdateRadarMapped`, `ResizeRadarPicture`, `FreeRadar`) is presentation (src/ingame/radar.cpp). The line of sight code and the players phase record a snapshot of what the minimap shows through the `RecordRadarUnits` and `RecordRadarMapped` slots (src/map/radar_capture.cpp), and presentation draws from the snapshot at the drain (#647). This is the boundary #17 asks to keep clear.
- The result is `Game::visibilityMask`, which ai, economy, map, orders, pathfinding and presentation read. `Player::explored` is read here and written elsewhere.

**Open questions.**

- `GetMapCell` has callers in many subsystems. It is the map cell accessor, not a LOS function. Should map own it, with los_radar importing it?
- `Game::visibilityMask` is read by pathfinding and ai as well as presentation. Which part is sim state and which is the player view (#22)?

## orders

Issue #18. 253 functions. The order state machines, VTOL orders and order lists (`src/orders/*.cpp`). The unit motion (`UnitMotion`) and the goal objects are movement's since #993: orders makes, steers and frees them through `g_seams.movement`.

Coverage: 95.3% of functions (243 of 255), 85.6% of lines, 65.6% of branches; 12 live functions no scenario enters, and 18 more are dead (data/coverage.csv).

**Live functions no scenario enters** (12 of 255 after `orders-immediate`, `orders-factory` and `orders-air` (#418), the three scenarios of #419, the three of #421, the ten of #426 and `save-midgame` (#422), `load-midgame` (#442), and `units-transport` and `units-transport-ship` (#428), and `mission-defeat`, `mission-victory` and `mission-radius` (#444); 243 are entered, 95.3%), by reason:

- Save and load only (1): `OrderKindFromSavedIndex`. `save-midgame` enters the save side of `Order`, and `load-midgame` (#442) enters `LowerBoundOrderTypes`, `OrderTypeNameLess`, `OrderKindFromName`, `ResolveUnitTypeKey`, the load constructor of `Order` and `Order::ReattachFxToUnit`. The move targets' save and load are movement's since #993 (see movement).
- No caller in the game (5): `RepairUnitNoMoveOrder`, `ReadyOrder`, `ClearAllWeaponTargets`, `VtolGetRepairedOrder` and `Sub`. Nothing creates `VtolGetRepairedOrder` (only its definition and table row name it). The `Sub` is the one of `unit_orders.cpp` at about line 1433 (the one at about line 1989 is `TeleportOrder`'s helper and is entered).
- Test only (2): `OrdersWriteState` and `WriteChain`. The seam's `WriteState` and its helper write orders' report (record 52, `ordersState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- Needs a case no scenario sets up yet (3): `??$OrdersPublishSetPosition@UVec3@@@@YGXPAUUnit@@ABUVec3@@H@Z` (the SET_POSITION effect, which only `TeleportOrder` publishes when it moves a unit, and no scenario teleports), and `std::_Construct` (the `Unit*` copy of `unit_orders.cpp`) and `CopyDwordIfNonNull`, which it calls. Since los_radar's `GetVisibleEnemiesInRadius` fills an array of references (#1028), only `DamagedAllyCollector::Visit` appends a `Unit*` here, and only for a damaged ally in range of a builder on `StandbyOrder` or `RepairPatrolOrder` with energy to spare, which no scenario sets up.
- WASM modules only (1): `OrderTextAddress` (a static in `order_list.cpp` that copies an order's text into the load data region). It runs only while the load data is attached, which happens only when the modules load as WASM (#564); the coverage run plays the modules as native code (#1411).
- Entered by the shutdown: `ClearOrderTypeTable` and `OrdersClearOrderTypeTable`, the seam's slot that calls it, by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**Entry points.** Phase roots: none. The scheduler's units phase (`SchedUnitsPhase`, game) calls `OrdersRunOrders` and `OrdersRunSecondaryOrders` between `UpdateUnitBody` and `UpdateMotion`.

21 functions are called from other subsystems. The most called, with their callers:

- `OrdersGetOrderType` (3 from ai, 1 from game)
- `CopyDwordIfNonNull` (3 from platform)
- `OrdersMissionTypeFromName` (1 from game, 1 from presentation, 1 from units)
- By calling subsystem (functions called): presentation 9, game 6, harness 4, units 4, ai 1, platform 1, seams 1

**Imports.** 127 functions of 13 subsystems, by target, each with the number of functions it calls there:

- movement (33): `PathGoal::SetPathOrder`, `OrderFx::Destroy`, `OrderFx::GetType`, `SerializeSave`, and 29 more
- game (32): `EconHandleOf`, `EconPublish`, `FeaturesPublishRemove`, `LoadDataAttached`, `LoadDataCopyText`, `LoadDataFreeText`, `LoadNative`, `MovementPublishSetMode`, `MovementPublishTarget`, `MovementPublishTargetValue`, `OrdersEventSize`, `OrdersPublishAttachToPiece`, `OrdersPublishBuildDecay`, `OrdersPublishBusy`, `OrdersPublishClearNetDirty`, `OrdersPublishFinishConstruction`, `OrdersPublishRepair`, `OrdersPublishSetBuildState`, `OrdersPublishSetFlags`, `OrdersPublishSetStance`, `OrdersPublishSetStateBits`, `OrdersPublishStartScript`, `RecordBuildMenuUpdate`, `RecordNanoParticles`, `RecordReverseNanoParticles`, `RecordSelectionOrdersDirty`, `RecordTeleportParticles`, `RecordUnitSpeech`, `WeaponsPublishAddStockpile`, `WeaponsPublishClaim`, `WeaponsPublishDamage`, `WeaponsPublishRelease`
- seams (20): `ScheduleTargetingTargetUnit`, `GetGameTypeNative`, `QueryScriptNative`, `CreateUnitNative`, and 16 more
- platform (10): `operator new`, `RandomInt`, `GetHeadingBetween`, `operator==`, and 6 more
- files (7): `HapiBank::OpenNamedBox`, `HapiBank::SeekBox`, `HapiBank::ReadBox`, `HapiBank::WriteBox`, and 3 more
- units (7): `AddBuildProgress`, `AddRepairProgress`, `UnitRefGet`, `LoadUnit`, and 3 more
- map (5): `CanPlaceFootprintAt`, `GetGroundHeight`, `IsPadSlotFree`, `SnapWorldPosToFootprint`, and 1 more
- network (5): `SendScriptCall`, `SendScriptCallByName`, `Player::GetEnergy`, `Player::GetMetal`, and 1 more
- 5 smaller targets: los_radar (3), features (2), economy (1), scripts (1), weapons (1)

**Sim writes.** 50 items in all, 44 after leaving out the shared value types (Vec3, Point, Point16, Fixed) and per-file copies of a struct (names ending in an address). The most used:

`Order::flags` (mixed); `Order::flags_42` (mixed); `Order::pos` (mixed); `Order::state` (mixed); `Order::next` (mixed); `Order::subFlags` (mixed); `Order::unit` (mixed); `Order::duration` (mixed); `Box::hi` (mixed); `Order::attached` (mixed); `Order::angle` (mixed)

**Sim reads.** 255 items only read, 254 named. The most used (`g_game`, the root pointer, left out):

`Unit::def` (mixed); `Seams::units` (sim); `Unit::motion` (mixed); `Order::target` (sim); `Seams::weapons` (sim); `Unit::list` (sim); `UnitDef::flags1` (mixed); `WeaponsSeam::WeaponCanReachUnit` (sim); `Unit::list2` (sim); `Unit::player` (sim); `Game::ticks` (mixed); `Seams::targeting` (sim)

**Draft interface.**

- Exports: 21 functions (`RunOrders`, `RunSecondaryOrders`, `AddOrder`, `DeleteOrders`, `GetOrderType`, `IssueAttackOrder`, `OrderType::GetTableEntry` (presentation)).
- Needs from seams: 127 functions in movement, seams, game, platform, units, files, network, los_radar, map, scripts, features, economy, weapons.
- Owns: 38 named sim items that only this subsystem writes, for example `Order::state`, `Order::pos`, `Order::next`, `Order::attached`, `Order::unit`.
- Shares: 6 named sim items that other subsystems also write, for example `Order::flags`, `Unit::pos`, `Unit::flags`, `Unit::health`, `Unit::buildLeft`.
- The units imports are the unit lifecycle and its answers: `CreateUnit`, `AddBuildProgress` and `AddRepairProgress`; its writes to a unit (`SET_POSITION`, `SET_STATE_BITS` and the rest) are units' events since #986, and the piece positions are imports from scripts. The weapons imports are mostly the claim and release of weapons, which orders reaches through seams.
- It is the heaviest writer of core unit fields: `Unit::pos` and `Unit::flags`. The fields are also written by units and presentation (`pos`), and by many other subsystems (`flags`).

**Open questions.**

- Which side owns `Unit::pos`, `flags`, `health` and `buildLeft` in the state block (#7): units, with orders going through its seam, or orders? This decides whether #18 can split.
- The split #18 allowed followed the `UnitMotion::` functions: motion and the goals are movement, a module of its own since #993 (`docs/movement-interface.md`).

## The remaining subsystems

Each has no module issue yet. Entry points and couplings come from the same tool (`uv run tools/coupling.py --summary NAME`); the numbers count functions.

**units** (151 functions). Phase root `UpdateAllUnits`; the scheduler's unit loop calls `UpdateUnitWeapons` (weapons), `RunScripts` (scripts), `RunOrders` (orders) and `UpdateMotion` (movement) between units' steps. 52 functions are called from outside; the busiest are `FindUnitTypeId` (17) and `CreateUnit` (1). It is called most by game (25 distinct functions) and seams (9). It imports 141 functions, mostly platform (47), presentation (7), seams (7) and files (16). It holds the unit table and lifecycle code (`CreateUnit`, `Unit::SetStateBits`); the COB scripts and piece queries are scripts' since #993, and it reaches them through `g_seams.scripts` and scripts' START event. It applies most of orders' writes, as units' events (#986). Coverage: 94.3% of functions (115 of 122), 88.9% of lines, 73.2% of branches; 7 live functions no scenario enters, and 28 more are dead (data/coverage.csv). The list of those 7 is under **units, functions no scenario enters** below.

**units, functions no scenario enters** (7 of 122 after `combat-deaths`, `meteors-earthquake` and `meteors-hailstorm` (#419) and `save-midgame` (#422), `load-midgame` (#442), and `units-transport` and `units-transport-ship` (#428), and `mission-defeat`, `mission-victory` and `mission-radius` (#444), and the six `console-` scenarios (#445); 115 are entered, 94.3%), by reason:

- Network only (4): `WriteUnitState`, `ReceiveUnitStates`, `ReadUnitState` and `CreateUnitFromPacket`.
- No caller in the game (1): `PathOrderAttach::~PathOrderAttach`. It is the virtual destructor of the unit reference that an order and a move target embed: they are freed by their own `Destroy`, which unlinks the reference through units' `UnitRefUnlink`, and since #993 the unlink is `UnitRef::Unlink`'s own body rather than an inline call of the destructor.
- Entered by the console: `KillAllUnits`, `KillUnitsOfType` and `ReloadUnitType`, by `console-units` (#445). `Selectable` is entered too since the coverage of #652, by a path not yet traced.
- Unit info dialog only (2): `MakePropList` and its static `spd`.
- Entered by the shutdown: `FreeUnitMemory`, `FreeUnitTypes`, `FreeUnitInfo`, `FreeUnitCategories`, `FreeDownloadMenus`, `FreeMovementClasses` and `FreeFactoryIndex` (from `FreePlayers`), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**players** (153 functions). Phase root `UpdatePlayers`, which calls into economy (`UpdatePlayerEconomy`), ai (`UpdatePlayerAI`, squads), pathfinding (`RunSearches`) and los_radar (its LOS calls) in turn. 29 functions are called from outside, mostly by game (21) and presentation (1); the busiest are `SetupPlayerSlot` (3) and `ResetPlayerSlots` (3); its writes come in as events (`docs/players-interface.md`). It imports 55 functions: platform 9, network 5, seams 7, files 9, presentation 0. It holds the per-player state and victory conditions. Coverage: 69.9% of functions (114 of 163), 76.1% of lines, 66.0% of branches; 49 live functions no scenario enters, and 10 more are dead (data/coverage.csv). The list of those 49 follows this paragraph.

**players, functions no scenario enters** (49 of 163 after `conditions-dark-side` and `conditions-shore-to-shore` (#420), `save-midgame` (#422) and `allied-victory` (#432), and `load-midgame` (#442), and `mission-defeat`, `mission-victory` and `mission-radius` (#444), the six `console-` scenarios (#445), and the ten `mission-` scenarios of #764; 114 are entered, 69.9%), by reason:

- Mission maps only (3): `DefeatAnyUnitPassesZ::DefeatAnyUnitPassesZ`, `DefeatAnyUnitPassesZ::IsSatisfied` and `DefeatAnyUnitPassesZ::VisitUnit`. `RegisterConditions` creates the condition classes from mission condition keys in the map file (`CommanderKilled`, `KillEnemyCommander`, `AllUnitsKilledOfType` and so on), in every game type, and `CheckVictory` and `CheckDefeat` read the lists only for game type 1. Three skirmish maps carry a condition key, all in `totala2.hpi`: Dark Side and Lava Alley carry `KillEnemyCommander`, and Shore to Shore carries `CommanderKilled`. The `conditions-dark-side` and `conditions-shore-to-shore` scenarios run them. The other keys appear on mission maps only, which have only `Easy`, `Medium` and `Hard` schemas and so load under game type 1 only (under game type 2, `Mission::SelectSchema` wants a `Network N` schema). The ten `mission-` scenarios of #764 and `mission-defeat`, `mission-victory` and `mission-radius` (#444) play missions of `tactics1.hpi`, `tactics2.hpi`, `tactics4.hpi`, `tactics5.hpi` and `tactics7.hpi` and enter every condition class but `DefeatAnyUnitPassesZ`: `mission-kill-of-type` the victory conditions `KillAllOfType` and `KillUnitType`, `mission-kill-mobile` `KillAllMobileUnits`, `mission-build-unit` `BuildUnitType`, `mission-capture` `CaptureUnitType`, `mission-passes-x` and `mission-passes-z` `UnitTypePassesX` and `UnitTypePassesZ`, `mission-timer` `VictoryTimerRunsOut`, and the defeat conditions `mission-defeat-all-units` `AllUnitsKilled`, `mission-defeat-of-type` `AllUnitsKilledOfType` and `mission-defeat-passes-x` `AnyUnitPassesX`. `AnyUnitPassesZ` is set by one mission, `CC19` (The Vebreen Fleet, `totala4.hpi`), and no scenario can load it: `RegisterDataArchives` adds at most ten `*.HPI` archives, so with the install's thirteen, `tactics1.hpi` to `tactics8.hpi`, `totala1.hpi` and `totala2.hpi` are added and `totala3.hpi`, `totala4.hpi` and `worlds.hpi` never are, and the campaign maps of `totala4.hpi` are not found. `SetStartingStorageBonus` and its static `AtLeast200` are entered from `InitPlayerResources` under game type 1 (the other call site is in `UpdatePlayers` under `commanderDeath == 2`, which the harness cannot set). Their `VisitUnit` slots are reached from their own `OnUnitDied` or `IsSatisfied`.
- Save and load only (36): `DefeatAllUnitsKilled::LoadState`, `DefeatAllUnitsKilled::SaveState`, `DefeatAllUnitsKilledOfType::LoadState`, `DefeatAllUnitsKilledOfType::SaveState`, `DefeatAnyUnitPassesX::LoadState`, `DefeatAnyUnitPassesX::SaveState`, `DefeatAnyUnitPassesZ::LoadState`, `DefeatAnyUnitPassesZ::SaveState`, `DefeatCommanderKilled::LoadState`, `DefeatCommanderKilled::SaveState`, `DefeatDeathTimerRunsOut::LoadState`, `DefeatDeathTimerRunsOut::SaveState`, `DefeatUnitTypeKilled::LoadState`, `DefeatUnitTypeKilled::SaveState`, `VictoryBuildUnitType::LoadState`, `VictoryBuildUnitType::SaveState`, `VictoryCaptureUnitType::LoadState`, `VictoryCaptureUnitType::SaveState`, `VictoryDestroyAllUnits::LoadState`, `VictoryDestroyAllUnits::SaveState`, `VictoryKillAllMobileUnits::LoadState`, `VictoryKillAllMobileUnits::SaveState`, `VictoryKillAllOfType::LoadState`, `VictoryKillAllOfType::SaveState`, `VictoryKillEnemyCommander::LoadState`, `VictoryKillEnemyCommander::SaveState`, `VictoryKillUnitType::LoadState`, `VictoryKillUnitType::SaveState`, `VictoryMoveUnitToRadius::LoadState`, `VictoryMoveUnitToRadius::SaveState`, `VictoryTimerRunsOut::LoadState`, `VictoryTimerRunsOut::SaveState`, `VictoryUnitTypePassesX::LoadState`, `VictoryUnitTypePassesX::SaveState`, `VictoryUnitTypePassesZ::LoadState`, `VictoryUnitTypePassesZ::SaveState`. `save-midgame` (#422) enters `MissionConditions::SaveConditions` and `SavePlayers`, but the save side of a condition runs only for a condition the map has, and The Pass has none, so the `SaveState` slots and their `LoadState` slots stay listed. `load-midgame` (#442) enters `LoadPlayerControllers`, `LoadPlayers` and `MissionConditions::LoadConditions`.
- Network only (3): `CountActiveAIPlayers` (the AI count of the online score reporter), and `RecordWatchModeNotice` and `RecordWatchPrompt` (the watch-mode notice and prompt of a defeated player).
- Needs a case no scenario sets up yet (3): `CompactPlayerRanks` and `CountsForRank` (the rank compaction: it runs from the COMPACT_RANKS event, which only the score panel publishes, or from `UpdatePlayersFinish` under the quirk flag `rankCompactionPerTick`, which is off), and `DeactivateConditionsNative` (the native `DeactivateConditions` slot). Its only caller deactivates the conditions when a mission map places no mission units, and every mission scenario places some.
- Slot no code calls (1): `LoadDefaultAIScript` (the `LoadDefaultAIScript` slot of players, which nothing calls).
- Test only (3): `PlayersWriteState`, `WriteCondition` and `HarnessConditionClass`. The seam's `WriteState` and its helpers write players' report (record 46, `playersState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- Entered by the console: `TransferEnergy` and `TransferMetal` (console `Give`, `console-economy`, through a TRANSFER event) and `MissionConditions::Deactivate` (console `Kill`, `console-units`) (#445).
- Entered by the shutdown: `FreePlayers` and `PlayersShutdown` (both called from `ShutdownIngameSystems`), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**map** (82 functions). No phase root. 26 functions are called from outside, by seams (10), game (8), orders (5), presentation (4) and los_radar (4); the busiest are `GetGroundHeight` (22), `SnapWorldPosToFootprint` (4), `IsPadSlotFree` (2) and `CanBuildAt` (2). It imports 16 functions: files 5, platform 4, game 3, los_radar 2, features 1, harness 1. It holds the terrain and the ground height, the pass maps and when they are current, and the footprints (`docs/map-interface.md`). Coverage: 96.1% of functions (73 of 76), 95.3% of lines, 83.8% of branches; 3 live functions no scenario enters, and 9 more are dead (data/coverage.csv).

**mission** (48 functions). No phase root. The mission, the campaign and the list of maps (`src/mission`, `interfaces/mission.h`, #983). 34 functions are called from outside, by seams (32), game (2), harness (1), network (1) and presentation (1); the busiest are `SetMissionType` (12) and the 25 other slots' functions, each through its filler. It imports 42 functions: platform 25, files 6, seams 0, game 3, presentation 3, wind_meteors 1. Its calls into players (the conditions of a mission) and wind_meteors (`LoadMeteorDefaults`) go through their seams. The inventory is `docs/mission-interface.md`. Coverage: 70.2% of functions (33 of 47), 77.5% of lines, 63.0% of branches; 14 live functions no scenario enters, and 1 more are dead (data/coverage.csv). The list of those 14 is under **mission, functions no scenario enters** below.

**map, functions no scenario enters** (3 of 76 after `sensors-los-off`, `los-off-mapped-ai` and `hailstorm-los-off` (#421) and `save-midgame` (#422), and `load-midgame` (#442), and `mission-defeat`, `mission-victory` and `mission-radius` (#444); 73 are entered, 96.1%), by reason:

- Load only (1): `ForceNeighborFootprintReclaim` (called from `LoadUnit`). `save-midgame` (#422) enters the save side, and `load-midgame` (#442) enters `LoadMetalPlotmap`, `LoadPlayerFeaturesPlotmap` and `LoadMappingData` (the saved game files).
- Test only (1): `MapWriteState`. The seam's `WriteState` writes map's report (record 45, `mapState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- No caller in the game (1): `GetTerrainPassValue`. Its only caller is the pathfinding world's `TerrainPass` (`src/seams/pathfinding_world.cpp`, #930), which only the HPA* demo calls; 3.1c's pathfinder reads the pass maps instead.
- Entered by the shutdown: `MapFreeBuckets` and `FreePassMaps` (`FreePassMaps` from `ShutdownIngameSystems` (#1002), `MapFreeBuckets` from there through los_radar's `FreeMapResources`), by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**mission, functions no scenario enters** (14 of 47 after the scenarios of `reference/scenarios/`; 33 are entered, 70.2%), by reason:

- Network lobby and map check only (6): `Mission::ComputeMapChecksum`, `MapCacheEntry::MapCacheEntry`, `MapCacheEntry::MapCacheEntry` (the two constructors), `MapCacheEntry::operator?4`, `MapCacheEntry::SetChecksum` (all four only from `ComputeMapChecksum`) and `Mission::GetTerrainLength` (the map check of a joining player).
- Multiplayer lobby and menus only (4): `Mission::GetTerrainSizeTier` (the lobby colour), and `Mission::GetPlanet`, `Mission::GetTranslatedName` and `Mission::HasMissionName` (the map list and mission menus). Test mode calls only `LoadMissionByName`.
- Campaign menu, end screen and restart only (4): `Mission::GetBriefing`, `Mission::SelectMission`, `Mission::AdvanceMission` and `Mission::GetMissionIndex`.
- Entered by the shutdown: `FreeOtaEnumCacheAndMission`, called from `ShutdownIngameSystems`, by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**scripts** (93 functions). No phase root: the scheduler's unit loop runs each unit's script through the `RunScripts` slot, between the unit's weapons and its body (#986). The COB interpreter, the unit scripts and the piece state (`src/scripts`, `interfaces/scripts.h`, #993). 21 functions are called from outside, by seams (16), orders (1), movement (0), weapons (0), units (1), features (1) and presentation (1); the busiest are `GetNanoPiecePosition` (15) and `GetPiecePosition` (1). It imports 26 functions: game 12, platform 6, files 4, seams 1, los_radar 1, presentation 1. Its effects on weapons (AIM_DONE, EXPLODE_PIECE), units (SCRIPT_VALUE, ATTACH_TO_PIECE) and map (SET_YARD) are events through the route table, and it reads the ground height through map's seam (`GetGroundHeight`). The inventory is `docs/scripts-interface.md`. Coverage: 74.7% of functions (65 of 87), 86.5% of lines, 78.2% of branches; 22 live functions no scenario enters, and 6 more are dead (data/coverage.csv). The list of those 22 is under **scripts, functions no scenario enters** below.

**scripts, functions no scenario enters** (22 of 87 after the scenarios of `reference/scenarios/`; 65 are entered, 74.7%), by reason:

- Base-class slots of `CobScript` that `UnitScript` overrides (13): `CobScript::AttachUnit`, `CobScript::DropUnit`, `CobScript::EmitSfx`, `CobScript::ExplodeLegacy`, `CobScript::ExplodePiece`, `CobScript::GetTransporterId`, `CobScript::GetUnitValue`, `CobScript::IsCarryingUnit`, `CobScript::IsPieceCached`, `CobScript::IsPieceShaded`, `CobScript::IsPieceVisible`, `CobScript::PlaySoundNoop`, `CobScript::SetUnitValue`. Every unit's script is a `UnitScript`, so the base bodies are never called.
- COB opcodes that no script of the game data uses (4): `UnitScript::IsCarryingUnit`, `UnitScript::GetTransporterId`, `UnitScript::PlaySoundNoop`, `Channel::XorOp`. No unit can reach them.
- Test only (3): `ScriptsWriteState`, `WriteScript` and `WriteChannel`. The seam's `WriteState` and its helpers write scripts' report (record 55, `scriptsState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- Needs a case no scenario sets up yet (2): `UnitScript::ExplodeLegacy` (the empty body of COB opcode 0x10009000, which no scenario's script runs) and `CreateObjectState` (the piece state of a unit whose type has no script; since #954 a feature's model takes `ObjectStateSize` and the INIT_STATE effect instead, and every unit type of the game data has a script).

**movement** (173 functions). No phase root: units' `UpdateUnit` calls `UpdateMotion` through movement's seam. `UnitMotion`, the goal objects (`PathGoal`, `LiteGoal`, `PatrolGoal`, `PackedGoal`, `PackedPosGoal`, `AiSearchGoal`) and the move targets of an order (`PathOrder`, `AirManeuverOrder`, `ApproachRadius`, `RingApproach`, `PointMarker`) (`src/movement`, `interfaces/movement.h`, #993). 47 functions are called from outside, by orders (33), seams (1), network (8) and game (2); the busiest are `PathGoal::SetPathOrder` (6) and `AirManeuverOrder::Destroy` (5). It imports 33 functions: platform 12, seams 4, files 4, pathfinding 4, network 3, scripts 0, units 1. The inventory is `docs/movement-interface.md`. Coverage: 66.7% of functions (118 of 177), 69.4% of lines, 62.2% of branches; 59 live functions no scenario enters, and 8 more are dead (data/coverage.csv). The list of those 59 is under **movement, functions no scenario enters** below.

**movement, functions no scenario enters** (59 of 177 after the scenarios of `reference/scenarios/`; 118 are entered, 66.7%), by reason:

- Network only (26): `LiteGoal::HasNetUnitState`, `LiteGoal::SerializeNetUnitState`, `AiSearchGoal::HasNetUnitState`, `AiSearchGoal::SerializeNetUnitState`, `PackedPosGoal::PackedPosGoal`, `PackedPosGoal::~PackedPosGoal`, `PackedPosGoal::DeserializeNetUnitState`, `PathGoal::DeserializeNetUnitState`, `PathGoal::HasNetUnitState`, `PathGoal::SerializeNetUnitState`, `PathGoal::ExportGoalPose`, `PathGoal::FillWaypointWorldPos`, `PathGoal::HasReadyWaypoints`, `PathGoal::TickTowardGoal`, `PathGoal::TryClaimRepath`, `PatrolGoal::PatrolGoal`, `PatrolGoal::DeserializeNetUnitState`, `PatrolGoal::FillWaypointWorldPos`, `PatrolGoal::HasReadyWaypoints`, `OrderFx::WriteBits`, `AirManeuverOrder::SerializeToBits`, `PathOrder::SerializeToBits` `UnitMotion::ReadNetState`, and the seam's `MovementHasNetState`, `MovementReadNetState` and `MovementWriteNetState`, which call them. These are the net-state methods of the goal objects and the bit writers. `PatrolGoal` and `PackedPosGoal` are made only for a player of type 3 (a remote human), and the `PathGoal` methods only run through them.
- Save and load only (13): `SerializeSave`, `OrderFx::OrderFx`, `OrderFx::GetType`, `AirManeuverOrder::AirManeuverOrder`, `AirManeuverOrder::AirManeuverOrder`, `AirManeuverOrder::SerializeToSave`, `ApproachRadius::ApproachRadius`, `ApproachRadius::Serialize`, `PathOrder::PathOrder`, `PathOrder::PathOrder`, `PathOrder::SerializeToSave`, `RingApproach::RingApproach` and `RingApproach::Serialize`. The constructors are the load constructors. `SubmitRepath` (#930) enters `ApproachRadius::GetType` and `RingApproach::GetType`. `save-midgame` enters the save side of `PointMarker` and `UnitMotion`, and `load-midgame` (#442) enters `UnitMotion::LoadMotion` and the load constructor of `PointMarker`.
- Test only (4): `MovementWriteState`, `WriteGoal`, `WritePoints` and `ClassOfGoal`. The seam's `WriteState` and its helpers write movement's report (record 53, `movementState`), which the harness dumps but does not hash, and only at the tick `-testdump` names; the coverage run does not pass it.
- Slot no code calls (8): `ApproachRadius::AppendGoalCell`, `ApproachRadius::ApproxDistExcess`, `RingApproach::AppendGoalCell`, `RingApproach::ApproxDistExcess`, `PointMarker::AppendGoalCell`, `PointMarker::ApproxDist`, `AiSearchGoal::TryClaimRepath` and `AppendAreaCells`. Since the pathfinding interface (#930) the pathfinder reads a goal's area (`GetGoalArea`) and keeps its own queue of repath requests, so no code calls these vtable slots of the goal objects any more; `AppendAreaCells` is called only by the three `AppendGoalCell`.
- No caller in the game (8): `TryGetDesiredHeading`, `OrderFx::ApproxDist`, `OrderFx::ContainsCell`, `OrderFx::Destroy`, `OrderFx::FillGoalCells`, `OrderFx::IsFxStyle`, `AirManeuverOrder::IsFxStyle` and `PathOrder::IsFxStyle`. The last seven are base-class slots of `OrderFx`, also of `AirManeuverOrder` and `PathOrder`.

**network** (342 functions). Phase root `HandleNetPackets`, which dispatches into every subsystem, so what it reaches says nothing about the owner. 97 functions are called from outside, mostly by presentation (54) and game (30); the busiest are `BroadcastPacket` (5), `BroadcastPlayerInfo` (19), `AddMessage` (8). It imports 122 functions: platform 52, presentation 24, players 3, units 7. Its packet handlers write many sim items (284 in all).

**network, functions no scenario enters** (231 of 297 after `save-midgame` (#422) and `allied-victory` (#432), and the six `console-` scenarios (#445), and `share-metal`, `share-energy` and `share-all` (#953); 66 are entered, 22.2%), by reason:

- Network only (150): `??$copy_backward@PAHPAH@std@@YGPAHPAH00@Z`, `??$copy_backward@PAVUnitSyncPlayer@@PAV1@@std@@YGPAVUnitSyncPlayer@@PAV1@00@Z`, `??$fill@PAHH@std@@YGXPAH0ABH@Z`, `??$fill@PAVUnitSyncPlayer@@V1@@std@@YGXPAVUnitSyncPlayer@@0ABV1@@Z`, `AddNetPlayer`, `AssignPlayerColor`, `AssignStartPositions`, `BitReader::ReadBits`, `BitReader::ReadSignedBits`, `BitWriter::BitWriter`, `BitWriter::FreeBuffer`, `BitWriter::GrowBuffer`, `BitWriter::SetByteAt`, `BitWriter::WriteBits`, `BroadcastAllyTeam`, `BroadcastPendingViewState`, `CheckDuplicatePlayerIds`, `CheckPlayerTimeouts`, `CloseNetSession`, `CommandAllowed`, `CopyWords`, `CountMessage`, `CountPacket`, `CreateNetGame`, `DefaultPacketHandler`, `DequeueByCalls`, `DropPlayer`, `EnumPlayersCallback`, `FindFirstActiveLocalIdInRejectPlayer`, `FindConnectedPlayerId`, `FindSlotByDpidInSetAlliance`, `FindSlotByDpidInRejectPlayer`, `FindLobbyHostDpid`, `FindLobbyHostPlayer`, `FindLobbyHostPlayerId`, `FindHostSlotInAssignStartPositions`, `FindSlotByIdInAddNetPlayer`, `FindSlotByIdInIsColorFree`, `FindSlotByIdInOpenTimeoutDialog`, `FirstJoinedId`, `FindFirstType1IdInAssignStartPositions`, `FormatNetStats`, `FrameQueue::QueueFrames`, `FrameQueue::ResetFrames`, `FrameQueue::~FrameQueue`, `FrameRing::Pop`, `FrameRing::Push`, `FreeTeam`, `GetCreatedLobbyInterface`, `GetFrame`, `GetHostDpid`, `GetLocalHumanDpid`, `GetSessionGuidInstance`, `HandlePing`, `HandlePlayerEconomy`, `HandleTimeoutDialog`, `InGame`, `InfoPacket`, `InitNetConnection`, `InitPacketManager`, `IsActiveLocalInSetAlliance`, `IsColorFree`, `IsConnected`, `IsReusable`, `IsActiveLocalAiInSetAlliance`, `IsActiveRemoteInSetAllianceB`, `IsTimedOut`, `IsActiveLocalHumanInRemovePlayer`, `IsActiveRemoteInSetAlliance`, `IsActiveRemoteInRemovePlayer`, `IsValid`, `JoinLobbyGame`, `JoinLobbyGameEntry`, `JoinLobbyGameThread`, `JoinNetGame`, `LeaveNetGame`, `LocalPlayer`, `NetCondenser::Accumulate`, `NetCondenser::ReceivePacket`, `NetCondenser::SendPacket`, `NetCondenser::SendPacketTo`, `NetSendFeatureHit`, `NetSendFeatureReclaimed`, `NetSendUnitDamage`, `NetSendUnitStates`, `NetSendWeaponFire`, `NetSendWeaponFireAt`, `NextFrameSeqInReceiveFrame`, `OpenTimeoutDialog`, `PacketBuffer::AppendPacket`, `PacketBuffer::FreePackets`, `PacketBuffer::RemovePacket`, `PacketChannel::AddPacket`, `PacketChannel::AllocBuffer`, `PacketChannel::AllocPacket`, `PacketChannel::EnqueuePacket`, `PacketChannel::GrowPools`, `PacketChannel::InitPools`, `PacketChannel::SendQueued`, `PacketChannel::~PacketChannel`, `PacketManager::AppendToSendBuffer`, `PacketManager::FindChannel`, `PacketManager::HandleIntegrityNop`, `PacketManager::QueueOnChannel`, `PacketManager::QueuePacket`, `PacketManager::SetDefaultSendPacing`, `PacketReceiver::FindPlayerFrameInfo`, `PacketReceiver::ReceiveFrame`, `PacketReceiver::~PacketReceiver`, `PacketRing::Peek`, `PacketRing::Pop`, `PacketRing::PopPacket`, `PacketRing::Push`, `PacketRing::PushPacket`, `PacketTrace`, `PeekFrame`, `Player::FreeSideDataAndFogSightCounts`, `Player::IsPlayableSlot`, `Player::SetType`, `PlayerFrameInfo::Initialize`, `PlayerFrameInfo::~PlayerFrameInfo`, `PrevFrameSeqInReceiveFrame`, `PumpNetPackets`, `QueryOnlineFlags`, `QueueCount`, `RIReport`, `RIReportGameChat`, `RISetCallbacks`, `ReceiveNetPacket`, `RejectPacketType2`, `RejectPacketType5`, `RejectPacketType6`, `RejectPacketType7`, `RejectPacketType8`, `RejectPlayer`, `RemovePlayer`, `ClearPlayerSlotInRemovePlayer`, `ReportPacketGap`, `SendLobbySyncRequests`, `SetAlliance`, `TakeFrame`, `UnitAt`, `UnitSync::CheckUnitAvailable`, `UnitSync::HandleSyncPacket`, `UnitSync::NotifyEntryChanged`, `UnitSync::ReceiveSyncPacket`, `UnitSync::SendSyncPacket`, `UnitSyncMap::FindExact`, `UnitSyncMap::LowerBound`, `UpdateTimeoutDialog`. Needs other machines or a network session; test mode runs every player on one machine. Covered by the replay recordings, #10 and #389.
- Network only (2): `SendLoadProgress`, `SendProbe`. Test mode reached them only in the loading frames, which it has skipped since #885 (it waits for the load in one frame). `SendLoadProgress` has no other caller (`LoadingScreenFrame`). No scenario enters `SendProbe`'s other caller, the main loop's wait branch. `PacketManager::SendAllQueued` is entered by the share pass of the `share-` scenarios (#953).
- Menu or front end only (67): `??$copy@PAVUnitSyncPlayer@@PAV1@@std@@YGPAVUnitSyncPlayer@@PAV1@00@Z`, `??$copy@PBUUnitSyncPacketElem@@PAU1@@std@@YGPAUUnitSyncPacketElem@@PBU1@0PAU1@@Z`, `AreAllPlayersReady`, `SyncRecordIntVectorBase::Capacity`, `SyncRecordIntVectorBase::count`, `SyncRecordIntVector::Size`, `SyncRecordIntVector::assign_first`, `SyncRecordIntVector::assign_second`, `SyncRecordIntVector::begin`, `SyncRecordIntVector::begin`, `SyncRecordIntVector::burn`, `SyncRecordIntVector::end`, `CopyDwordRangeOverwrite`, `CountComputerPlayers`, `CountHumanPlayers`, `CountLocalComputerPlayers`, `CreateLocalPlayer`, `CreateUnitSync`, `DeleteUnitSync`, `FindPlayerInUse`, `FindReadyPlayer`, `FinishUnitSync`, `IsUnitDefFlags2Bit16Set`, `GetRejectReasonText`, `IsPlaying`, `UnitSyncMapLess::operator?R`, `NopChecksumEntryDtor`, `OnlineGetLinkInfo`, `OnlineProcessButtonCommand`, `OnlineTranslate`, `PacketSequencer::Inl`, `PacketSequencer::PacketSequencer`, `PacketSequencer::SendUnsequenced`, `PacketSequencer::operator?4`, `Pass`, `RequestPlayerColor`, `SendNetHeartbeat`, `SyncChecksumVector::~SyncChecksumVector`, `SyncPlayerRecord::operator?4`, `UnitSync::AllPlayersSynced`, `UnitSync::AllowUnit`, `UnitSync::ApplyToUnitTypes`, `UnitSync::DisallowUnit`, `UnitSync::End`, `UnitSync::Find`, `UnitSync::GetSyncStatusText`, `UnitSync::GetUnitEntry`, `UnitSync::IsPlayerSynced`, `UnitSync::PopChangedEntry`, `UnitSync::ProcessSync`, `UnitSync::SetUnitLimit`, `UnitSync::UnitSync`, `UnitSync::~UnitSync`, `UnitSyncIter::UnitSyncIter`, `UnitSyncIter::operator?8`, `UnitSyncMap::Buynode`, `UnitSyncMap::End`, `UnitSyncMap::Erase`, `UnitSyncMap::Init`, `UnitSyncMap::UnitSyncMap`, `UnitSyncMap::operator?A`, `UnitSyncMap::~UnitSyncMap`, `UnitSyncPlayer::UnitSyncPlayer`, `UnitSyncPlayer::UnitSyncPlayer`, `UnitSyncPlayer::operator?4`, `UnitSyncPlayer::~UnitSyncPlayer`, `allocator::destroy`. The lobby, menus and dialogs, which test mode skips. Covered by #398's UI log.
- Console command, host only (4): `CmdCompression`, `GetByteRates`, `PacketManager::NopRet_D`, `SumMessageStats`. Network settings and statistics (`CmdCompression`, `CmdNetStats`), which change no game state, so #445's `console` key leaves them out. Covered by #398.
- Key, window or screenshot input only (2): `CycleMessageUnits`, `ScrollToNextMessageUnit`. Test mode sends no input. Covered by #398.
- Shutdown only (4): `EmptyAtexitHandler`, `LeaveNetGameCallback`, `NetCondenser::~NetCondenser`, `PacketManager::~PacketManager`. `LeaveNetGameCallback` is the window's close handler (`HOST_EVENT_CLOSE`), installed for menus and single-player battles too, and no scenario closes the window. `EmptyAtexitHandler` (registered by `RegisterEmptyAtexit`), the destructors of the condensers `g_receiveCondenser` and `g_sendCondenser`, and `PacketManager::~PacketManager` (from `DestroySimGlobals`, game) run from `atexit` handlers. The profile is written by the `atexit` handler `HarnessInit` registers, so an `atexit` handler registered before it (by an initialiser that runs before `WinMain`) runs after the profile is written and is never counted. `ui-dialogs` (#1055), which leaves the game through its exit menu, enters `ReleasePacketData` and `RemoveLocalPlayers`.
- Command-line switch only (2): `Onl_LoadConfigFile`, `SetPacketRate`. Switches a scenario cannot pass (`-blockscan` and the network options).
- Entered by the console scenarios (#445): `SendShareEnergy`, `SendShareMetal`, `SendPacketToPlayer`, `FindSlotByDpidInSendPacketToPlayer`, `PlayerReady` and `Player::SetType`, which the console commands `Give` and `AI` reach.

**game** (451 functions). Phase root `StepAllGafSequences`. Start-up, load, save and shutdown code, and the main loop: `MainLoopTick`, `RunGameSteps` (which calls every phase root), `UpdateFramePacing`, `BattleFrame`, `EndGameFrame`, `MainFrameTick`, `RunEndGameState` and `UpdateBattleRoom` (the last two pump `HandleNetPackets`) are set to game by `override`, because what drives the step is not presentation. 279 functions are called from outside, by platform (102 distinct functions) and presentation (44); the busiest are `SetCursorMode` (19), `SimAllocTagged` (21), `AllocSite::~AllocSite` (12). It imports 635 functions, the most of any subsystem, 220 of them from presentation, then platform 106, network 30, files 23 and units 25.

**game, functions no scenario enters** (93 of 464 after `save-midgame` (#422) and `allied-victory` (#432), and `load-midgame` (#442), and `mission-defeat`, `mission-victory` and `mission-radius` (#444), and the six `console-` scenarios (#445); 371 are entered, 80.0%), by reason:

- Network only (9): `PreBattleFrame`, `RecordMessage`, `UpdateBattleRoom`, `MovementPublishSetSpeed` (movement's SET_SPEED, which `ReadUnitState` publishes from a unit state packet), `WeaponsPublishRemoteDamage` (the remote damage packet's event, which `HandleNetPackets` publishes), `ScheduleUnitsDeliver` (units' inbox, delivered by `ReceiveUnitStates` after each unit's `UpdateMotion`), `FillScoreTables` and `IsReporterDllLoaded` (the score tables of the online score reporter of the lobby and of `UnitSync`), `PlayerRecordAt` (a static of `DrawSyncStatus`, the load-progress strip drawn only for game type 3 while waiting for other machines). Needs other machines or a network session; test mode runs every player on one machine. Covered by the replay recordings, #10 and #389.
- Needs a case no scenario sets up yet (3): `RecordTeleportParticles` (the sparks of a teleport order), and `RelocateCob` and `RelocateCobPointers` (the copy of a compiled script into the load data region, which a block field takes only in a replay of a module that reads one; no block field of the game holds the address of a script yet).
- Menu or front end only (2): `SaveAllMissionsSetting`, `SaveNumSkirmishPlayers` (called from the skirmish menu). The lobby, menus and dialogs, which test mode skips. Covered by #398's UI log.
- Save and load only (8): `DeleteHapiBank`, `ListSavedGames`, `LoadGameScreenHandler`, `SaveGameScreenHandler`, `SavedGameSelectHandler`, `ShowLoadGameScreen`, `ShowSaveGameScreen`, `ShowSavedGameInfo`. Test mode saves (the `save` key, `save-midgame`) and loads that save (the `load` key, `load-midgame`, #442), which enters `FreeSummaryBank`, `LoadSavedGameState`, `OpenHapiBank` and `OpenSummaryBank`. The screens and handlers of the save and load menus are never entered.
- Console command, game logic only (1): `CmdInclude` (it reads `debugdat\include.txt`). The `console` key leaves it out (#445): a scenario reads no file beyond the game data. The other functions of this group, `ExecuteCommandLine` and `DefaultCommandHandler` among them, are entered by the six `console-` scenarios (#445), and `CmdPrintWeights` and the AI slot commands (`plan`, `weight` and `limit`) by `ai-react`.
- Console command, display, sound, debugger or host only (31): `CmdAntiAlias`, `CmdBigBrother`, `CmdCDPlay`, `CmdCDStop`, `CmdClock`, `CmdContour`, `CmdDebugBreak`, `CmdFShadow`, `CmdFilm`, `CmdFilmSpeed`, `CmdGamma`, `CmdLight`, `CmdLogo`, `CmdMakePoster`, `CmdMemDump`, `CmdMusicMode`, `CmdNetStats`, `CmdNoShake`, `CmdProfile`, `CmdRCache`, `CmdSave`, `CmdScreenChat`, `CmdScrollSpeed`, `CmdSelBoxes`, `CmdSenderror`, `CmdShading`, `CmdShadow`, `CmdSing`, `CmdSound3D`, `CmdSwitchAlt`, `CmdTShadow`. Commands that only change presentation or the host (display and sound settings, the camera, the debugger, files, network statistics). Typed console input; the `console` key (#445) leaves them out, except `CmdNow`, the cheat code `Now Film Chris Include Reload Assert` that enables the debug commands, which every console scenario types. Covered by #398.
- Console command only (4): `ConsoleShareMapping`, `ConsoleShareRadar`, `LosRadarPublishShareMapping`, `LosRadarPublishShareRadar`. The console commands `ShareMapping` and `ShareRadar` publish los_radar's share events (#978), and `CmdShareAll` publishes them only in a network game; no console scenario types either command.
- Key, window or screenshot input only (3): `InstallOutOfMemoryHandler`, `SaveCdLists`, and `PlayersPublishCompactRanks` (the score panel publishes the rank compaction, and it shows only while F4 is on or Space is held). Test mode sends no input. Covered by #398.
- Shutdown only (1): `DestroySimGlobals`. It is the `atexit` handler `SimCreate` registers, first run from the initialiser `InitMemoryCache`, and it destroys `SimGlobals`. The profile is written by the `atexit` handler `HarnessInit` registers, so an `atexit` handler registered before it (by an initialiser that runs before `WinMain`) runs after the profile is written and is never counted.
- Error paths only (9): `Fail`, `Fatal`, `Fatal`, `Fatal`, `FatalAddress`, `OutOfBlock`, `OutOfMemoryHandler`, `ReportViaException`, `SimBlockTakeFailure`. Fatal errors and out-of-memory handlers, which a passing run never reaches. The second `Fatal` is match setup's (`src/game/match_setup.cpp`), for a block size or search step count out of range. The third `Fatal` and `FatalAddress` are the mapped load data's (`src/state/load_data.cpp`), for a region that is out of memory or full, or an address that is not in it. `SimBlockTakeFailure` (`src/state/block.cpp`) formats the message of a sim block allocation failure, which a passing run never has.
- Test only (4): `QuirksFlipFirstSim`, `SimBlockForEach`, `SimBlockSize`, and `SimPayloadSize`. `QuirksFlipFirstSim` is the quirk-freeze check's deliberate failure (`quirks_tamper`), which exits 2 and so has no stored trace. `SimBlockForEach` is called only by the harness's block scan, which `reference.py --check` runs with `-blockscan` and the coverage run does not. `SimBlockSize` is called only by the harness's round trip of the block (`--roundtrip`), which the coverage run does not pass. `SimPayloadSize` is called only by `SimFree` while the replay recorder or the replayer is on, to give the size of a freed block that a named object sat in, which the coverage run does not record. `LoadNativeIfLoadData` is called only by the replay recorder, to name a pointer that may or may not be load data, which the coverage run does not record.
- Moddable-only key (1): `QuirksNormalise`. Entered by a `quirks` line, which the reference harness does not read, so a scenario with one has no stored trace.
- WASM modules only (16): `FindMapped`, `HashBytes`, `LoadDataAttach`, `LoadDataCopyText`, `LoadDataFreeText`, `LoadDataRegisterBytes`, `LoadDataWriteClassWords`, `MapPointer`, `MapRegistered`, `NoteFace`, `Rebase`, `RelocateGaf`, `RelocateModelNode`, `RelocateTable`, `SimBlockAttach`, `Slot`. With WASM modules (#564) the module loader attaches the sim block and the load data region inside the modules' shared memory and relocates the load data into it (`src/wasm/modules.cpp`, `src/state/load_data.cpp`); the coverage run plays the modules as native code (#1411), so the block reserves its own memory (`Reserve`, `SimBlockNew`) and none of these runs.
- Command-line switch only (1): `SwitchValue`. It reads the `-blockbytes` and `-searchsteps` switches of match setup; test mode sets the match setup itself (`MatchSetupRequest`), so the command line is never read.
- Entered by the shutdown: `AtexitNoOp`, `FreeLogos`, `FreeSideFonts`, `ShutdownGame`, `ShutdownIngameAndQuit`, `ShutdownIngameSystems` and `WriteGameRegistryValue`, by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**files, functions no scenario enters** (28 of 142 after `save-midgame` (#422), and `load-midgame` (#442), and `mission-defeat`, `mission-victory` and `mission-radius` (#444), and the six `console-` scenarios (#445); 114 are entered, 80.3%), by reason:

- Network only (6): `LzssCompress`, `LzssDisablePreset`, `LzssDisablePreset`, `LzssEnablePreset`, `LzssEnablePreset`, `LzssExpand`. Needs other machines or a network session; test mode runs every player on one machine. Covered by the replay recordings, #10 and #389.
- Menu or front end only (5): `ChangeDirectory`, `ChangeDrive`, `GetCurrentDriveLetter`, `GetDriveDirectory`, `GetStartDirectory`. The lobby, menus and dialogs, which test mode skips. Covered by #398's UI log.
- Save and load only (2): `AccountBank::WriteAuditFile`, `encryptByte`. Test mode saves (the `save` key, `save-midgame`) and loads that save (the `load` key, `load-midgame`, #442), which enters the `GetDoubleItem`, `GetStringItem` and `ReadBox` readers of `AccountBank` and `HapiBank`.
- Entered by the console: `MatchWildcard`, reached only through `DefaultCommandHandler` (a unit name typed at the console), by `console-units` (#445).
- Key, window or screenshot input only (4): `HAPI_OpenFileAppend`, `HAPI_OpenFileAppend`, `HAPI_WriteFile`, `HAPI_WriteFile`. Test mode sends no input. Covered by #398.
- Error paths only (1): `SquashErrorString`. Fatal errors and out-of-memory handlers, which a passing run never reaches.
- Developer tool only (2): `HAPI_CreateFile`, `RenameFile`. The GUI layout editor.
- Game data only (8): `FreeArchiveRecord`, `HAPI_LoadOpenFile`, `HAPI_LoadOpenFile`, `HAPI_TellFile`, `RemoveFile`, `RemoveFile`, `WriteBufferToFile`, `WriteBufferToFile`. Entered only with files the stock install lacks (OVR banks, `download` TDFs, briefings) or with a cache missing (palette and shade tables written on first run). `AccountBank::GetIntegerItem`, `AccountBank::LoadAccount`, `HapiBank::GetIntegerItem`, the other copy of `HAPI_TellFile` and `SquashUnpackedSize` are entered by the load of `load-midgame` (#442).
- Entered by the shutdown: both `HAPI_CloseArchive`, by `ui-dialogs` (#1055), which leaves the game through its exit menu, so `ShutdownIngameSystems` runs and the profile is written at the CRT's exit (#1155).

**state, functions no scenario enters** (52 of 565 after the scenarios of `reference/scenarios/`; 513 are entered, 90.8%), by reason:

- Shutdown only (2): `BlockVector::~BlockVector` and `BlockVector::~BlockVector`, the destructors of the LOS table and order table arrays. Both are members of `SimGlobals` (`g_losTables`, `g_missionOrderTableVec`), destroyed by game's `DestroySimGlobals`, an `atexit` handler that runs after the profile is written (the LOS tables are also freed from `FreeLosTables`, which is dead). `ui-dialogs` (#1055), which leaves the game through its exit menu, enters the destructor of the damage table array, from `FreeWeaponTypes`.
- Template instances no entered function uses (49): `??8@YG_NABU?$Ref@D@@PAD@Z`, `??8@YG_NABU?$Ref@G@@PAG@Z`, `??8@YG_NABU?$Ref@UFrameRing@@@@PAUFrameRing@@@Z`, `??8@YG_NABU?$Ref@VOrderFx@@@@PAVOrderFx@@@Z`, `??8@YG_NABU?$Ref@VPlayerFrameInfo@@@@PAVPlayerFrameInfo@@@Z`, `??9@YG_NABU?$Ref@UWeaponDef@@@@PAUWeaponDef@@@Z`, `??9@YG_NABU?$Ref@VPlayerFrameInfo@@@@PAVPlayerFrameInfo@@@Z`, `BlockVector::Capacity`, `BlockVector::Capacity`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::CopyAssign`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::Erase`, `BlockVector::operator?4`, `BlockVector::operator?4`, `Ref::Ref`, `Ref::Ref`, `Ref::Ref`, `Ref::get`, `Ref::get`, `Ref::get`, `Ref::get`, `Ref::get`, `Ref::get`, `Ref::operator?B`, `Ref::operator?B`, `Ref::operator?B`, `Ref::operator?B`, `Ref::operator?B`, `Ref::operator?C`, `Ref::operator?C`, `Ref::operator?C`, `Ref::operator?C`, `Ref::operator?C`, `Ref::operator?C`, `Ref::operator?C`, `Ref::operator?D`. These are the `Ref` accessors and comparisons of `interfaces/ref.h` and the `BlockVector` members of `src/state/block_vector.h`, one instance for each type and member. No function a scenario enters calls them.
- Error paths only (1): `RefOutsideBlock`. The fatal error of a `Ref` whose pointer lies outside the state block, which a passing run never reaches.

**harness** (1499 functions). The test harness of #3 (`src/harness`). No phase root. 163 functions are called from outside; the busiest are `HarnessViewRand` (21), `HarnessCrtSeed` (2). It imports 147 functions (game 39, platform 40).

**presentation** (1432 functions). Rendering, UI and sound (`src/graphics`, `src/gui`, `src/frontend`, `src/ingame`, `src/sound`), except what a phase walk reaches, the main loop and frame handlers (game), and the timer, window and environment code of `src/graphics/display.cpp` (platform). No phase root, and none of its functions calls one (a test checks this). 300 functions are called from outside, mostly by game (220 distinct functions); the busiest are `PlaySoundByName` (7), `GetDisplay` (20), `GetGafFrame` (13). It imports 405 functions: platform 160, network 54, files 32, game 44, map 4. The reverse direction is the one to remove: the nine module subsystems import from presentation, weapons, los_radar and features most of all. Its coverage varies between runs in the functions that follow. `UpdateCdCategoryByActivity` samples the sim's CD-activity counts on a wall-clock timer (`GetTicks`, which reads `host_time_ms`), so which of its branches run depends on how fast the run went. `Lock` (a static copy in each of `src/graphics/palette.cpp`, `pcx.cpp` and `surface.cpp`) and `LockMain` (`src/gui/mouse.cpp`) are the main thread's side of the blit lock: they wait on its event only when the cursor thread holds the lock at that instant, so their wait lines and branches run in some runs and not others (one wait in `LockMain` is 3 lines and 2 branch sides, which the run behind the baseline of b80c7cc40 counted and the next nightly did not, #1563). `OnCdFadeTimer` and `OnNextTrackTimer` (`src/sound/cd_audio.cpp`) are the wall-clock timer callbacks of the CD fade. `Sound::SetTrackCategory`, which many callers use, adds `OnCdFadeTimer` on a change from a category other than 4, with no fade running, when the playback order is 4 or the new category is 2 or 3; the end of a fade into category 0 adds `OnNextTrackTimer`. `frontend-endgame` and `frontend-skirmish` enter `OnCdFadeTimer` and run its fade steps; the end of the fade and `OnNextTrackTimer` are reached only by long scenarios (`skirmish4-long`, `long-great-divide-2p`, `long-greenhaven-8p`), and not in every run (#1563). Leaving both functions out also drops the entry and fade steps that the two frontend scenarios cover. `data/coverage.csv` marks each of them, every copy of `Lock` included, with an `unstable:` row and `tools/coverage.py` leaves them out of the presentation counts; `FindGafEntry` also read as varying because a lost counter update makes llvm-cov report a saturated count, which the tool now ignores.

**platform** (1546 functions). Devices, files, memory, the TDF and `HapiBank` readers, the console and the C library, and the timers (`GetTicks`, `GetMilliseconds`), window and environment code of `src/graphics/display.cpp` (set by `override`). No phase root. 314 functions are called from outside, by presentation (160 distinct functions), game (106), network (52) and units (47); the busiest are `GameFreeThunk` (162), `operator new` (125), `operator delete` (83), then `Translate` (77) and `GameAllocIgnoreTag` (77). It imports 288 functions: game 102, presentation 46.

**seams** (227 functions). No phase root. The native side of the seam function tables of #8 (`src/seams`). 192 functions are called from outside. It imports 146 functions.

**files** (169 functions). No phase root. The archive and bank readers (`src/files`: `HapiBank`, HPI and SQSH archives). 78 functions are called from outside.

## The sim event queue

Sim tells presentation what happened through one queue, so that sim calls no presentation function and keeps no result of one. The queue is a ring of 4096 records of 32 bytes (128 KiB) in the shared state block (one allocation tagged `SIM EVENTS`, made with the sim globals), classed `view`, and in no trace, so it never changes a digest. A save does not hold it: it is empty at the start of a match, after a load and after each frame's drain.

A record is, in order, `kind` (u16), `flags` (u16), `tick` (u32, the tick the event was recorded in) and six u32 arguments (unused ones are 0). The queue also holds a head and a tail, which count the records drained and recorded, and a count of the events dropped. The records between head and tail are the pending events, oldest first.

Sim records an event with `RecordSimEvent(kind, flags, args, count)`, an engine service of `interfaces/services.h`. Values that sim owns (positions, amounts, flags) are copied into the record at that moment. A unit is recorded by its index in the unit table, never by address, a player by its index, and a text, a sound or a GUI screen by its number in a table published with the kind (below). No argument is an address. A check that reads only sim state (whether the unit is alive, for instance) is made by sim before it records. A check that depends on the machine (which player is the local one, the selection, the camera, the screen, the sound settings, a display option) is made by presentation at the drain, so that sim records the same events on every machine.

An event with more than six arguments (up to twelve) takes a second record straight after the first, with flag bit 15 set (`SIM_EVENT_CONTINUED`) and the seventh to twelfth arguments. Both records are recorded or neither: a queue with room for one only drops the event. The drain reads the pair as one event. The arguments below are listed as one run, in order, and a number in brackets is the count of values (a position is three: x, y, z, as fixed-point integers).

Presentation drains the queue at fixed points, in every mode: at the start of each frame (`MainFrameTick`), before the speech pump, which is the first reader of speech; on entry to `RunGameSteps`; in each step after every phase from 1 to 7 (the drain after phase 7 comes before the camera follow and the particle update); and at each step's end, before the step is closed, for what the later parts of the step recorded (the resource sharing of network play, the blink and the expiry of eyeballs); and in `ShutdownIngameSystems`, after the kill of every unit and before `FreeUnitMemory` frees the units, for what the kills of a game's shutdown recorded (a layout change and the units' last speech), which name units by index. The frame-start and entry drains take what was recorded outside any step (the units placed at the start of a match, which speak at once; a build menu change, a screen redraw, a line of speech from an order). Nothing is recorded between the last step's closing drain and the end of the call, so there is no drain after the loop. A drain takes the records in order, oldest first, and acts on each as the call it replaced did. Each drain sits before the first reader of what was recorded, because 3.1c applied these effects inline, where they were recorded: the speech pump reads the speech queue at the start of the next frame, and the camera follow and the particle update read shakes and new particles in the same step. A re-implementation must keep these drain points: draining later moves the shake and the first update of new particles by a step, which the traces cannot see but the stored frames can. Drawing from the view random stream, the only stream presentation draws from, moves with the effect to the drain, and it is not hashed. The drain after each phase, and not one after the last, is there for the order of those draws: in 3.1c every emitter draws when it is called, so the draws of a phase come before the draws of the next phase, and a draw made inline by a later phase (a puff of smoke from the projectiles) must come after the queued effects of the earlier phases (the wake of a ship). A drain only after phase 7 let the inline draw come first, which swapped the values two emitters received; every later shake offset and particle timer then differed, 20 to 35 ticks before any count of draws did. The view draws are counted in the UI log (`view` record, docs/ui-log.md), and the check compares them with the reference tick by tick.

When the queue is full, a test-mode run ends with a fatal error naming the queue, so that a scenario can never lose an event unseen. When playing, the new event is dropped and counted. The most that one step recorded in the 65 scenarios of the suite is 123 records, and the first drain after a load held 352 (336 plumes over the geothermal vents of one map, recorded while the features were placed), so the ring holds more than eleven times the larger count.

The radar events carry no values in the record: sim appends a snapshot to the radar arena, a second buffer of the state block (2 MiB, one allocation tagged `SIM RADAR`, classed `view`, in no trace), and records the snapshot's offset. A units snapshot is 8 bytes and 48 bytes per unit the radar shows and 12 bytes per projectile it shows. A mapped snapshot is 12 bytes and one byte per half-resolution map cell. The drain draws from the snapshots in order and, when the queue is empty, empties the arena. A full arena ends a test-mode run with a fatal error, as a full queue does, and drops the snapshot when playing.

To add a kind of event: add its name and the meaning of its arguments to `SimEventKind` in `interfaces/sim_events.h`, record it in sim, handle it in the drain of presentation, and add its section to docs/sim-events.md.

The kinds, with the arguments of each and what the drain does:

| kind | arguments | the drain |
|---|---|---|
| 1, unit speech | the unit, the kind of line (the voice slot, as the unit's sound category names it), a speech text (below). Flag bit 0: only said while the unit is off screen | Skips the event when the unit does not belong to the local player, when it has died since (its alive bit is clear: its death removes its pending lines) and, for the flagged event, when the unit is on screen at that moment. Then the line enters the speech queue, which keeps one line per kind, orders the lines by priority and speaks the first when the speech interval has passed. A slot freed and given to a new unit in the same frame cannot be told from the old one, which is the one case that differs from speaking at the call |
| 2, sound | a sound name (below), the play flag | Plays the sound by name |
| 3, nano particles | the origin (3), the low and high corners of the target box (6), the particle list | A build, repair or resurrect beam of particles flows from the origin to the box |
| 4, reverse nano particles | the low and high corners of the source box (6), the origin (3), the particle list | A reclaim or capture beam of particles flows from the box to the origin |
| 5, teleport particles | the start (3), the end (3), the lifetime in ticks, the particle list | Sparks fly from the start to the end |
| 6, thrust particles | the start (3), the end (3), the period, the lifetime in ticks, the particle list | A jet plume streams from the start to the end |
| 7, wake particles | the start (3), the end (3), the period, the particle list | A wake trails from the start to the end |
| 8, bubbles | the start (3), the end (3), the period, the particle list | Bubbles rise from the start to the end |
| 9, weapon smoke | the position (3), the particle list | A puff of smoke where a weapon fired |
| 10, timed plume | the position (3), the particle list | A plume over a geothermal vent |
| 11, screen shake | the two offsets, the strength | Adds to the shake of the screen, unless the player turned screen shake off |
| 12, disc activity | the amount, two players | Counts the amount in the disc activity meter (which picks the music) when either player is the local player |
| 13, forces destroyed | the player | Prints the message that the side's forces are destroyed, in the side's name and with one of three texts chosen from the view random stream |
| 14, score flash | the killer's slot, the loser's player | Flashes the killer and the loser on the score panel, when the player's options show it |
| 15, selection orders dirty | the unit | Redraws the orders panel when the unit is selected and belongs to the local player |
| 16, build menu update | the unit | Writes the queued build counts into the build menu when the unit is the one shown |
| 17, deselect | the unit | Removes the unit from the selection when it can no longer be selected (unfinished, in transit or in a transport that is not allowed to carry it) |
| 18, redraw screen | a screen (below) | Marks the GUI as changed when that screen is on top |
| 19, focus commander | the force flag | Centres the camera on the commander of the viewed player and, with the flag, selects it and closes the open screens |
| 20, close screens | the force flag | Closes the screens above the game screen, unless a dialog is open and the flag is 0 |
| 21, player took the lead | the player, the kills that put it there | Prints the message that the player has taken the lead, in the player's name and with the kills |
| 22, player left | the player's network id | Prints the message that the player left the game, in the player's name and with one of eight texts chosen from the view random stream, unless the local player was rejected or no slot has the id |
| 23, build queue sound | the player of the unit, the change | Plays the add or subtract sound of the build menu when the player is the one shown |
| 25, watch prompt | the player | Asks the local player whether to keep watching after a defeat |
| 26, watch mode notice | the player | Tells the local player that hosting AI players that are still alive keeps the match going |
| 27, smoke | the position (3), the emit period, the lifetime in ticks, the particle list | A smoke plume rises from the position: over a corpse, or behind an explosion on land. The smoke picks its animation frames from the view random stream |
| 28, white smoke | the position (3), the particle list | A puff of white smoke: a burning feature, a projectile trail or end, a venting piece of a unit |
| 29, black smoke | the position (3), the particle list | A puff of black smoke from a unit's script |
| 30, sound at | the sound index of the game, the position (3), the players who hear it (bit n for player n) | Plays the sound at the position, when the sound settings allow it and the local player is one who hears it (the position is on the map and, as sim saw it when recording, explored or in sight of that player). With 3D sound off, a sound off screen plays quieter |
| 31, sound at name | a sound name (below), the position (3), the players who hear it | Plays the named sound at the position, with the same checks as kind 30 |
| 32, remove speech | the unit | Drops the unit's pending lines from the speech queue |
| 33, message | a message text (below), the value | Puts the line in the message log: the text with ON or OFF (value 0 or not) for a toggle, or with the number |

The particle list is the index of the list the particles are drawn in. A particle kind that sim cannot change is not an argument.

**Speech texts.** Argument 3 of a unit speech is 0 for the text of the line's kind, or one of these; the text is translated at the drain: 1 Attacking, 2 Building, 3 Building complete, 4 Capture failed, 5 Capturing, 6 Construction stopped, 7 Construction terminated, 8 Construction terminated by hostile action, 9 Guarding, 10 I can't get there, 11 I can't reach the construction site, 12 Landing, 13 Landing aborted, 14 Landing aborted: all pads are occupied, 15 Landing aborted: no pads available, 16 Landing failed, 17 Loading, 18 Loading unit, 19 Patrolling, 20 Preparing for transport, 21 Reclaiming, 22 Reclamation failed, 23 Repair aborted., 24 Repairing, 25 Repair mission failed, 26 Repairs unsuccessful., 27 Ressurection failed, 28 Resurrection complete, 29 Resurrection failed, 30 Starting construction, 31 Target area was blocked, 32 That unit cannot be captured, 33 That unit cannot be reclaimed, 34 That unit is a cloud of vapor and cannot be captured, 35 Transport mission failed, 36 Unable to create any more units, 37 Unable to unload unit, 38 Unit is too heavy to transport, 39 Unit is too large to transport, 40 Unit repaired, 41 Unloading, 42 Unloading process is proceeding non-optimally, 43 Waiting for target area to clear.

**Sound names.** 0 is "Victory Condition", the cue of a satisfied victory condition, and 1 is "treeburn", the sound of a feature catching fire.

**Screens.** 0 is "BUILDER.GUI", the build menu.

**Message texts.** 0 Toggled ShareMetal to: %s, 1 Toggled ShareEnergy to: %s, 2 Toggled ShareMapping to: %s, 3 Toggled ShareLOS to: %s, 4 Toggled ShareRadar to: %s (each with ON or OFF), 5 OK.  Will share metal if above %d, 6 OK.  Will share energy if above %d.

**What stays a call.** A call whose result sim uses, or that sim makes to set up a screen or load an asset, is not an event: the dialog handlers and the dialogs that sim builds and hands a handler to, the camera follow block of the unit update, the model state of COB pieces, the radar picture and the load-time asset calls are not on the queue (#608 removes them). The visibility check of a unit effect (`UnitScript::EmitSfx`) stays where it is, because it also gates the piece transforms that sim stores. An error box that stops the game until it is answered (a unit file or mission file that cannot be used) is a platform call through `host_message`, not an event. `GetLocalizedString` reads loaded data into the unit and mission definitions that sim keeps, so it is a service of the engine, which no module imports, not an event.

## Calls that are not events

Sim calls these engine services instead of recording an event, because they build or load what sim keeps and return a result: the GAF readers (`GetGafFrame`, `InitGafSequence` and `StepGafSequence` of `interfaces/services.h`, and `GetGafSequenceFrame`, `FindGafEntry` and `LoadGaf` of `src/util/engine_services.h`), the model and script loaders (`Load3do`, `MirrorObject`, `BindModelTextures`, `GetObjectHeight`, `LoadCobScript`, `FreeCobScript`, `GetCobChecksum`), the frame and asset loaders (`AllocFrame`, `BuildLensFrame`, `StripExtension`, `LoadSoundByName`), the unit picture cache (`InitUnitPictureCache`, `FreeUnitPictureCache`, `ReleaseUnitPictures`), the map list (`LoadMapList`, `FreeOtaEnumCache`) and the radar frame of a TED map (`BuildTedRadarFrame`). The piece transforms (`CreateObjectState`, `FreeObjectState`, `UpdateObjectState`) are units code reached through three units seam slots, the conditions object is built through the players slot `NewConditions`, and the build count change is the orders slot `QueueBuildOrder`.

Presentation code that used to run inside a tick runs from the frame code now. The auto-follow camera block (the follow key, the selection and camera cycling) is `UpdateAutoFollow`, called by the frame code right after the unit update and before the phase hash, at the point of the tick where it used to run.

## Coverage

`data/coverage.csv` is the baseline of how much of each subsystem the scenarios of `reference/scenarios/` run, measured with clang source-based coverage of the coverage build (#385). Besides one totals row per subsystem it lists each subsystem's never-entered functions and its dead functions. Raising it is #405.

```sh
tools/coverage_runtime.sh                     # fetch the profile runtime sources of compiler-rt
cmake -S . -B build/coverage -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/clang-cl-i686.cmake -DBT_COVERAGE=ON
cmake --build build/coverage
uv run tools/coverage.py --exe build/coverage/TotalA.exe --game-dir ~/.ta           # play the suite, print the table
uv run tools/coverage.py --exe build/coverage/TotalA.exe --game-dir ~/.ta --check   # fail if a subsystem's coverage fell
uv run tools/coverage.py --exe build/coverage/TotalA.exe --game-dir ~/.ta --write   # replace the baseline
```

Every column counts functions the way `tools/coverage.py` does, which is not the way the table at the top does: `entered of live functions` and `never entered` count the live functions of the compiler's export (inline and generated ones included) and `dead` the functions 3.1c cannot reach, while the table at the top counts every function of `data/rwsets.csv`. The `Coverage:` line of each section above counts the same way as this table. The simulation subsystems are in bold. `state` is the shared state block code (`interfaces/ref.h`, `src/state/`), not a simulation subsystem. A function counts as entered when its execution count is above 0; a line is hit when its count is above 0; each branch condition has a true and a false side, and each side taken at least once is covered. Branches are `-` where the subsystem has none. The function counts are the compiler's: they include inline and compiler-generated functions, so they differ from the counts above.

A dead function is one that 3.1c's code cannot reach: the modern link drops it, and no function the link keeps has it inlined. The coverage link keeps every function, because the profile data names each one, so `tools/aliases.py` walks the sections again without the profile data as a root and writes `live_counters.txt` beside the exe; a function that was not entered and whose profile counter is not in that file is dead. A function inlined into a kept function is live, though it has no symbol of its own. Dead functions have their own rows in `data/coverage.csv` (`dead` 1) and are left out of the function, line and branch counts and out of the never-entered column; the dead column gives their number. A static function's profile counter is named by the file's basename and the function (`file.cpp_<name>`), and `display.cpp`, `settings.cpp` and `sound.cpp` each occur twice in the tree, so a static with the same decorated name in both files of such a pair would share a counter name and a dead one could read as live; the baseline shows no such case.

`--write` also writes `data/coverage_functions.csv`, the same measurement per entered function: its counts, and its unhit lines and untaken branch sides as offsets from the function's first line. When `--check` finds a fall it names, for each subsystem that fell, the functions that lost lines or sides against that file, so one run is enough to say what is no longer reached.

A live function whose lines, branches or entry follow timing (a wall-clock sampler, a wait on a lock another thread holds, a timer callback such a sampler starts) is marked by hand with a row of `functions` 0, `dead` 0 and a reason starting `unstable:`. It is left out of every count of its subsystem, the function counts included, since a run may not enter it at all. `--write` keeps the row, and `--check` and `--write` fail on a row that matches no live function. A branch side whose count is 2^62 or more (an underflowed counter, from an update lost between threads) is not covered.

A live function that the suite cannot enter by design is counted apart, like a dead one: its row has `functions` 1, `dead` 0 and a reason starting `kit:` or `demo:`, and it is left out of every count of its subsystem, the never-entered column included. `kit:` marks the native of a seam slot that the oracle kit added and no 3.1c code calls (only in `seams`). `demo:` marks a function of the HPA* pathfinder demo (`src/ai/pathfind_hpa.cpp`, #930) or of the idle ai demo (`src/ai/ai_idle.cpp`, #968): alternatives to 3.1c's pathfinder and ai that a scenario can select only by changing its traces, so the pathfinding and ai rows measure the default modules alone. `--check` fails when such a function is entered, and `tools/coverage.py` prints both lists after its table. A never-entered function defined under `src/wasm/` is counted apart in the same way without a hand-written row: its reason `wasm:` follows from its path (the coverage run plays the modules as native code, so no scenario can enter the host glue), `--write` writes it and `--check` ignores it on reading, and `tools/coverage.py` prints it in a third list. An entered function under `src/wasm/` counts as before.

| subsystem | entered of live functions | functions | lines | branches | never entered | dead |
|---|---|---|---|---|---|---|
| **wind_meteors** | 16 of 16 | 100.0% | 98.0% | 75.0% | 0 | 0 |
| **economy** | 53 of 55 | 96.4% | 92.2% | 74.2% | 2 | 3 |
| **features** | 55 of 55 | 100.0% | 90.7% | 77.8% | 0 | 4 |
| **ai** | 107 of 122 | 87.7% | 84.3% | 79.2% | 15 | 31 |
| **pathfinding** | 72 of 79 | 91.1% | 83.3% | 69.1% | 7 | 10 |
| **weapons** | 107 of 117 | 91.5% | 91.5% | 75.9% | 10 | 19 |
| **targeting** | 21 of 21 | 100.0% | 96.2% | 79.1% | 0 | 1 |
| **los_radar** | 97 of 99 | 98.0% | 93.0% | 77.0% | 2 | 22 |
| **orders** | 243 of 255 | 95.3% | 85.6% | 65.6% | 12 | 18 |
| **units** | 115 of 122 | 94.3% | 88.9% | 73.2% | 7 | 28 |
| **players** | 114 of 163 | 69.9% | 76.1% | 66.0% | 49 | 10 |
| **map** | 73 of 76 | 96.1% | 95.3% | 83.8% | 3 | 9 |
| **mission** | 33 of 47 | 70.2% | 77.5% | 63.0% | 14 | 1 |
| **scripts** | 65 of 87 | 74.7% | 86.5% | 78.2% | 22 | 6 |
| **movement** | 118 of 177 | 66.7% | 69.4% | 62.2% | 59 | 8 |
| files | 114 of 142 | 80.3% | 80.5% | 66.1% | 28 | 35 |
| game | 371 of 464 | 80.0% | 65.0% | 45.5% | 93 | 26 |
| network | 66 of 297 | 22.2% | 12.6% | 5.1% | 231 | 74 |
| platform | 374 of 681 | 54.9% | 40.9% | 28.7% | 307 | 89 |
| presentation | 773 of 1146 | 67.5% | 52.4% | 42.7% | 373 | 295 |
| seams | 218 of 234 | 93.2% | 94.7% | 59.6% | 16 | 0 |
| state | 513 of 565 | 90.8% | 74.5% | 51.3% | 52 | 59 |

Functions are assigned to a subsystem by `data/subsystems.csv` first, then by the names of special members (`X::X`, `X::~X`, `X::operator<code>`). A function still without a row is `state` when its file is under `interfaces/` or `src/state/`, else it gets the subsystem that the rules of `tools/coupling.py` give its name and file. Functions in `src/harness/`, `build/` and `toolchain/` are left out.

The runtime is clang's profile runtime (`lib/profile` of compiler-rt), built from source for i686 against the MSVC 5 C runtime in `CMakeLists.txt`. It works under Wine, so the fallback of clang's trace-pc-guard instrumentation was not needed. The game ends with `TerminateProcess`, and the runtime's own initialiser is not linked, so `host_exit` writes the profile itself (`__llvm_profile_initialize_file`, then `__llvm_profile_write_file`). A scenario that leaves the game through its exit menu (`ui-dialogs`, #1055) ends at the CRT's `exit` instead, and there the `atexit` handler that `HarnessInit` registers in the coverage build writes it the same way (#1155). An `atexit` handler registered before `HarnessInit` runs after that write, so its functions are never counted. `LLVM_PROFILE_FILE` takes a `Z:\` path.

## Notes from the data

- **`order_targets.cpp` is in orders.** It holds the order goal objects (`PathGoal`, `PointMarker`, `RingApproach` and the rest: most of the file is in orders), so the file rule puts it in `orders`, while #16 lists it for targeting. Targeting is then small, and most of it is from `unit_targets.cpp`. The pathfinding section shows the same line from the other side: the goals are what pathfinding calls into.
- **`movement_class.cpp` is units'.** The file holds the movement class table and its definition functions, plus `NopAfterFeatureEnum`, which is features'. The pass maps are map's, in `src/map/pass_map.cpp` (#1002), while #14 lists `movement_class.cpp` for pathfinding.
- **`unit_targets.cpp` is split four ways** by the name rules: units and targeting hold most of it, orders and weapons the rest.
- **Phases cut across subsystems.** The phase roots are in wind_meteors, economy, features, weapons, units, players and game, and none is in ai, pathfinding, los_radar or orders. `UpdatePlayers` runs economy, ai, pathfinding and los_radar work, and `UpdateAllUnits` runs orders and weapons work. A module's entry point is often called from another subsystem's phase, not from the loop.
- **`g_game` is left out of the read lists.** Every subsystem reads it as the root pointer; the fields behind it are the items listed.

Limits of the data:

- `Game::` fields are keyed by name, not by offset. Each source file declares its own partial view of `struct Game`, so two names for one offset are two items, and two subsystems can share bytes the tables show as separate. A clang layout run would fix this.
- Only strong writes count as writes. An address taken or a pointer passed to a non-const parameter counts as a read, so a setter that writes through a pointer (targeting's) shows as a reader, and the callee's own rows show the write.
- Shared value types (`Vec3`, `Point`, `Point16`, `Fixed`) and unrelated structs with one name (`Grid`, `Pos`) give every subsystem that touches them a row. The value types are left out of the named counts and lists but still counted in the totals; the unrelated structs are not left out.
- Calls through a function pointer or a virtual method appear only where `data/hazard_edges.csv` resolves them by hand.
- Destructors are missing from the call data until #133, so the cleanup calls of a subsystem are undercounted.
- A function in a mixed folder (`src/game`, `src/map`) is assigned by file, then by phase walk, then by name. The overrides in `data/subsystems.csv` fix the known misses; a wrong assignment shows as a surprising coupling above.
