#include <stdio.h>
#include "../state/block.h"
#include "energy_rating.h"
#include "../../interfaces/ref.h"
#include <string.h>
#include <stdlib.h>
#include <minmax.h>
#include <math.h>
#include <vector>
#include <new>
#include "../state/block_vector.h"
#include "win_types.h"


#pragma pack(push, 1)

#include "../units/unit_type_set.h"

#include "../weapons/weapon_def.h"

#include "../weapons/unit_weapon_slot.h"

#include "../orders/order.h"

#include "../util/vec3.h"
#include "../util/ftol.h"

static inline int Vec3Length(const Vec3* v)
{
    double fx = v->x;
    double fy = v->y;
    double fz = v->z;
    return bx_ftol(sqrt(fx * fx + fy * fy + fz * fz));
}

static inline void Vec3Scale(Vec3* v, int s)
{
    v->x = (int)(((__int64)v->x * s) >> 16);
    v->y = (int)(((__int64)v->y * s) >> 16);
    v->z = (int)(((__int64)v->z * s) >> 16);
}

static inline Vec3 PosPlus(const Vec3& a, const Vec3& b)
{
    Vec3 r;
    r.x = a.x + b.x;
    r.y = a.y + b.y;
    r.z = a.z + b.z;
    return r;
}
static inline Vec3 PosMinus(const Vec3& a, const Vec3& b)
{
    Vec3 r;
    r.x = a.x - b.x;
    r.y = a.y - b.y;
    r.z = a.z - b.z;
    return r;
}

static inline Vec3 MakeVec3(int x, int y, int z)
{
    Vec3 v;
    v.x = x;
    v.y = y;
    v.z = z;
    return v;
}

struct WeaponDefRatingView {
    char unknown_0[0xd4];
    unsigned short damage;
    char unknown_d6[6];
    int range;
    char unknown_e0[0x2a];
    char index;
};

#include "../units/unit_def.h"

struct Flags241 {
    unsigned int unknown_241 : 5;
    unsigned int downloadable : 1;
    unsigned int builder : 1;
    unsigned int unused7 : 4;
    unsigned int flying : 1;
    unsigned int unused12 : 20;
};
struct Flags245 {
    unsigned int unknown_bits : 4;
    unsigned int flag4 : 1;
    unsigned int unused5 : 7;
    unsigned int special : 1;
    unsigned int unused13 : 19;
};

struct Player;
struct Group;
struct Economy;
class SquadTimer;

#include "../units/unit.h"

struct Sound;
struct HapiBank;
struct TdfFile;
struct TdfRecord;
struct Gadget;
struct Layer;
struct UnitSync;
struct Packet;
struct Pathfinder;
#include "../network/player.h"
inline int Unit::Ready() { return (flags & 0x10000000) && !(flags & 0x4000); }

struct Economy {
    char unknown_0[0x8c];
    float energy;
    float energyIncome;
    float energyUsage;
    float cost;
};

#include "group.h"

void __stdcall OrderSquad(Player*, int, unsigned char, int, Unit*, Vec3*, int, int);

#include "squad_manager.h"

#include "../weapons/projectile.h"

#include "squad_timer.h"

#include "../graphics/movies.h"

void RegisterUnitOrders(void);
#include "../ingame/control_panel.h"


#include "../orders/mission_type.h"

#include "../map/feature.h"

#include "../map/cell.h"

#include "../mission/mission.h"

#include "../game/game.h"

#include "player_ai.h"

#include "../util/vec.h"

struct MirroredBasePos {
    int a, b, c;
};

struct MovableVec3 {
    int x;
    int y;
    int z;

    int Length() const
    {
        double fx = x;
        double fy = y;
        double fz = z;
        return bx_ftol(sqrt(fx * fx + fy * fy + fz * fz));
    }
    void Scale(int s)
    {
        x = (int)(((__int64)x * s) >> 16);
        y = (int)(((__int64)y * s) >> 16);
        z = (int)(((__int64)z * s) >> 16);
    }
};

static inline MovableVec3 operator-(const MovableVec3& p, const MovableVec3& q)
{
    MovableVec3 r;
    r.x = p.x - q.x;
    r.y = p.y - q.y;
    r.z = p.z - q.z;
    return r;
}

#include "../units/squad.h"

#pragma pack(pop)

#include "../../link/globals.h"

void __stdcall ScaleUnitWeights(int player, UnitTypeSet* set, float value, int count);
void __stdcall SetUnitLimits(int player, UnitTypeSet* set, int value, int param_4);
#include "ai_player.h"
#include "../../interfaces/seams.h"
#include "../../interfaces/orders.h"
#include "../../interfaces/state_writer.h"
#include "../quirks/quirks.h"
#include "../state/sim_globals.h"
#include "../state/sim_effects.h"
#include "../util/file_printf.h"
#include "../orders/unit_orders.h"
#include "../sound/sound.h"
#include "../util/engine_services.h"
#include "../game/targeting_events.h"
#include "../../interfaces/economy.h"
#include "../units/squads.h"
#include "../../interfaces/ai.h"
#include "../game/ai_events.h"
#include "../util/math.h"
#include "pathfind.h"

#include "../util/commands.h"
#include "../files/files_api.h"
int __stdcall GetWeaponRange(Unit*, unsigned char);
int __stdcall IsCountBelowAiLimit(int, unsigned short, int);

static const float kZeroFloatAi = 0.0f;

static inline Vec3 Direction(short angle, int scale)
{
    Vec3 v;
    v.x = -ScaledSin(angle, scale);
    v.y = 0;
    v.z = -ScaledCos(angle, scale);
    return v;
}

static inline Point16 WorldToCell(Vec3 v, Point16 origin)
{
    Point16 c;
    c.x = (v.x - (origin.x << 19) + 0x80000) >> 20;
    c.y = (v.z - (origin.y << 19) + 0x80000) >> 20;
    return c;
}

static inline int DistSq(const Point16& a, const Point16& b)
{
    int dy = a.y - b.y;
    int dx = a.x - b.x;
    return dx * dx + dy * dy;
}

static inline void PopHeap(KeyedCell* f, KeyedCell* l)
{
    PopHeapFirst((HeapEntry*)f, (HeapEntry*)(l - 1), (HeapEntry*)(l - 1), *(HeapEntry*)(l - 1), (int*)0);
}

static inline float Max(float a, float b) { return a > b ? a : b; }

static inline Vec3 MoveTowards(const Vec3* from, const Vec3* to, int maxLen)
{
    Vec3 d = PosMinus(*to, *from);
    int len = Vec3Length(&d);
    if (maxLen >= len)
        return *to;
    Vec3Scale(&d, (int)(((__int64)maxLen << 16) / len));
    Vec3 r;
    r.x = from->x + d.x;
    r.y = from->y + d.y;
    r.z = from->z + d.z;
    return r;
}

static inline void CellToWorld(Vec3* out, Point16 p, Point16 origin) {
    out->x=(origin.x+p.x*2)<<19;
    out->z=(origin.y+p.y*2)<<19;
}

void Group::Send(unsigned char mode, int remove, Unit* target, Vec3* pos, int flags, int extra)
{
    OrderSquad(player, id, mode, remove, target, pos, flags, extra);
}

static Unit* AiUnitOf(unsigned int offset)
{
    Ref<Unit> ref;
    ref.offset = offset;
    return ref.get();
}

// FUNCTION: 0x406c90
static void SetAiCommandsEnabled(int bits)
{
    g_aiCommandsEnabled = 0;
    if ((bits & 8) || (g_game->difficulty == 0 && (bits & 1)) || (g_game->difficulty == 1 && (bits & 2))
        || (g_game->difficulty == 2 && (bits & 4)))
        g_aiCommandsEnabled = 1;
}

#pragma auto_inline(off)
// FUNCTION: 0x406da0
void EnableAICommands()
{
    g_aiCommandsEnabled = 1;
}
#pragma auto_inline(on)

// FUNCTION: 0x406db0
static void ScaleWeights(const AiWeight* e)
{
    if (g_aiCommandsEnabled != 0) {
        UnitTypeSet set;
        memcpy(&set, e->types, sizeof(set));
        for (char i = 0; i < 10; i++) {
            if (g_game->players[i].ai != 0) {
                ScaleUnitWeights(i, &set, e->scale, e->fix);
            }
        }
    }
}

// FUNCTION: 0x406e40
static void SetLimits(const AiLimit* e)
{
    if (g_aiCommandsEnabled != 0) {
        UnitTypeSet set;
        memcpy(&set, e->types, sizeof(set));
        for (char i = 0; i < 10; i++) {
            if (g_game->players[i].active != 0 && g_game->players[i].type == 2) {
                SetUnitLimits(i, &set, e->limit, e->fix);
            }
        }
    }
}

// FUNCTION: 0x406ee0
int __stdcall IsCountBelowAiLimit(unsigned char player, unsigned short id, int value)
{
    return IsUnderLimit(player, id, value);
}

// FUNCTION: 0x406f40
void FUN_00406f40(void)
{
}

// FUNCTION: 0x406f80
static void ReactToAttack(Unit* unit)
{
    if ((unit->def->flags2&0x1000) && unit->player->active && unit->player->type==2) {
        unit->player->ai->nextAction=RandomInt(300)+(unsigned int)g_game->ticks+30;
        AiPublishStop(unit, 0);
    }
}

int __stdcall AiApply(const AiEventHeader* event, unsigned int size)
{
    if (size < sizeof(AiEventHeader))
        return 0;
    if (size < AiEventSize(event->kind))
        return 0;
    Unit* unit = AiUnitOf(event->unit);
    switch (event->kind) {
    case AI_REACT_TO_ATTACK:
        if (unit == nullptr)
            return 0;
        ReactToAttack(unit);
        return 1;
    case AI_SET_SQUAD: {
        int squad = reinterpret_cast<const AiSetSquad*>(event)->squad;
        if (unit == nullptr || squad < -1 || squad > 9 || !unit->player || !unit->player->groups)
            return 0;
        SetUnitSquad(unit, squad);
        return 1;
    }
    case AI_PLAN: {
        unsigned int plan = reinterpret_cast<const AiPlan*>(event)->difficulties;
        if (plan > 15)
            return 0;
        SetAiCommandsEnabled(plan);
        return 1;
    }
    case AI_WEIGHT:
        if (g_aiCommandsEnabled == 0)
            return 0;
        ScaleWeights(reinterpret_cast<const AiWeight*>(event));
        return 1;
    case AI_LIMIT:
        if (g_aiCommandsEnabled == 0)
            return 0;
        SetLimits(reinterpret_cast<const AiLimit*>(event));
        return 1;
    case AI_RELOAD_PROFILES:
        ResetAIUnitTables();
        return 1;
    }
    return 0;
}

