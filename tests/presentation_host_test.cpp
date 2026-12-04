#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../src/harness/presentation_host.h"
#include "../src/harness/view_block.h"

static PlayerView s_view;
static PlayerView s_back;
static unsigned char s_bytes[sizeof(PlayerView)];
static unsigned char s_again[sizeof(PlayerView)];
static int s_failed = 0;
static char s_lines[4096];
static int s_failures = 0;

static void Check(int ok, const char* what)
{
    if (!ok) {
        printf("FAIL: %s\n", what);
        s_failed = 1;
    }
}

static void Pattern(void* p, unsigned bytes, unsigned seed)
{
    unsigned char* b = (unsigned char*)p;
    for (unsigned i = 0; i < bytes; i++)
        b[i] = (unsigned char)(i * 7 + seed);
}

static void Fill()
{
    ViewBegin(&s_view);
    ViewUnit* a = ViewAddUnit(&s_view);
    ViewUnit* b = ViewAddUnit(&s_view);
    Check(a != 0 && b != 0, "two units");
    ViewAddPieces(&s_view, a, 5);
    ViewAddOrders(&s_view, a, 2);
    ViewAddOrders(&s_view, b, 1);
    ViewAddFeature(&s_view);
    ViewAddProjectile(&s_view);
    ViewAddDebris(&s_view);
    ViewAddExplodedPiece(&s_view);
    ViewAddBlip(&s_view);
    ViewAddMessage(&s_view);
    ViewAddMessage(&s_view);
    ViewSetGrid(&s_view, 20, 10);
    Pattern(s_view.units, s_view.unitCount * (unsigned)sizeof(ViewUnit), 1);
    s_view.unitCount = 2;
    Pattern(s_view.pieces, s_view.pieceCount * (unsigned)sizeof(ViewPiece), 2);
    Pattern(s_view.orders, s_view.orderCount * (unsigned)sizeof(ViewOrder), 3);
    Pattern(s_view.features, s_view.featureCount * (unsigned)sizeof(ViewFeature), 4);
    Pattern(s_view.messages, s_view.messageCount * (unsigned)sizeof(ViewMessage), 5);
    Pattern(s_view.sight, ViewSightCells(&s_view), 6);
    Pattern(s_view.players, sizeof s_view.players, 7);
}

static void TestRoundTrip()
{
    Fill();
    unsigned size = ViewSerialize(&s_view, s_bytes);
    const char* error = "";
    Check(PhViewDeserialize(s_bytes, size, &s_back, &error), "a serialised view deserialises");
    unsigned again = ViewSerialize(&s_back, s_again);
    Check(again == size && memcmp(s_bytes, s_again, size) == 0, "serialise, deserialise and serialise again are equal");
    Check(!PhViewDeserialize(s_bytes, size - 1, &s_back, &error), "a view cut by a byte is refused");
    Check(!PhViewDeserialize(s_bytes, 10, &s_back, &error), "a view shorter than its header is refused");
}

static void Fail(const char* text)
{
    s_failures++;
    strcpy(s_lines, text);
}

static void Sound(unsigned tick, const char* kind, const char* name, const int* volume, const int* position)
{
    char line[200];
    sprintf(line, "%u %s %s %d %d\n", tick, kind, name, volume != 0 ? *volume : 99, position != 0 ? position[2] : 98);
    strcat(s_lines, line);
}

static void UiInput(unsigned, int, int, int) {}
static void UiScroll(unsigned, int, int) {}
static void UiView(unsigned, unsigned) {}

static void UiSpeed(unsigned tick, int speed)
{
    char line[80];
    sprintf(line, "%u speed %d\n", tick, speed);
    strcat(s_lines, line);
}

static void UiUnits(unsigned tick, const char* kind, int group, unsigned count, const int* units)
{
    char line[200];
    sprintf(line, "%u %s %d:", tick, kind, group);
    for (unsigned i = 0; i < count; i++)
        sprintf(line + strlen(line), " %d", units[i]);
    strcat(s_lines, line);
    strcat(s_lines, "\n");
}

static void Command(unsigned tick, const void*, unsigned size)
{
    char line[80];
    sprintf(line, "command %u %u\n", tick, size);
    strcat(s_lines, line);
}

static void Log(const char*) {}
static const char* SideName(int side)
{
    return side == 0 ? "ARM" : side == 1 ? "CORE" : NULL;
}
static void FrameBegin(const PhFrameRecord*) {}
static void FrameEnd(const PhFrameRecord*) {}

