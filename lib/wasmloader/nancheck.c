#include "nancheck.h"

#include <string.h>

#include "format.h"

typedef struct {
    const unsigned char* at;
    const unsigned char* end;
    int bad;
} reader;

enum {
    KIND_NONE,
    KIND_F32,
    KIND_F64
};

static const char* const arithmetic[11] = {"ceil", "floor", "trunc", "nearest", "sqrt", "add", "sub", "mul", "div", "min", "max"};

static unsigned byte_at(reader* r)
{
    if (r->at >= r->end) {
        r->bad = 1;
        return 0;
    }
    return *r->at++;
}

static unsigned long u32_at(reader* r)
{
    unsigned long value = 0;
    unsigned shift = 0;
    unsigned b;
    do {
        b = byte_at(r);
        if (shift < 32) {
            value |= (unsigned long)(b & 0x7f) << shift;
        }
        shift += 7;
        if (shift > 35) {
            r->bad = 1;
            return 0;
        }
    } while ((b & 0x80) && !r->bad);
    return value;
}

static void skip_leb(reader* r)
{
    unsigned count = 0;
    while ((byte_at(r) & 0x80) && !r->bad) {
        if (++count >= 10) {
            r->bad = 1;
        }
    }
}

static void skip_bytes(reader* r, unsigned long count)
{
    if ((unsigned long)(r->end - r->at) < count) {
        r->bad = 1;
        r->at = r->end;
        return;
    }
    r->at += count;
}

static void skip_name(reader* r)
{
    skip_bytes(r, u32_at(r));
}

static void skip_valtype(reader* r)
{
    unsigned b = byte_at(r);
    if (b == 0x63 || b == 0x64) {
        skip_leb(r);
    }
}

static void skip_blocktype(reader* r)
{
    if (r->at < r->end && (*r->at == 0x63 || *r->at == 0x64)) {
        r->at++;
    }
    skip_leb(r);
}

static void skip_limits(reader* r)
{
    unsigned long flags = u32_at(r);
    skip_leb(r);
    if (flags & 1) {
        skip_leb(r);
    }
    if (flags & 8) {
        skip_leb(r);
    }
}

static void skip_memarg(reader* r)
{
    unsigned long align = u32_at(r);
    if (align & 0x40) {
        skip_leb(r);
    }
    skip_leb(r);
}

static int scalar_kind(unsigned op, char* name, size_t size)
{
    if (op >= 0x8d && op <= 0x97) {
        wl_format(name, size, "f32.%s", arithmetic[op - 0x8d]);
        return KIND_F32;
    }
    if (op >= 0x9b && op <= 0xa5) {
        wl_format(name, size, "f64.%s", arithmetic[op - 0x9b]);
        return KIND_F64;
    }
    if (op == 0xb6) {
        wl_format(name, size, "f32.demote_f64");
        return KIND_F32;
    }
    if (op == 0xbb) {
        wl_format(name, size, "f64.promote_f32");
        return KIND_F64;
    }
    return KIND_NONE;
}

static const char* vector_float(unsigned long op)
{
    switch (op) {
    case 0x5e: return "f32x4.demote_f64x2_zero";
    case 0x5f: return "f64x2.promote_low_f32x4";
    case 0x67: return "f32x4.ceil";
    case 0x68: return "f32x4.floor";
    case 0x69: return "f32x4.trunc";
    case 0x6a: return "f32x4.nearest";
    case 0x74: return "f64x2.ceil";
    case 0x75: return "f64x2.floor";
    case 0x7a: return "f64x2.trunc";
    case 0x94: return "f64x2.nearest";
    case 0xe3: return "f32x4.sqrt";
    case 0xe4: return "f32x4.add";
    case 0xe5: return "f32x4.sub";
    case 0xe6: return "f32x4.mul";
    case 0xe7: return "f32x4.div";
    case 0xe8: return "f32x4.min";
    case 0xe9: return "f32x4.max";
    case 0xef: return "f64x2.sqrt";
    case 0xf0: return "f64x2.add";
    case 0xf1: return "f64x2.sub";
    case 0xf2: return "f64x2.mul";
    case 0xf3: return "f64x2.div";
    case 0xf4: return "f64x2.min";
    case 0xf5: return "f64x2.max";
    case 0x105: return "f32x4.relaxed_madd";
    case 0x106: return "f32x4.relaxed_nmadd";
    case 0x107: return "f64x2.relaxed_madd";
    case 0x108: return "f64x2.relaxed_nmadd";
    case 0x10d: return "f32x4.relaxed_min";
    case 0x10e: return "f32x4.relaxed_max";
    case 0x10f: return "f64x2.relaxed_min";
    case 0x110: return "f64x2.relaxed_max";
    }
    return NULL;
}

