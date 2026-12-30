#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "win_types.h"
#include "../state/load_data.h"

#include "../mission/mission.h"
#include "../state/sim_events.h"
#include "../state/sim_radar.h"
#include "../state/game_rand.h"
#include "../../interfaces/seams.h"
#include "../../interfaces/map.h"
#include "../../interfaces/pathfinding.h"
#include "../../interfaces/economy.h"
#include "../../interfaces/los_radar.h"
#include "../../interfaces/players.h"
#include "../../interfaces/wind_meteors.h"
#include "../seams/economy_world.h"
#include "../../interfaces/host.h"
#include "game_state.h"
#include "match_setup.h"
#include "../state/block.h"
#include "console_commands.h"
#include "../util/tdf.h"
#include "../harness/harness.h"

struct Force640x480Display;
struct GafSequenceSource;

#pragma pack(push, 1)
#include "../gui/gui.h"

#include "../network/player.h"

#include "game.h"

class Sound;

#pragma pack(pop)

// GLOBAL: 0x511de8
extern Game* g_game;

extern const char g_offscreenSurfaceName[];

int __stdcall AllocSurface(const char* name, int width, int height);
#include "../graphics/surface.h"

// FUNCTION: 0x490ac0
void CreateOffscreenSurface()
{
    g_game->screen = (void*)AllocSurface(g_offscreenSurfaceName, g_game->width_37e1f, g_game->screenHeight);
    SetRestoreSurface((int)g_game->screen);
}

#include "../graphics/object_pool.h"

// FUNCTION: 0x490b00
void FreeOffscreenSurface()
{
    GameFreeThunk((int*)g_game->screen);
    g_game->screen = 0;
    SetRestoreSurface(0);
    RestoreScreen();
}

void __stdcall SetCloseHandler(void (__cdecl *callback)(int), int param);
void __cdecl LeaveNetGameCallback(int param);
#include "../frontend/options.h"
#include "main_loop.h"
#include "game_load.h"
#include "../ingame/build_placement.h"
#include "../util/engine_services.h"

// FUNCTION: 0x490b30
void __stdcall SetGameMode(int param)
{
    g_game->mode_391f1 = param;
    switch (param) {
    case 0:
        g_game->handler = InitFrame;
        break;
    case 1:
        g_game->handler = ReturnToMainMenuFrame;
        break;
    case 2:
        g_game->handler = MenuFrame;
        break;
    case 3:
        g_game->handler = PreBattleFrame;
        break;
    case 4:
        g_game->handler = CampaignSetupFrame;
        break;
    case 5:
        g_game->handler = LoadingScreenFrame;
        break;
    case 6:
        g_game->handler = BattleFrame;
        break;
    case 7:
        g_game->handler = EndGameFrame;
        break;
    default:
        g_game->handler = 0;
        break;
    }
    if (param == 6) {
        SetCloseHandler(HandleBattleQuitPrompt, 0);
    } else {
        SetCloseHandler(LeaveNetGameCallback, 0);
    }
}

#include "../util/math.h"
#include "scheduler.h"
#include "wind_meteors_events.h"

#if BT_ACCESS_LOG
#include "../../lib/accesslog/access_log.h"
#endif

// FUNCTION: 0x490c40
void __cdecl UpdateWindOnStream(RandStream stream)
{
#if BT_ACCESS_LOG
    AccessLogPassScope accessPass(ACCESS_PASS_WIND);
    AccessLogEntity();
#endif
    if (g_game->windCounter < ((unsigned int)g_game->ticks)) {
        g_game->windCounter += ((int)((__int64)GameRand(stream) * 10 / 0x8000) + 5) * 30;

        int range = g_game->windSpeedMax - g_game->windSpeedMin;
        int n = RandomInt(range);
        g_game->windSpeed = g_game->windSpeedMin + n;
        if (g_game->windSpeed != 0)
            g_game->windDirection = RandomInt(0x10000);

        g_game->windX = -ScaledSin((short)g_game->windDirection, g_game->windSpeed) * 2;
        g_game->windZ = -ScaledCos((short)g_game->windDirection, g_game->windSpeed) * 2;

        g_game->windStrength = (float)g_game->windSpeed / (float)g_game->windSpeedDenominator;
        if (1.0 < g_game->windStrength)
            g_game->windStrength = 1.0f;

        g_game->windEnabled = 1;
    } else {
        g_game->windEnabled = 0;
    }
}

