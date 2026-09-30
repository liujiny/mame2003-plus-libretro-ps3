#!/usr/bin/env python3
"""Test the real PGM low-memory init/layouts without ROMs or a PS3 SDK.

Checks decoded pixels/pen usage, zero-copy ownership, address wrap, allocation
order and failure cleanup. --sanitize enables AddressSanitizer and UBSan.
"""
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import tempfile


PREAMBLE = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
typedef uint8_t UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef UINT8 data8_t;
typedef UINT16 data16_t;
typedef UINT32 data32_t;
typedef UINT32 pen_t;
#define INLINE inline
#define RETRO_LOG_ERROR 3
#define RETRO_LOG_INFO 1
#define LOGPRE "test: "
#define MAX_MEMORY_REGIONS 8
#define REGION_GFX1 101
#define REGION_GFX2 102
#define REGION_GFX3 103
#define REGION_GFX4 104
#define ROMREGION_DISPOSE 0x100
#define CHECK(c) do { if (!(c)) { \
    fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#c); exit(1); } } while (0)
static struct {
    struct { unsigned type, flags; size_t length; UINT8 *base; }
        memory_region[MAX_MEMORY_REGIONS];
} machine;
#define Machine (&machine)
static size_t live, peak, auto_size;
static void *auto_data;
static int fail_colour, fail_background, in_init, errors;
static void log_cb(int level, const char *fmt, ...)
{
    (void)fmt;
    if (level == RETRO_LOG_ERROR) errors++;
}
static int slot(unsigned type)
{
    int i;
    for (i=0;i<MAX_MEMORY_REGIONS;i++)
        if (machine.memory_region[i].type == type) return i;
    return -1;
}
static UINT8 *memory_region(unsigned type)
{
    int i=slot(type);
    return i<0 ? NULL : machine.memory_region[i].base;
}
static size_t memory_region_length(unsigned type)
{
    int i=slot(type);
    return i<0 ? 0 : machine.memory_region[i].length;
}
static void add_live(size_t size)
{
    live+=size;
    if (live>peak) peak=live;
}
static int new_memory_region(unsigned type, size_t size, unsigned flags)
{
    int i;
    if (in_init && type==REGION_GFX2) {
        /* Sprite ROM must already be gone before re-allocating BG storage. */
        CHECK(!memory_region(REGION_GFX3));
        if (fail_background) return 1;
    }
    CHECK(slot(type)<0);
    for (i=0;i<MAX_MEMORY_REGIONS;i++) if (!machine.memory_region[i].base) {
        UINT8 *p=malloc(size);
        CHECK(p);
        machine.memory_region[i].base=p;
        machine.memory_region[i].length=size;
        machine.memory_region[i].type=type;
        machine.memory_region[i].flags=flags;
        memset(p,0xa5,size);
        add_live(size);
        return 0;
    }
    return 1;
}
static void free_memory_region(unsigned type)
{
    int i=slot(type);
    if (i<0) return;
    live-=machine.memory_region[i].length;
    free(machine.memory_region[i].base);
    memset(&machine.memory_region[i],0,sizeof(machine.memory_region[i]));
}
static void *auto_malloc(size_t size)
{
    CHECK(!memory_region(REGION_GFX2));
    CHECK(memory_region(REGION_GFX3));
    CHECK(!auto_data);
    if (fail_colour) return NULL;
    auto_data=malloc(size);
    CHECK(auto_data);
    auto_size=size;
    add_live(size);
    return auto_data;
}
"""

TESTS = r"""
static void compare_layouts(struct GfxLayout old, struct GfxLayout raw,
        UINT8 *data, size_t bytes)
{
    struct GfxElement *a, *b;
    old.total=raw.total=(bytes*8)/old.charincrement;
    a=decodegfx(data,&old);
    b=decodegfx(data,&raw);
    CHECK(a && b);
    CHECK(a->width==b->width && a->height==b->height);
    CHECK(a->line_modulo==b->line_modulo);
    CHECK(a->char_modulo==b->char_modulo);
    CHECK(a->total_elements==b->total_elements);
    CHECK(b->gfxdata==data && a->gfxdata!=data);
    CHECK(b->flags & GFX_DONT_FREE_GFXDATA);
    CHECK((a->flags & GFX_PACKED)==(b->flags & GFX_PACKED));
    CHECK(!memcmp(a->gfxdata,b->gfxdata,a->char_modulo*a->total_elements));
    CHECK(a->pen_usage && b->pen_usage);
    CHECK(!memcmp(a->pen_usage,b->pen_usage,a->total_elements*sizeof(UINT32)));
    freegfx(a);
    freegfx(b);
    /* ASan catches freeing the referenced ROM during freegfx(). */
    data[0]^=1;
    data[0]^=1;
}
static void setup(void)
{
    unsigned i;
    CHECK(live==0 && !auto_data);
    fail_colour=fail_background=in_init=errors=0;
    peak=0;
    CHECK(!new_memory_region(REGION_GFX1,0x3000,ROMREGION_DISPOSE));
    CHECK(!new_memory_region(REGION_GFX2,0x3000/5*8,ROMREGION_DISPOSE));
    CHECK(!new_memory_region(REGION_GFX3,0x7000,ROMREGION_DISPOSE));
    CHECK(!new_memory_region(REGION_GFX4,0x4000,0));
    for (i=0;i<0x3000;i++) memory_region(REGION_GFX1)[i]=(i*7+(i>>3)*13)&255;
    for (i=0;i<0x7000;i++) memory_region(REGION_GFX3)[i]=(i*11+(i>>5)*17)&255;
}
static void cleanup(void)
{
    unsigned i;
    for (i=0;i<MAX_MEMORY_REGIONS;i++) {
        unsigned type=machine.memory_region[i].type;
        if (type) free_memory_region(type);
    }
    free(auto_data);
    auto_data=NULL;
    live-=auto_size;
    auto_size=0;
    CHECK(live==0);
}
static void success(void)
{
    size_t i, j;
    UINT8 *text, *bg, *colours;
    UINT8 expected_colours[0x7000/2*3];
    setup();
    text=memory_region(REGION_GFX1);
    colours=memory_region(REGION_GFX3);
    for (i=0;i<0x7000/2;i++) {
        unsigned packet=colours[i*2] | (colours[i*2+1]<<8);
        for (j=0;j<3;j++) expected_colours[i*3+j]=(packet>>(j*5))&31;
    }
    in_init=1;
    pgm_init_graphics();
    CHECK(pgm_gfx_init_ok && !errors);
    CHECK(memory_region(REGION_GFX1)==text);
    CHECK(!(machine.memory_region[slot(REGION_GFX1)].flags & ROMREGION_DISPOSE));
    CHECK(!(machine.memory_region[slot(REGION_GFX2)].flags & ROMREGION_DISPOSE));
    CHECK(!memory_region(REGION_GFX3));
    CHECK(pgm_sprite_a_region_size==0x7000/2*3);
    CHECK(auto_size==pgm_sprite_a_region_size);
    CHECK(pgm_sprite_a_region_allocate==0x10000);
    CHECK(!memcmp(expected_colours,pgm_sprite_a_region,sizeof(expected_colours)));
    /* Same ratios as KOV's 12/19.2/28/16 MiB regions, scaled to KiB.
     * Peak is text + masks + packed colours + exact expanded colours. */
    CHECK(peak==0x3000+0x4000+0x7000+0x7000/2*3);
    bg=memory_region(REGION_GFX2);
    for (i=0;i<0x3000/5;i++) {
        uint64_t packet=0;
        for (j=0;j<5;j++) packet|=(uint64_t)text[i*5+j]<<(j*8);
        for (j=0;j<8;j++) CHECK(bg[i*8+j]==((packet>>(j*5))&31));
    }
    compare_layouts(old_pgm8_charlayout,pgm8_charlayout,text,0x3000);
    compare_layouts(old_pgm32_charlayout,pgm32_charlayout,bg,0x3000/5*8);
    for (i=0;i<0x20000;i++) {
        size_t wrapped=i & (pgm_sprite_a_region_allocate-1);
        unsigned expected=wrapped<auto_size ? expected_colours[wrapped] : 0;
        CHECK(pgm_sprite_colour(pgm_sprite_a_region,
            pgm_sprite_a_region_allocate-1,auto_size,i)==expected);
    }
    CHECK(pgm_sprite_colour(pgm_sprite_a_region,0xffff,auto_size,UINT32_MAX)==0);
    cleanup();
}
static void failures(void)
{
    setup(); fail_colour=1; in_init=1;
    pgm_init_graphics();
    CHECK(!pgm_gfx_init_ok && errors && !pgm_sprite_a_region);
    CHECK(!memory_region(REGION_GFX2) && memory_region(REGION_GFX3));
    cleanup();
    setup(); fail_background=1; in_init=1;
    pgm_init_graphics();
    CHECK(!pgm_gfx_init_ok && errors && pgm_sprite_a_region);
    CHECK(!memory_region(REGION_GFX2) && !memory_region(REGION_GFX3));
    cleanup();
    setup(); free_memory_region(REGION_GFX1); in_init=1;
    pgm_init_graphics();
    CHECK(!pgm_gfx_init_ok && errors);
    cleanup();
    setup(); free_memory_region(REGION_GFX2); in_init=1;
    pgm_init_graphics();
    CHECK(!pgm_gfx_init_ok && errors && !pgm_sprite_a_region);
    cleanup();
    setup(); free_memory_region(REGION_GFX3); in_init=1;
    pgm_init_graphics();
    CHECK(!pgm_gfx_init_ok && errors && !pgm_sprite_a_region);
    cleanup();
    setup();
    machine.memory_region[slot(REGION_GFX2)].length--;
    CHECK(!expand_32x32x5bpp() && errors);
    machine.memory_region[slot(REGION_GFX2)].length++;
    cleanup();
}
int main(void)
{
    success(); failures(); success();
    puts("PASS: PGM packed/raw pixels and pen masks, ownership, allocation peak/order,");
    puts("      sprite bounds/wrap, failed allocations and repeat initialisation");
    return 0;
}
"""


def function(source, signature):
    start = source.index(signature)
    body = source.index("{", start)
    depth = 1
    end = body + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end] + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    driver = (root / "src/drivers/pgm.c").read_text()
    draw = (root / "src/drawgfx.c").read_text()
    header = (root / "src/drawgfx.h").read_text()
    pgm_header = (root / "src/includes/pgm.h").read_text()

    # Free/recreate only EMPTY workspaces. Catch future ROM definitions that
    # add data to GFX2, where this optimisation would otherwise destroy it.
    roms = re.sub(r"/\*.*?\*/|//[^\n]*", "", driver, flags=re.S)
    workspaces = 0
    for block in re.findall(r"ROM_START\(.*?ROM_END", roms, re.S):
        regions = re.split(r"(?=ROM_REGION(?:16_BE|16_LE|32_BE|32_LE)?\s*\()", block)
        for region in regions:
            if "REGION_GFX2" in region:
                assert not re.search(r"ROM_(?:LOAD|COPY|FILL|CONTINUE|RELOAD)", region), region
                workspaces += 1
    assert workspaces >= 20, workspaces
    print(f"PASS: all {workspaces} PGM background regions are empty workspaces", flush=True)

    types = header[header.index("#define MAX_GFX_PLANES"):header.index("struct GfxDecodeInfo")]
    layouts = driver[driver.index("static struct GfxLayout pgm8_charlayout"):
                     driver.index("static struct GfxDecodeInfo")]
    old_layouts = ("#undef PGM_LOW_MEMORY\n#define PGM_LOW_MEMORY 0\n" +
                   layouts.replace("pgm8_charlayout", "old_pgm8_charlayout")
                   .replace("pgm32_charlayout", "old_pgm32_charlayout"))
    functions = "\n".join(function(draw, sig) for sig in (
        "static INLINE int readbit(", "static void calc_penusage(",
        "void decodechar(", "struct GfxElement *decodegfx(", "void freegfx("))
    init = driver[driver.index("static int expand_32x32x5bpp("):
                  driver.index("static void pgm_basic_init(")]
    source = (PREAMBLE + types + pgm_header + old_layouts +
              "#undef PGM_LOW_MEMORY\n#define PGM_LOW_MEMORY 1\n" + layouts +
              functions + init + TESTS)
    with tempfile.TemporaryDirectory(prefix="pgm-memory-") as tmp:
        test = Path(tmp) / "test.c"
        exe = Path(tmp) / "test"
        test.write_text(source)
        cmd = shlex.split(args.cc) + ["-O1", "-g", "-Wall", "-Wextra",
                                     "-Wno-sign-compare", "-Werror", "-D__PS3__"]
        if args.sanitize:
            cmd += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        subprocess.run(cmd + [str(test), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