static const char* relaxed_integer(unsigned long op)
{
    switch (op) {
    case 0x100: return "i8x16.relaxed_swizzle";
    case 0x101: return "i32x4.relaxed_trunc_f32x4_s";
    case 0x102: return "i32x4.relaxed_trunc_f32x4_u";
    case 0x103: return "i32x4.relaxed_trunc_f64x2_s_zero";
    case 0x104: return "i32x4.relaxed_trunc_f64x2_u_zero";
    case 0x109: return "i8x16.relaxed_laneselect";
    case 0x10a: return "i16x8.relaxed_laneselect";
    case 0x10b: return "i32x4.relaxed_laneselect";
    case 0x10c: return "i64x2.relaxed_laneselect";
    case 0x111: return "i16x8.relaxed_q15mulr_s";
    case 0x112: return "i16x8.relaxed_dot_i8x16_i7x16_s";
    case 0x113: return "i32x4.relaxed_dot_i8x16_i7x16_add_s";
    }
    return NULL;
}

static int wrapped(reader r, int kind)
{
    static const unsigned char nan32[4] = {0x00, 0x00, 0xc0, 0x7f};
    static const unsigned char nan64[8] = {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xf8, 0x7f};
    const unsigned char* nan = kind == KIND_F32 ? nan32 : nan64;
    size_t nan_size = kind == KIND_F32 ? sizeof nan32 : sizeof nan64;
    unsigned long local;
    if (byte_at(&r) != 0x22) {
        return 0;
    }
    local = u32_at(&r);
    if (byte_at(&r) != (kind == KIND_F32 ? 0x43u : 0x44u) || (size_t)(r.end - r.at) < nan_size || memcmp(r.at, nan, nan_size)) {
        return 0;
    }
    r.at += nan_size;
    if (byte_at(&r) != 0x20 || u32_at(&r) != local || byte_at(&r) != 0x20 || u32_at(&r) != local) {
        return 0;
    }
    if (byte_at(&r) != (kind == KIND_F32 ? 0x5bu : 0x61u) || byte_at(&r) != 0x1b) {
        return 0;
    }
    return !r.bad;
}

static int skip_simd(reader* r, unsigned long op)
{
    if (op <= 11 || op == 92 || op == 93) {
        skip_memarg(r);
    } else if (op == 12 || op == 13) {
        skip_bytes(r, 16);
    } else if (op >= 21 && op <= 34) {
        skip_bytes(r, 1);
    } else if (op >= 84 && op <= 91) {
        skip_memarg(r);
        skip_bytes(r, 1);
    } else if (op > 0x113) {
        return 0;
    }
    return 1;
}

static int skip_misc(reader* r, unsigned long op)
{
    switch (op) {
    case 0: case 1: case 2: case 3: case 4: case 5: case 6: case 7:
    case 19: case 20: case 21: case 22:
        return 1;
    case 9: case 11: case 13: case 15: case 16: case 17:
        skip_leb(r);
        return 1;
    case 8: case 10: case 12: case 14:
        skip_leb(r);
        skip_leb(r);
        return 1;
    }
    return 0;
}

static int skip_gc(reader* r, unsigned long op)
{
    switch (op) {
    case 15: case 26: case 27: case 28: case 29: case 30:
        return 1;
    case 0: case 1: case 6: case 7: case 11: case 12: case 13: case 14: case 16:
    case 20: case 21: case 22: case 23:
        skip_leb(r);
        return 1;
    case 2: case 3: case 4: case 5: case 8: case 9: case 10: case 17: case 18: case 19:
        skip_leb(r);
        skip_leb(r);
        return 1;
    case 24: case 25:
        skip_bytes(r, 1);
        skip_leb(r);
        skip_leb(r);
        skip_leb(r);
        return 1;
    }
    return 0;
}

static int skip_atomic(reader* r, unsigned long op)
{
    if (op == 3) {
        skip_bytes(r, 1);
        return 1;
    }
    if (op <= 2 || (op >= 0x10 && op <= 0x4e)) {
        skip_memarg(r);
        return 1;
    }
    return 0;
}

static int skip_immediates(reader* r, unsigned op)
{
    unsigned long count;
    unsigned long i;
    if ((op >= 0x45 && op <= 0xc4) || op <= 0x01 || op == 0x05 || op == 0x0a || op == 0x0b || op == 0x0f || op == 0x19 || op == 0x1a
        || op == 0x1b || op == 0xd1 || op == 0xd3 || op == 0xd4) {
        return 1;
    }
    switch (op) {
    case 0x02: case 0x03: case 0x04: case 0x06:
        skip_blocktype(r);
        return 1;
    case 0x07: case 0x08: case 0x09: case 0x0c: case 0x0d: case 0x10: case 0x12: case 0x14: case 0x15: case 0x18:
    case 0x20: case 0x21: case 0x22: case 0x23: case 0x24: case 0x25: case 0x26: case 0x3f: case 0x40: case 0x41: case 0x42:
    case 0xd0: case 0xd2: case 0xd5: case 0xd6:
        skip_leb(r);
        return 1;
    case 0x11: case 0x13:
        skip_leb(r);
        skip_leb(r);
        return 1;
    case 0x0e:
        count = u32_at(r);
        for (i = 0; i <= count && !r->bad; i++) {
            skip_leb(r);
        }
        return 1;
    case 0x1c:
        count = u32_at(r);
        for (i = 0; i < count && !r->bad; i++) {
            skip_valtype(r);
        }
        return 1;
    case 0x1f:
        skip_blocktype(r);
        count = u32_at(r);
        for (i = 0; i < count && !r->bad; i++) {
            unsigned catch_kind = byte_at(r);
            if (catch_kind <= 1) {
                skip_leb(r);
            } else if (catch_kind > 3) {
                return 0;
            }
            skip_leb(r);
        }
        return 1;
    case 0x43:
        skip_bytes(r, 4);
        return 1;
    case 0x44:
        skip_bytes(r, 8);
        return 1;
    case 0xfb:
        return skip_gc(r, u32_at(r));
    case 0xfc:
        return skip_misc(r, u32_at(r));
    case 0xfe:
        return skip_atomic(r, u32_at(r));
    }
    if (op >= 0x28 && op <= 0x3e) {
        skip_memarg(r);
        return 1;
    }
    return 0;
}