// FUNCTION: 0x490da0
void ResetGameSpeed()
{
    if (g_seams.mission->GetGameType() == 3) {
        g_game->gameSpeed = (unsigned short)(10);
        g_game->effectiveGameSpeed = 10;
    }
    g_game->carry = 0;
}


#include "../network/net_game.h"
int __stdcall BroadcastPacket(int player, void* data, int size);
void __stdcall AddMessage(char* text, int key, int value, int last);

// FUNCTION: 0x490df0
void __stdcall SetGameSpeed(int speed, int broadcast)
{
    if (speed > 0x14)
        speed = 0x14;
    if (speed < 1)
        speed = 1;
    if (speed != g_game->gameSpeed) {
        char buf[100];
        int d = speed - 10;
        if (d == 0) {
            strcpy(buf, Translate("Game Speed Normal"));
        } else {
            sprintf(buf, "%s  %c%d\n", Translate("Game Speed"),
                    (d > 0) ? '+' : ' ', d);
        }
        AddMessage(buf, 2, 0, 10);
    }
    g_game->gameSpeed = speed;
    g_game->effectiveGameSpeed = speed;
    if (broadcast) {
        HarnessUiSpeed(speed);
        char data[3];
        data[0] = 0x19;
        data[1] = 1;
        data[2] = (char)speed;
        BroadcastPacket(GetLocalDpid(), data, 3);
    }
}

// FUNCTION: 0x490ee0
void IncreaseGameSpeed()
{
    unsigned short value = g_game->gameSpeed;
    if (value < 0x14) {
        SetGameSpeed(value + 1, 1);
    }
}

// FUNCTION: 0x490f10
void DecreaseGameSpeed()
{
    unsigned short value = g_game->gameSpeed;
    if (value > 1) {
        SetGameSpeed(value - 1, 1);
    }
}

struct CdListsBlock {
    char unknown_0[0x24];
    unsigned char tracks[0xaa0 - 0x24];
};

extern CdListsBlock g_cdListsDiscEntries;

#include "settings.h"

// FUNCTION: 0x490f40
void LoadCdLists(void)
{
    unsigned int size = 0xaa0;
    if (ReadGameRegistryValue("CDLISTS", &g_cdListsDiscEntries, &size) == 0) {
        memset(&g_cdListsDiscEntries, 0, sizeof(g_cdListsDiscEntries));
    }
}

#include "../sound/sound.h"

// FUNCTION: 0x490f80
void SaveCdLists()
{
    for (int i = 0; i < ((Sound*)g_game->sound)->GetTrackCount(); i++) {
        g_cdListsDiscEntries.tracks[i] = ((Sound*)g_game->sound)->GetCategoryOfTrack(i + 1);
    }
    WriteGameRegistryValue((void*)"CDLISTS", &g_cdListsDiscEntries, sizeof(g_cdListsDiscEntries));
}

extern int DAT_0051e848;
extern int g_cachedCdTrackTypes;
extern int DAT_0051e850;
extern int DAT_0051e854;
extern int DAT_0051e858;
extern int* g_savegameSideList;