static unsigned int AiPlayerSlotOf(const Ref<Player>& ref)
{
    int slot = g_game->SlotOf(ref.get());
    return slot < 0 ? 0xffu : (unsigned int)slot;
}

template <class T>
static void AiWriteRawVector(const StateWriter* w, const char* sizeField, const char* bytesField, BlockVector<T>& v, unsigned int elem)
{
    const unsigned char* begin = (const unsigned char*)v.Begin();
    const unsigned char* end = (const unsigned char*)v.End();
    int span = begin != nullptr ? (int)(end - begin) : 0;
    unsigned int n = 0;
    if (span > 0 && (unsigned int)span % elem == 0 && (unsigned int)span / elem <= (1u << 20))
        n = (unsigned int)span / elem;
    w->Int(sizeField, 0, 4, n);
    w->Bytes(bytesField, 0, begin, (int)(n * elem));
}

#define AI_RAW_VECTOR(w, vec, name, elem) AiWriteRawVector(w, "ai." name ".size", "ai." name, vec, elem)

static void AiWritePlayerAI(const StateWriter* w, const PlayerAI* ai)
{
    w->Int("ai.owner", 0, 1, AiPlayerSlotOf(ai->owner));
    w->Int("ai.index", 0, 1, ai->index);
    w->Int("ai.centre.x", 0, 4, (unsigned int)ai->centre.x);
    w->Int("ai.centre.y", 0, 4, (unsigned int)ai->centre.y);
    w->Int("ai.centre.z", 0, 4, (unsigned int)ai->centre.z);
    w->Int("ai.pos_41.x", 0, 4, (unsigned int)ai->pos_41.x);
    w->Int("ai.pos_41.y", 0, 4, (unsigned int)ai->pos_41.y);
    w->Int("ai.pos_41.z", 0, 4, (unsigned int)ai->pos_41.z);
    w->Int("ai.center.x", 0, 2, (unsigned short)ai->center.x);
    w->Int("ai.center.y", 0, 2, (unsigned short)ai->center.y);
    w->Int("ai.centerPad", 0, 4, ((const unsigned int*)&ai->center)[1]);
    w->Int("ai.builders", 0, 4, (unsigned int)ai->builders);
    w->Int("ai.lastTick", 0, 4, ai->lastTick);
    w->Int("ai.spacing0.x", 0, 2, (unsigned short)ai->spacing0.x);
    w->Int("ai.spacing0.y", 0, 2, (unsigned short)ai->spacing0.y);
    w->Int("ai.offset0.x", 0, 2, (unsigned short)ai->offset0.x);
    w->Int("ai.offset0.y", 0, 2, (unsigned short)ai->offset0.y);
    w->Int("ai.margin0", 0, 4, (unsigned int)ai->margin0);
    w->Int("ai.spacing1.x", 0, 2, (unsigned short)ai->spacing1.x);
    w->Int("ai.spacing1.y", 0, 2, (unsigned short)ai->spacing1.y);
    w->Int("ai.offset1.x", 0, 2, (unsigned short)ai->offset1.x);
    w->Int("ai.offset1.y", 0, 2, (unsigned short)ai->offset1.y);
    w->Int("ai.margin1", 0, 4, (unsigned int)ai->margin1);
    w->Int("ai.searchRadius", 0, 4, (unsigned int)ai->searchRadius);
    PlayerAI* m = const_cast<PlayerAI*>(ai);
    AI_RAW_VECTOR(w, m->cells, "cells", 8);
    AI_RAW_VECTOR(w, m->vec_65, "vec_65", 3);
    AI_RAW_VECTOR(w, m->counts, "counts", 2);
    AI_RAW_VECTOR(w, m->vec_8d, "vec_8d", 1);
    AI_RAW_VECTOR(w, m->weights, "weights", 1);
    AI_RAW_VECTOR(w, m->vec_ad, "vec_ad", 1);
    AI_RAW_VECTOR(w, m->vec_bd, "vec_bd", 4);
    AI_RAW_VECTOR(w, m->values, "values", 4);
    AI_RAW_VECTOR(w, m->locked, "locked", 4);
}

static void AiWriteTimer(const StateWriter* w, unsigned int t, SquadTimer* timer)
{
    static const unsigned int classes[10] = { 0, 7, 2, 3, 6, 1, 2, 3, 4, 5 };
    unsigned int cls = classes[t];
    w->Int("timers[%u].class", t, 4, cls);
    w->Int("timers[%u].next", t, 4, (unsigned int)timer->next);
    w->Int("timers[%u].player", t, 4, timer->player);
    if (cls == 2) {
        AssaultTimer* a = static_cast<AssaultTimer*>(timer);
        w->Int("timers[%u].minimum", t, 4, (unsigned int)a->minimum);
        w->Int("timers[%u].maximum", t, 4, (unsigned int)a->maximum);
        w->Int("timers[%u].limit", t, 4, (unsigned int)a->limit);
        w->Int("timers[%u].kind", t, 4, (unsigned int)a->kind);
        w->Int("timers[%u].attacking", t, 4, (unsigned int)a->attacking);
    } else if (cls == 3) {
        w->Int("timers[%u].other", t, 4, (unsigned int)static_cast<EscortTimer*>(timer)->other);
    } else if (cls == 5) {
        SpatialTimer* sp = static_cast<SpatialTimer*>(timer);
        w->Int("timers[%u].best.x", t, 4, (unsigned int)sp->best.x);
        w->Int("timers[%u].best.y", t, 4, (unsigned int)sp->best.y);
        w->Int("timers[%u].best.z", t, 4, (unsigned int)sp->best.z);
        w->Int("timers[%u].probe.x", t, 4, (unsigned int)sp->probe.x);
        w->Int("timers[%u].probe.y", t, 4, (unsigned int)sp->probe.y);
        w->Int("timers[%u].probe.z", t, 4, (unsigned int)sp->probe.z);
        w->Int("timers[%u].step.x", t, 4, (unsigned int)sp->step.x);
        w->Int("timers[%u].step.y", t, 4, (unsigned int)sp->step.y);
        w->Int("timers[%u].step.z", t, 4, (unsigned int)sp->step.z);
        w->Int("timers[%u].bestRating", t, 4, (unsigned int)sp->bestRating);
    }
}

static void WriteAiRecords(const StateWriter* w)
{
    char name[64];
    for (int i = 0; i < 10; i++) {
        const PlayerAI* ai = g_playerAI[i].get();
        if (ai == nullptr)
            continue;
        sprintf(name, "aiState.players[%d]", i);
        w->Begin(43, name);
        AiWritePlayerAI(w, ai);
    }
    for (int i = 0; i < 10; i++) {
        SquadManager* manager = g_game->players[i].ai.get();
        if (manager == nullptr)
            continue;
        sprintf(name, "aiState.players[%d].squadManager", i);
        w->Begin(43, name);
        w->Int("player", 0, 1, AiPlayerSlotOf(manager->player));
        w->Int("index", 0, 1, manager->index);
        w->Int("countdown", 0, 4, (unsigned int)manager->countdown);
        w->Int("unused_9", 0, 4, (unsigned int)manager->unused_9);
        w->Int("nextAction", 0, 4, (unsigned int)manager->nextAction);
        w->Handle("cursor", 0, STATE_HANDLE_UNIT, manager->cursor.offset);
        for (unsigned int t = 0; t < 10; t++) {
            SquadTimer* timer = manager->timers[t].get();
            if (timer != nullptr)
                AiWriteTimer(w, t, timer);
        }
    }
    for (int i = 0; i < 10; i++) {
        Squad* squads = (Squad*)g_game->players[i].groups.get();
        if (squads == nullptr)
            continue;
        for (int sq = 0; sq < 10; sq++) {
            Squad* squad = &squads[sq];
            sprintf(name, "aiState.players[%d].squads[%d]", i, sq);
            w->Begin(43, name);
            w->Int("owner", 0, 1, AiPlayerSlotOf(squad->owner));
            w->Int("index", 0, 4, (unsigned int)squad->index);
            w->Int("word8", 0, 4, ((const unsigned int*)squad)[2]);
            w->Int("wordC", 0, 4, ((const unsigned int*)squad)[3]);
            unsigned int n = squad->items.Size();
            w->Int("items.size", 0, 4, n);
            for (unsigned int k = 0; k < n; k++)
                w->Handle("items[%u]", k, STATE_HANDLE_UNIT, squad->items[k].offset);
        }
    }
}

void __stdcall AiWriteState(const StateWriter* w)
{
    unsigned int count = 0;
    for (int i = 0; i <= 10; i++)
        if (g_game->players[i].ai != nullptr)
            count++;
    w->Begin(43, "aiState");
    w->Int("commandsEnabled", 0, 4, g_aiCommandsEnabled);
    w->Int("count", 0, 4, count);
    unsigned int k = 0;
    for (int i = 0; i <= 10; i++) {
        SquadManager* manager = g_game->players[i].ai.get();
        if (manager == nullptr)
            continue;
        unsigned int next[10];
        for (int j = 0; j < 10; j++)
            next[j] = manager->timers[j] != nullptr ? (unsigned int)manager->timers[j]->next : 0;
        w->Int("manager[%u].player", k, 4, i);
        w->Int("manager[%u].countdown", k, 4, manager->countdown);
        w->Int("manager[%u].nextAction", k, 4, manager->nextAction);
        w->Bytes("manager[%u].timers", k, next, sizeof(next));
        k++;
    }
    WriteAiRecords(w);
}

