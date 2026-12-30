#ifndef STATE_LOAD_DATA_H
#define STATE_LOAD_DATA_H

void __cdecl LoadDataAttach(unsigned char* native, unsigned base, unsigned size, void (__stdcall* fatal)(const char* text));

void __cdecl LoadDataWriteClassWords(const unsigned* words, unsigned count);

void __cdecl LoadDataRegister(const void* buffer, unsigned size);

void __cdecl LoadDataRegisterTable(const void* table, unsigned size);

void __cdecl LoadDataRegisterFrame(const void* frame, unsigned size);

void __cdecl LoadDataRegisterModel(const void* model, unsigned size);

void __cdecl LoadDataRegisterCob(const void* script, unsigned size);

void __cdecl LoadDataRegisterBytes(const void* bytes, unsigned size);

void __cdecl LoadDataUnregister(const void* buffer);

unsigned __cdecl LoadDataCopyText(const char* text);

void __cdecl LoadDataFreeText(unsigned address);

void __cdecl LoadDataStepFaces(void);

void __cdecl LoadDataStoreByte(unsigned char* native, unsigned char value);

int __cdecl LoadDataAttached(void);

unsigned __cdecl LoadAddress(const void* native);

unsigned __cdecl LoadAddressIfLoadData(const void* native);

void* __cdecl LoadNative(unsigned address);

void* __cdecl LoadNativeOrOwn(unsigned address);

void __cdecl LoadDataMirror(void (__cdecl* bind)(void* model));

void* __cdecl LoadNativeModel(unsigned address);

int __cdecl LoadDataIsOwn(unsigned address);

unsigned __cdecl LoadAddressIfOwn(const void* native);

unsigned __cdecl LoadOwnBytes(const void* native);

void* __cdecl LoadNativeIfLoadData(unsigned address);

void* __cdecl LoadNativeIfRegion(unsigned address);

unsigned __cdecl LoadDataAllocationCount(void);

int __cdecl LoadDataAllocationAt(unsigned index, unsigned* address, unsigned* size);

void __cdecl LoadDataCheck(unsigned tick);

int __cdecl LoadDataTakeBracketClosed(void);

void __cdecl LoadDataBegin(void);

void __cdecl LoadDataMark(void);

void __cdecl LoadDataBeginMatch(void);

void __cdecl LoadDataEnd(void);

unsigned __cdecl LoadDataAlloc(unsigned size);

unsigned __stdcall LoadGetGafFrame(unsigned table, int index);

void* __stdcall LoadGetGafFrameNative(unsigned table, int index);

void* __stdcall LoadGetGafSequenceFrame(void* cursor);

void __stdcall LoadInitGafSequence(void* cursor, unsigned animation, int index);

int __stdcall LoadStepGafSequence(void* cursor);

#endif