// FUNCTION: 0x490fe0
void ReopenCdAudio()
{
    char tracks[16] = {1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0};
    char buf[0x88];

    int saved = ((Sound*)g_game->sound)->GetTrackCategory();
    host_music_close();
    host_music_open();
    ((Sound*)g_game->sound)->EnableCdAudio(g_game->musicMode & 1);
    ((Sound*)g_game->sound)->SetPlaybackOrder(g_game->cdMode);
    ((Sound*)g_game->sound)->SetTrackCategory(saved);

    int id = ((Sound*)g_game->sound)->GetDiscSerial();
    int index = 0;
    int* slot = &DAT_0051e848;
    while (1) {
        if (*slot != id) {
            slot = (int*)((char*)slot + 0x88);
            index++;
            if ((int)slot < (int)&g_cdListsDiscEntries + 0x20 + (int)sizeof(g_cdListsDiscEntries))
                continue;
            goto newdisc;
        }
        break;
    }
    {
        memcpy(buf, (char*)&g_cdListsDiscEntries + index * 0x88, 0x88);
        for (int j = index; j > 0; j--)
            memcpy((char*)&g_cdListsDiscEntries + j * 0x88,
                   (char*)&g_cdListsDiscEntries + (j - 1) * 0x88, 0x88);
        memcpy(&g_cdListsDiscEntries, buf, 0x88);
        ((Sound*)g_game->sound)->CopyTrackTypeTable(&g_cachedCdTrackTypes);
    }
newdisc:
    if (index == 0x14) {
        if (((Sound*)g_game->sound)->GetTrackCount() == 0x10) {
            if (((Sound*)g_game->sound)->IsFirstTrackData() != 0) {
                ((Sound*)g_game->sound)->CopyTrackTypeTable(tracks);
            }
        }
        int p = (int)&g_cdListsDiscEntries + 0xa18;
        for (; p > (int)&g_cdListsDiscEntries; p -= 0x88)
            memcpy((void*)p, (void*)(p - 0x88), 0x88);
        g_cachedCdTrackTypes = *(int*)&tracks[0];
        DAT_0051e850 = *(int*)&tracks[4];
        DAT_0051e854 = *(int*)&tracks[8];
        DAT_0051e858 = *(int*)&tracks[12];
        DAT_0051e848 = id;
    }
    if ((g_game->netGameFlags & 4) != 0 && g_game->mode_391f1 == 6)
        ((Sound*)g_game->sound)->PlayNextTrack();
    else
        ((Sound*)g_game->sound)->StopCdAudio();
}

extern const char g_skirmishInfoTag[];
extern const char g_cdListsKey[];
extern const char g_guisDirName[];
extern const char g_animsDirName[];
extern const char g_fontsDirName[];
extern const char g_commonGuiName[];
extern const char g_hattFont12Name[];
extern const char g_hattFont11Name[];
extern const char g_unitLimitKey[];

#include "../graphics/display.h"
#include "data_files.h"
#include "../frontend/frontend.h"
void __stdcall InitPacketTables(void* param_1);
#include "../sound/sound_types.h"
#include "../graphics/palette_tables.h"
void __stdcall MakeGrayTable(void* palette);
void __stdcall MakeBlueTable(void* palette);
#include "../debug/debug_lib.h"
#include "settings.h"
#include "side_data.h"
#include "../graphics/palette.h"
void* __stdcall GetGafFrame(void* gaf, int frame);
void __stdcall InitCursorFrames(void* p, void* value);
#include "../gui/gui_file.h"
#include "../graphics/draw.h"
#include "main.h"

