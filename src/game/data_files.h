#ifndef DATA_FILES_H
#define DATA_FILES_H
struct Font;
struct GafFrame;

void __stdcall CheckGpfVersion();
Font* __stdcall LoadFontByName(const char* name);
void* __stdcall LoadPaletteByName(char* name);
void __stdcall FindGafSequence(int gaf, char* name);
void __stdcall LoadGameResources();
void __stdcall FreeAnimFiles();
void __stdcall AddAnimplayPointer(void* item);
void __stdcall LoadGameFonts();
void __stdcall FreeGameFonts();
void __stdcall LoadTextureGafs();
void __stdcall FreeTextureGafs();
void __cdecl BindOwnModelTextures(void* model);

#include "../util/engine_services.h"
GafFrame* __stdcall LoadRadarPic(const char* path, int* outX, int* outY);
int __stdcall LoadDefaultPalette();

#endif