static void TestCalls()
{
    static const PhSinks sinks = { Fail, Sound, UiInput, UiScroll, UiView, UiUnits, Command, Log, FrameBegin, FrameEnd, SideName,
                                   UiSpeed };
    PhSetSinks(&sinks);
    PhSetFrameTick(7);
    s_lines[0] = '\0';
    PhSoundPlay("dir\\boom", -585, 1, 1, 2, 3);
    PhSoundWav("");
    Check(strcmp(s_lines, "7 play boom -585 3\n7 wav - 99 98\n") == 0, "sound calls write the log's fields");
    s_lines[0] = '\0';
    int units[3] = { 9, 2, 5 };
    PhInterfaceSelect(3, units);
    PhInterfaceGroup(4, 0, units);
    Check(strcmp(s_lines, "7 select -1: 2 5 9\n7 group 4:\n") == 0, "unit lists go out in ascending order");
    s_lines[0] = '\0';
    PhInterfaceSpeed(11);
    Check(strcmp(s_lines, "7 speed 11\n") == 0, "a speed request is a speed record at the frame's tick");
    int bad = 12345;
    Check(PhCommandSend(&bad, sizeof bad) != 0 && strstr(PhCommandSend(&bad, sizeof bad), "not a PresentationCommandKind") != 0,
          "an unknown kind is refused");
    int kind = PRESENTATION_COMMAND_PLAYERS_LEAVE_GAME;
    Check(PhCommandSend(&kind, sizeof kind) != 0 && strstr(PhCommandSend(&kind, sizeof kind), "payload's size") != 0,
          "a header alone is the wrong size of LEAVE_GAME");
    unsigned char leave[sizeof(PlayersEventHeader)];
    memset(leave, 0, sizeof leave);
    memcpy(leave, &kind, sizeof kind);
    s_lines[0] = '\0';
    Check(PhCommandSend(leave, sizeof leave) == 0, "LEAVE_GAME with its header alone is sent");
    Check(strcmp(s_lines, "command 8 8\n") == 0 || strncmp(s_lines, "command 8 ", 10) == 0, "a command is stamped with the tick plus one");
}

static void TestStartMatch()
{
    static const PhSinks sinks = { Fail, Sound, UiInput, UiScroll, UiView, UiUnits, Command, Log, FrameBegin, FrameEnd, SideName,
                                   UiSpeed };
    static PresentationMatch match;
    const char* setup = "# bt-setup 1\nmap Coast To Coast\nlos_type 0\nplayer_slots 4\nplayer0.controller human\nplayer1.controller ai\n";
    char digest[16];
    sprintf(digest, "%08x\n", PhSetupDigest(setup));
    memset(&match, 0, sizeof match);
    match.gameType = PRESENTATION_GAME_TYPE_SKIRMISH;
    match.map = "Coast To Coast";
    match.difficulty = 1;
    match.commanderDeath = 1;
    match.mapping = 1;
    match.lineOfSight = 1;
    match.losType = 0;
    match.startPositions = PRESENTATION_START_POSITIONS_FIXED;
    match.playerSlots = 4;
    for (int i = 0; i < PRESENTATION_MAX_PLAYERS; i++) {
        match.players[i].side = i % 2 == 0 ? "arm" : "Core";
        match.players[i].team = 5;
        match.players[i].color = i;
        match.players[i].metal = 1000;
        match.players[i].energy = 1000;
    }
    match.players[0].controller = PRESENTATION_CONTROLLER_HUMAN;
    match.players[1].controller = PRESENTATION_CONTROLLER_AI;

    PhSetSinks(&sinks);
    Check(PhInterfaceStartMatch(&match) == 1, "a call is refused when the recording holds no menu-started match");
    PhSetSinks(&sinks);
    PhSetExpectedSetup(digest);
    match.losType = 1;
    Check(PhInterfaceStartMatch(&match) == 1, "a setup that differs from the scenario's is refused");
    Check(PhSetupWritten() != NULL && strstr(PhSetupWritten(), "los_type") == NULL, "the refused setup is the one the record spells");
    match.losType = 0;
    Check(PhInterfaceStartMatch(&match) == 0, "the setup the scenario's log spells is accepted");
    Check(PhSetupWritten() != NULL && strcmp(PhSetupWritten(), setup) == 0, "the host writes the scenario's setup log from the record");
    Check(PhInterfaceStartMatch(&match) == 1, "a second call is refused");
    PhSetSinks(&sinks);
    PhSetExpectedSetup(digest);
    match.players[1].side = "arm";
    Check(PhInterfaceStartMatch(&match) == 1 && strstr(PhSetupWritten(), "player1.side ARM") != NULL, "a slot's side that is not its default is written");
    match.players[1].side = "arm\nplayer9.controller ai";
    Check(PhInterfaceStartMatch(&match) == 1 && PhSetupWritten() == NULL, "a side with a line feed is refused");
    match.players[1].side = "CORE";
    match.map = "Coast\rTo Coast";
    Check(PhInterfaceStartMatch(&match) == 1 && PhSetupWritten() == NULL, "a map with a carriage return is refused");
    match.map = "Coast To Coast";
    match.players[1].side = "nosuch";
    Check(PhInterfaceStartMatch(&match) == 1 && PhSetupWritten() == NULL, "a side the data does not hold is refused");
}