// FUNCTION: 0x491200
void InitGame()
{
    unsigned int size;

    {
        host_memory mem;
        host_memory_status(&mem);
    }
    g_game->width_37e1f = GetScreenWidth();
    g_game->screenHeight = GetScreenHeight();
    g_game->screen = (void*)AllocSurface(g_offscreenSurfaceName, g_game->width_37e1f,
                                      g_game->screenHeight);
    SetRestoreSurface((int)g_game->screen);
    g_game->endGameFlags &= 0xfffe;
    g_game->endGameFlags &= 0xfffd;
    g_game->restartMissionRequest = 0;
    g_seams.mission->SetMissionType(0);
    if (g_seams.mission->GetGameType() == 3) {
        g_game->gameSpeed = (unsigned short)(10);
        g_game->effectiveGameSpeed = 10;
    }
    g_game->carry = 0;
    g_game->maxUnitsSetting = (unsigned short)(((short)g_game->maxUnits_37eec));
    g_game->maxUnits = (unsigned short)(((short)g_game->maxUnitsSetting));
    g_game->mode = 3;
    g_game->uiOptionFlags &= 0xfdff;
    g_game->uiOptionFlags &= 0xff7f;
    g_game->uiOptionFlags &= 0xfeff;
    SetPageFlipping(0);
    LoadGameResources();
    InitSound();
    ResetFrontendState();
    InitPacketTables(g_game->chatHudRing);
    LoadDataBegin();
    g_seams.orders->RegisterAllOrderTypes();
    LoadDataEnd();
    LoadDataMark();
    RegisterAICommands();
    LoadGameFonts();
    LoadDefaultPalette();
    LoadAllSound();
    LoadAlphaTable(g_game->paletteRgba);
    LoadShadeTable(g_game->paletteRgba);
    LoadLightTable(g_game->paletteRgba);
    MakeGrayTable(g_game->paletteRgba);
    MakeBlueTable(g_game->paletteRgba);
    g_game->options = (SkirmishOptionsTable*)(GameAllocIgnoreTag(g_skirmishInfoTag, 0x22c));
    LoadSettings();
    size = 0xaa0;
    int ok = ReadGameRegistryValue(g_cdListsKey, &g_cdListsDiscEntries, &size);
    if (ok == 0)
        memset(&g_cdListsDiscEntries, 0, 0xaa0);
    ((Sound*)g_game->sound)->EnableCdAudio(g_game->musicMode & 1);
    ((Sound*)g_game->sound)->SetPlaybackOrder(g_game->cdMode);
    ((Sound*)g_game->sound)->SetCdCallback(ReopenCdAudio);
    ReopenCdAudio();
    ((Sound*)g_game->sound)->SetTrackCategory(0);
    ApplyBrightnessAndVolume();
    LoadSideData();
    LoadLogos();
    SetBrightness(0.5 - g_game->brightness * -0.041666668f);
    SetCurrentGuiContext(&g_game->gui);
    SetGuiPath(&g_game->gui, g_guisDirName);
    SetAnimsPath(&g_game->gui, g_animsDirName);
    SetFontsPath(&g_game->gui, g_fontsDirName);
    SetDefaultFont(&g_game->gui.font, g_game->fontComix);
    InitCursorFrames(&g_game->gui, GetGafFrame(g_game->cursorNormal, 0));
    LoadGafFile(&g_game->gui, g_commonGuiName);
    LoadGafIntoSlot(&g_game->gui, g_hattFont12Name, 0);
    LoadGafIntoSlot(&g_game->gui, g_hattFont11Name, 1);
    g_game->gui.language = (FontGlyphTable*)g_game->gui.values[0];
    SetTextKeyColor(0xfe);
    SetFont(g_game->fontComix);
    g_game->debugMode = 0;
    g_game->movieCaptureIndex = 0;
    g_game->valueSet = 0;
    g_game->valueSet_38c63 = 0;
    g_game->unusedAfterMovieOutputRateDirty = 0;
    g_game->pendingSaveStore = 0;
    g_game->moviePlayer = 0;
    g_game->mode_391f1 = 0;
    g_game->handler = InitFrame;
    SetCloseHandler(LeaveNetGameCallback, 0);
    {
        host_memory mem2;
        host_memory_status(&mem2);
    }
    ClearPictureCache();
    g_game->gui.clearQuickKeys = 1;
    int limit = GetPreferenceInt((char *)g_unitLimitKey, 0xfa);
    if (limit > 500)
        limit = 500;
    else if (limit < 20)
        limit = 20;
    g_game->maxUnits_37eec = (unsigned short)(limit);
}

struct PacketBufferOwnerView;

#include "../gui/gui_file.h"
void __stdcall ReleasePacketData(PacketBufferOwnerView* obj);

