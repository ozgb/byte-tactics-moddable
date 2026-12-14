#ifndef WASM_PRESENTATION_GLUE_H
#define WASM_PRESENTATION_GLUE_H

#include <wasmtime.h>
#include "../harness/presentation_host.h"

PhFeed* PresentationModuleFeedOpen(const char* file, const PhHeader* header, const char** error);
int __stdcall PresentationGlueOutOfFuel(unsigned* budget);
int __stdcall PresentationGlueReadingFuel(void);
void __stdcall PresentationGlueOneLine(char* text);
int __stdcall PresentationGlueTakeImport(const char* module, const char* name, wasmtime_val_raw_t* a, const char** error);

#endif
