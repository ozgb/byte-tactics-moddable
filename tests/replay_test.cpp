#include <stdio.h>
#include <string.h>

#include "../src/harness/replay_objects.h"
#include "../src/harness/replay_text.h"

static int g_failures;

static void Check(bool ok, const char* what)
{
    if (!ok) {
        printf("FAIL: %s\n", what);
        g_failures++;
    }
}

static void CheckText(const ReplayText& text, const char* want, const char* what)
{
    if (strcmp(text.Data(), want) != 0) {
        printf("FAIL: %s: got %s, want %s\n", what, text.Data(), want);
        g_failures++;
    }
}

static void TestNumbers()
{
    ReplayText t;
    t.AddInt(-5);
    t.AddChar(' ');
    t.AddUnsigned(4000000000u);
    t.AddChar(' ');
    t.AddHex32(0x20);
    t.AddChar(' ');
    t.AddF32(0x3f800000u);
    t.AddChar(' ');
    t.AddF64(0, 0x3ff00000u);
    CheckText(t, "-5 4000000000 0x00000020 f32:0x3f800000 f64:0x3ff0000000000000", "numbers");
}

static void TestStrings()
{
    ReplayText t;
    t.AddString("gamedata\\meteor");
    t.AddChar(' ');
    t.AddString("a\"b\n\t\x01\xff");
    t.AddChar(' ');
    t.AddString(0);
    t.AddChar(' ');
    t.AddString("");
    CheckText(t, "\"gamedata\\\\meteor\" \"a\\\"b\\n\\t\\x01\\xff\" null \"\"", "strings");
}

static void TestGrowth()
{
    ReplayText t;
    for (int i = 0; i < 5000; i++)
        t.Add("0123456789");
    Check(t.Size() == 50000, "grown size");
    ReplayText u;
    u.Add("x");
    u.AddText(t);
    Check(u.Size() == 50001 && u.Data()[0] == 'x' && u.Data()[50000] == '9', "added text");
    t.Clear();
    Check(t.Size() == 0 && strcmp(t.Data(), "") == 0, "cleared");
}

static void TestKnown()
{
    ReplayKnown k;
    k.Reset();
    Check(k.Changed("a", "1"), "first value is a change");
    Check(!k.Changed("a", "1"), "same value is not");
    Check(k.Changed("a", "2"), "new value is");
    Check(!k.Changed("a", "2"), "new value then stays");
    k.Set("b", "7");
    Check(!k.Changed("b", "7"), "set value is known");
    Check(k.Changed("c", "7"), "other name is a change");
    k.Reset();
    Check(k.Changed("a", "2"), "reset forgets");
}

static void TestKnownStamp()
{
    ReplayKnown k;
    k.Set("Cell#4.metal", "9");
    int at = k.Index("Cell#4.metal");
    Check(at >= 0 && !k.Stamped(at, 9), "a new entry is not stamped");
    k.Stamp(at, 9);
    Check(k.Stamped(at, 9) && !k.Stamped(at, 8), "a stamp holds the word it was made with");
    k.Set("Cell#4.metal", "9");
    Check(k.Stamped(at, 9), "setting the same value keeps the stamp");
    Check(!k.Changed("Cell#4.metal", "9") && k.Stamped(at, 9), "an unchanged value keeps the stamp");
    Check(k.Changed("Cell#4.metal", "5") && !k.Stamped(at, 9), "a changed value clears the stamp");
    k.Stamp(at, 5);
    k.Set("Cell#4.metal", "");
    Check(!k.Stamped(at, 5), "setting another value clears the stamp");
    k.Stamp(at, 5);
    k.Edit("Cell#4.metal");
    Check(!k.Stamped(at, 5), "editing a value in place clears the stamp");
}

