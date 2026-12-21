"""The texts of a presentation module's run that a gate passes on (docs/presentation-gate.md, "Submitting a module").

The host writes the refusal that ended a run to refusal.txt in the run directory, and a frame too big for the scratch area to
failure.txt; nothing is read from the log, which holds the module's own strings. `canonical` cuts a refusal to the forms listed
here, so no name or number of the module's crosses; TOO_BIG is the one form of failure.txt, whose numbers are the host's.
TIME_LIMIT is the form of a run that the gate stopped at its time limit (`time_limit`), whose number is the gate's."""

from __future__ import annotations

import re

FILE = "refusal.txt"
FAILURE = "failure.txt"
TOO_BIG = re.compile(r"testpresent: frame [0-9]{1,9}: presentation: frame [0-9]{1,9}: the input arrays take [0-9]{1,12} bytes "
                     r"and the scratch area holds [0-9]{1,12}")
TIME_LIMIT = re.compile(r"the run reached the time limit of [0-9]{1,6} s")
FUEL = "fuel: the module ran out of fuel"
TRAP = "trap: the module trapped"
IMPORTED = "load: the module has an import the interface does not list"
UNLISTED = "refused"

IMPORTS = frozenset("""
FrameBegin FrameEnd Palette TargetCreate TargetFree Target Clip Picture Cursor Sprite SpriteOpaque SpriteBlend SpriteGray
SpriteShadow SpriteLit SpriteErase Lens Quad Blit Copy Clear Fill Fade Gray Dither Outline OutlineLit Line Pixel Circle
CircleDashed Polygon Text Pixels Terrain Model Cargo Projectile Debris Shard PictureFromTarget Play Loop PlayFile Wav WavLoop WavFile StopAll
StopStream TrackCount Playing SetCategory PlayTrack StartNarration StopMusic PauseMusic ResumeMusic SetMusicVolume Scroll View Select Group Groupsel Pause Console StartMatch LeaveMatch GraphicsRuntimeTooOld Speed RestoreSpeed Send OpenRead Close Seek Tell Read Length LengthByName
ReadAt MatchWildcard FindFirst FindNext FindClose CountDirectoryEntries
""".split())

WHOLE = frozenset([
    UNLISTED,
    *(f"pointer argument {slot} is outside the module memory" for slot in range(10)),
    "a music category is outside 0 to 4",
    "a music track is outside 1 to the track count",
    "a music volume is outside 0 to 64",
    "a name has a byte the display log spells with %: below 0x21 or above 0x7e",
    "a string is longer than 65536 bytes",
    "a string of the match is outside the module memory",
    "a string runs past the module memory",
    "a picture file name is longer than 259 bytes",
    "a name is missing",
    "a sound name has a byte outside 0x20 to 0x7e",
    "a sound name is longer than 255 bytes",
    "a piece name is not ended by a 0 in its 32 bytes",
    "draw has a bit that is not a DisplayModelDraw",
    "no surface of that name has been made",
    "no target is set",
    "null handle",
    "returned a buffer other than the one it was given",
    "the buffer runs past the module memory",
    "the buffer size is below 1",
    "the cache is not a DisplayModelCache",
    "the corners run past the module memory",
    "the count is below 0",
    "the count is outside 0 to 8192",
    "the event runs past the module memory",
    "the find data runs past the module memory",
    "the handle table is full",
    "the item is longer than the host's line",
    "the item runs past the module memory",
    "the key is not a DisplayModelKey",
    "the kind is not a PresentationCommandKind",
    "the match runs past the module memory",
    "the name is longer than 127 bytes",
    "the name is longer than 159 bytes",
    "the palette runs past the module memory",
    "the path is longer than 255 bytes",
    "the piece count is outside 0 to 512",
    "the pieces run past the module memory",
    "the pixels run past the module memory",
    "the search table is full",
    "the size is not the payload's size of its kind",
    "the size is outside 1 to 16384",
    "the source corners run past the module memory",
    "the state is below -1",
    "the type and model names are longer than the host's line allows",
    "the units run past the module memory",
    "a cargo item without its model",
    "a model has no unit definition",
    "a model item too long",
    "a model item without its fields",
    "a model item without its light",
    "a model with too many pieces",
    "a picture line without its fields",
    "a picture sequence that has already ended",
    "cannot load palettes\\PALETTE.PAL",
    "more frames ticks than the replay marks",
    "no memory for a display frame",
    "no memory for a model picture",
    "no memory for a picture",
    "no player to lend its colour",
    "no room in the picture cache",
    "too many fonts",
    "too many models",
    "too many picture files",
    "too many pictures",
    "too many targets",
])

CUT = (
    "a copy whose destination is outside the clip",
    "a copy whose source rectangle is outside its source",
    "a cursor name without its entry",
    "a debris piece with too many corners",
    "a kept picture that was never made",
    "a picture line whose pixels do not fit its size",
    "a picture whose rectangle is outside its target",
    "a picture name without its entry",
    "a picture name without its frame",
    "a picture with no picture line",
    "a piece in another order in",
    "a piece name without its model",
    "a piece without its fields in",
    "a pixels item whose picture does not fit its area",
    "a pixels item whose picture does not fit its target",
    "a terrain item whose scroll and size are outside the map",
    "cannot load the model",
    "cannot load the picture file",
    "cannot read",
    "cannot write",
    "no memory for the target",
    "no palette file has the hash",
    "no palette is known with the hash",
    "no such cursor",
    "no such frame in the picture",
    "no such picture",
    "no such piece",
    "the list draws another map",
    "the model has another number of pieces",
    "unknown handle",
)

REFUSAL = re.compile(r"import ([A-Za-z]+): (.*)", re.S)


def time_limit(seconds: str | int) -> str:
    """The text of a run that was stopped after `seconds`, a form of TIME_LIMIT."""
    return f"the run reached the time limit of {seconds} s"


def canonical(text: str) -> str | None:
    """The listed form of a refusal, without what follows a text of CUT; None when the text has none."""
    if text in (FUEL, TRAP, IMPORTED):
        return text
    found = REFUSAL.fullmatch(text)
    if not found or found[1] not in IMPORTS:
        return None
    if found[2] in WHOLE:
        return text
    return next((f"import {found[1]}: {start}" for start in CUT if found[2].startswith(start)), None)


def of_host(text: str) -> str | None:
    """The refusal a gate reports for the host's refusal file: None when the host wrote none, a listed form otherwise."""
    if not text:
        return None
    listed = canonical(text)
    if listed is not None:
        return listed
    found = REFUSAL.fullmatch(text)
    return f"import {found[1]}: {UNLISTED}" if found and found[1] in IMPORTS else TRAP
