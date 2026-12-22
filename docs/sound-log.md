# The sound log

A test-mode run of the game writes `sound.txt` beside `trace.txt`. It lists every
sound the game asks to start or stop, in the order it asked, so that two builds can be
compared on the sounds they ask for without playing them. It records what the game
decided, not what a mixer made of it: nothing in it depends on the audio device,
the host or the platform.

## Format

The first line is `bt-sound 1`, the format version. Every other line is one event:

    <tick> <kind> <name> <volume> <x> <y> <z>

Fields are separated by one space. A field that does not apply to the event is `-`.
A `name` can itself contain a space (`Victory Condition`), so a line is read from the
right: the last four fields are `volume`, `x`, `y` and `z` (each a number or `-`), the
first two are `tick` and `kind`, and everything between `kind` and `volume` is the
`name`, spaces included.
There are no blank lines, and the file ends with a newline.

| Field | Meaning |
| --- | --- |
| `tick` | The game tick (decimal, from 0) at which the event happened. |
| `kind` | What happened, one of the kinds below. |
| `name` | The sound's name: the logical name the game's sound table gives the sound or, when it has none, the table's file name for it (at most 32 characters, without its directory), or, for a file played straight from disk, the file name without its directory (extension included). Both `\` and `/` end a directory: whatever its source, the logged name is the text after the last `\` or `/` it holds, so a narration path whose file name holds a separator of its own is cut there too (no stored line has such a path). `-` when the game holds no name for the sound, or when that text is empty. |
| `volume` | The volume the game asked for, a signed decimal integer in hundredths of a decibel of attenuation (0 is full volume, -585 is the usual in-game level, -1585 is the level for a sound off the visible screen). `-` when the event carries none. |
| `x y z` | The position of the sound as the game computed it, three signed decimal integers in the game's own screen-relative units (x to the right, z up the screen, y always 0). `-` for all three when the sound has no position. |

The game computes no separate pan: a positional sound carries its position and the
audio layer derives the pan from it, so a position is the only stereo placement the
log can hold.

## Kinds

| Kind | Event |
| --- | --- |
| `play` | The game asks for a one-shot sound from its sound table. It carries `volume`, and a position when the game placed the sound in the world. |
| `loop` | The game asks for a looping sound from its sound table. Same fields as `play`. |
| `play_file` | The game asks for a sound file to be played from disk (unit speech). `name` is the file name, `volume` the requested volume, no position. |
| `wav` | The game asks for a one-shot sound on the plain system sound path. Only `name`. |
| `wav_loop` | The game asks for a looping sound on the plain system sound path. Only `name`. |
| `wav_file` | The game asks for a sound file to be played from disk on the plain system sound path. `name` is the file name. |
| `stop_all` | The game stops every sound that is playing. |
| `stop_stream` | The game stops the stream, the briefing narration and whatever else streams from disk. |
| `music_category` | The music's category changes (since presentation 1.18). `name` is the new category in decimal, 0 to 4; the game's own check that the category differs from the last comes first, so a repeat is not logged. `volume` is the request's `fade` (since 1.20, `reference-traces-v119`): 1 when the change starts a fade of the playing track, 0 when it does not (`docs/presentation-interface.md`, section 4, "`music`"). |
| `music_track` | The game asks the music to play a track from its start (since 1.18). `name` is the track number in decimal, counted from 1. Every request is logged, a request for the track asked for last included, as a second line: `frontend-music-orders` asks for track 1 at ticks 41 and 50 and stores both lines. The game makes no request, and so no line, for its current track while the music device answers that a track plays; that one check reads the device, and a test-mode run's device never answers that a track plays (`docs/presentation-interface.md`, section 4, "`music`"). The fades and the gaps between tracks, which the game's timers make, are not logged. |
| `music_stop` | The game stops the music (since 1.19): when a match ends (a match's end, a leave, a restart or a saved game's load), when the music page closes outside a match, at the music page's stop button, when the page's CD music option is turned off, and at a console line's `CDStop` (since 1.20). No `name`. |
| `music_pause` | The game pauses the music as the in-match options menu opens (since 1.19), when the player's own on/off switch for CD music is on and the music is not stopped (the switch, not the options' CD music setting: `docs/presentation-interface.md`, section 4, "The player's switch"). No `name`. |
| `music_resume` | The game resumes the paused music as the in-match options menu closes (since 1.19), on the same conditions as `music_pause`. No `name`. |
| `music_volume` | The game sets the music's volume from the options' music volume (since 1.19): at the session's start, and each time the options apply their volumes (a slider of the options moves, the brightness one included, and an Undo, Restore Defaults or Cancel puts settings back). `name` is the option's value in decimal, 0 to 64; a request that repeats the volume is logged too. |
| `narration` | The game asks for a narration file to be streamed after a short delay (since 1.18): a briefing's, or the glamour screen's. `name` is the file name without its directory. The stream's own start is not logged, only this request. |

The log records what the game asked for, never what the audio device did with it. A
line is written at the point where the game requests a sound, after the checks that
read game or settings state (the sound volume and flags, whether sound is switched
off, whether the position is visible to the local player) and before anything that
depends on the device or on which buffers are free. A request the device then fails
to carry out is still logged, and the game's choice of which buffer to free is not
logged at all.

## What the check compares

For each scenario, the check compares the log of a run with the stored log of the
same scenario, line by line and byte by byte, including the header line. Two logs
are equal when they have the same lines in the same order. The first line that
differs is reported with its number and both texts; a log that is longer or shorter
than the other differs at the first line only one of them has.

A scenario with no stored log is not compared, and is counted in the summary.
