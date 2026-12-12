#include <string.h>
#include "../state/block.h"
#include "../state/load_data.h"
#include <stdlib.h>

#include "cob_script.h"
#include "cob_types.h"
#include "../units/unit_def.h"
#include "../../interfaces/seams.h"
#include "../util/engine_services.h"
#include "../game/weapons_events.h"

struct QueryChannelView {
    char unknown_0[0x24];
    int count;
    char unknown_28[0x3c - 0x28];
    int unknown_3c;
    int values[5];
    char unknown_54[0xa4 - 0x54];
};

struct SavedScript {
    int checksum;
    Channel channels[8];
    int activeCount;
};

#include "../files/files_api.h"

#include "../graphics/display.h"
#include "../graphics/object_pool.h"
#include "../util/math.h"

#ifndef BT_REPLAY_INJECT_TURN_SCALE
#define BT_REPLAY_INJECT_TURN_SCALE 1
#endif

// FUNCTION: 0x4b0610
CobScript::CobScript()
{
    table = 0;
    pieces = 0;
    statics = 0;
    for (int i = 0; i < 8; i++) {
        channels[i].state = 0;
    }
    activeCount = 0;
    scale = SIM_TICKS_PER_SECOND;
}

// FUNCTION: 0x4b0650
void CobScript::AttachUnit(unsigned short, int, int)
{
}

// FUNCTION: 0x4b0660
void CobScript::DropUnit(unsigned short)
{
}

// FUNCTION: 0x4b0670
void CobScript::SetUnitValue(int, int)
{
}

// FUNCTION: 0x4b0680
int CobScript::GetUnitValue(int, int, int, int, int)
{
    return 0;
}

// FUNCTION: 0x4b0690
int CobScript::IsCarryingUnit(int)
{
    return 0;
}

// FUNCTION: 0x4b06a0
int CobScript::GetTransporterId()
{
    return 0;
}

// FUNCTION: 0x4b06b0 ??_GCobScript@@UAEPAXI@Z
// FUNCTION: 0x4b06f0
CobScript::~CobScript()
{
    if (pieces) {
        GameFreeThunk(pieces.get());
    }
    if (statics) {
        GameFreeThunk((int*)statics);
    }
}

// FUNCTION: 0x4b0720
void CobScript::SetCob(UnitDef* type)
{
    ScriptTable* data = (ScriptTable*)LoadNative((unsigned)type->data);
    table = data;
    if (data != 0) {
        checksum = CobChecksumOf((int)data);
        pieces = (Piece*)SimRealloc(pieces, data->pieceCount * 0x4c);
        statics = (int*)SimRealloc(statics, data->staticCount * 4);
        memset(pieces, 0, data->pieceCount * 0x4c);
    }
}

// FUNCTION: 0x4b07a0
ScriptTable* CobScript::GetCob()
{
    return table;
}

// FUNCTION: 0x4b07b0
int CobScript::FUN_004b07b0(int, int)
{
    return 0;
}

// FUNCTION: 0x4b07c0
int CobScript::FindScript(const char* name)
{
    for (int i = 0; i < table->count; i++) {
        if (strcmp(name, table->names[i]) == 0) {
            return i;
        }
    }
    return -1;
}

// FUNCTION: 0x4b0830
int CobScript::StartThreadByName(const char* name)
{
    if (table == 0) {
        return -1;
    }
    return StartThread(FindScript(name));
}

// FUNCTION: 0x4b08c0
int CobScript::StartThread(int id)
{
    if (id < 0 || id >= table->count)
        return -1;
    for (int i = 0; i < 8; i++) {
        if (channels[i].state == 0) {
            channels[i].state = 0x1000000;
            channels[i].pc = table->entries[id];
            channels[i].sp = -1;
            channels[i].callback = 0;
            channels[i].signal = 1;
            activeCount++;
            return i;
        }
    }
    return -1;
}

// FUNCTION: 0x4b0940
int CobScript::StartScript(const char* name, Callback* callback, int update)
{
    int i = StartThread(FindScript(name));
    if (i < 0)
        return 0;
    channels[i].callback = callback;
    if (update) {
        if (activeCount) {
            for (int j = 0; j < 8; j++)
                RunThread(j, 0);
        }
        AnimatePieces(0);
    }
    return 1;
}

