#include "../state/block.h"
#include "../units/unit.h"
#include "unit_script.h"
#include "../units/unit_def.h"
#include "../state/load_data.h"
#include "../util/engine_services.h"

int __stdcall LoadUnitScript(UnitDef* type, const char* name)
{
    if (type->data != nullptr && !LoadDataIsOwn((unsigned)type->data))
        FreeCobScript((CobScriptHeader*)LoadNative((unsigned)type->data));
    CobScriptHeader* script = LoadCobScript((char*)name);
    type->data = (void*)LoadAddress(script);
    return script != nullptr;
}

void NewUnitScript(Unit* self)
{
    self->script = new (kSim) UnitScript;
}

// FUNCTION: 0x485e30 ??_GUnitScript@@UAEPAXI@Z
UnitScript* EmitUnitScriptDeletingDtor() { return new UnitScript; }