static void TestKnownColumn()
{
    ReplayKnown k;
    int* a = k.Column(3, 10);
    a[4] = 77;
    Check(k.Column(3, 10)[4] == 77, "a column keeps what it was given");
    Check(k.Column(4, 10)[4] == 0, "another field has its own column");
    Check(k.Column(3, 12)[4] == 0, "a column of another length starts again");
    k.Column(3, 12)[4] = 5;
    k.Reset();
    Check(k.Column(3, 12)[4] == 0, "reset forgets the columns");
}

static void TestKnownMany()
{
    ReplayKnown k;
    char name[32];
    char value[16];
    for (int i = 0; i < 5000; i++) {
        sprintf(name, "Unit#%d.health", i);
        sprintf(value, "%d", i);
        k.Set(name, value);
    }
    bool all = true;
    for (int i = 0; i < 5000; i++) {
        sprintf(name, "Unit#%d.health", i);
        sprintf(value, "%d", i);
        all = all && !k.Changed(name, value) && strcmp(k.Get(name), value) == 0;
    }
    Check(all, "thousands of names are all found again");
    Check(k.Get("Unit#5000.health") == 0, "an unknown name has no value");
}

static void TestKnownGrows()
{
    ReplayKnown k;
    char name[48];
    char value[24];
    for (int i = 0; i < 100000; i++) {
        sprintf(name, "Unit#%d.resourceSlot.energyMake", i);
        sprintf(value, "f32:0x%08x", i);
        Check(k.Changed(name, value), "a new name of many is a change");
    }
    bool all = true;
    for (int i = 0; i < 100000; i += 7) {
        sprintf(name, "Unit#%d.resourceSlot.energyMake", i);
        sprintf(value, "f32:0x%08x", i);
        all = all && !k.Changed(name, value);
    }
    Check(all, "a hundred thousand names are all kept");
    k.Reset();
    Check(k.Get("Unit#7.resourceSlot.energyMake") == 0, "reset forgets them all");
    Check(k.Changed("Unit#7.resourceSlot.energyMake", "f32:0x00000007"), "and a name can be set again");
}

static void TestOrdinals()
{
    ReplayOrdinals o;
    o.Reset();
    int x, y, z;
    Check(o.Of(0, 0) == 0, "null has no ordinal");
    Check(o.Of(0, &x) == 1 && o.Of(0, &y) == 2 && o.Of(0, &x) == 1, "first use numbers");
    Check(o.Of(1, &x) == 1, "kinds number apart");
    Check(o.Of(1, &z) == 2, "second of the kind");
    o.Reset();
    Check(o.Of(0, &y) == 1, "reset renumbers");
}

static void TestOrdinalsMany()
{
    static char objects[5000];
    ReplayOrdinals o;
    o.Reset();
    ReplayClearFailure();
    bool all = true;
    for (unsigned i = 0; i < 1000; i++)
        all = all && o.Of(1, &objects[i]) == i + 1;
    Check(all && ReplayFailure() == nullptr, "a thousand handles of one kind in one call are numbered, as a map list of 895 records needs");
    Check(o.Of(1, &objects[999]) == 1000, "and the last is found again");
    unsigned i = 1000;
    while (i < 5000 && ReplayFailure() == nullptr)
        o.Of(1, &objects[i++]);
    Check(ReplayFailure() != nullptr && strstr(ReplayFailure(), "more than 4096 handles of kind 1") != nullptr, "past the capacity the failure says which limit and kind, and the recorder does not abort");
    ReplayClearFailure();
    Check(o.Of(16, &objects[0]) == 0 && ReplayFailure() != nullptr, "a kind past the table is a failure too");
    ReplayClearFailure();
}

int main()
{
    TestNumbers();
    TestStrings();
    TestGrowth();
    TestKnown();
    TestKnownMany();
    TestKnownStamp();
    TestKnownColumn();
    TestKnownGrows();
    TestOrdinals();
    TestOrdinalsMany();
    if (g_failures == 0) {
        printf("replay_test: all passed\n");
        return 0;
    }
    printf("replay_test: %d failed\n", g_failures);
    return 1;
}
