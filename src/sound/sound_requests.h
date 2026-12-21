#pragma once

#include "sound.h"

class SoundRequests : public Sound {
public:
    int StopCdAudioLogged();
    void EnableCdAudioLogged(int on);
    int SetAuxVolumeLogged(int volume, int temporary);
};