// FUNCTION: 0x4b0a10
int CobScript::StartScriptByIndex(int id, Callback* callback, int update)
{
    int i = StartThread(id);
    if (i < 0)
        return 0;
    channels[i].callback = callback;
    if (update) {
        if (activeCount) {
            for (int j = 0; j < 8; j++)
                RunThread(j, 0);
        }
        AnimatePieces(0);
    }
    return 1;
}

// FUNCTION: 0x4b0a70
int CobScript::StartScriptWithArgs(char* name, Callback* callback, int update, int count, int a, int b, int c, int d)
{
    return StartScriptWithArgsByIndex(FindScript(name), callback, update, count, a, b, c, d);
}

// FUNCTION: 0x4b0b00
int CobScript::StartScriptWithArgsByIndex(int index, Callback* callback, int update,
                                           int count, int a, int b, int c, int d)
{
    int i = StartThread(index);
    if (i < 0) {
        if (callback)
            WeaponsPublishAimDone(SCHED_SCRIPTS, callback, 0);
        return 0;
    }
    Channel* ch = &channels[i];
    ch->callback = callback;
    ch->stack[++ch->sp] = a;
    ch->stack[++ch->sp] = b;
    ch->stack[++ch->sp] = c;
    ch->stack[++ch->sp] = d;
    channels[i].sp = count - 1;
    if (update) {
        if (activeCount) {
            for (int j = 0; j < 8; j++)
                RunThread(j, 0);
        }
        AnimatePieces(0);
    }
    return 1;
}

// FUNCTION: 0x4b0bc0
int CobScript::QueryScript(const char* name, int* arg0, int* arg1, int* arg2, int* arg3)
{
    return QueryScriptByIndex(FindScript(name), arg0, arg1, arg2, arg3);
}

// FUNCTION: 0x4b0c40
int CobScript::QueryScriptByIndex(int index, int* arg0, int* arg1, int* arg2, int* arg3)
{
    int i = this->StartThread(index);
    if (i < 0)
        return 0;
    QueryChannelView* c = (QueryChannelView*)((char*)this + i * 0xa4);
    c->unknown_3c = 0;
    int& cnt = c->count;
    c->values[++cnt] = arg0 ? *arg0 : 0;
    c->values[++cnt] = arg1 ? *arg1 : 0;
    c->values[++cnt] = arg2 ? *arg2 : 0;
    c->values[++cnt] = arg3 ? *arg3 : 0;
    c->count = 3;
    this->RunThread(i, 0);
    if (arg0) *arg0 = c->values[0];
    if (arg1) *arg1 = c->values[1];
    if (arg2) *arg2 = c->values[2];
    if (arg3) *arg3 = c->values[3];
    return 1;
}

// FUNCTION: 0x4b0d20
void CobScript::RemoveCallback(Callback* callback)
{
    if (activeCount != 0) {
        for (int i = 0; i < 8; i++) {
            if ((channels[i].state & 0xff000000) != 0 && channels[i].callback == callback) {
                channels[i].callback = 0;
            }
        }
    }
}

// FUNCTION: 0x4b0d60
void CobScript::RunScripts(int elapsed)
{
    if (activeCount) {
        for (int j = 0; j < 8; j++)
            RunThread(j, elapsed);
    }
    AnimatePieces(elapsed);
}

