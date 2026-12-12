#ifndef TESTS_REPLAY_GAMEDIR_H
#define TESTS_REPLAY_GAMEDIR_H

struct FilesSeam;

bool ReplayGameDirUse(const char* directory);
void ReplayGameDirRegister();
void ReplayGameDirLeave();
bool ReplayGameDirActive();
const FilesSeam* ReplayGameDirFiles();
void ReplayGameDirFile(const char* name, unsigned* size, char* hash);

#endif