static int check_body(reader* r, unsigned long function, char* words, size_t words_size)
{
    unsigned long groups = u32_at(r);
    unsigned long i;
    char name[32];
    for (i = 0; i < groups && !r->bad; i++) {
        skip_leb(r);
        skip_valtype(r);
    }
    while (r->at < r->end && !r->bad) {
        unsigned op = byte_at(r);
        int kind = scalar_kind(op, name, sizeof name);
        if (kind != KIND_NONE) {
            if (!wrapped(*r, kind)) {
                wl_format(words, words_size, "function %lu: %s is not wrapped", function, name);
                return 0;
            }
            continue;
        }
        if (op == 0xfd) {
            unsigned long sub = u32_at(r);
            const char* vector = vector_float(sub);
            const char* relaxed = relaxed_integer(sub);
            if (vector) {
                wl_format(words, words_size, "function %lu: %s is a vector float operation", function, vector);
                return 0;
            }
            if (relaxed) {
                wl_format(words, words_size, "function %lu: %s is a relaxed SIMD operation", function, relaxed);
                return 0;
            }
            if (skip_simd(r, sub)) {
                continue;
            }
        } else if (skip_immediates(r, op)) {
            continue;
        }
        wl_format(words, words_size, "function %lu: the float check cannot read the instruction 0x%02x", function, op);
        return 0;
    }
    if (r->bad) {
        wl_format(words, words_size, "function %lu: the float check cannot read its body", function);
        return 0;
    }
    return 1;
}

static void count_imports(reader* r, unsigned long* functions)
{
    unsigned long count = u32_at(r);
    unsigned long i;
    for (i = 0; i < count && !r->bad; i++) {
        unsigned kind;
        skip_name(r);
        skip_name(r);
        kind = byte_at(r);
        if (kind == 0) {
            skip_leb(r);
            ++*functions;
        } else if (kind == 1) {
            skip_valtype(r);
            skip_limits(r);
        } else if (kind == 2) {
            skip_limits(r);
        } else if (kind == 3) {
            skip_valtype(r);
            skip_bytes(r, 1);
        } else if (kind == 4) {
            skip_bytes(r, 1);
            skip_leb(r);
        } else {
            r->bad = 1;
        }
    }
}

int wl_nan_check(const unsigned char* wasm, size_t size, char* words, size_t words_size)
{
    reader r;
    unsigned long imported = 0;
    r.at = wasm;
    r.end = wasm + size;
    r.bad = 0;
    if (size < 8 || memcmp(wasm, "\0asm", 4)) {
        wl_format(words, words_size, "the float check cannot read the module");
        return 0;
    }
    r.at += 8;
    while (r.at < r.end && !r.bad) {
        unsigned id = byte_at(&r);
        unsigned long length = u32_at(&r);
        reader section;
        if (r.bad || (unsigned long)(r.end - r.at) < length) {
            r.bad = 1;
            break;
        }
        section.at = r.at;
        section.end = r.at + length;
        section.bad = 0;
        r.at += length;
        if (id == 2) {
            count_imports(&section, &imported);
            if (section.bad) {
                r.bad = 1;
            }
        } else if (id == 10) {
            unsigned long bodies = u32_at(&section);
            unsigned long i;
            for (i = 0; i < bodies && !section.bad; i++) {
                unsigned long body_size = u32_at(&section);
                reader body;
                if (section.bad || (unsigned long)(section.end - section.at) < body_size) {
                    section.bad = 1;
                    break;
                }
                body.at = section.at;
                body.end = section.at + body_size;
                body.bad = 0;
                section.at += body_size;
                if (!check_body(&body, imported + i, words, words_size)) {
                    return 0;
                }
            }
            if (section.bad) {
                r.bad = 1;
            }
        }
    }
    if (r.bad) {
        wl_format(words, words_size, "the float check cannot read the module");
        return 0;
    }
    return 1;
}
