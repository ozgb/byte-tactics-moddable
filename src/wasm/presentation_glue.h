#ifndef WASM_PRESENTATION_GLUE_H
#define WASM_PRESENTATION_GLUE_H

#include "../harness/presentation_host.h"

PhFeed* PresentationModuleFeedOpen(const char* file, const PhHeader* header, const char** error);
int __stdcall PresentationGlueOutOfFuel(unsigned* budget);
void __stdcall PresentationGlueWriteRefusal(int outOfFuel);

#endif