static void Put32(unsigned char** p, unsigned v)
{
    memcpy(*p, &v, 4);
    *p += 4;
}

static void TestReader()
{
    Fill();
    unsigned size = ViewSerialize(&s_view, s_bytes);
    unsigned char* file = (unsigned char*)calloc(size + PH_HEADER_BYTES + 4096, 1);
    unsigned char* p = file;
    memcpy(p, "BTPR", 4);
    p += 4;
    *p++ = 3;
    *p++ = 0;
    *p++ = 0;
    *p++ = 0;
    Put32(&p, 77);
    *p++ = 0x80;
    *p++ = 2;
    *p++ = 0xe0;
    *p++ = 1;
    p = file + PH_HEADER_BYTES;
    for (int frame = 1; frame <= 3; frame++) {
        *p++ = 'F';
        *p++ = frame == 1 ? 1 : 0;
        *p++ = frame == 1 ? 1 : frame == 2 ? 2 : 3;
        *p++ = 0;
        Put32(&p, (unsigned)frame);
        Put32(&p, (unsigned)frame);
        Put32(&p, 1);
        Put32(&p, 1);
        Put32(&p, 0);
        Put32(&p, frame == 2 ? 1 : 0);
        Put32(&p, frame == 3 ? 1 : 0);
        Put32(&p, 4);
        Put32(&p, 10);
        Put32(&p, 11);
        if (frame == 2) {
            Put32(&p, 2);
            Put32(&p, 34);
            Put32(&p, 8);
            Put32(&p, 5);
            Put32(&p, 6);
        }
        if (frame == 3) {
            Put32(&p, 3);
            Put32(&p, 9);
            Put32(&p, 0x4000fffd);
            Put32(&p, 0x00010005);
        }
        if (frame == 1) {
            Put32(&p, size);
            memcpy(p, s_bytes, size);
            p += size;
        } else if (frame == 2) {
            Put32(&p, size);
            Put32(&p, 1);
            Put32(&p, 200);
            Put32(&p, 3);
            *p++ = 0xaa;
            *p++ = 0xbb;
            *p++ = 0xcc;
        }
    }
    PhReader reader;
    PhFrameRecord record;
    const char* error = "";
    FILE* stream = fopen("presentation_host_test.bin", "w+b");
    Check(stream != NULL && fwrite(file, 1, (size_t)(p - file), stream) == (size_t)(p - file), "the recording is written");
    if (stream == NULL)
        return;
    rewind(stream);
    Check(PhReaderOpen(&reader, stream, (unsigned)(p - file), &error) && reader.header.viewSeed == 77, "a header is read");
    Check(PhReaderNext(&reader, &record, &error) == 1 && record.matchEvent == 1 && record.viewSize == size && record.inputCount == 1
              && record.inputs[0].a == 10 && record.eventCount == 0,
          "frame 1 is whole");
    Check(PhReaderNext(&reader, &record, &error) == 1 && record.view[200] == 0xaa && record.view[202] == 0xcc
              && record.view[203] == s_bytes[203],
          "frame 2 is the first with a run written over it");
    Check(record.radarCount == 1 && record.radar[0].tick == 2 && record.radar[0].kind == 34 && record.radar[0].size == 8
              && record.radar[0].bytes[0] == 5 && record.radar[0].bytes[4] == 6,
          "frame 2 has its radar snapshot");
    Check(PhReaderNext(&reader, &record, &error) == 1 && record.view[200] == 0xaa && record.radarCount == 0, "frame 3 is the same");
    Check(record.poseCount == 1 && record.poses[0].tick == 3 && record.poses[0].unit == 9 && record.poses[0].bank == -3
              && record.poses[0].heading == 0x4000 && record.poses[0].pitch == 5 && record.poses[0].dropped == 1,
          "frame 3 has its pose");
    Check(PhReaderNext(&reader, &record, &error) == 0, "the file ends");
    PhReaderClose(&reader);
    file[4] = 2;
    rewind(stream);
    fwrite(file, 1, 8, stream);
    rewind(stream);
    Check(!PhReaderOpen(&reader, stream, (unsigned)(p - file), &error) && strcmp(error, "the version is not 3") == 0,
          "a version 2 recording is refused");
    fclose(stream);
    remove("presentation_host_test.bin");
    free(file);
}

int main()
{
    TestRoundTrip();
    TestCalls();
    TestStartMatch();
    TestReader();
    if (!s_failed)
        printf("presentation_host_test: all passed\n");
    return s_failed;
}
