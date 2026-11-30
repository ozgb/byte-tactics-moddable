#include <stddef.h>

#include "../../interfaces/seams.h"
#include <string.h>

#include "../../interfaces/ai.h"
#include "../../interfaces/weapons.h"
#include "../util/engine_services.h"
#include "ai_world.h"

void AiInbox(const void* event, unsigned int size)
{
    const AiEventHeader* e = static_cast<const AiEventHeader*>(event);
    int outcome = g_seams.ai->Apply(e, size);
    if (e->kind == AI_RELOAD_PROFILES && outcome != 0)
        g_seams.ai->LoadProfiles();
    HarnessAiEvent(e, size, outcome);
}

void AiOnWeaponsAttacked(const void* event, unsigned int size)
{
    if (size < sizeof(WeaponsAttacked))
        return;
    const WeaponsAttacked* effect = static_cast<const WeaponsAttacked*>(event);
    AiReactToAttack e;
    memset(&e, 0, sizeof(e));
    e.h.kind = AI_REACT_TO_ATTACK;
    e.h.unit = effect->h.unit;
    e.attacker = effect->attacker;
    e.damage = effect->amount;
    AiInbox(&e, sizeof(e));
}