// FUNCTION: 0x4071f0
Unit* SquadManager::FindNearestEnemyUnit(int x,int y,int z)
{
    int best=0x7fffffff;
    Unit* result=0;
    for(unsigned char i=0;i<10;++i) {
        Player* p=&g_game->players[i];
        if(i>=10) continue;
        if(p->active && (p->type==1 || p->type==2 || p->type==3) && p->index!=10 && !player->allied[p->index]) {
            Unit* u=p->unitsBegin;
            Unit* last=p->unitsEnd;
            for(;u<=last;++u) {
                if((u->flags&0x10000000) && u->mode!=2 && !(u->flags&0x8000) && !(*(unsigned short*)&u->activateFlags&4)) {
                    int dz=z-u->pos.z;
                    int dx=x-u->pos.x;
                    int distance=(int)(((__int64)dx*dx)>>32)+(int)(((__int64)dz*dz)>>32);
                    if(distance<best) { result=u; best=distance; }
                }
            }
        }
    }
    return result;
}

// FUNCTION: 0x407350
SquadTimer::SquadTimer(SquadManager* p, Group* q)
    : owner(p), group(q), next(0), player(p->index)
{
}

// FUNCTION: 0x407380
void SquadTimer::OnTimer()
{
}

// FUNCTION: 0x407390 ??_GSquadTimer@@UAEPAXI@Z

// FUNCTION: 0x4073b0
int SquadTimer::TryGetBaseBuildOrScoutCentroid(Vec3* out)
{
    if (owner->timers[5]->GetAveragePosition(out))
        return 1;
    if (owner->timers[1]->GetAveragePosition(out))
        return 1;
    return owner->timers[4]->GetAveragePosition(out) != 0;
}

// FUNCTION: 0x407410
int SquadTimer::GetAveragePosition(Vec3* out)
{
    Group* g = group;
    int n = g->units.Size();
    if (n == 0)
        return 0;
    int x = 0, y = 0, z = 0;
    for (BlockVector<Ref<Unit> >::iterator it = g->units.Begin(); it != g->units.End(); ++it) {
        x += (*it)->xWhole;
        y += (*it)->yWhole;
        z += (*it)->zWhole;
    }
    *out = MakeVec3(x / n << 16, y / n << 16, z / n << 16);
    return 1;
}

// FUNCTION: 0x4074a0
int SquadTimer::CountGroupUnitsInRadius(Vec3* pos, int radius)
{
    int count = 0;
    int squared = radius * radius;
    Unit* u = group->player->unitsBegin;
    Unit* last = group->player->unitsEnd;
    for (; u <= last; ++u) {
        if (u->group == group->id) {
            int dz = pos->z - u->pos.z;
            int dx = pos->x - u->pos.x;
            int distance = (int)(((__int64)dx * dx) >> 32) + (int)(((__int64)dz * dz) >> 32);
            if (distance <= squared)
                ++count;
        }
    }
    return count;
}

// FUNCTION: 0x407560
void AssaultTimer::RebalanceAssaultGroupByCentroid(int kind, int limit)
{
    SquadTimer* other = owner->timers[kind];
    if (other == this)
        return;
    if (group->units.Empty()) {
        if (other->group->units.Empty())
            return;
        SetUnitSquad(other->group->units[0], group->id);
    }
    int sx = 0, sz = 0;
    BlockVector<Ref<Unit> >::iterator it;
    for (it = group->units.Begin(); it != group->units.End(); ++it) {
        sx += (*it)->xWhole;
        sz += (*it)->zWhole;
    }
    int cx, cz;
    while (1) {
        Group* g = group;
        cx = sx / (int)g->units.Size();
        cz = sz / (int)g->units.Size();
        if (g->units.Size() == 1)
            break;
        int maxd = 0;
        BlockVector<Ref<Unit> >::iterator best = g->units.End();
        for (it = g->units.Begin(); it != g->units.End(); ++it) {
            int dx = (*it)->xWhole - cx;
            int dz = (*it)->zWhole - cz;
            int d = dx * dx + dz * dz;
            if (d > maxd) {
                maxd = d;
                best = it;
            }
        }
        if (maxd < limit * (int)g->units.Size())
            break;
        SetUnitSquad(*best, kind);
        sx -= (*best)->xWhole;
        sz -= (*best)->zWhole;
    }
    std::vector<Unit*> list;
    for (it = other->group->units.Begin(); it != other->group->units.End(); ++it) {
        int dx = (*it)->xWhole - cx;
        int dz = (*it)->zWhole - cz;
        int d = dx * dx + dz * dz;
        if (d < limit * (int)group->units.Size())
            list.push_back(*it);
    }
    for (std::vector<Unit*>::iterator moved = list.begin(); moved != list.end(); ++moved)
        SetUnitSquad(*moved, group->id);
}

static inline int Rally(Ref<SquadManager>& owner, Vec3* pos)
{
    if (owner->timers[5]->GetAveragePosition(pos))
        return 1;
    if (owner->timers[1]->GetAveragePosition(pos))
        return 1;
    if (owner->timers[4]->GetAveragePosition(pos))
        return 1;
    return 0;
}

// FUNCTION: 0x4077e0
void AssaultTimer::OnTimer()
{
    Vec3 pos;
    Vec3 retreat;
    next = (unsigned int)g_game->ticks + 300;
    RebalanceAssaultGroupByCentroid(kind, limit);
    if (!group->units.Empty()) {
        if ((int)group->units.Size() <= minimum || (!attacking && (int)group->units.Size() < maximum)) {
            if (Rally(owner, &retreat)) {
                attacking = 0;
                group->Send(2, 0, 0, &retreat, 160, 0);
                return;
            }
        }
        attacking = 1;
        GetAveragePosition(&pos);
        Unit* target = owner->FindNearestEnemyUnit(pos);
        if (target)
            group->Send(3, 0, target, 0, 0, 0);
    }
}

// FUNCTION: 0x407930
// FUNCTION: 0x407980 ??_GAssaultTimer@@UAEPAXI@Z
AssaultTimer::AssaultTimer(SquadManager* p, Group* q, int a, int b)
    : SquadTimer(p, q), limit(b), kind(a)
{
    attacking = 0;
    maximum = 6;
    minimum = 3;
}

// FUNCTION: 0x4079a0
// FUNCTION: 0x4079d0 ??_GEscortTimer@@UAEPAXI@Z
EscortTimer::EscortTimer(SquadManager* p, Group* q, int a)
    : SquadTimer(p, q), other(a)
{
}

// FUNCTION: 0x4079f0
void EscortTimer::OnTimer()
{
    next = (unsigned int)g_game->ticks + 150;
    SquadTimer* o = owner->timers[other];
    if (!group->units.Empty()
        && !o->group->units.Empty()) {
        Vec3 pos;
        if (o->GetAveragePosition(&pos)) {
            Group* g = group;
            OrderSquad(g->player, g->id, 2, 0, 0, &pos, 0, 0);
        }
    }
}

// FUNCTION: 0x407a90
// FUNCTION: 0x407ac0 ??_GSquadScoutTimer@@UAEPAXI@Z
SquadScoutTimer::SquadScoutTimer(SquadManager* p, Group* q)
    : SquadTimer(p, q)
{
}

static inline Vec3 GetRallyPoint(int index)
{
    Vec3 p;
    GetBasePosition(index, &p);
    return p;
}

// FUNCTION: 0x407ae0
void SquadScoutTimer::OnTimer()
{
    Vec3 dest;
    int delay = RandomInt(900) + 30;
    next = (unsigned int)g_game->ticks + delay;
    if ((int)group->units.Size() < 5) {
        Vec3 pos = GetRallyPoint(player);
        if ((((Vec3Words*)&pos)->xWhole | ((Vec3Words*)&pos)->zWhole) == 0) {
            GetAveragePosition(&dest);
            Unit* target = owner->FindNearestEnemyUnit(dest);
            if (g_quirks.patrolNullEnemySkip && target == 0)
                return;
            group->Send(9, 1, 0, &target->pos, 0, 0);
        } else {
            int n = RandomInt(2) + 2;
            int w = g_game->baseX / 8, h = g_game->baseY / 8;
            for (int i = 0; i < n; i++) {
                int dx = (RandomInt(w) - w / 2) << 16;
                dest.x = pos.x + dx;
                dest.y = pos.y;
                int dz = (RandomInt(h) - h / 2) << 16;
                dest.z = pos.z + dz;
                if (i == 0)
                    group->Send(2, 0, 0, &dest, 0, 0);
                else
                    group->Send(9, 1, 0, &dest, 0, 0);
            }
        }
    } else {
        dest.y = 0;
        if (RandomInt(2)) {
            dest.x = RandomInt(g_game->baseX) << 16;
            dest.z = (RandomInt(2) ? MakeFixed(0) : MakeFixed(g_game->baseY - 1)).value;
        } else {
            dest.x = (RandomInt(2) ? MakeFixed(0) : MakeFixed(g_game->baseX - 1)).value;
            dest.z = RandomInt(g_game->baseY) << 16;
        }
        group->Send(9, 0, 0, &dest, 0, 0);
    }
}

// FUNCTION: 0x407d40
// FUNCTION: 0x407e70 ??_GSpatialTimer@@UAEPAXI@Z
SpatialTimer::SpatialTimer(SquadManager* p, void* q)
    : SquadTimer(p, (Group*)q)
{
    int x = bx_ftol(g_game->baseX / 2 * 65536.0);
    best = MakeVec3(x, 0, bx_ftol(g_game->baseY / 2 * 65536.0));
    x = bx_ftol(g_game->baseX / 2 * 65536.0);
    probe = MakeVec3(x, 0, bx_ftol(g_game->baseY / 2 * 65536.0));
    x = bx_ftol(g_game->baseX / 2 * 65536.0);
    step = MakeVec3(x, 0, bx_ftol(g_game->baseY / 2 * 65536.0));
    bestRating = 0;
}

static inline int IsExplored(Player* player, Vec3Words* pos)
{
    int tx = pos->xWhole >> 5;
    int ty = (pos->zWhole - (pos->yWhole >> 1)) >> 5;
    if ((unsigned int)tx < (unsigned int)player->exploredWidth && (unsigned int)ty < (unsigned int)player->exploredHeight &&
        player->explored[(unsigned int)player->exploredWidth * ty + tx])
        return 1;
    return 0;
}

static inline int IsVisible(Player* player, Vec3Words* pos)
{
    if ((g_game->mapFlags & 2) == 2)
        return IsExplored(player, pos);
    return g_seams.los_radar->IsPointVisible(player, (Vec3*)pos);
}