// FUNCTION: 0x4b0da0
void CobScript::RunThread(unsigned int channel, int elapsed)
{
    Channel *c = &channels[channel];
    if ((c->state & 0xff000000) == 0)
        return;
    if ((c->state & 0xff000000) == 0x2000000)
    {
        switch (c->state & 0xf00000)
        {
        case 0x100000:
            if (pieces[c->piece].turnSpeed[c->axis] == 0)
                c->state = 0x1000000;
            break;
        case 0x200000:
            if (pieces[c->piece].moveSpeed[c->axis] == 0)
                c->state = 0x1000000;
            break;
        case 0x400000:
            c->delay -= elapsed;
            if (c->delay <= 0)
                c->state = 0x1000000;
            break;
        }
    }
    if ((c->state & 0xff000000) == 0x1000000)
    {
        int running = 1;
        int value;
        int arguments[4];
        do
        {
            Piece *p;
            unsigned int opcode = table->code[c->pc];
            switch (opcode & 0x100ff000)
            {
            case 0x10001000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                pieces[piece].move[axis] = c->Pop();
                pieces[piece].moveSpeed[axis] = c->Pop() / scale;
                p = pieces;
                if (p[piece].move[axis] < GetPieceTranslation(piece, axis))
                    p[piece].moveSpeed[axis] = -p[piece].moveSpeed[axis];
                pieces[piece].active = 1;
                changed = 1;
                c->pc += 3;
                break;
            }
            case 0x10002000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                pieces[piece].turn[axis] = c->Pop() & 0xffff;
                pieces[piece].acceleration[axis] = 0;
                pieces[piece].turnSpeed[axis] = c->Pop() / scale;
                p = pieces;
                int delta = p[piece].turn[axis] - GetPieceRotation(piece, axis);
                if (delta == 0)
                    p[piece].turnSpeed[axis] = 0;
                else if ((abs(delta) > 0x8000) ^ (delta < 0))
                    p[piece].turnSpeed[axis] = -p[piece].turnSpeed[axis];
                pieces[piece].active = 1;
                changed = 1;
                c->pc += 3;
                break;
            }
            case 0x10003000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                pieces[piece].turn[axis] = -1;
                pieces[piece].spin[axis] = c->Pop() / scale;
                pieces[piece].acceleration[axis] = c->Pop() / scale;
                if (pieces[piece].acceleration[axis] == 0)
                    pieces[piece].turnSpeed[axis] = pieces[piece].spin[axis];
                pieces[piece].active = 1;
                changed = 1;
                c->pc += 3;
                break;
            }
            case 0x10004000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                pieces[piece].spin[axis] = 0;
                pieces[piece].acceleration[axis] = -(c->Pop() / scale);
                if (pieces[piece].acceleration[axis] == 0)
                    pieces[piece].turnSpeed[axis] = 0;
                c->pc += 3;
                break;
            }
            case 0x10005000: {
                SetPieceVisible(table->code[c->pc + 1], 1);
                c->pc += 2;
                break;
            }
            case 0x10006000: {
                SetPieceVisible(table->code[c->pc + 1], 0);
                c->pc += 2;
                break;
            }
            case 0x10007000: {
                SetPieceCached(table->code[c->pc + 1], 1);
                c->pc += 2;
                break;
            }
            case 0x10008000: {
                SetPieceCached(table->code[c->pc + 1], 0);
                c->pc += 2;
                break;
            }
            case 0x10009000: {
                int a = c->Pop();
                int b = c->Pop();
                ExplodeLegacy(table->code[c->pc + 1], b, a);
                c->pc += 2;
                break;
            }
            case 0x1000a000: {
                PlaySoundNoop(table->code[c->pc + 1]);
                c->pc += 2;
                break;
            }
            case 0x1000b000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                pieces[piece].move[axis] = c->Pop();
                pieces[piece].moveSpeed[axis] = 0;
                SetPieceTranslation(piece, axis, pieces[piece].move[axis]);
                c->pc += 3;
                break;
            }
            case 0x1000c000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                pieces[piece].turn[axis] = c->Pop() & 0xffff;
                pieces[piece].acceleration[axis] = 0;
                pieces[piece].turnSpeed[axis] = 0;
                SetPieceRotation(piece, axis, pieces[piece].turn[axis]);
                c->pc += 3;
                break;
            }
            case 0x1000d000: {
                SetPieceShaded(table->code[c->pc + 1], 1);
                c->pc += 2;
                break;
            }
            case 0x1000e000: {
                SetPieceShaded(table->code[c->pc + 1], 0);
                c->pc += 2;
                break;
            }
            case 0x1000f000: {
                int a = c->Pop();
                EmitSfx(table->code[c->pc + 1], a);
                c->pc += 2;
                break;
            }
            case 0x10011000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                c->state = 0x2100000;
                c->axis = axis;
                c->piece = piece;
                c->pc += 3;
                running = 0;
                break;
            }
            case 0x10012000: {
                int piece = table->code[c->pc + 1];
                int axis = table->code[c->pc + 2];
                c->state = 0x2200000;
                c->axis = axis;
                c->piece = piece;
                running = 0;
                c->pc += 3;
                break;
            }
            case 0x10013000: {
                c->state = 0x2400000;
                running = 0;
                c->delay = scale * c->Pop() / 1000;
                c->pc++;
                break;
            }
            case 0x10021000: {
                switch (opcode & 7)
                {
                case 1:
                    value = table->code[c->pc + 1];
                    break;
                case 2:
                    value = c->stack[table->code[c->pc + 1]];
                    break;
                case 4:
                    value = statics[table->code[c->pc + 1]];
                    break;
                }
                c->Push(value);
                c->pc += 2;
                break;
            }
            case 0x10022000: {
                c->sp++;
                c->pc++;
                break;
            }
            case 0x10023000: {
                switch (opcode & 7)
                {
                case 2: {
                    int a = c->Pop();
                    c->stack[table->code[c->pc + 1]] = a;
                    break;
                }
                case 4: {
                    int a = c->Pop();
                    statics[table->code[c->pc + 1]] = a;
                    break;
                }
                }
                c->pc += 2;
                break;
            }
            case 0x10024000: {
                c->sp--;
                c->pc++;
                break;
            }
            case 0x10031000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b + a);
                c->pc++;
                break;
            }
            case 0x10032000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b - a);
                c->pc++;
                break;
            }
            case 0x10033000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b * a);
                c->pc++;
                break;
            }
            case 0x10034000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b / a);
                c->pc++;
                break;
            }
            case 0x10035000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b & a);
                c->pc++;
                break;
            }
            case 0x10036000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b | a);
                c->pc++;
                break;
            }
            case 0x10037000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b ^ a);
                c->pc++;
                break;
            }
            case 0x10038000: {
                int a = c->Pop();
                c->Push(~a);
                c->pc++;
                break;
            }
            case 0x10041000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(RandomInt(a - b + 1) + b);
                c->pc++;
                break;
            }
            case 0x10042000: {
                int a = c->Pop();
                c->Push(GetUnitValue(a, 0, 0, 0, 0));
                c->pc++;
                break;
            }
            case 0x10043000: {
                int a = c->Pop();
                int b = c->Pop();
                int d = c->Pop();
                int e = c->Pop();
                int f = c->Pop();
                c->Push(GetUnitValue(f, e, d, b, a));
                c->pc++;
                break;
            }
            case 0x10044000: {
                int a = c->Pop();
                c->Push(IsCarryingUnit(a));
                c->pc++;
                break;
            }
            case 0x10045000: {
                c->Push(GetTransporterId());
                c->pc++;
                break;
            }
            case 0x10051000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b < a);
                c->pc++;
                break;
            }
            case 0x10052000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b <= a);
                c->pc++;
                break;
            }
            case 0x10053000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b > a);
                c->pc++;
                break;
            }
            case 0x10054000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b >= a);
                c->pc++;
                break;
            }
            case 0x10055000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b == a);
                c->pc++;
                break;
            }
            case 0x10056000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b != a);
                c->pc++;
                break;
            }
            case 0x10057000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b && a);
                c->pc++;
                break;
            }
            case 0x10058000: {
                int a = c->Pop();
                int b = c->Pop();
                c->Push(b || a);
                c->pc++;
                break;
            }
            case 0x10059000: {
                c->XorOp();
                c->pc++;
                break;
            }
            case 0x1005a000: {
                int a = c->Pop();
                c->Push(!a);
                c->pc++;
                break;
            }
            case 0x10061000: {
                int count = table->code[c->pc + 2];
                int child = this->StartThread(table->code[c->pc + 1]);
                if (child >= 0)
                {
                    if (count > 0)
                    {
                        int *dest = &channels[child].stack[count];
                        int i = count;
                        do
                        {
                            --dest;
                            int a = c->Pop();
                            i--;
                            *dest = a;
                        } while (i);
                    }
                    channels[child].signal = c->signal;
                }
                c->pc += 3;
                break;
            }
            case 0x10062000: {
                int count = table->code[c->pc + 2];
                int child = this->StartThread(table->code[c->pc + 1]);
                if (child >= 0)
                {
                    if (count > 0)
                    {
                        int *dest = &channels[child].stack[count];
                        int i = count;
                        do
                        {
                            --dest;
                            int a = c->Pop();
                            i--;
                            *dest = a;
                        } while (i);
                    }
                    channels[child].signal = c->signal;
                }
                c->waiting = child;
                c->state = 0x2800000;
                c->pc += 3;
                running = 0;
                break;
            }
            case 0x10063000: {
                int count = table->code[c->pc + 2];
                for (int i = count - 1; i >= 0; i--)
                    arguments[i] = c->Pop();
                c->pc += 3;
                break;
            }
            case 0x10064000: {
                c->pc = table->code[c->pc + 1];
                break;
            }
            case 0x10065000: {
                if (c->callback)
                    WeaponsPublishAimDone(SCHED_SCRIPTS, c->callback.get(), c->Pop());
                c->state = 0;
                activeCount--;
                Wake(channel);
                running = 0;
                break;
            }
            case 0x10066000: {
                int a = c->Pop();
                if (a == 0)
                    c->pc = table->code[c->pc + 1];
                else
                    c->pc += 2;
                break;
            }
            case 0x10067000: {
                int mask = c->Pop();
                for (int i = 0; i < 8; i++)
                {
                    if (channels[i].state && (mask & channels[i].signal))
                    {
                        channels[i].state = 0;
                        activeCount--;
                        Wake(i);
                        if (i == channel)
                            running = 0;
                    }
                }
                c->pc++;
                break;
            }
            case 0x10068000: {
                c->signal = c->Pop();
                c->pc++;
                break;
            }
            case 0x10071000: {
                int a = c->Pop();
                this->ExplodePiece(table->code[c->pc + 1], a);
                c->pc += 2;
                break;
            }
            case 0x10082000: {
                int a = c->Pop();
                int b = c->Pop();
                SetUnitValue(b, a);
                c->pc++;
                break;
            }
            case 0x10083000: {
                int a = c->Pop();
                int b = c->Pop();
                int d = c->Pop();
                AttachUnit(d, b, a);
                c->pc++;
                break;
            }
            case 0x10084000: {
                DropUnit(c->Pop());
                c->pc++;
                break;
            }
            default:
                c->state = 0;
                running = 0;
                activeCount--;
                break;
            }
        } while (running);
    }
}

