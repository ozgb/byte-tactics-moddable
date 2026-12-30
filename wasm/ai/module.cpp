#include <stddef.h>
#include <string.h>
#include <new>
#include "src/state/block.h"
#include "src/state/sim_globals.h"
#include "src/util/engine_services.h"
#include "interfaces/services.h"
#include "interfaces/seams.h"
#include "interfaces/ai.h"
#include "interfaces/orders.h"
#include "interfaces/mission.h"
#include "interfaces/los_radar.h"
#include "interfaces/weapons.h"
#include "interfaces/economy.h"
#include "interfaces/targeting.h"
#include "interfaces/map.h"
#include "interfaces/files.h"
#include "interfaces/units.h"

#pragma pack(push, 1)
#include "src/game/game.h"
#include "src/util/vec3.h"
#include "src/ai/squad_manager.h"
#pragma pack(pop)

struct Player;
struct Unit;
struct UnitDef;
struct Cell;
struct Projectile;
struct MissionParams;
class UnitTypeSet;

#define IMPORT(module, name) __attribute__((import_module(module), import_name(name)))
#define EXPORT(name) __attribute__((export_name(name)))

extern "C" {
IMPORT("services", "RandomInt") int service_RandomInt(int range);
IMPORT("services", "SimAlloc") void* service_SimAlloc(unsigned int size);
IMPORT("services", "SimAllocTagged") void* service_SimAllocTagged(const char* tag, unsigned int size);
IMPORT("services", "SimFree") void service_SimFree(void* p);
IMPORT("services", "RecordSimEvent") void service_RecordSimEvent(int kind, unsigned int flags, const unsigned int* args, unsigned int count);
IMPORT("services", "Emit") void service_Emit(const void* effect, unsigned int size);
IMPORT("orders", "GetOrderType") int orders_GetOrderType(int mode, Unit* unit, Unit* target, Vec3* pos);
IMPORT("mission", "GetGameType") int mission_GetGameType(void);
IMPORT("mission", "GetNameSlot") const char* mission_GetNameSlot(int index);
IMPORT("mission", "GetMissionParams") void mission_GetMissionParams(MissionParams* out);
IMPORT("los_radar", "GetMapCell") Cell* los_radar_GetMapCell(int x, int y);
IMPORT("los_radar", "IsPointVisible") int los_radar_IsPointVisible(Player* player, Vec3* pos);
IMPORT("los_radar", "GetSeenUnitsInRadius") int los_radar_GetSeenUnitsInRadius(int player, const Vec3* pos, int radius, Ref<Unit>* out, int capacity);
IMPORT("weapons", "FindTargetableProjectile") Projectile* weapons_FindTargetableProjectile(Unit* unit, unsigned int weapon);
IMPORT("weapons", "WeaponCanReachPos") int weapons_WeaponCanReachPos(Unit* unit, Vec3* from, Vec3* to, int flags);
IMPORT("economy", "GetEnergyUse") double economy_GetEnergyUse(int type);
IMPORT("files", "LengthByName") int files_LengthByName(const char* name);
IMPORT("files", "ReadAt") void* files_ReadAt(const char* name, void* buffer, int pos, unsigned int size);
IMPORT("units", "UnitTypeSetAddTypeOrCategory") void units_UnitTypeSetAddTypeOrCategory(UnitTypeSet* self, const char* text, int* out);
IMPORT("targeting", "GetWeaponTargetUnit") Unit* targeting_GetWeaponTargetUnit(Unit* unit, int weapon);
IMPORT("targeting", "FindWeaponTarget") Unit* targeting_FindWeaponTarget(Unit* unit, int weapon, int useRange);
IMPORT("map", "CanBuildAt") int map_CanBuildAt(UnitDef* unit, const Point16* cell, int type, Player* player);
IMPORT("map", "CanPlaceUnitFootprint") int map_CanPlaceUnitFootprint(UnitDef* unit, int otherTypeId, const Point16* cell, int flags);
}

int __stdcall RandomInt(int range) { return service_RandomInt(range); }
void* __cdecl SimAlloc(unsigned int size) { return service_SimAlloc(size); }
void* __cdecl SimAllocTagged(const char* tag, unsigned int size) { return service_SimAllocTagged(tag, size); }
void __cdecl SimFree(void* p) { service_SimFree(p); }
void __stdcall RecordSimEvent(SimEventKind kind, unsigned int flags, const unsigned int* args, unsigned int count)
{
    service_RecordSimEvent(kind, flags, args, count);
}
void __stdcall EmitFrom(int outbox, const void* effect, unsigned int size) { service_Emit(effect, size); }
void __cdecl GameFreeThunk(void* p) { service_SimFree(p); }