static inline Vec3 Offset(int angle, int distance)
{
    Vec3 v;
    v.x = -ScaledSin(angle, distance);
    v.y = 0;
    v.z = -ScaledCos(angle, distance);
    return v;
}

// FUNCTION: 0x407e90
void SpatialTimer::OnTimer()
{
    int delay = RandomInt(150) + 30;
    next = g_game->ticks + delay;
    if (group->units.Empty())
        return;
    std::vector<Unit*> unused;
    if (RandomInt(10) == 0) {
        probe = best;
        int angle = RandomInt(0x10000);
        step = Offset(angle, 0x1400000);
    }
    probe += step;
    Vec3 here = probe;
    if (IsVisible((Player*)group->player, (Vec3Words*)&here)) {
        int r = SumUnitRatingsInRange(player, &here, 0xa0);
        if (RandomInt(r) > RandomInt(bestRating)) {
            bestRating = r;
            best = probe;
        }
    }
    for (BlockVector<Ref<Unit> >::iterator it = group->units.Begin();
         it != group->units.End(); ++it) {
        Unit* u = *it;
        if (u->def->c04) {
            if (u->motion || g_seams.weapons->WeaponCanReachPos(u, (Vec3*)&u->pos, (Vec3*)&best, 0)) {
                MissionType kind = MissionType(g_seams.orders->GetOrderType(3, u, nullptr, (Vec3*)&best));
                if (kind.index)
                    AiPublishAddOrder(u, kind.index, 0, nullptr, &best, 0, 0);
            }
        }
    }
}

static inline int FixMul(int a, int b)
{
    return (int)(((__int64)a * b) >> 16);
}

static inline int FixDiv(int a, int b)
{
    return (int)(((__int64)a << 16) / b);
}

static inline int MapRange()
{
    return (g_game->mapWidth + g_game->mapHeight) / 3 << 16;
}

static inline int IsFlag12(const UnitDef* def)
{
    return def->flags2 & 0x1000;
}

// FUNCTION: 0x408100
void ScoutTimer::OnTimer()
{
    next = (unsigned int)g_game->ticks + 90;
    Vec3 origin;
    GetBasePosition(player, &origin);
    BlockVector<Ref<Unit> >::iterator it;
    for (it = group->units.Begin(); it != group->units.End(); ++it) {
        Unit* u = *it;
        if (u->def->count
            && (!IsFlag12(u->def.get())
                || (GetBuilderCount(player) < 5 && (unsigned int)g_game->ticks >= (unsigned int)owner->nextAction))
            && (!u->list || !(u->list->flags_42 & 8))) {
            unsigned short idx = ChooseBuildOption(player, u);
            if (idx) {
                Vec3 pos;
                pos.x = 0;
                pos.y = 0;
                pos.z = 0;
                int ok = FindBuildPosition(player, &u->pos, &g_game->defs[idx], &pos);
                if (IsFlag12(u->def.get())) {
                    int range = MapRange();
                    origin.y = pos.y;
                    Vec3 offset = pos - origin;
                    int len = Vec3Length(&offset);
                    if (len > range || len > range)
                        ok = 0;
                }
                if (ok) {
                    MissionType kind = MissionType(g_seams.orders->GetOrderType(0xe, u, nullptr, &pos));
                    AiPublishAddOrder(u, kind.index, 0, nullptr, &pos, idx, 1);
                }
            }
        }
    }
    for (it = group->units.Begin(); it != group->units.End(); ++it) {
        Unit* u = *it;
        Vec3 target;
        if ((!u->list || (u->list->flags_42 & 0x4000))
            && (!IsFlag12(u->def.get()) || GetBuilderCount(player) >= 5)) {
            target = origin;
            if (IsFlag12(u->def.get())) {
                origin.y = u->pos.y;
                Vec3 d = origin - u->pos;
                if (Vec3Length(&d) > 0x2800000)
                    d = Direction(RandomInt(0x10000), 0x2800000);
                target = origin + d;
                MissionType kind;
                kind = MissionType(g_seams.orders->GetOrderType(2, u, nullptr, &target));
                AiPublishAddOrder(u, kind.index, 0, nullptr, &target, 0, 0);
                kind = MissionType(g_seams.orders->GetOrderType(9, u, nullptr, &origin));
                AiPublishAddOrder(u, kind.index, 1, nullptr, &origin, 0, 0);
            } else {
                Vec3 d = origin - u->pos;
                int len = Vec3Length(&d);
                if (len < 0x1400000) {
                    if (len < 0x100000) {
                        d = Direction(RandomInt(0x10000), 0x1400000);
                    } else {
                        int s = FixDiv(0x1400000, len);
                        d.x = FixMul(s, d.x);
                        d.y = FixMul(d.y, s);
                        d.z = FixMul(d.z, s);
                    }
                    target = u->pos + d;
                }
                MissionType kind = MissionType(g_seams.orders->GetOrderType(9, u, nullptr, &target));
                AiPublishAddOrder(u, kind.index, 0, nullptr, &target, 0, 0);
            }
        }
    }
}

// FUNCTION: 0x4085d0
// FUNCTION: 0x408600 ??_GScoutTimer@@UAEPAXI@Z
ScoutTimer::ScoutTimer(SquadManager* p, Group* q)
    : SquadTimer(p, q)
{
}


// FUNCTION: 0x408620
void BuildTimer::TryIssueIdleFactoryBuildOrder(Unit* unit)
{
    if (unit->list != nullptr)
        return;
    unsigned short idx = ChooseBuildOption(player, unit);
    if (idx != 0)
        {
            AiPublishQueueBuild(unit, idx, 1);
            RecordBuildQueueSound(unit->playerIndex, 1);
        }
}

// FUNCTION: 0x408670
void __stdcall UpdateConverter(Unit* unit)
{
    Economy* economy = (Economy*)unit->player.get();
    if (economy->cost + economy->cost < economy->energy) {
        if ((((Player*)economy)->energyIncome - ((Player*)economy)->energyUsage) > kZeroFloatAi && RandomInt(5) != 0) {
            AiPublishActivate(unit, 1, 1);
        }
    } else {
        AiPublishActivate(unit, 1, 0);
    }
}

// FUNCTION: 0x4086d0
void BuildTimer::OnTimer()
{
    next = (unsigned int)g_game->ticks + 30;
    for (BlockVector<Ref<Unit> >::iterator it = group->units.Begin(); it != group->units.End(); ++it) {
        Unit* u = *it;
        if ((u->flags & 0x20000000) && (u->flags & 0x10000000) && !(u->flags & 0x4000)) {
            if (u->def->makesMetal) {
                if (((Economy*)u->player.get())->cost + ((Economy*)u->player.get())->cost < ((Economy*)u->player.get())->energy) {
                    if ((u->player->energyIncome - u->player->energyUsage) > kZeroFloatAi && RandomInt(5))
                        AiPublishActivate(u, 1, 1);
                } else
                    AiPublishActivate(u, 1, 0);
            } else if (u->def->count && !u->list) {
                unsigned short id = ChooseBuildOption(player, u);
                if (id)
                {
                    AiPublishQueueBuild(u, id, 1);
                    RecordBuildQueueSound(u->playerIndex, 1);
                }
            }
        }
    }
}

// FUNCTION: 0x4087e0
// FUNCTION: 0x408810 ??_GBuildTimer@@UAEPAXI@Z
BuildTimer::BuildTimer(SquadManager* p, Group* q)
    : SquadTimer(p, q)
{
}

// FUNCTION: 0x408830
void SquadManager::AssignSquads()
{
    for (Unit* u = player->unitsBegin; u <= player->unitsEnd; ++u) {
        if(u->flags&0x20) {
            AiPublishSetStates(u, ((Flags245*)&u->def->flags2)->special ? 1 : 2, 2);
            if(!u->group) {
                if(u->flags&0x20000000) {
                    if(u->flags&0x80000000) SetUnitSquad(u,5);
                    else SetUnitSquad(u,1);
                } else if(((Flags241*)&u->def->flags1)->builder) SetUnitSquad(u,4);
                else if(((Flags241*)&u->def->flags1)->flying) SetUnitSquad(u,8);
                else if(u->def->minwaterdepth>0) SetUnitSquad(u,7);
                else if(u->flags&0x80000000) SetUnitSquad(u,3);
            }
        }
    }
}

// FUNCTION: 0x408920
void __stdcall RetargetWeapon(Unit* unit, unsigned int weapon)
{
    if (unit->weapons[weapon].weapon->flags.b.interceptor) {
        Projectile* p = g_seams.weapons->FindTargetableProjectile(unit, weapon);
        if (p)
            TargetingPublishSetPos(SCHED_AI, unit, (Vec3*)((int*)p + 1), weapon);
        else
            TargetingPublishClear(SCHED_AI, unit, weapon);
    } else if ((unit->flags & 0x300000) == 0x200000) {
        Unit* r = ScheduleTargetingFind(unit, weapon, 1);
        if (r)
            TargetingPublishSetUnit(SCHED_AI, unit, r, weapon);
        else
            TargetingPublishClear(SCHED_AI, unit, weapon);
    }
}

// FUNCTION: 0x4089a0
void SquadManager::RetargetWeapons(int force)
{
    for (int i = 0; i <= g_game->maxUnitsSetting / 30; i++) {
        if (cursor && cursor != player->unitsEnd) {
            Unit* next = cursor;
            next++;
            cursor = next;
        } else
            cursor = player->unitsBegin;
        if (cursor->unitDefIndex != 0 && cursor->buildLeft == kZeroFloatAi && (cursor->flags & 0x80000000)
            && (cursor->flags & 0x300000) == 0x200000) {
            for (unsigned char w = 0; w < 3; w++) {
                if ((cursor->weapons[w].flags & 2) && (cursor->weapons[w].flags & 0x10)
                    && !(unsigned char)cursor->weapons[w].weapon->flags.b.dropped
                    && (force || !cursor->weapons[w].weapon->flags.b.commandFire)) {
                    Unit* target = ScheduleTargetingTargetUnit(cursor, w);
                    if (target && (player->allied[target->player->index]
                        || cursor->def->weaponCategories[w]->Contains(target->unitDefIndex)
                        || (cursor->weapons[w].weapon->flags.b.paralyzer && (target->activateFlags & 0x10))))
                        target = 0;
                    if (!target)
                        RetargetWeapon(cursor, w);
                }
            }
        }
    }
}