// FUNCTION: 0x4b1c00
void CobScript::AnimatePieces(int elapsed)
{
    if (elapsed == 0)
        return;
    if (changed == 0)
        return;
    changed = 0;
    for (int i = 0; i < table->pieceCount; i++) {
        if (pieces[i].active != 0) {
            pieces[i].active = 0;
            for (int j = 0; j <= 2; j++) {
                if (pieces[i].e[1][j] != 0) {
                    int v = GetPieceTranslation(i, j);
                    v += elapsed * pieces[i].e[1][j];
                    if (pieces[i].e[1][j] > 0) {
                        if (v >= pieces[i].e[0][j]) {
                            v = pieces[i].e[0][j];
                            pieces[i].e[1][j] = 0;
                        } else
                            pieces[i].active = 1;
                    } else {
                        if (v <= pieces[i].e[0][j]) {
                            v = pieces[i].e[0][j];
                            pieces[i].e[1][j] = 0;
                        } else
                            pieces[i].active = 1;
                    }
                    SetPieceTranslation(i, j, v);
                }
                if (pieces[i].e[5][j] != 0) {
                    pieces[i].e[3][j] += pieces[i].e[5][j];
                    if (pieces[i].e[5][j] > 0) {
                        if (pieces[i].e[3][j] >= pieces[i].e[4][j]) {
                            pieces[i].e[3][j] = pieces[i].e[4][j];
                            pieces[i].e[5][j] = 0;
                        }
                    } else {
                        if (pieces[i].e[3][j] <= pieces[i].e[4][j]) {
                            pieces[i].e[3][j] = pieces[i].e[4][j];
                            pieces[i].e[5][j] = 0;
                        }
                    }
                }
                if (pieces[i].e[3][j] != 0) {
                    int r = GetPieceRotation(i, j);
                    int cur = r;
                    int step = elapsed * pieces[i].e[3][j] * BT_REPLAY_INJECT_TURN_SCALE;
                    r += step;
                    int want = pieces[i].e[2][j];
                    if (want != -1) {
                        if (pieces[i].e[3][j] > 0) {
                            if ((want - cur + 0x10000) % 0x10000 <= step) {
                                r = want;
                                pieces[i].e[3][j] = 0;
                            } else
                                pieces[i].active = 1;
                        } else {
                            if ((cur - want + 0x10000) % 0x10000 <= -step) {
                                r = want;
                                pieces[i].e[3][j] = 0;
                            } else
                                pieces[i].active = 1;
                        }
                    } else
                        pieces[i].active = 1;
                    SetPieceRotation(i, j, r & 0xffff);
                }
            }
            if (pieces[i].active != 0)
                changed = 1;
        }
    }
}