const SimHeap kSim = {};
void* __cdecl operator new(size_t size, const SimHeap&) { return service_SimAlloc(size); }
void* __cdecl operator new[](size_t size, const SimHeap&) { return service_SimAlloc(size); }
void operator delete(void* p) noexcept { service_SimFree(p); }
void operator delete(void* p, size_t) noexcept { service_SimFree(p); }

int __stdcall ScheduleMapCanBuildAt(UnitDef* unit, Point16 cell, short type, Player* player)
{
    return map_CanBuildAt(unit, &cell, type, player);
}
int __stdcall ScheduleMapCanPlaceUnitFootprint(UnitDef* unit, unsigned short otherTypeId, Point16 cell, int flags)
{
    return map_CanPlaceUnitFootprint(unit, otherTypeId, &cell, flags);
}
Unit* __stdcall ScheduleTargetingTargetUnit(Unit* unit, int weapon) { return targeting_GetWeaponTargetUnit(unit, weapon); }
Unit* __stdcall ScheduleTargetingFind(Unit* unit, unsigned char weapon, int useRange)
{
    return targeting_FindWeaponTarget(unit, weapon, useRange);
}

void __stdcall ScaleUnitWeights(int player, unsigned int* mask, float scale, int lock);
void __stdcall SetUnitLimits(int player, unsigned int* mask, int value, int lock);
void __stdcall ScaleUnitWeights(int player, UnitTypeSet* set, float scale, int lock)
{
    ScaleUnitWeights(player, (unsigned int*)set, scale, lock);
}
void __stdcall SetUnitLimits(int player, UnitTypeSet* set, int value, int lock)
{
    SetUnitLimits(player, (unsigned int*)set, value, lock);
}

int __stdcall IsCountBelowAiLimit(unsigned char player, unsigned short id, int value);
int __stdcall IsCountBelowAiLimit(int player, unsigned short id, int value)
{
    return IsCountBelowAiLimit((unsigned char)player, id, value);
}

void __stdcall OrderSquad(Player* owner, int key, unsigned char mode, int remove, Unit* target, int flags, int a, int b);
void __stdcall OrderSquad(Player* owner, int key, unsigned char mode, int remove, Unit* target, Vec3* pos, int a, int b)
{
    OrderSquad(owner, key, mode, remove, target, (int)pos, a, b);
}

Unit* SquadManager::FindNearestEnemyUnit(Vec3 pos) { return FindNearestEnemyUnit(pos.x, pos.y, pos.z); }

extern "C" int bx_ScaledSin(short angle, int scale);
extern "C" int bx_ScaledCos(short angle, int scale);
int __cdecl ScaledSin(int angle, int scale) { return bx_ScaledSin((short)angle, scale); }
int __cdecl ScaledCos(int angle, int scale) { return bx_ScaledCos((short)angle, scale); }

SimGlobals& SimCreate() { __builtin_trap(); }

static const size_t kTempBytes = 24576;
static unsigned char s_temp[kTempBytes] __attribute__((aligned(8)));
static size_t s_tempTop;
static size_t s_tempHigh;

static size_t TempRound(size_t bytes) { return (bytes + 7) & ~(size_t)7; }

extern "C" void* wasm_temp_alloc(size_t bytes)
{
    bytes = TempRound(bytes);
    if (bytes > kTempBytes - s_tempTop)
        __builtin_trap();
    void* p = s_temp + s_tempTop;
    s_tempTop += bytes;
    if (s_tempTop > s_tempHigh)
        s_tempHigh = s_tempTop;
    return p;
}

extern "C" void* wasm_temp_grow(void* p, size_t old_bytes, size_t new_bytes)
{
    old_bytes = TempRound(old_bytes);
    if (p != nullptr && (unsigned char*)p + old_bytes == s_temp + s_tempTop) {
        s_tempTop -= old_bytes;
        return wasm_temp_alloc(new_bytes);
    }
    void* q = wasm_temp_alloc(new_bytes);
    if (p != nullptr)
        memcpy(q, p, old_bytes);
    return q;
}

extern "C" void wasm_temp_free(void* p, size_t bytes)
{
    bytes = TempRound(bytes);
    if ((unsigned char*)p + bytes == s_temp + s_tempTop)
        s_tempTop = (unsigned char*)p - s_temp;
    if (s_tempTop == 0 && s_tempHigh != 0) {
        memset(s_temp, 0, s_tempHigh);
        s_tempHigh = 0;
    }
}

void __stdcall ParseDownloadableAiWeightScripts(int player);
void __stdcall ReparseAiWeightScriptsIfLimitNotSticky(int player);
void __stdcall LoadAIProfiles();
void __stdcall CreatePlayerAI(int player);
void __stdcall DestroyPlayerAI(int player);
void __stdcall UpdatePlayerAI(int player);
void __stdcall RebuildFeatureCells(int player);
void __stdcall CreateSquads(Player* owner);
void __stdcall FreeSquads(Player* owner);
int __stdcall AiApply(const AiEventHeader* event, unsigned int size);

