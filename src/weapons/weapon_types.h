#ifndef WEAPON_TYPES_H
#define WEAPON_TYPES_H

class TdfRecord;

struct SoundIndexList {
    int count;
    char names[0x100][0x20];
    char files[0x100][0x20];
};

void __stdcall LoadWeaponTypes();
void __stdcall LoadWeaponType(TdfRecord* parser, SoundIndexList* sounds);
void __stdcall FreeWeaponTypes();

#endif
