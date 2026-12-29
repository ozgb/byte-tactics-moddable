#include <string.h>
#include "../state/load_data.h"
#include "../state/block.h"
#include <vector>

#include "../util/tdf.h"
#include "weapon_def.h"
#include "damage_table.h"

#define PI 3.14159265358979

#include "../util/engine_services.h"
#include "../../interfaces/services.h"

static inline bool operator==(const StringRef& a, const StringRef& b) {
    return strcmp(a.ptr, b.ptr) == 0;
}

static inline bool Ne(const StringRef& a, const StringRef& b) {
    return !(a == b);
}

static inline bool Less(const char* a, const char* b) {
    return _strcmpi(a, b) < 0;
}

#include "../map/los_tables.h"

static void RestoreDamageNames(DamageTable* table)
{
    for (DamageTableEntry* e = table->v.Begin(); e != table->v.End(); e++) {
        unsigned address = (unsigned)e->name.ptr;
        new (&e->name) StringRef((const char*)LoadNative(address));
        LoadDataFreeText(address);
    }
}

inline DamageTableEntry* DamageTable::LowerBound(const char* key) {
    DamageTableEntry* first = v.Begin();
    DamageTableEntry* last = v.End();
    while (first != last) {
        DamageTableEntry* mid = first + (last - first) / 2;
        if (Less(mid->name.ptr, key))
            first = mid + 1;
        else
            last = mid;
    }
    return first;
}

#include "weapons.h"

#pragma pack(push, 1)
#include "../game/game.h"
#include "../state/sim_globals.h"
#pragma pack(pop)

#include "../../link/globals.h"

#include "../game/data_files.h"
#include "../graphics/display.h"
#include "../graphics/pcx.h"
void __stdcall MirrorObject(void* p);
void __stdcall BindModelTextures(void* a, char* b);
#include "../game/data_files.h"
void* __stdcall FindGafEntry(void* a, char* b);

#include "../files/files_api.h"
#include "weapon_types.h"
#include "../game/cd_check.h"
extern void __cdecl operator delete(void*);
#include "../graphics/object_pool.h"
#include "../../interfaces/seams.h"
#include "../../interfaces/mission.h"
#include "../util/ftol.h"

static int SoundIndexOf(SoundIndexList* list, const char* name, const char* file)
{
    int i;
    for (i = 0; i < list->count; i++) {
        if (name != nullptr) {
            if (list->names[i][0] != 0 && _strnicmp(list->names[i], name, 0x20) == 0)
                return i;
        } else {
            if (_strnicmp(list->files[i], file, 0x20) == 0)
                return i;
        }
    }
    if (list->count + 1 >= 0x100)
        return 0;
    strncpy(list->files[list->count], file, 0x20);
    if (name != nullptr)
        strncpy(list->names[list->count], name, 0x20);
    else
        list->names[list->count][0] = 0;
    list->count++;
    return i;
}

static void ReadSoundIndexList(SoundIndexList* list)
{
    TdfFile obj;
    char name[32];
    char path[256];
    char value[256];

    memset(list, 0, sizeof(SoundIndexList));
    BuildDataPath(path, "gamedata", "allsound", "TDF");
    if (obj.LoadFile(path)) {
        int i = 0;
        int more = obj.SelectRecordAt(i);
        while (more) {
            obj.current->CopyRecordName(name, 0x20);
            if (obj.current->GetFieldString(value, "sound", 0x100, g_emptyText))
                SoundIndexOf(list, name, value);
            i++;
            obj.ResetCurrentRecord();
            more = obj.SelectRecordAt(i);
        }
        obj.Unload();
    }
}

static int WeaponSoundIndex(SoundIndexList* list, const char* file)
{
    LoadSoundByName(nullptr, file);
    return SoundIndexOf(list, nullptr, file);
}

// FUNCTION: 0x42e310
void LoadWeaponTypes()
{
    SoundIndexList* sounds = (SoundIndexList*)GameAllocIgnoreTag("Sound Index List", sizeof(SoundIndexList));
    ReadSoundIndexList(sounds);
    int n = 0;
    for (int i = 0; i < 0x100; i++) {
        WeaponDef* p = &g_game->weapons[i];
        p->index = n++;
        p->name[0] = 0;
    }

    char path[256];
    std::vector<StringRef> files;
    ListDirectory("Weapons\\*.tdf", 0, &files);

    for (StringRef* p = files.begin(); p < files.end(); p++) {
        TdfFile parser;
        BuildDataPath(path, "Weapons", p->ptr, "TDF");
        if (parser.LoadFile(path)
            && (parser.flags || UsesDataArchives() == 0)) {
            int i = 0;
            while (1) {
                parser.ResetCurrentRecord();
                if (!parser.SelectRecordAt(i))
                    break;
                LoadWeaponType(parser.current, sounds);
                i++;
            }
        }
    }
    GameFreeThunk(sounds);
}

