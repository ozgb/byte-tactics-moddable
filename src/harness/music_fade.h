#ifndef MUSIC_FADE_H
#define MUSIC_FADE_H

enum {
    MUSIC_FADE_FRAMES = 38,
    MUSIC_GAP_FRAMES = 121,
    MUSIC_TRACK_END_KIND = 12
};

struct MusicFade {
    unsigned endFrame;
};

inline void MusicFadeReset(MusicFade* fade)
{
    fade->endFrame = 0;
}

inline void MusicFadeAsked(MusicFade* fade, unsigned frame, int category)
{
    fade->endFrame = frame + MUSIC_FADE_FRAMES + (category == 0 ? MUSIC_GAP_FRAMES : 0);
}

inline int MusicFadeEnds(MusicFade* fade, unsigned frame)
{
    if (fade->endFrame == 0 || frame < fade->endFrame)
        return 0;
    fade->endFrame = 0;
    return 1;
}

#endif