// FUNCTION: 0x4916a0
void ShutdownGame(void)
{
    for (int i = 0; i < ((Sound*)g_game->sound)->GetTrackCount(); i++) {
        g_cdListsDiscEntries.tracks[i] = ((Sound*)g_game->sound)->GetCategoryOfTrack(i + 1);
    }
    WriteGameRegistryValue((void*)"CDLISTS", &g_cdListsDiscEntries, 0xaa0);
    FreePictureCache();
    FreeGafSlot(&g_game->gui, 1);
    FreeGafSlot(&g_game->gui, 0);
    FreeCommonGuiGaf(&g_game->gui);
    FreeLogos();
    FreeSideFonts();
    FreeSounds();
    FreeGameFonts();
    ShutdownSound();
    FreeAnimFiles();
    GameFreeThunk((int*)g_game->screen);
    g_game->screen = 0;
    SetRestoreSurface(0);
    RestoreScreen();
    g_seams.orders->ClearOrderTypeTable();
    GameFreeThunk((int*)((void*)g_game->options));
    g_game->options = (SkirmishOptionsTable*)(0);
    g_seams.units->FreeUnitInfo();
    ReleasePacketData((PacketBufferOwnerView*)g_game->chatHudRing);
    g_seams.mission->FreeOtaEnumCacheAndMission();
}

#include "../../interfaces/seams.h"

extern unsigned int g_scorePanelSlidePos;
extern unsigned int g_cdActivityRingWriteIdx;
extern int g_cdActivitySampleRing[30];

#include "../network/packets.h"
#include "../ingame/info_panel.h"
#include "../graphics/particles.h"
#include "../ingame/control_panel.h"
unsigned int GetTicks();