static void LoadWeaponModel(TdfRecord* parser, WeaponDef* w)
{
    char model[0x100];
    if (parser->GetFieldString(model, "model", 0x100, g_emptyText) != 0) {
        unsigned char i;
        unsigned char count = (unsigned char)(w - g_game->weapons);
        for (i = 0; i < count; i++) {
            if (_strcmpi(model, g_game->weapons[i].modelName) == 0) {
                g_game->weapons[count].modelName[0] = 0;
                g_game->weapons[count].model = g_game->weapons[i].model;
                return;
            }
        }
        char path[0x100];
        BuildDataPath(path, "objects3d", model, "3DO");
        void* h = Load3do(path);
        if (h == 0)
            FatalError(path);
        MirrorObject(h);
        BindModelTextures(h, model);
        g_game->weapons[count].model = (void*)LoadAddress(h);
        strcpy(g_game->weapons[count].modelName, model);
    } else {
        w->model = 0;
    }
}

void __stdcall EnsureWeaponModel(WeaponDef* w)
{
    if (w->model != nullptr)
        return;
    char path[256];
    std::vector<StringRef> files;
    ListDirectory("Weapons\\*.tdf", 0, &files);
    for (StringRef* p = files.begin(); p < files.end(); p++) {
        TdfFile parser;
        BuildDataPath(path, "Weapons", p->ptr, "TDF");
        if (parser.LoadFile(path) && (parser.flags || UsesDataArchives() == 0)) {
            int i = 0;
            while (1) {
                parser.ResetCurrentRecord();
                if (!parser.SelectRecordAt(i))
                    break;
                if (&g_game->weapons[parser.current->GetFieldInt("ID", -1)] == w) {
                    LoadWeaponModel(parser.current, w);
                    return;
                }
                i++;
            }
        }
    }
}

void __stdcall FreeWeaponModels()
{
    for (int i = 0; i < 256; i++) {
        WeaponDef* o = &g_game->weapons[i];
        if (strlen(o->modelName) != 0 && o->model != nullptr) {
            if (!LoadDataIsOwn((unsigned)o->model))
                GameFreeThunk(LoadNative((unsigned)o->model));
        }
    }
    for (int i = 0; i < 256; i++) {
        WeaponDef* o = &g_game->weapons[i];
        o->model = nullptr;
        o->modelName[0] = 0;
    }
}