#if defined(__wasm32__)
const unsigned int kAiClassWords = 0x10100000;

template <class T> struct TimerClassWord;
template <> struct TimerClassWord<AssaultTimer> { enum { index = 3 }; };
template <> struct TimerClassWord<BuildTimer> { enum { index = 4 }; };
template <> struct TimerClassWord<EscortTimer> { enum { index = 17 }; };
template <> struct TimerClassWord<SquadTimer> { enum { index = 25 }; };
template <> struct TimerClassWord<ScoutTimer> { enum { index = 28 }; };
template <> struct TimerClassWord<SpatialTimer> { enum { index = 29 }; };
template <> struct TimerClassWord<SquadScoutTimer> { enum { index = 30 }; };

static inline unsigned int ClassWord(int index) { return ((const unsigned int*)kAiClassWords)[index]; }

template <class T>
static inline T* StampTimer(T* timer)
{
    *(unsigned int*)timer = ClassWord(TimerClassWord<T>::index);
    return timer;
}

static void RunTimer(SquadTimer* timer)
{
    unsigned int word = *(unsigned int*)timer;
    if (word == ClassWord(TimerClassWord<AssaultTimer>::index))
        static_cast<AssaultTimer*>(timer)->AssaultTimer::OnTimer();
    else if (word == ClassWord(TimerClassWord<BuildTimer>::index))
        static_cast<BuildTimer*>(timer)->BuildTimer::OnTimer();
    else if (word == ClassWord(TimerClassWord<EscortTimer>::index))
        static_cast<EscortTimer*>(timer)->EscortTimer::OnTimer();
    else if (word == ClassWord(TimerClassWord<SquadTimer>::index))
        timer->SquadTimer::OnTimer();
    else if (word == ClassWord(TimerClassWord<ScoutTimer>::index))
        static_cast<ScoutTimer*>(timer)->ScoutTimer::OnTimer();
    else if (word == ClassWord(TimerClassWord<SpatialTimer>::index))
        static_cast<SpatialTimer*>(timer)->SpatialTimer::OnTimer();
    else if (word == ClassWord(TimerClassWord<SquadScoutTimer>::index))
        static_cast<SquadScoutTimer*>(timer)->SquadScoutTimer::OnTimer();
    else
        __builtin_trap();
}

static inline void DeleteTimer(SquadTimer* timer) { SimFree(timer); }
#else
template <class T>
static inline T* StampTimer(T* timer) { return timer; }
static inline void RunTimer(SquadTimer* timer) { timer->OnTimer(); }
static inline void DeleteTimer(SquadTimer* timer) { delete timer; }
#endif

// FUNCTION: 0x408bf0
void SquadManager::TickTimers()
{
    if (--countdown <= 0) {
        countdown = 30;
        AssignSquads();
    }
    for (int i = 0; i < 10; i++) {
        if (timers[i] != 0 && timers[i]->next <= (unsigned int)g_game->ticks) {
            RunTimer(timers[i]);
        }
    }
}

#ifndef BT_REPLAY_INJECT_SQUAD_PERIOD
#define BT_REPLAY_INJECT_SQUAD_PERIOD 30
#endif

// FUNCTION: 0x408c40
void SquadManager::TickIfActive()
{
    if (player->active != 0 && player->type == 2) {
        if (--countdown <= 0) {
            countdown = BT_REPLAY_INJECT_SQUAD_PERIOD;
            AssignSquads();
        }
        for (int i = 0; i < 10; i++) {
            if (timers[i] != 0 && timers[i]->next <= (unsigned int)g_game->ticks) {
                RunTimer(timers[i]);
            }
        }
        RetargetWeapons(1);
        return;
    }
    RetargetWeapons(0);
}

// FUNCTION: 0x408cb0
SquadManager::SquadManager(Player* p)
{
    player = p;
    index = p->index;
    unused_9 = 0;
    countdown = 30;
    cursor = 0;
    nextAction = 0;
    for (int i = 0; i < 10; i++)
        timers[i] = 0;
    timers[1] = StampTimer(new (kSim) BuildTimer(this, &player->groups[1]));
    timers[4] = StampTimer(new (kSim) ScoutTimer(this, &player->groups[4]));
    timers[5] = StampTimer(new (kSim) SquadTimer(this, &player->groups[5]));
    timers[2] = StampTimer(new (kSim) AssaultTimer(this, &player->groups[2], 3, 20000));
    timers[3] = StampTimer(new (kSim) EscortTimer(this, &player->groups[3], 2));
    timers[6] = StampTimer(new (kSim) AssaultTimer(this, &player->groups[6], 7, 50000));
    timers[7] = StampTimer(new (kSim) EscortTimer(this, &player->groups[7], 6));
    timers[8] = StampTimer(new (kSim) SquadScoutTimer(this, &player->groups[8]));
    timers[9] = StampTimer(new (kSim) SpatialTimer(this, &player->groups[9]));
}

// FUNCTION: 0x408f10
void SquadManager::DeleteTimers()
{
    for (int i = 0; i < 10; i++) {
        if (timers[i] != 0) {
            DeleteTimer(timers[i]);
        }
    }
}

typedef BlockVector<Ref<Unit> > UnitPtrVectorInsert;
typedef void (UnitPtrVectorInsert::*UnitPtrInsertFn)(
    UnitPtrVectorInsert::iterator, UnitPtrVectorInsert::size_type, const Ref<Unit>&);

void __stdcall AiUpdateSquads(int player)
{
    SquadManager* manager = g_game->players[player].ai.get();
    if (manager == nullptr)
        return;
    manager->TickIfActive();
}

void __stdcall AiFreeSquadManager(Player* player)
{
    SquadManager* manager = player->ai.get();
    if (manager == nullptr)
        return;
    manager->DeleteTimers();
    delete manager;
    player->ai = nullptr;
}

const unsigned int kSquadManagerUnpackedBytes = 64;

void __stdcall AiCreateSquadManager(Player* player)
{
    player->ai = new (SimAlloc(kSquadManagerUnpackedBytes)) SquadManager(player);
}

void __stdcall ReserveUnitPtrVector(UnitPtrVectorInsert* units, int extra)
{
    units->Reserve(extra + units->Size());
}

// FUNCTION: 0x408f30 ?insert@?$vector@PAUUnit@@V?$allocator@PAUUnit@@@std@@@std@@QAEXPAPAUUnit@@IABQAU3@@Z
UnitPtrInsertFn g_insert_00408f30 = &UnitPtrVectorInsert::Insert;

// FUNCTION: 0x409160
PlayerAI::PlayerAI(unsigned char p)
    : owner(&g_game->players[p]), index(p),
      center(g_game->width / 2, g_game->height / 2), builders(0)
{
    lastTick = 0;
    searchRadius = 0;
    InitPlacementGrid();
    int n = g_game->unitDefCount;
    weights.Resize(n, 0);
    counts.Resize(n, 0);
    {
        BuildRatingWeights e;
        e.a = 0;
        e.b = 0;
        e.c = 0;
        vec_65.Resize(n, e);
    }
    {
        PercentByte f;
        f.value = 0;
        vec_ad.Resize(n, f);
    }
    {
        UnitTypeInt g;
        g.value = 0;
        vec_bd.Resize(n, g);
        g.value = 0;
        values.Resize(n, g);
        g.value = 0;
        locked.Resize(n, g);
    }
    InitUnitTables();
}

// FUNCTION: 0x409470
void PlayerAI::InitUnitTables()
{
    int n = g_game->unitDefCount;
    for (int i = 0; i < n; ++i) {
        UnitDef* def = &g_game->defs[i];
        weights[i] = 0;
        if (!def->mobile)
            weights[i] += 40;
        if (def->ids)
            weights[i] += 20;
        counts[i] = 0;
        vec_ad[i].value = 100;
        vec_bd[i].value = 0;
        values[i].value = -1;
        locked[i].value = 0;
    }
}

#define MIN(a, b) (((a) > (b)) ? (b) : (a))

// FUNCTION: 0x409520
int __stdcall RateWeapons(UnitDef* p)
{
    int result = 1;
    if (((Flags245*)&p->flags2)->flag4)
        result = 0xb;
    Ref<WeaponDefRatingView>* pp = (Ref<WeaponDefRatingView>*)p->weapons;
    for (int i = 3; i != 0; i--) {
        WeaponDefRatingView* s = pp->get();
        if (s->index != 0)
            result = result + s->damage / 40 + s->range / 100 + 5;
        pp++;
    }
    if (MIN(result, 100) < -100)
        return -100;
    return MIN(result, 100);
}

static double __stdcall EnergyUseOf(UnitDef* def)
{
    return g_seams.economy->GetEnergyUse((EconType)(def - g_game->defs.get()));
}

// FUNCTION: 0x4095d0
int __stdcall RateUnitType(UnitDef* p)
{
    int result = 1;
    if (p->extractsMetal != 0.0f)
        result = 0xb;
    if (p->makesMetal != 0)
        result += 10;
    if (EnergyUseOf(p) < 0.0f)
        result += 10;
    result = (int)((int)(result - p->metalCost * -0.01f) - p->energyCost * -0.002f);
    int extra = 1;
    if (((Flags245*)&p->flags2)->flag4)
        extra = 0xb;
    Ref<WeaponDefRatingView>* pp = (Ref<WeaponDefRatingView>*)p->weapons;
    for (int i = 3; i != 0; i--) {
        WeaponDefRatingView* s = pp->get();
        if (s->index != 0)
            extra = extra + s->damage / 40 + s->range / 100 + 5;
        pp++;
    }
    result += (signed char)((MIN(extra, 100) < -100) ? -100 : MIN(extra, 100));
    if (MIN(result, 100) < -100)
        return -100;
    return MIN(result, 100);
}

int __stdcall RateUnitTypeForWeights(UnitDef* p)
{
    int result = 1;
    if (p->extractsMetal != 0.0f)
        result = 0xb;
    if (p->makesMetal != 0)
        result += 10;
    if (EnergyUseOf(p) < 0.0f)
        result += 10;
#ifdef __clang__
    result = (int)((int)((double)result - (double)p->metalCost * -0.01f) - (double)p->energyCost * -0.002f);
#else
    result = (int)((int)(result - p->metalCost * -0.01f) - p->energyCost * -0.002f);
#endif
    result += (signed char)RateWeapons(p);
    if (MIN(result, 100) < -100)
        return -100;
    return MIN(result, 100);
}