// FUNCTION: 0x4b1e50
int CobScript::IsPieceVisible(int)
{
    return 0;
}

// FUNCTION: 0x4b1e60
int CobScript::IsPieceCached(int)
{
    return 0;
}

// FUNCTION: 0x4b1e70
int CobScript::IsPieceShaded(int)
{
    return 0;
}

// FUNCTION: 0x4b1e80
void CobScript::ExplodeLegacy(int, int, int)
{
}

// FUNCTION: 0x4b1e90
void CobScript::PlaySoundNoop(int)
{
}

// FUNCTION: 0x4b1ea0
void CobScript::EmitSfx(int, int)
{
}

// FUNCTION: 0x4b1ec0
void CobScript::SaveScriptState(HapiBank* file)
{
    ScriptTable* script = (ScriptTable*)LoadNativeIfLoadData((unsigned)table);
    file->SeekBox(0);

    SavedScript big;
    big.checksum = checksum;
    for (int n = 0; n < 8; n++) {
        big.channels[n] = channels[n];
        big.channels[n].callback = 0;
    }
    big.activeCount = activeCount;
    file->WriteBox(&big, 0x528);
    file->WriteBox(statics, script->staticCount * 4);

    for (int i = 0; i < script->pieceCount; i++) {
        SavedPiece rec;
        rec.visible = IsPieceVisible(i);
        rec.cached = IsPieceCached(i);
        rec.shaded = IsPieceShaded(i);
        for (int j = 0; j <= 2; j++) {
            rec.move[j] = pieces[i].move[j];
            rec.moveSpeed[j] = pieces[i].moveSpeed[j];
            rec.turn[j] = pieces[i].turn[j];
            rec.turnSpeed[j] = pieces[i].turnSpeed[j];
            rec.spin[j] = pieces[i].spin[j];
            rec.acceleration[j] = pieces[i].acceleration[j];
            rec.translation[j] = GetPieceTranslation(i, j);
            rec.rotation[j] = GetPieceRotation(i, j);
        }
        file->WriteBox(&rec, 0x6c);
    }
}