// FUNCTION: 0x4917d0
void LoadBattleAssets()
{
#if BT_ACCESS_LOG
    AccessLogSaveLoadScope accessWindow(ACCESS_WINDOW_LOAD);
#endif
    ResetChatHudIndices();
    memset(&g_game->chatRecipients_2bf1_b, 0, 11);
    g_game->orderMode = 1;
    g_game->buildTypeIndex = 0;
    g_game->bit5_2cc6 = 0;
    g_game->bit6_2cc6 = 0;
    g_game->hoverUnitId = 0;
    g_game->bits_37ebe.bit0_37ebe = 0;
    g_game->bits_37ebe.bit11_37ebe = 0;
    g_game->restartMissionRequest = 0;
    g_game->bits_37f2f_1.bit9_37f2f = 0;
    g_game->bits_37f2f_1.bit7_37f2f = 0;
    g_game->bits_37f2f_1.bit8_37f2f = 0;
    LoadLightBar();
    ResetSpeech();
    SimEventsClear();
    SimCaptureClear();
    LoadTextureGafs();
    g_seams.features->LoadFeatureFileList();
    HarnessPlan("[open 1] features.LoadFeatureFileList()");
    g_seams.units->InitUnitCategories();
    HarnessPlan("units.InitUnitCategories()");
    g_seams.features->NopAfterFeatureEnum();
    HarnessPlan("features.NopAfterFeatureEnum()");
    CreateParticleLists();
    g_seams.weapons->AllocWeaponArray();
    HarnessPlan("weapons.AllocWeaponArray()");
    g_seams.weapons->LoadWeaponTypes();
    HarnessPlan("weapons.LoadWeaponTypes()");
    g_seams.los_radar->LoadTntMap();
    HarnessPlan("los_radar.LoadTntMap()");
    EnsureMapTileData();
    ResetCameraState();
    g_seams.units->LoadUnitTypes();
    HarnessPlan("units.LoadUnitTypes()");
    g_seams.units->LoadDownloadMenus();
    HarnessPlan("units.LoadDownloadMenus()");
    g_seams.units->AllocateUnitMemory();
    HarnessPlan("units.AllocateUnitMemory()");
    g_seams.features->ResolveFeatureLinks();
    HarnessPlan("features.ResolveFeatureLinks()");
    g_seams.features->FreeFeatureFileList();
    HarnessPlan("features.FreeFeatureFileList()");
    MapMoveLimits limits[32];
    int classes = g_seams.units->GetMovementLimits(limits, 32);
    HarnessPlan("units.GetMovementLimits(block limits, 32) = %d", classes);
    g_seams.map->BuildAllPassMaps(limits, classes);
    HarnessPlan("map.BuildAllPassMaps(block limits, %d)", classes);
    PublishWindMeteors(WIND_METEORS_RESET, nullptr);
    SchedWindPhase(RAND_STREAM_LOAD);
    HarnessPlan("wind_meteors.Apply(block event WIND_METEORS_RESET, %d)", (int)sizeof(WindMeteorsEventHeader));
    HarnessPlan("wind_meteors.UpdateWind(%d)", (int)RAND_STREAM_LOAD);
    g_game->xform = GameAllocIgnoreTag("TEMP XFORM PTS", 0x960);
    g_game->projected = GameAllocIgnoreTag("TEMP PROJECTED PTS", 0x640);
    g_game->assemPoints = GameAllocIgnoreTag("ASSEM PTS", 0xa0);
    g_game->lastTick = GetTicks();
    g_game->ticks = (int)(0);
    if (g_seams.mission->GetGameType() == 3) {
        g_game->gameSpeed = (unsigned short)(10);
        g_game->effectiveGameSpeed = 10;
    }
    g_game->carry = 0;
    g_seams.wind_meteors->InitMeteors();
    HarnessPlan("wind_meteors.InitMeteors()");
    g_seams.los_radar->InitRadar();
    HarnessPlan("los_radar.InitRadar()");
    EnsureRadarPicture();
    PathMapInfo mapInfo;
    mapInfo.width = g_game->width;
    mapInfo.height = g_game->height;
    mapInfo.unitSlots = g_game->poolCount;
    mapInfo.moveClassCount = 0;
    for (int i = 0; i < 32; i++) {
        int present = g_seams.pathworld->MoveClass(i) != 0;
        HarnessPlan("engine.MoveClass(%d) = %d", i, present);
        if (present)
            mapInfo.moveClassCount++;
    }
    LosRadarMapInfo losInfo;
    losInfo.unitSlots = g_game->poolCount;
    EconMapInfo econInfo;
    econInfo.unitSlots = g_game->poolCount;
    econInfo.playerCount = g_game->numPlayers;
    unsigned int pathRegionSize = g_seams.pathfinding->RegionSize(&mapInfo);
    HarnessPlan("pathfinding.RegionSize(block PathMapInfo{%d,%d,%d,%d})", mapInfo.width, mapInfo.height, mapInfo.unitSlots, mapInfo.moveClassCount);
    unsigned int defaultRegionSize = DefaultPathfindingSeam()->RegionSize(&mapInfo);
    unsigned int econRegionSize = g_seams.economy->RegionSize(&econInfo);
    HarnessPlan("economy.RegionSize(block EconMapInfo{%d,%d})", econInfo.unitSlots, econInfo.playerCount);
    unsigned int defaultEconRegionSize = DefaultEconomySeam()->RegionSize(&econInfo);
    PlayersMapInfo playersInfo;
    playersInfo.playerCount = g_game->numPlayers;
    unsigned int playersRegionSize = g_seams.players->RegionSize(&playersInfo);
    HarnessPlan("players.RegionSize(block PlayersMapInfo{%d})", playersInfo.playerCount);
    unsigned int defaultPlayersRegionSize = DefaultPlayersSeam()->RegionSize(&playersInfo);
    unsigned int losRegionSize = g_seams.los_radar->RegionSize(&losInfo);
    HarnessPlan("los_radar.RegionSize(block LosRadarMapInfo{%d})", losInfo.unitSlots);
    unsigned int defaultLosRegionSize = DefaultLosRadarSeam()->RegionSize(&losInfo);
    MatchSetupSizeBlock((pathRegionSize > defaultRegionSize ? pathRegionSize - defaultRegionSize : 0)
        + (econRegionSize > defaultEconRegionSize ? econRegionSize - defaultEconRegionSize : 0)
        + (losRegionSize > defaultLosRegionSize ? losRegionSize - defaultLosRegionSize : 0)
        + (playersRegionSize > defaultPlayersRegionSize ? playersRegionSize - defaultPlayersRegionSize : 0));
    void* econRegion = SimAllocRegion("Economy region", econRegionSize);
    g_seams.economy->Init(&econInfo, NativeEconomyWorld(), econRegion, econRegionSize);
    HarnessPlan("economy.Init(block EconMapInfo, block region \"Economy region\", size)");
    void* losRegion = SimAllocRegion("LosRadar region", losRegionSize);
    g_seams.los_radar->Init(&losInfo, losRegion, losRegionSize);
    HarnessPlan("los_radar.Init(block LosRadarMapInfo, block region \"LosRadar region\", size)");
    void* playersRegion = SimAllocRegion("Players region", playersRegionSize);
    g_seams.players->Init(&playersInfo, playersRegion, playersRegionSize);
    HarnessPlan("players.Init(block PlayersMapInfo, block region \"Players region\", size)");
    g_seams.players->InitPlayers();
    HarnessPlan("players.InitPlayers()");
    void* pathRegion = SimAllocRegion("AISearch region", pathRegionSize);
    g_seams.pathfinding->Init(&mapInfo, pathRegion, pathRegionSize);
    HarnessPlan("pathfinding.Init(block PathMapInfo, block region \"AISearch region\", size)");
    g_seams.weapons->InitExplosions();
    HarnessPlan("weapons.InitExplosions()");
    InitCommands();
    for (int i = 0; i < 10; i++)
        g_game->players[i].unitsCreated = 0;
    g_game->bits.flag2 = 0;
    g_game->endGameVictory = 0;
    g_game->bits.flag5 = 0;
    g_game->bits.flag6 = 0;
    g_game->bits_2bee_2.flags_2bee = 0;
    g_game->field_2a46 = 0xff;
    g_cdActivityRingWriteIdx = 0;
    memset(g_cdActivitySampleRing, 0, sizeof(g_cdActivitySampleRing));
    g_scorePanelSlidePos = 0;
}