// FUNCTION: 0x409730
void PlayerAI::ComputeBaseWeights()
{
    vec_8d.Resize(g_game->unitDefCount, 0);
    {
        BuildRatingWeights e;
        e.a = 0;
        e.b = 0;
        e.c = 0;
        vec_65.Resize(g_game->unitDefCount, e);
    }
    for (int i = 1; i < g_game->unitDefCount; i++) {
        UnitDef* def = &g_game->defs[(unsigned short)i];
        vec_8d[i] = RateUnitTypeForWeights(def);

        int a = 1;
        BuildRatingWeights* e = &vec_65[i];
        int n = (short)counts[i];
        if (def->c04)
            a = 21;
        if (def->canbuild && n < 3)
            a += 30;
        if (EnergyUseOf(def) < 0.0f)
            a += 50;
        if (def->HasField1ce())
            a += 50;
        if (def->makesMetal)
            a += 25;
        unsigned int flags = def->flags1;
        if ((flags >> 11) & 1)
            a += 40;
        if (def->sonardistance)
            a += 15;
        if (def->radardistance)
            a += 5;
        int x = bx_ftol(a + min(max(def->energymake, 0.0f), 30.0f));
        if (n == 0)
            x *= 4;
        if (n == 1)
            x *= 2;
        if (def->minwaterdepth >= 0)
            x *= 3;
        if (owner->unitCount > (unsigned short)(g_game->unitsPerPlayer / 2)) {
            x += (char)vec_8d[i] / 2;
        }
        if (def->c08)
            x = 0;
        if ((flags >> 24) & 1)
            x = 0;
        if (def->windgenerator != 0.0f && g_game->windSpeedMax < g_game->windSpeedDenominator / 2)
            x = 0;
        x = min(x, 100);
        e->a = x;
        e->c = ComputeEnergyRating(def->energyCost, EnergyUseOf, def);
#ifdef __clang__
        e->b = (char)bx_ftol(max(0.0f, min(100.0f, (double)(float)((double)def->metalCost * -0.02f + (def->makesMetal ? 25 : 0)) + (def->extractsMetal != 0.0f ? 100 : 0))));
#else
        e->b = (char)max(0.0f, min(100.0f, (float)(def->metalCost * -0.02f) + (def->makesMetal ? 25 : 0) + (def->extractsMetal != 0.0f ? 100 : 0)));
#endif
    }
}

// FUNCTION: 0x409dc0
void __stdcall ScaleUnitWeights(int player, unsigned int* mask, float scale, int lock)
{
    PlayerAI* p = g_playerAI[player];
    for (unsigned short i = 1; i < g_game->unitDefCount; i++) {
        if (mask[i >> 5] & (1 << (i & 0x1f))) {
            int off = i * 4;
            if (*(int*)(off + (int)p->vec_bd.Begin()) == 0) {
                p->vec_ad[i].value = (unsigned char)__min(__max(bx_ftol(p->vec_ad[i].value * scale), 0), 100);
                if (lock)
                    *(int*)(off + (int)p->vec_bd.Begin()) = 1;
            }
        }
    }
}

// FUNCTION: 0x409e90
void __stdcall SetUnitLimits(int player, unsigned int* mask, int value, int lock)
{
    PlayerAI* p = g_playerAI[player];
    for (unsigned short i = 1; i < g_game->unitDefCount; i++) {
        if ((mask[i >> 5] & (1 << (i & 0x1f))) && p->locked[i].value == 0) {
            p->values[i].value = value;
            if (lock)
                p->locked[i].value = 1;
        }
    }
}

#pragma auto_inline(off)
// FUNCTION: 0x409f20
int __stdcall IsUnderLimit(int player, unsigned short index, int value)
{
    if (index >= 1 && index < g_game->unitDefCount) {
        int* values = (int*)&g_playerAI[player]->values[0];
        if (values[index] == -1)
            return 1;
        return value < values[index];
    }
    return 0;
}
#pragma auto_inline(on)

static void RunProfileLine(CommandArgs* line)
{
    char empty[1] = {0};
    const char* word = line->GetArg(0, empty);
    if (!_strcmpi(word, "plan")) {
        int bits = 0;
        for (int i = 1; i < line->count; ++i) {
            if (!_strcmpi(line->GetArg(1, empty), "any")) bits |= 8;
            if (!_strcmpi(line->GetArg(i, empty), "easy")) bits |= 1;
            if (!_strcmpi(line->GetArg(i, empty), "medium")) bits |= 2;
            if (!_strcmpi(line->GetArg(i, empty), "hard")) bits |= 4;
        }
        SetAiCommandsEnabled(bits);
    } else if (!_strcmpi(word, "weight")) {
        AiWeight e;
        memset(&e, 0, sizeof(e));
        UnitTypeSet set;
        g_seams.units->UnitTypeSetAddTypeOrCategory(&set, line->GetArg(1, empty), &e.fix);
        memcpy(e.types, set.bits, sizeof(e.types));
        e.scale = line->GetFloatArg(2, 0);
        ScaleWeights(&e);
    } else if (!_strcmpi(word, "limit")) {
        AiLimit e;
        memset(&e, 0, sizeof(e));
        UnitTypeSet set;
        g_seams.units->UnitTypeSetAddTypeOrCategory(&set, line->GetArg(1, empty), &e.fix);
        memcpy(e.types, set.bits, sizeof(e.types));
        e.limit = line->GetIntArg(2, 0);
        SetLimits(&e);
    }
}

static void RunProfileText(char* text, int len)
{
    CommandArgs line;
    line.InitArgs();
    while (len > 0) {
        int n = 0;
        while (n < len && text[n] != '\n')
            n++;
        line.Tokenize(text, text + n);
        if (line.count >= 1)
            RunProfileLine(&line);
        text += n + 1;
        len -= n + 1;
    }
}

// FUNCTION: 0x409f80
void __stdcall ParseDownloadableAiWeightScripts(int player)
{
    PlayerAI* p = g_playerAI[player];
    EnableAICommands();
    for (unsigned short i = 1; i < g_game->unitDefCount; i++) {
        UnitDef* def = &g_game->defs[i];
        if (((Flags241*)&def->flags1)->downloadable) {
            if (p->vec_bd[i].value != 1) {
                int len = strlen(def->aiWeight);
                if (len != 0)
                    RunProfileText(def->aiWeight, len);
            }
        }
    }
}

// FUNCTION: 0x40a040
void __stdcall ReparseAiWeightScriptsIfLimitNotSticky(int player)
{
    PlayerAI* p = g_playerAI[player];
    EnableAICommands();
    for (unsigned short i = 1; i < g_game->unitDefCount; i++) {
        UnitDef* def = &g_game->defs[i];
        if (((Flags241*)&def->flags1)->downloadable) {
            if (p->locked[i].value != 1) {
                int len = strlen(def->aiWeight);
                if (len != 0)
                    RunProfileText(def->aiWeight, len);
            }
        }
    }
}

void __stdcall LoadAIProfiles()
{
    int size;
    const char* name = g_seams.mission->GetNameSlot(7);
    char* text = (char*)HAPI_LoadFile(name, &size);
    if (!text)
        text = (char*)HAPI_LoadFile("ai\\default.txt", &size);
    if (text) {
        RunProfileText(text, size);
        GameFreeThunk(text);
    }
    for (int i = 0; i < 10; i++) {
        Player* p = &g_game->players[i];
        if (p->active && p->type == 2) {
            ParseDownloadableAiWeightScripts(i);
            ReparseAiWeightScriptsIfLimitNotSticky(i);
        }
    }
}

// FUNCTION: 0x40a100
void ResetAIPlayers()
{
    ResetAIUnitTables();
    LoadAIProfiles();
}

void __stdcall ResetAIUnitTables()
{
    for (int i = 0; i < 10; i++) {
        if (g_game->players[i].active != 0 && g_game->players[i].type == 2) {
            g_playerAI[i]->InitUnitTables();
        }
    }
}

// FUNCTION: 0x40a150
void PlayerAI::InitPlacementGrid()
{
    margin0 = 3;
    spacing0.x = RandomInt(10) + margin0 + 8;
    spacing0.y = RandomInt(3) + margin0 + 8;
    offset0.x = RandomInt(spacing0.x) - spacing0.x / 2;
    offset0.y = RandomInt(spacing0.y) - spacing0.y / 2;
    margin1 = 6;
    spacing1.x = RandomInt(0x14) + margin1 + 8;
    spacing1.y = RandomInt(3) + margin1 + 8;
    offset1.x = RandomInt(spacing1.x) - spacing1.x / 2;
    offset1.y = RandomInt(spacing1.y) - spacing1.y / 2;
}

// FUNCTION: 0x40a260
bool PlayerAI::FindCellNearFeatures(UnitDef* type, Vec3* pos, BlockVector<KeyedCell>* list, int range, Point16* out)
{
    if (list->Empty())
        return false;
    std::vector<KeyedCell> heap;
    heap.reserve(list->Size());
    int rangeSq = range * range;
    Point16 center = WorldToCell(*pos, *(Point16*)&type->f14a);
    for (BlockVector<KeyedCell>::iterator p = list->Begin(); p != list->End(); p++) {
        int d = DistSq(p->pos, center);
        if (d <= rangeSq) {
            heap.push_back(*p);
            heap.back().key = -d;
        }
    }
    if (2 <= heap.end() - heap.begin())
        MakeHeap((HeapEntry *)heap.begin(), (HeapEntry *)heap.end(), (int*)0, (HeapEntry *)(KeyedCell*)0);
    int limit = -1;
    int best = 0;
    Point16 result;
    while (!heap.empty()) {
        Point16 cell = heap.front().pos;
        cell.x -= (type->footprintx - 3) / 2;
        cell.y -= (type->footprintz - 3) / 2;
        int d = DistSq(cell, center);
        if (limit >= 0 && d > limit + 160)
            break;
        if (ScheduleMapCanBuildAt(type, cell, 0, 0) && g_lastPlaceMetalSum > best) {
            result = cell;
            best = g_lastPlaceMetalSum;
            if (limit == -1)
                limit = d;
        }
        PopHeap(heap.begin(), heap.end());
        heap.pop_back();
    }
    if (best == 0)
        return false;
    if (out)
        *out = result;
    return true;
}

