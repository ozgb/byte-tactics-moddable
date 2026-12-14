#ifndef TESTS_REPLAY_WASM_H
#define TESTS_REPLAY_WASM_H

void ReplayWasmSelect(const char* wasmPath, const char* subsystem = nullptr);
const char* ReplayWasmRefusal(const char* text);
void ReplayWasmSetTrapHook(void (*hook)(const char* errorClass, const char* text));
bool ReplayWasmActive();
bool ReplayWasmExports(const char* subsystem, const char* slot);
const char* ReplayWasmSubsystem();
void ReplayWasmReload();
void ReplayWasmUseSeam();
void ReplayWasmReloadPair(const char* directory, const char* first, const char* second);
void ReplayWasmNoBudgets();
unsigned char* ReplayWasmLinear(unsigned address);
const char* ReplayWasmText(const char* text);
void ReplayWasmTextRelease();
unsigned ReplayWasmLoadDataBase();
bool ReplayWasmClassWordsIntact();

#endif