struct Force640x480Display {
    char unknown_0[0x40];
    HWND hwnd;
};

#include "../graphics/display.h"
void __stdcall SetOffscreenSurface(int surface);

// FUNCTION: 0x491a70
void Force640x480Surfaces()
{
    g_game->width_37e1f = 0x280;
    g_game->screenHeight = 0x1e0;
    if (GetScreenWidth() != 0x280 || GetScreenHeight() != 0x1e0) {
        GameFreeThunk((int*)g_game->screen);
        g_game->screen = 0;
        SetRestoreSurface(0);
        RestoreScreen();
        host_window_place(0, 0, 0x280, 0x1e0);
        SetResolution(0x280, 0x1e0);
        g_game->screen = (void*)AllocSurface(g_offscreenSurfaceName, g_game->width_37e1f, g_game->screenHeight);
        SetRestoreSurface((int)g_game->screen);
        SetOffscreenSurface((int)g_game->screen);
    }
}

#include "../frontend/endgame.h"
#include "../ingame/game_dialogs.h"
#include "../units/unit.h"
#include "../network/net_game.h"

// FUNCTION: 0x491b60
void ShutdownIngameSystems()
{
    g_game->flags_2a44 &= 0xfffb;
    HarnessSoundEvent("music_stop", -1, nullptr, nullptr, nullptr);
    ((Sound*)g_game->sound)->StopCdAudio();
    ((Sound*)g_game->sound)->SetTrackCategory(4);
    CollectEndGameStats();
    g_seams.wind_meteors->EmptyShutdownPreCleanup();
    Unit* unitsEnd = g_game->unitsEnd;
    for (Unit* u = g_game->units; u != nullptr && u <= unitsEnd; u = (Unit*)((char*)u + 0x118)) {
        if (u->unitDefIndex != 0)
            g_seams.units->KillUnit(u, 8);
    }
    DrainSimEvents();
    g_seams.units->FreeUnitMemory();
    DestroyParticleLists();
    g_seams.weapons->FreeExplosions();
    void* pathRegion = g_seams.pathfinding->Shutdown();
    if (pathRegion != nullptr)
        SimFree(pathRegion);
    void* econRegion = g_seams.economy->Shutdown();
    if (econRegion != nullptr)
        SimFree(econRegion);
    void* losRegion = g_seams.los_radar->Shutdown();
    if (losRegion != nullptr)
        SimFree(losRegion);
    g_seams.players->FreePlayers();
    void* playersRegion = g_seams.players->Shutdown();
    if (playersRegion != nullptr)
        SimFree(playersRegion);
    g_seams.los_radar->FreeRadar();
    g_seams.los_radar->FreeMapResources();
    ReleaseMapTileData();
    ReleaseRadarPicture();
    GameFreeThunk((int*)g_game->assemPoints);
    GameFreeThunk((int*)g_game->projected);
    GameFreeThunk((int*)g_game->xform);
    g_game->assemPoints = 0;
    g_game->projected = 0;
    g_game->xform = 0;
    g_seams.units->FreeDownloadMenus();
    g_seams.units->FreeUnitTypes();
    g_seams.weapons->FreeWeaponTypes();
    ReleaseWeaponModels();
    FreeTextureGafs();
    g_seams.weapons->FreeWeaponArray();
    g_seams.units->FreeMovementClasses();
    g_seams.map->FreePassMaps();
    g_seams.units->FreeUnitCategories();
    if (g_seams.mission->GetGameType() == 3) {
        CloseNetSession();
    }
}