// FUNCTION: 0x40a5d0
bool PlayerAI::FindRandomPlacementCell(UnitDef* type, Vec3* pos, int range, Point16* out)
{
    int areaY = type->footprintz;
    int areaX = type->footprintx;
    MissionParams mission;
    g_seams.mission->GetMissionParams(&mission);
    int threshold = mission.surfaceMetal * areaY * areaX * 2;
    Point16 spacing = type->minwaterdepth < 0 ? spacing0 : spacing1;
    Point16 offset = type->minwaterdepth < 0 ? offset0 : offset1;
    int margin = type->minwaterdepth < 0 ? margin0 : margin1;
    for (int i = 0; i < 30; i++) {
        int dist = RandomInt(range) << 16;
        int angle = RandomInt(0x10000);
        Vec3 v = PosPlus(Direction(angle, dist), *pos);
        Point16 cell = WorldToCell(v, *(Point16*)&type->f14a);
        cell.x = cell.x / spacing.x * spacing.x + offset.x + RandomInt(spacing.x - margin - type->footprintx);
        cell.y = cell.y / spacing.y * spacing.y + offset.y + RandomInt(spacing.y - margin - type->footprintz);
        if (ScheduleMapCanPlaceUnitFootprint(type, 0, cell, 1) && g_lastPlaceMetalSum <= threshold) {
            if (out)
                *out = cell;
            return true;
        }
    }
    return false;
}

// FUNCTION: 0x40a7b0
void PlayerAI::BuildFeatureCells()
{
    cells.Clear();
    int w = g_game->width;
    for (int y = 0; y < g_game->height; y++) {
        Cell* row = g_seams.los_radar->GetMapCell(0, y);
        for (int x = 0; x < w; x++) {
            if (row[x].feature < 0xfffb) {
                Feature* f = &g_game->features[row[x].feature];
                if (f->metal != 0.0f && (f->flags16 & 0x200))
                    cells.PushBack(KeyedCell(x, y, f->metal));
            }
        }
    }
}

// FUNCTION: 0x40ad20
void PlayerAI::UpdateEveryThirtyTicks()
{
    if ((unsigned int)g_game->ticks >= lastTick + 0x1e) {
        this->RefreshUnitLists();
        lastTick = (unsigned int)g_game->ticks;
        if (RandomInt(0x1e) == 0) {
            this->ComputeBaseWeights();
        }
    }
}
// FUNCTION: 0x40ad70
void __stdcall ProbeUnitDefEnergyRate(int unused1, int unused2, int param_3)
{
    EnergyUseOf((UnitDef*)param_3);
}

// FUNCTION: 0x40b1c0
int __stdcall SumUnitRatingsInRange(int player, Vec3* pos, int range)
{
    int total = 0;
    PlayerAI* p = g_playerAI[player];
    Ref<Unit> seen[64];
    int count = g_seams.los_radar->GetSeenUnitsInRadius(player, pos, range, seen, 64);
    Ref<Unit>* units = seen;
    std::vector<Ref<Unit> > more;
    if (count > 64) {
        more.resize(count);
        g_seams.los_radar->GetSeenUnitsInRadius(player, pos, range, &more[0], count);
        units = &more[0];
    }
    for (int i = 0; i < count; i++) {
        Unit* u = units[i];
        total += (signed char)p->vec_8d[u->unitDefIndex];
    }
    return total;
}

// FUNCTION: 0x40b2c0
void __stdcall UpdatePlayerAI(int player)
{
    PlayerAI* p = g_playerAI[player];
    if (p && (unsigned int)g_game->ticks >= p->lastTick + 0x1e) {
        p->RefreshUnitLists();
        p->lastTick = (unsigned int)g_game->ticks;
        if (RandomInt(0x1e) == 0) {
            p->ComputeBaseWeights();
        }
    }
}

// FUNCTION: 0x40b320
void __stdcall CreatePlayerAI(int player)
{
    Ref<PlayerAI>& slot = g_playerAI[player];
    slot = new (kSim) PlayerAI(player);
    slot->ComputeBaseWeights();
}

// FUNCTION: 0x40b370
void __stdcall RebuildFeatureCells(int param_1)
{
    g_playerAI[param_1]->BuildFeatureCells();
}

// FUNCTION: 0x40b390
void __stdcall DestroyPlayerAI(int player)
{
    delete g_playerAI[player].get();
    g_playerAI[player]=0;
}

// FUNCTION: 0x40ba80
void __stdcall GetBasePosition(int index, Vec3* out)
{
    Vec3* entry = (Vec3*)((char*)g_playerAI[index].get() + 0x35);
    *out = *entry;
}

// FUNCTION: 0x40bab0
void __stdcall GetMirroredBasePosition(int index, int unused, MirroredBasePos* out)
{
    out->a = (g_game->baseX << 16) -
             ((MirroredBasePos*)((char*)g_playerAI[index].get() + 0x35))->a;
    out->b = 0;
    out->c = (g_game->baseX << 16) -
             ((MirroredBasePos*)((char*)g_playerAI[index].get() + 0x35))->c;
}

// FUNCTION: 0x40bb00
int __stdcall GetBuildRating(int player,unsigned short type)
{
    PlayerAI* owner=g_playerAI[player];
    Player* p=&g_game->players[player];
    if(p->energy<50.0f) return 0;
    if(p->metal<25.0f) return 0;
    if(g_seams.mission->GetGameType()==1 && (g_game->defs[type].flags1&0x20)) return 0;
    int energyCap=min(1000,bx_ftol(p->energyCapacity));
    int metalCap=min(500,bx_ftol(p->metalCapacity));
    int energy=bx_ftol(Max(0.0f,(energyCap-p->energy)*0.125f));
    int metal=bx_ftol(Max(0.0f,(metalCap-p->metal)*0.25f));
    if((p->energyIncome - p->energyUsage)<1.0f) energy+=20;
    if((p->metalIncome - p->metalUsage)<1.0f) metal+=20;
    if(p->energyIncome<50.0f) energy+=100;
    else if(p->energyIncome<200.0f) energy+=10;
    if(p->metalIncome<3.0f) metal+=100;
    else if(p->metalIncome<5.0f) metal+=20;
    int metal2=min(max(metal,0),100);
    int energy2=min(max(energy-metal2,0),100);
    int normal=max(100-metal2-energy2,0);
    if(!IsCountBelowAiLimit(player,type,owner->counts[type])) return 0;
    BuildRatingWeights* r=&owner->vec_65[type];
    return (normal*r->a+r->b*metal2+r->c*energy2)*owner->vec_ad[type].value/10000;
}

// FUNCTION: 0x40bdb0
unsigned short __stdcall ChooseBuildOption(unsigned int player, Unit* unit)
{
    unsigned short chosen = 0;
    int total = 0;
    for (int i = 0; i < unit->def->count; i++) {
        unsigned short id = unit->def->ids[i];
        int r = GetBuildRating(player, id);
        if (r > 0) {
            total += r;
            if (RandomInt(total) < r)
                chosen = id;
        }
    }
    if (chosen != 0) {
        if (strcmp(unit->def->side, g_game->defs[chosen].side) != 0)
            chosen = 0;
    }
    return chosen;
}

// FUNCTION: 0x40beb0
MovableVec3 __stdcall MoveToward(const MovableVec3* from, const MovableVec3* to,
                                     int maxLen)
{
    MovableVec3 d = *to - *from;
    int len = d.Length();
    if (maxLen >= len)
        return *to;
    d.Scale((int)(((__int64)maxLen << 16) / len));
    MovableVec3 r;
    r.x = from->x + d.x;
    r.y = from->y + d.y;
    r.z = from->z + d.z;
    return r;
}

// FUNCTION: 0x40bfe0
int __stdcall FindBuildPosition(int player, const Vec3* from, UnitDef* type, Vec3* out)
{
    PlayerAI* ai=g_playerAI[player];
    int maximum=g_game->baseX > g_game->baseY ? g_game->baseX : g_game->baseY;
    if (ai->searchRadius<maximum) ai->searchRadius+=160;
    Vec3 pos=MoveTowards(from,(const Vec3*)&ai->centre,ai->searchRadius<<16);
    Point16 cell;
    int result;
    MissionParams mission;
    g_seams.mission->GetMissionParams(&mission);
    if (type->extractsMetal!=0.0f && mission.surfaceMetal<RandomInt(255))
        result=ai->FindCellNearFeatures(type,&pos,&ai->cells,ai->searchRadius*4,&cell);
    else result=ai->FindRandomPlacementCell(type,&pos,ai->searchRadius,&cell);
    if (result) {
        CellToWorld(out,cell,*(Point16*)&type->f14a);
        ai->searchRadius=0;
    }
    return result;
}

// FUNCTION: 0x40c200
int __stdcall GetUnitCount(int param_1, unsigned int param_2)
{
    unsigned int idx = param_2 & 0xffff;
    PlayerAI* ai = g_playerAI[param_1];
    return (int)ai->counts[idx];
}

// FUNCTION: 0x40c230
int __stdcall GetBuilderCount(int param_1)
{
    void* ptr = g_playerAI[param_1].get();
    return *(int*)((char*)ptr + 0x75);
}

// FUNCTION: 0x40c250
void __stdcall DumpPlayerAI(int player, void* file)
{
    PlayerAI* ai=g_playerAI[player];
    char buffer[256];
    unsigned int hours=(unsigned int)g_game->ticks/108000;
    int remaining=(unsigned int)g_game->ticks-hours*108000;
    int minutes=remaining/1800;
    int seconds=(remaining-minutes*1800)/30;
    sprintf(buffer,"%02d:%02d:%02d",hours,minutes,seconds);
    FilePrintf(file,"gametime: '%s'\r\n",buffer);
    FilePrintf(file,"player:   '%s' num: %d\r\n",g_game->players[player].name,player);
    switch(g_game->players[player].type) {
    case 1: strcpy(buffer,"HUMAN"); break;
    case 2: strcpy(buffer,"AI"); break;
    default: strcpy(buffer,"INVALID"); break;
    }
    FilePrintf(file,"controller: %s\r\n",buffer);
    FilePrintf(file,"terrain:    '%s'\r\n",g_seams.mission->GetNameSlot(1));
    FilePrintf(file,"profile:    '%s'\r\n",g_seams.mission->GetNameSlot(7));
    const char* difficulties[]={"EASY","MEDIUM","HARD"};
    FilePrintf(file,"difficulty: '%s'\r\n",difficulties[g_game->difficulty]);
    FilePrintf(file,"================================================\r\n");
    FilePrintf(file,"<limit> - <base:baseML:baseEL> : <end result - before economy-based tweaks> - <unit name>\r\n");
    for (unsigned short i=1;i<g_game->unitDefCount;++i) {
        UnitDef* type=&g_game->defs[i];
        if (ai->values[i].value<0) FilePrintf(file,"n/a ");
        else FilePrintf(file,"%4d",ai->values[i].value);
        sprintf(buffer," - %3d : %3d : %3d = %3d - '%s\t\t:%s'\r\n",ai->vec_65[i].a,ai->vec_65[i].b,ai->vec_65[i].c,ai->vec_ad[i].value,type->unitname,type->name);
        FilePrintf(file,buffer);
    }
}