// FUNCTION: 0x42e440
void __stdcall LoadWeaponType(TdfRecord* parser, SoundIndexList* sounds) {
    char* id = (char*)parser->GetRecordName();
    WeaponDef* w = &g_game->weapons[parser->GetFieldInt("ID", -1)];
    strcpy(w->name, id);
    parser->GetFieldString(w->description, "name", 0x40, g_emptyText);

    w->speed =
        bx_ftol(parser->GetFieldDouble("weaponvelocity", 0.0) * 2184.5333333333333);
    w->startSpeed =
        bx_ftol(parser->GetFieldDouble("startvelocity", 0.0) * 2184.5333333333333);
    w->acceleration =
        bx_ftol(parser->GetFieldDouble("weaponacceleration", 0.0) *
              72.81777777777778);
    w->range = parser->GetFieldInt("range", 0x7fff);
    w->coverage = parser->GetFieldInt("coverage", 0);
    w->reloadTime = (unsigned short)bx_ftol(parser->GetFieldDouble("reloadtime", 0.0) * 30.0);
    w->energyPerShot = (float)parser->GetFieldDouble("energypershot", 0.0);
    w->metalPerShot = (float)parser->GetFieldDouble("metalpershot", 0.0);
    w->areaOfEffect = (unsigned short)parser->GetFieldInt("areaofeffect", 0);
    w->edgeDamage = (float)parser->GetFieldDouble("edgeeffectiveness", 0.0);
    w->lifetime = (unsigned short)bx_ftol(parser->GetFieldDouble("weapontimer", 0.0) * 30.0);
    w->flags.b.noAutoRange = parser->GetFieldInt("noautorange", 0);
    w->turnRate =
        (unsigned short)bx_ftol(parser->GetFieldDouble("turnrate", 0.0) * 0.03333333333333333);
    w->burst = (unsigned short)parser->GetFieldInt("burst", 0);
    w->burstRate = (unsigned short)bx_ftol(parser->GetFieldDouble("burstrate", 0.0) * 30.0);
    w->spread = (unsigned short)parser->GetFieldInt("sprayangle", 0);
    w->duration = (unsigned short)bx_ftol(parser->GetFieldDouble("duration", 0.0) * 30.0);
    w->lifeRand = (unsigned short)bx_ftol(parser->GetFieldDouble("randomdecay", 0.0) * 30.0);
    w->smokeRate = (unsigned short)bx_ftol(parser->GetFieldDouble("smokedelay", 0.0) * 30.0);
    w->flightTime = (unsigned short)bx_ftol(parser->GetFieldDouble("flighttime", 0.0) * 30.0);
    w->holdTime = (unsigned short)bx_ftol(parser->GetFieldDouble("holdtime", 0.0) * 30.0);
    w->pitch =
        parser->GetFieldDouble("minbarrelangle", -11.25) * (PI / 180);
    w->fireStarter = (unsigned char)parser->GetFieldInt("firestarter", 0);
    w->shotKind = (unsigned char)parser->GetFieldInt("rendertype", 0);
    w->colour = (unsigned char)parser->GetFieldInt("color", 0);
    w->colour2 = (unsigned char)parser->GetFieldInt("color2", 0);
    w->flags.b.soundTrigger = parser->GetFieldInt("soundtrigger", 0);
    w->flags.b.guidance = parser->GetFieldInt("guidance", 0);
    w->flags.b.tracks = parser->GetFieldInt("tracks", 0);
    w->flags.b.lineOfSight = parser->GetFieldInt("lineofsight", 0);
    int ballistic = parser->GetFieldInt("ballistic", 0);
    w->flags.b.ballistic = ballistic;
    w->flags.b.unitsOnly = parser->GetFieldInt("unitsonly", 0);
    w->flags.b.groundBounce = parser->GetFieldInt("groundbounce", 0);
    w->flags.b.waterWeapon = parser->GetFieldInt("waterweapon", 0);
    w->flags.b.toAirWeapon = parser->GetFieldInt("toairweapon", 0);
    w->flags.b.smokeTrail = parser->GetFieldInt("smoketrail", 0);
    w->flags.b.turret = parser->GetFieldInt("turret", 0);
    w->flags.b.selfProp = parser->GetFieldInt("selfprop", 0);
    w->flags.b.propeller = parser->GetFieldInt("propeller", 0);
    w->flags.b.noExplode = parser->GetFieldInt("noexplode", 0);
    w->flags.b.burnBlow = parser->GetFieldInt("burnblow", 0);
    w->flags.b.twoPhase = parser->GetFieldInt("twophase", 0);
    w->flags.b.cruise = parser->GetFieldInt("cruise", 0);
    w->flags.b.commandFire = parser->GetFieldInt("commandfire", 0);
    w->flags.b.stockpile = parser->GetFieldInt("stockpile", 0);
    w->flags.b.targetable = parser->GetFieldInt("targetable", 0);
    w->flags.b.interceptor = parser->GetFieldInt("interceptor", 0);
    w->flags.b.beamWeapon = parser->GetFieldInt("beamweapon", 0);
    w->flags.b.shellWeapon = parser->GetFieldInt("shellweapon", 0);
    int dropped = parser->GetFieldInt("dropped", 0);
    w->flags.b.dropped = dropped;
    w->flags.b.vLaunch = parser->GetFieldInt("vlaunch", 0);
    w->flags.b.meteor = parser->GetFieldInt("meteor", 0);
    w->flags.b.noRadar = parser->GetFieldInt("noradar", 0);
    w->flags.b.paralyzer = parser->GetFieldInt("paralyzer", 0);
    w->flags.b.startSmoke = parser->GetFieldInt("startsmoke", 0);
    w->flags.b.endSmoke = parser->GetFieldInt("endsmoke", 0);
    w->accuracy = (short)parser->GetFieldInt("accuracy", 0);
    w->tolerance = (unsigned short)parser->GetFieldInt("tolerance", 0);
    w->pitchTolerance = (unsigned short)parser->GetFieldInt("pitchtolerance", 0);
    w->shakeMagnitude = parser->GetFieldInt("shakemagnitude", 0);
    w->shakeDuration = bx_ftol(parser->GetFieldDouble("shakeduration", 0.0) * 30.0);

    char model[0x100];
    LoadWeaponModel(parser, w);
    w->explosionSeq = 0;
    char gaf[0x100];
    if (parser->GetFieldString(gaf, "explosiongaf", 0x100, g_emptyText) != 0 &&
        parser->GetFieldString(model, "explosionart", 0x100, g_emptyText) != 0) {
        void* a = LoadAnimGaf(gaf);
        void* r = FindGafEntry(a, model);
        LoadDataStoreByte((unsigned char*)r + 2, 0);
        w->explosionSeq = (void*)LoadAddress(r);
    }
    w->splash = 0;
    MissionParams mission;
    g_seams.mission->GetMissionParams(&mission);
    if (mission.lavaWorld != 0) {
        if (parser->GetFieldString(gaf, "lavaexplosiongaf", 0x100, g_emptyText) != 0 &&
            parser->GetFieldString(model, "lavaexplosionart", 0x100, g_emptyText) != 0) {
            void* a = LoadAnimGaf(gaf);
            void* r = FindGafEntry(a, model);
            LoadDataStoreByte((unsigned char*)r + 2, 0);
            w->splash = (void*)LoadAddress(r);
        }
    } else {
        if (parser->GetFieldString(gaf, "waterexplosiongaf", 0x100, g_emptyText) != 0 &&
            parser->GetFieldString(model, "waterexplosionart", 0x100, g_emptyText) != 0) {
            void* a = LoadAnimGaf(gaf);
            void* r = FindGafEntry(a, model);
            LoadDataStoreByte((unsigned char*)r + 2, 0);
            w->splash = (void*)LoadAddress(r);
        }
    }
    if (parser->GetFieldString(model, "soundstart", 0x100, g_emptyText) != 0) {
        w->sound = (unsigned short)WeaponSoundIndex(sounds, model);
    } else {
        w->sound = 0xffff;
    }
    if (parser->GetFieldString(model, "soundhit", 0x100, g_emptyText) != 0) {
        w->soundHit = (unsigned short)WeaponSoundIndex(sounds, model);
    } else {
        w->soundHit = 0xffff;
    }
    if (parser->GetFieldString(model, "soundwater", 0x100, g_emptyText) != 0) {
        w->soundWater = (unsigned short)WeaponSoundIndex(sounds, model);
    } else {
        w->soundWater = 0xffff;
    }
    TdfRecord* damage = parser->FindSubRecord("DAMAGE");
    if (damage != 0) {
        w->damage = (unsigned short)damage->GetFieldInt("default", 0);
        if (w->table && LoadDataAttached())
            RestoreDamageNames(w->table);
        int index = 0;
        char* key = damage->GetFieldName(index);
        while (key) {
            if (_strcmpi(key, "default") != 0) {
                int value = damage->GetFieldInt(key, 0);
                if (!w->table)
                    w->table = new (kSim) DamageTable;
                StringRef name(key);
                DamageTable* m = w->table;
                DamageTableEntry* e = m->LowerBound(name.ptr);
                int* r;
                if (e == m->v.End() || Ne(e->name, name)) {
                    e = m->v.Insert(e, DamageTableEntry(name, 0));
                    r = &e->value;
                } else {
                    r = &e->value;
                }
                *r = value;
            }
            key = damage->GetFieldName(++index);
        }
        if (w->table && LoadDataAttached()) {
            DamageTable* m = w->table;
            for (DamageTableEntry* e = m->v.Begin(); e != m->v.End(); e++) {
                unsigned address = LoadDataCopyText(e->name.ptr);
                e->name.ReleaseRef();
                e->name.ptr = (char*)address;
            }
        }
    } else {
        w->damage = 0;
    }
    SetWeaponFireHandler(w);
}

// FUNCTION: 0x42f3a0
void FreeWeaponTypes()
{
    int i = 0;
    while (i < 256) {
        WeaponDef* o = &g_game->weapons[i];
        if (strlen(o->modelName) != 0) {
            if (!LoadDataIsOwn((unsigned)o->model))
                GameFreeThunk(LoadNative((unsigned)o->model));
            o->model = 0;
            o->modelName[0] = 0;
        }
        if (o->table) {
            if (LoadDataAttached())
                RestoreDamageNames(o->table);
            delete o->table;
            o->table = 0;
        }
        i++;
    }
}