static int ReadBoxInto(HapiBank* file, int* dst, int size)
{
    char chunk[256];
    int done = 0;
    while (done < size) {
        int want = size - done < (int)sizeof chunk ? size - done : (int)sizeof chunk;
        int got = file->ReadBox(chunk, want);
        memcpy((char*)dst + done, chunk, got);
        done += got;
        if (got != want)
            break;
    }
    return done;
}

// FUNCTION: 0x4b2040
int CobScript::LoadScriptState(HapiBank* file)
{
    ScriptTable* script = (ScriptTable*)LoadNativeIfLoadData((unsigned)table);
    int size = script->staticCount * 4;
    int bytes = script->pieceCount * 0x6c;
    if (file->GetBoxSize() != bytes + 0x528 + size) {
        return 0;
    }
    file->SeekBox(0);
    SavedScript big;
    if (file->ReadBox(&big, 0x528) != 0x528) {
        return 0;
    }
    if (checksum != big.checksum) {
        return 0;
    }
    for (int n = 0; n < 8; n++) {
        channels[n] = big.channels[n];
        channels[n].callback = 0;
    }
    activeCount = big.activeCount;
    if (ReadBoxInto(file, statics, size) != size) {
        return 0;
    }
    SavedPiece* buffer = (SavedPiece*)SimAllocTagged("Piece States", bytes);
    if (file->ReadBox(buffer, bytes) != bytes) {
        return 0;
    }
    for (int i = 0; i < script->pieceCount; i++) {
        pieces[i].active = 1;
        SetPieceVisible(i, buffer[i].visible);
        SetPieceCached(i, buffer[i].cached);
        SetPieceShaded(i, buffer[i].shaded);
        for (int j = 0; j <= 2; j++) {
            pieces[i].move[j] = buffer[i].move[j];
            pieces[i].moveSpeed[j] = buffer[i].moveSpeed[j];
            pieces[i].turn[j] = buffer[i].turn[j];
            pieces[i].turnSpeed[j] = buffer[i].turnSpeed[j];
            pieces[i].spin[j] = buffer[i].spin[j];
            pieces[i].acceleration[j] = buffer[i].acceleration[j];
            SetPieceTranslation(i, j, buffer[i].translation[j]);
            SetPieceRotation(i, j, buffer[i].rotation[j]);
        }
    }
    changed = 1;
    GameFreeThunk(buffer);
    return 1;
}