template class BlockVector<Ref<Unit> >;

// FUNCTION: 0x40c510 ??0?$vector@PAUUnit@@V?$allocator@PAUUnit@@@std@@@std@@QAE@ABV?$allocator@PAUUnit@@@1@@Z

inline void __stdcall CopyOneByte(PercentByte* dest, const PercentByte* src) { new (dest) PercentByte(*src); }
inline void __stdcall CopyDwordPair(KeyedCell* dest, const KeyedCell* src) { new (dest) KeyedCell(*src); }
namespace std {
inline void _Construct(PercentByte* dest, const PercentByte& src) { CopyOneByte(dest, &src); }
inline void _Construct(KeyedCell* dest, const KeyedCell& src) { CopyDwordPair(dest, &src); }
}

typedef BlockVector<Ref<Unit> > SimUnitPtrVector;
typedef BlockVector<KeyedCell> KeyedCellVector;
typedef BlockVector<BuildRatingWeights> BuildRatingVector;
typedef BlockVector<PercentByte> PercentByteVector;
typedef BlockVector<UnitTypeInt> UnitTypeIntVector;
typedef BlockVector<short> ShortVector;
typedef BlockVector<unsigned char> ByteVector;

typedef BlockVector<SimUnitPtrVector> UnitPtrVectorVector;
typedef UnitPtrVectorVector& (UnitPtrVectorVector::*UnitPtrVectorVectorAssignFn)(const UnitPtrVectorVector&);
// FUNCTION: 0x40c530 ??1?$vector@PAUUnit@@V?$allocator@PAUUnit@@@std@@@std@@QAE@XZ
UnitPtrVectorVectorAssignFn g_assign_0040c530 = &UnitPtrVectorVector::operator=;

typedef SimUnitPtrVector::size_type (SimUnitPtrVector::*UnitPtrVectorSizeFn)() const;
// FUNCTION: 0x40c560 ?size@?$vector@PAUUnit@@V?$allocator@PAUUnit@@@std@@@std@@QBEIXZ
UnitPtrVectorSizeFn g_size_0040c560 = &SimUnitPtrVector::Size;

typedef BlockVector<KeyedCellVector> KeyedCellVectorVector;
typedef KeyedCellVectorVector& (KeyedCellVectorVector::*KeyedCellVectorVectorAssignFn)(const KeyedCellVectorVector&);
// FUNCTION: 0x40c580 ??1?$vector@UKeyedCell@@V?$allocator@UKeyedCell@@@std@@@std@@QAE@XZ
KeyedCellVectorVectorAssignFn g_assign_0040c580 = &KeyedCellVectorVector::operator=;

typedef KeyedCellVector::size_type (KeyedCellVector::*KeyedCellVectorSizeFn)() const;
// FUNCTION: 0x40c5b0 ?size@?$vector@UKeyedCell@@V?$allocator@UKeyedCell@@@std@@@std@@QBEIXZ
KeyedCellVectorSizeFn g_size_0040c5b0 = &KeyedCellVector::Size;

typedef BlockVector<BuildRatingVector> BuildRatingVectorVector;
typedef BuildRatingVectorVector& (BuildRatingVectorVector::*BuildRatingVectorVectorAssignFn)(const BuildRatingVectorVector&);
// FUNCTION: 0x40c5d0 ??1?$vector@UBuildRatingWeights@@V?$allocator@UBuildRatingWeights@@@std@@@std@@QAE@XZ
BuildRatingVectorVectorAssignFn g_assign_0040c5d0 = &BuildRatingVectorVector::operator=;

typedef void (PercentByteVector::*PercentByteVectorResizeFn)(unsigned int, const PercentByte&);
// FUNCTION: 0x40c600 ?resize@?$vector@UPercentByte@@V?$allocator@UPercentByte@@@std@@@std@@QAEXIABUPercentByte@@@Z
PercentByteVectorResizeFn g_resize_0040c600 = &PercentByteVector::Resize;

typedef void (UnitTypeIntVector::*UnitTypeIntVectorResizeFn)(unsigned int, const UnitTypeInt&);
// FUNCTION: 0x40c7f0 ?resize@?$vector@UUnitTypeInt@@V?$allocator@UUnitTypeInt@@@std@@@std@@QAEXIABUUnitTypeInt@@@Z
UnitTypeIntVectorResizeFn g_resize_0040c7f0 = &UnitTypeIntVector::Resize;

typedef SimUnitPtrVector::iterator (SimUnitPtrVector::*UnitPtrVectorEraseFn)(
    SimUnitPtrVector::iterator, SimUnitPtrVector::iterator);
// FUNCTION: 0x40c9f0 ?erase@?$vector@PAUUnit@@V?$allocator@PAUUnit@@@std@@@std@@QAEPAPAUUnit@@PAPAU3@0@Z
UnitPtrVectorEraseFn g_erase_0040c9f0 = &SimUnitPtrVector::Erase;

typedef KeyedCellVector::size_type (KeyedCellVector::*KeyedCellVectorCapacityFn)() const;
// FUNCTION: 0x40ca30 ?capacity@?$vector@UKeyedCell@@V?$allocator@UKeyedCell@@@std@@@std@@QBEIXZ
KeyedCellVectorCapacityFn g_capacity_0040ca30 = &KeyedCellVector::Capacity;

typedef KeyedCellVector::iterator (KeyedCellVector::*KeyedCellVectorInsertFn)(KeyedCellVector::iterator, const KeyedCell&);
// FUNCTION: 0x40ca50 ?insert@?$vector@UKeyedCell@@V?$allocator@UKeyedCell@@@std@@@std@@QAEPAUKeyedCell@@PAU3@ABU3@@Z
KeyedCellVectorInsertFn g_insert_0040ca50 = &KeyedCellVector::Insert;

typedef BuildRatingVector::size_type (BuildRatingVector::*BuildRatingVectorSizeFn)() const;
// FUNCTION: 0x40cc80 ?size@?$vector@UBuildRatingWeights@@V?$allocator@UBuildRatingWeights@@@std@@@std@@QBEIXZ
BuildRatingVectorSizeFn g_size_0040cc80 = &BuildRatingVector::Size;

typedef void (BuildRatingVector::*BuildRatingVectorInsertFn)(BuildRatingVector::iterator, unsigned int, const BuildRatingWeights&);

void __stdcall ReserveBuildRatingVector(BuildRatingVector* v, int extra)
{
    v->Reserve(extra + v->Size());
}

// FUNCTION: 0x40cca0 ?insert@?$vector@UBuildRatingWeights@@V?$allocator@UBuildRatingWeights@@@std@@@std@@QAEXPAUBuildRatingWeights@@IABU3@@Z
BuildRatingVectorInsertFn g_insert_0040cca0 = &BuildRatingVector::Insert;

typedef BuildRatingVector::iterator (BuildRatingVector::*BuildRatingVectorEraseFn)(
    BuildRatingVector::iterator, BuildRatingVector::iterator);
// FUNCTION: 0x40cfb0 ?erase@?$vector@UBuildRatingWeights@@V?$allocator@UBuildRatingWeights@@@std@@@std@@QAEPAUBuildRatingWeights@@PAU3@0@Z
BuildRatingVectorEraseFn g_erase_0040cfb0 = &BuildRatingVector::Erase;

typedef ShortVector::size_type (ShortVector::*ShortVectorSizeFn)() const;
// FUNCTION: 0x40d000 ?size@?$vector@FV?$allocator@F@std@@@std@@QBEIXZ
ShortVectorSizeFn g_size_0040d000 = &ShortVector::Size;

typedef void (ShortVector::*ShortVectorInsertFn)(
    ShortVector::iterator, ShortVector::size_type, const short&);
// FUNCTION: 0x40d020 ?insert@?$vector@FV?$allocator@F@std@@@std@@QAEXPAFIABF@Z
ShortVectorInsertFn g_insert_0040d020 = &ShortVector::Insert;

typedef ShortVector::iterator (ShortVector::*ShortVectorEraseFn)(
    ShortVector::iterator, ShortVector::iterator);
// FUNCTION: 0x40d240 ?erase@?$vector@FV?$allocator@F@std@@@std@@QAEPAFPAF0@Z
ShortVectorEraseFn g_erase_0040d240 = &ShortVector::Erase;

// FUNCTION: 0x40d290 ?insert@?$vector@EV?$allocator@E@std@@@std@@QAEXPAEIABE@Z
void (BlockVector<unsigned char>::*g_insert_0040d290)(unsigned char*, unsigned int,
                                                      const unsigned char&) = &BlockVector<unsigned char>::Insert;

typedef ByteVector::iterator (ByteVector::*ByteVectorEraseFn)(
    ByteVector::iterator, ByteVector::iterator);
// FUNCTION: 0x40d470 ?erase@?$vector@EV?$allocator@E@std@@@std@@QAEPAEPAE0@Z
ByteVectorEraseFn g_erase_0040d470 = &ByteVector::Erase;

typedef UnitTypeIntVector::size_type (UnitTypeIntVector::*UnitTypeIntVectorSizeFn)() const;
// FUNCTION: 0x40d4c0 ?size@?$vector@UUnitTypeInt@@V?$allocator@UUnitTypeInt@@@std@@@std@@QBEIXZ
UnitTypeIntVectorSizeFn g_size_0040d4c0 = &UnitTypeIntVector::Size;