Game* g_game;
SimGlobals* g_simGlobals;
char g_extTdf[4];
unsigned int g_blockBase;

static OrdersSeam s_orders = {.GetOrderType = (int(__stdcall*)(unsigned char, Unit*, Unit*, Vec3*))orders_GetOrderType};
static MissionSeam s_mission = {.GetGameType = mission_GetGameType, .GetNameSlot = mission_GetNameSlot,
                                .GetMissionParams = mission_GetMissionParams};
static LosRadarSeam s_losRadar = {.GetMapCell = los_radar_GetMapCell, .IsPointVisible = los_radar_IsPointVisible,
                                  .GetSeenUnitsInRadius = los_radar_GetSeenUnitsInRadius};
static WeaponsSeam s_weapons = {.FindTargetableProjectile = weapons_FindTargetableProjectile,
                                .WeaponCanReachPos = weapons_WeaponCanReachPos};
static EconomySeam s_economy = {.GetEnergyUse = (double(__stdcall*)(EconType))economy_GetEnergyUse};

static void* __stdcall FilesLoad(const char* name, int* size)
{
    if (size)
        *size = -1;
    int len = files_LengthByName(name);
    if (len <= 0)
        return 0;
    void* buffer = service_SimAlloc((unsigned int)len);
    if (files_ReadAt(name, buffer, 0, (unsigned int)len) == 0) {
        service_SimFree(buffer);
        return 0;
    }
    if (size)
        *size = len;
    return buffer;
}

static FilesSeam s_files = {.Load = FilesLoad};
static UnitsSeam s_units = {.UnitTypeSetAddTypeOrCategory = units_UnitTypeSetAddTypeOrCategory};

Seams g_seams = {
    .economy = &s_economy,
    .weapons = &s_weapons,
    .los_radar = &s_losRadar,
    .orders = &s_orders,
    .mission = &s_mission,
    .files = &s_files,
    .units = &s_units,
};

static const unsigned int kSquadManagerUnpackedBytes = 64;

static void AiUpdateSquads(int player)
{
    SquadManager* manager = g_game->players[player].ai.get();
    if (manager == nullptr)
        return;
    manager->TickIfActive();
}

static void AiFreeSquadManager(Player* player)
{
    SquadManager* manager = player->ai.get();
    if (manager == nullptr)
        return;
    manager->DeleteTimers();
    service_SimFree(manager);
    player->ai = nullptr;
}

static void AiCreateSquadManager(Player* player)
{
    player->ai = new (service_SimAlloc(kSquadManagerUnpackedBytes)) SquadManager(player);
}

extern "C" {
EXPORT("Apply") int export_Apply(const AiEventHeader* event, unsigned int size) { return AiApply(event, size); }
EXPORT("CreatePlayerAI") void export_CreatePlayerAI(int player) { CreatePlayerAI(player); }
EXPORT("DestroyPlayerAI") void export_DestroyPlayerAI(int player) { DestroyPlayerAI(player); }
#ifdef BT_STATICS_TICK
static volatile int s_tickCount;
EXPORT("UpdatePlayerAI") void export_UpdatePlayerAI(int player) { s_tickCount = s_tickCount + 1; UpdatePlayerAI(player); }
#else
EXPORT("UpdatePlayerAI") void export_UpdatePlayerAI(int player) { UpdatePlayerAI(player); }
#endif
EXPORT("RebuildFeatureCells") void export_RebuildFeatureCells(int player) { RebuildFeatureCells(player); }
EXPORT("ParseDownloadableAiWeightScripts") void export_ParseDownloadableAiWeightScripts(int player) { ParseDownloadableAiWeightScripts(player); }
EXPORT("ReparseAiWeightScriptsIfLimitNotSticky") void export_ReparseAiWeightScriptsIfLimitNotSticky(int player) { ReparseAiWeightScriptsIfLimitNotSticky(player); }
EXPORT("CreateSquads") void export_CreateSquads(Player* owner) { CreateSquads(owner); }
EXPORT("FreeSquads") void export_FreeSquads(Player* owner) { FreeSquads(owner); }
EXPORT("UpdateSquads") void export_UpdateSquads(int player) { AiUpdateSquads(player); }
EXPORT("CreateSquadManager") void export_CreateSquadManager(Player* player) { AiCreateSquadManager(player); }
EXPORT("FreeSquadManager") void export_FreeSquadManager(Player* player) { AiFreeSquadManager(player); }
#ifdef BT_STATICS_RELOAD
static volatile int s_reloadCount;
EXPORT("LoadProfiles") void export_LoadProfiles(void) { s_reloadCount = s_reloadCount + 1; LoadAIProfiles(); }
#else
EXPORT("LoadProfiles") void export_LoadProfiles(void) { LoadAIProfiles(); }
#endif
}
