#ifndef TESTS_REPLAY_CORE_TDF_H
#define TESTS_REPLAY_CORE_TDF_H

unsigned CoreTdfRecordOrdinal(const void* record);
int CoreTdfLoadFile(void* file, const char* path);
int CoreTdfSelectRecord(void* file, const char* name);
int CoreTdfSelectRecordAt(void* file, int index);
void CoreTdfDestruct(void* file);
int CoreTdfGetFieldInt(void* record, const char* name, int def);
double CoreTdfGetFieldDouble(void* record, const char* name, double def);
int CoreTdfGetFieldString(void* record, char* dst, char* key, int size, char* def);

#endif