// FUNCTION: 0x491c60
void ShutdownIngameAndQuit()
{
    BlankScreen();
    RemoveLocalPlayers();
    ShutdownIngameSystems();
    QuitApp(0);
}

struct Gui;

void __stdcall SetCursorAnimation(Gui* p, GafSequenceSource* src);

// FUNCTION: 0x491c80
void __stdcall SetCursorMode(int n)
{
    if (((signed char)g_game->cursorMode) != n) {
        g_game->cursorMode = (char)(n);
        SetCursorAnimation(&g_game->gui, g_game->table[n]);
    }
}

#include "../ingame/selection.h"
int __stdcall ResolveCursorModeForSelection(unsigned char mode);

// FUNCTION: 0x491cc0
void __stdcall UpdateBattleHoverMode(int unused)
{
    unsigned char flags = g_game->inputFlags;

    if ((flags & 2) != 0 && g_game->orderMode == 0xe) {
        UpdatePlacementGhostValidity();
        return;
    }
    if ((flags & 2) == 0 && (flags & 1) == 0) {
        if (((signed char)g_game->cursorMode) != 0x13) {
            g_game->cursorMode = (char)(0x13);
            SetCursorAnimation(&g_game->gui, g_game->table[0x13]);
        }
        return;
    }
    g_game->hoverUnitId = PickUnitUnderCursor();
    int n = ResolveCursorModeForSelection(g_game->orderMode);
    if (((signed char)g_game->cursorMode) != n) {
        g_game->cursorMode = (char)(n);
        SetCursorAnimation(&g_game->gui, g_game->table[n]);
    }
}

#include "../gui/dialogs.h"

// FUNCTION: 0x491d70
int __stdcall PopUntilNamedLayout(int force)
{
    unsigned short flags = g_game->flags_37ebe;
    if (((flags & 0x800) || (flags & 0x65) || (g_game->lobbyUiDirtyFlags & 0xe0)) && force == 0) {
        g_game->flags_37ebe = flags | 0x10;
        return 0;
    }
    g_game->unitIndex = (unsigned short)(0);
    while (g_game->gui.layer) {
        if (IsScreenNamed(&g_game->gui, g_game->name))
            return 1;
        CloseTopScreen(&g_game->gui);
    }
    return 0;
}

// FUNCTION: 0x491e10
void CloseTopScreenIfNotNamed()
{
    if (!IsScreenNamed(&g_game->gui, g_game->name)) {
        g_game->unitIndex = (unsigned short)(0);
        CloseTopScreen(&g_game->gui);
    }
}

extern int* g_savegameFileNames;
extern int* g_savegameDescs;
extern int* g_savegameRadarPreview;

// FUNCTION: 0x491e50
void FreePreviewCaches()
{
    if (g_savegameFileNames != 0) {
        GameFreeThunk(g_savegameFileNames);
    }
    if (g_savegameDescs != 0) {
        GameFreeThunk(g_savegameDescs);
    }
    if (g_savegameSideList != 0) {
        GameFreeThunk(g_savegameSideList);
    }
    g_savegameSideList = 0;
    g_savegameDescs = 0;
    g_savegameFileNames = 0;
    if (g_savegameRadarPreview != 0) {
        GameFreeThunk(g_savegameRadarPreview);
    }
    g_savegameRadarPreview = 0;
}
