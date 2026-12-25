#!/usr/bin/env python3
"""Compile the driver's actual sprite walker, COP latch and DMA 0x14 tilemap
latching code against a tiny raster/tilemap test bed.

No ROM or PS3 SDK is needed. Pass --source - to check an older driver from
git show and verify that regressions fail before the fix.
"""

import argparse
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


PREAMBLE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
typedef unsigned char UINT8;
typedef unsigned short UINT16;
typedef unsigned int UINT32;
typedef signed char INT8;
typedef signed short INT16;
typedef signed int INT32;
typedef unsigned int offs_t;
typedef UINT8 data8_t;
#define UNUSEDARG __attribute__((unused))
#define WRITE_HANDLER(name) void name(UNUSEDARG offs_t offset, UNUSEDARG data8_t data)
#define READ_HANDLER(name) data8_t name(UNUSEDARG offs_t offset)
#define RAIDEN2_DEBUG 0
#define TRANSPARENCY_PEN 1
#define WIDTH 320
#define HEIGHT 240
#define BACKGROUND 0x3456
struct rectangle { int min_x, max_x, min_y, max_y; };
struct mame_bitmap { UINT16 pixels[HEIGHT][WIDTH]; };
struct GfxElement { int unused; };
struct MachineTest { struct GfxElement *gfx[3]; };
struct tilemap {
    const char *name;
    unsigned dirty_count;
    unsigned all_dirty_count;
    int last_dirty_tile;
};
static struct tilemap tm_bg = { "bg", 0, 0, -1 };
static struct tilemap tm_mid = { "mid", 0, 0, -1 };
static struct tilemap tm_fg = { "fg", 0, 0, -1 };
static struct tilemap tm_tx = { "tx", 0, 0, -1 };
static struct tilemap *background_layer = &tm_bg;
static struct tilemap *midground_layer = &tm_mid;
static struct tilemap *foreground_layer = &tm_fg;
static struct tilemap *text_layer = &tm_tx;
static UINT8 back_ram[0x800], fore_ram[0x800], mid_ram[0x800], text_ram[0x1000];
static unsigned char *back_data = back_ram, *fore_data = fore_ram, *mid_data = mid_ram;
static UINT8 *videoram = text_ram;
static int bg_bank, mid_bank, fg_bank, tx_bank;
static UINT8 r2_scroll[12];
static UINT16 r2_layer_enable;
static UINT16 r2_prg_bank;
static UINT8 fake_bank_rom[0x40000];
static UINT8 *r2_bank_rom = fake_bank_rom;
static struct GfxElement sprite_gfx;
static struct MachineTest machine = {{ NULL, NULL, &sprite_gfx }};
static struct MachineTest *Machine = &machine;
static UINT8 ram[0x1000], snapshot[0x1000];
static UINT8 *spriteram = ram, *buffered_spriteram = snapshot;
static size_t spriteram_size = sizeof(ram);
static UINT16 layers;
static int r2_video_enable(void) { return layers; }
static struct mame_bitmap bitmap;
static const struct rectangle visible = { 0, WIDTH - 1, 0, HEIGHT - 1 };
struct draw_call { int tile, color, flipx, flipy, x, y; };
static struct draw_call draws[4096];
static unsigned draw_count;
static unsigned sprite_latch_calls;
static struct { int gfx, tile, color, flags; } last_tile_info;
static void draw_sprites(struct mame_bitmap *, const struct rectangle *, int);

#define SET_TILE_INFO(GFX, CODE, COLOR, FLAGS) do { \
    last_tile_info.gfx = (GFX); \
    last_tile_info.tile = (CODE); \
    last_tile_info.color = (COLOR); \
    last_tile_info.flags = (FLAGS); \
} while (0);

#define r2_debug_access(a, v, w) ((void)0)
#define r2_debug_bank() ((void)0)

static UINT8 cpu_readmem20(UINT32 addr) { (void)addr; return 0; }
static void cpu_writemem20(UINT32 addr, UINT8 val) { (void)addr; (void)val; }
static void cpu_setbank(int bank, void *ptr) { (void)bank; (void)ptr; }
static int cpu_getactivecpu(void) { return 0; }

static void tilemap_mark_tile_dirty(struct tilemap *tm, int tile_index)
{
    if (!tm) return;
    tm->dirty_count++;
    tm->last_dirty_tile = tile_index;
}

static void tilemap_mark_all_tiles_dirty(struct tilemap *tm)
{
    if (!tm) return;
    tm->all_dirty_count++;
}

/* Same operation as generic video's buffer_spriteram_w handler. */
static WRITE_HANDLER(buffer_spriteram_w)
{
    sprite_latch_calls++;
    memcpy(buffered_spriteram, spriteram, spriteram_size);
}

static void latch(void)
{
    buffer_spriteram_w(0, 0);
}

static void render(int priority)
{
    latch();
    draw_sprites(&bitmap, &visible, priority);
}

#define CHECK(condition) do { if (!(condition)) { \
    fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #condition); \
    exit(1); } } while (0)

/* Use a nontransparent black tile 0. An empty sprite descriptor is not the
 * same thing as a decoded tile whose pixels all happen to be pen 15. */
static void drawgfx(struct mame_bitmap *dest, const struct GfxElement *gfx,
        unsigned code, unsigned color, int flipx, int flipy, int sx, int sy,
        const struct rectangle *cliprect, int transparency, int pen)
{
    int x, y;
    struct draw_call *call;
    CHECK(gfx == &sprite_gfx);
    CHECK(transparency == TRANSPARENCY_PEN && pen == 15);
    CHECK(draw_count < sizeof(draws) / sizeof(draws[0]));
    call = &draws[draw_count++];
    call->tile = code; call->color = color;
    call->flipx = flipx; call->flipy = flipy;
    call->x = sx; call->y = sy;
    for (y = sy; y < sy + 16; ++y)
        for (x = sx; x < sx + 16; ++x)
            if (x >= cliprect->min_x && x <= cliprect->max_x &&
                y >= cliprect->min_y && y <= cliprect->max_y)
                dest->pixels[y][x] = code ? (UINT16)(code | 1) : 0;
}

static void write_word(unsigned offset, unsigned value)
{
    ram[offset] = value & 0xff;
    ram[offset + 1] = (value >> 8) & 0xff;
}

static void sprite(unsigned offset, unsigned attr, unsigned code,
        unsigned x, unsigned y)
{
    write_word(offset, attr);
    write_word(offset + 2, code);
    write_word(offset + 4, x);
    write_word(offset + 6, y);
}

static void reset(void)
{
    int x, y;
    memset(ram, 0, sizeof(ram));
    memset(snapshot, 0, sizeof(snapshot));
    spriteram_size = sizeof(ram);
    draw_count = 0;
    layers = 0;
    for (y = 0; y < HEIGHT; ++y)
        for (x = 0; x < WIDTH; ++x)
            bitmap.pixels[y][x] = BACKGROUND;
}

/* ROT270: source (x,y) -> display (y, WIDTH - 1 - x). */
static UINT16 displayed_pixel(unsigned x, unsigned y)
{
    return bitmap.pixels[x][WIDTH - 1 - y];
}
"""

TESTS = r"""
int main(void)
{
    unsigned p, x, y;

    /* Empty/control entries may contain nonzero size, priority and colour.
     * Check all passes, including a stale entry beyond the first slot. */
    for (p = 0; p < 4; ++p)
    {
        reset();
        sprite(0, 0x7700 | (p << 6) | 0x38, 0, 0, 0);
        sprite(8, 0x7700 | (p << 6) | 0x38, 0, 128, 64);
        render(p);
        CHECK(draw_count == 0);
        for (y = 0; y < HEIGHT; ++y)
            for (x = 0; x < WIDTH; ++x)
                CHECK(bitmap.pixels[y][x] == BACKGROUND);
        CHECK(displayed_pixel(0, WIDTH - 1) == BACKGROUND);
    }
    puts("PASS: code-zero control/empty entries never draw a rotated corner block");

    /* Do not hide real sprites at the same location, palette or slot. */
    for (p = 0; p < 4; ++p)
    {
        reset();
        sprite(0, p << 6, 0x1234, 0, 0);
        render((p + 1) & 3);
        CHECK(draw_count == 0);
        draw_sprites(&bitmap, &visible, p);
        CHECK(draw_count == 1 && draws[0].tile == 0x1234);
        CHECK(draws[0].color == 0);
        CHECK(displayed_pixel(0, WIDTH - 1) != BACKGROUND);
    }
    puts("PASS: real sprites remain visible at the corner in all four priorities");

    reset();
    sprite(0, 0, 1, 0, 0);
    sprite(8, 0, 2, 0, 0);
    render(0);
    CHECK(draw_count == 2 && draws[0].tile == 2 && draws[1].tile == 1);

    reset();
    sprite(0, 0x1100, 0x1234, 64, 80);
    render(0);
    CHECK(draw_count == 4);
    CHECK(draws[0].tile == 0x1234 && draws[0].x == 64 && draws[0].y == 80);
    CHECK(draws[1].tile == 0x1235 && draws[1].x == 64 && draws[1].y == 96);
    CHECK(draws[2].tile == 0x1236 && draws[2].x == 80 && draws[2].y == 80);

    reset();
    sprite(0, 0x9900, 0x1234, 64, 80);
    render(0);
    CHECK(draw_count == 4 && draws[0].flipx && draws[0].flipy);
    CHECK(draws[0].x == 80 && draws[0].y == 96);
    CHECK(draws[3].x == 64 && draws[3].y == 80);

    /* Only the descriptor's initial code is a sentinel. A valid group that
     * wraps the 16-bit tile index must still expand both tiles. */
    reset();
    sprite(0, 0x0100, 0xffff, 32, 32);
    render(0);
    CHECK(draw_count == 2 && draws[0].tile == 0xffff && draws[1].tile == 0);
    puts("PASS: sprite order, multi-tile expansion, flips and tile-index wrap");

    reset();
    sprite(0, 0, 7, 0x1f8, 0x1f8);
    render(0);
    CHECK(draw_count == 1 && draws[0].x == -8 && draws[0].y == -8);
    CHECK(bitmap.pixels[0][0] == 7 && bitmap.pixels[8][8] == BACKGROUND);

    reset();
    sprite(0xff8, 0, 9, WIDTH - 1, HEIGHT - 1);
    render(0);
    CHECK(draw_count == 1 && bitmap.pixels[HEIGHT - 1][WIDTH - 1] == 9);

    reset();
    sprite(0, 0, 7, 0, 0);
    layers = 0x10;
    render(0);
    CHECK(draw_count == 0);
    puts("PASS: clipping, coordinate wrap, sprite-RAM bounds and layer disable");

    /* The CPU/COP may rewrite just half of a descriptor before display.
     * Neither this mixed record nor a complete next-frame record may leak
     * through without a write to the sprite-latch register. */
    reset();
    sprite(0x100, 0x00c0, 0x1234, 160, 0);
    draw_sprites(&bitmap, &visible, 3);
    CHECK(draw_count == 0); /* no latch yet */
    latch();
    write_word(0x102, 0x52ba); /* new opaque code, old edge coordinates */
    draw_sprites(&bitmap, &visible, 3);
    CHECK(draw_count == 1 && draws[0].tile == 0x1234);
    sprite(0x100, 0x00c0, 0x5678, 80, 80);
    draw_count = 0;
    draw_sprites(&bitmap, &visible, 3);
    CHECK(draw_count == 1 && draws[0].tile == 0x1234 && draws[0].y == 0);
    latch();
    draw_count = 0;
    draw_sprites(&bitmap, &visible, 3);
    CHECK(draw_count == 1 && draws[0].tile == 0x5678 && draws[0].y == 80);
    memset(ram, 0, sizeof(ram));
    latch();
    draw_count = 0;
    draw_sprites(&bitmap, &visible, 3);
    CHECK(draw_count == 0); /* the next latch retires old sprites */
    puts("PASS: partial/live sprite writes are invisible until the hardware latch");

    reset();
    sprite(0xff8, 0, 11, 16, 32);
    render(0);
    CHECK(draw_count == 1 && draws[0].tile == 11);
    spriteram_size = 7;
    draw_count = 0;
    draw_sprites(&bitmap, &visible, 0);
    CHECK(draw_count == 0);
    puts("PASS: complete latched list, including the final slot, and short-buffer guard");

    /* Verify single-pass priority bucketing matches 4-pass draw_sprites identically. */
    reset();
    sprite(0x000, 0x0000, 0x0000, 10, 10); /* zero-code skipped */
    sprite(0x008, 0x00c5, 0x1001, 20, 30); /* pri 3 */
    sprite(0x010, 0x0042, 0x1002, 40, 50); /* pri 1 */
    sprite(0x018, 0x0001, 0x1003, 60, 70); /* pri 0 */
    sprite(0x020, 0x0083, 0x1004, 80, 90); /* pri 2 */
    sprite(0x028, 0x00c6, 0x1005, 100, 110); /* pri 3, higher slot drawn first */
    latch();
    r2_build_sprite_buckets();
    for (p = 0; p < 4; ++p)
    {
        struct draw_call ref_draws[32];
        unsigned ref_cnt, k;
        draw_count = 0;
        draw_sprites(&bitmap, &visible, (int)p);
        ref_cnt = draw_count;
        CHECK(ref_cnt <= 32);
        memcpy(ref_draws, draws, ref_cnt * sizeof(ref_draws[0]));
        draw_count = 0;
        draw_sprites_bucket(&bitmap, &visible, (int)p);
        CHECK(draw_count == ref_cnt);
        for (k = 0; k < ref_cnt; ++k)
            CHECK(memcmp(&draws[k], &ref_draws[k], sizeof(ref_draws[0])) == 0);
    }
    puts("PASS: single-pass priority bucketing matches draw_sprites identically");

    /* Verify 0x068e triggers exactly one sprite latch per 16-bit write via r2_cop_w. */
    reset();
    r2_reset_cop();
    sprite_latch_calls = 0;
    sprite(0x20, 0x0000, 0x2222, 48, 64);
    r2_cop_w(0x68e - 0x400, 0x00); /* low byte only: must not latch yet */
    CHECK(sprite_latch_calls == 0);
    draw_sprites(&bitmap, &visible, 0);
    CHECK(draw_count == 0);
    r2_cop_w(0x68f - 0x400, 0x00); /* high byte completes 16-bit write: latch once */
    CHECK(sprite_latch_calls == 1);
    draw_sprites(&bitmap, &visible, 0);
    CHECK(draw_count == 1 && draws[0].tile == 0x2222);
    (void)r2_cop_r(0x68e - 0x400);
    (void)r2_dst1_r(0);
    puts("PASS: 0x068e latches sprites exactly once per 16-bit COP write");

    /* Verify COP DMA 0x14 tilemap latching:
     * 1) Pre-DMA boot writes pass directly through to display buffers.
     * 2) After first DMA 0x14, live work-RAM writes do not leak or mark dirty.
     * 3) Subsequent DMA 0x14 latches only changed tiles and updates get_*_tile_info.
     * 4) r2_state_postload resynchronizes buffers and restores latch state. */
    r2_reset_cop();
    memset(back_ram, 0, sizeof(back_ram));
    memset(fore_ram, 0, sizeof(fore_ram));
    memset(mid_ram,  0, sizeof(mid_ram));
    memset(text_ram, 0, sizeof(text_ram));
    memset(r2_back_buf, 0, sizeof(r2_back_buf));
    memset(r2_fore_buf, 0, sizeof(r2_fore_buf));
    memset(r2_mid_buf,  0, sizeof(r2_mid_buf));
    memset(r2_text_buf, 0, sizeof(r2_text_buf));
    r2_tilemap_latched = 0;
    bg_bank = 0; mid_bank = 1; fg_bank = 6; tx_bank = 0;
    tm_bg.dirty_count = tm_mid.dirty_count = tm_fg.dirty_count = tm_tx.dirty_count = 0;
    tm_bg.all_dirty_count = tm_mid.all_dirty_count = tm_fg.all_dirty_count = tm_tx.all_dirty_count = 0;

    /* Pre-DMA pass-through (boot/self-test compatibility). */
    raiden2_text_w(4, 0x34);
    raiden2_text_w(5, 0x12);
    CHECK(tm_tx.dirty_count == 2 && tm_tx.last_dirty_tile == 2);
    get_text_tile_info(2);
    CHECK(last_tile_info.tile == 0x234 && last_tile_info.color == 1);

    /* Trigger first COP DMA 0x14 via r2_cop_w (mode 0x14 at 0x47e, trigger at 0x6fc). */
    r2_cop_w(0x47e - 0x400, 0x14);
    r2_cop_w(0x47f - 0x400, 0x00);
    r2_cop_w(0x47a - 0x400, 0x7b);
    r2_cop_w(0x47b - 0x400, 0x02);
    r2_cop_w(0x6fc - 0x400, 0x00);
    r2_cop_w(0x6fd - 0x400, 0x00);
    CHECK(r2_tilemap_latched == 1 && r2_sprites_cur_start != 0);

    /* Post-DMA writes to foreground/background/midground/text stay isolated in work RAM. */
    tm_bg.dirty_count = tm_mid.dirty_count = tm_fg.dirty_count = tm_tx.dirty_count = 0;
    raiden2_background_w(10, 0x11); raiden2_background_w(11, 0x20);
    raiden2_foreground_w(12, 0x22); raiden2_foreground_w(13, 0x30);
    raiden2_midground_w(14, 0x33);  raiden2_midground_w(15, 0x40);
    raiden2_text_w(6, 0x44);        raiden2_text_w(7, 0x50);
    CHECK(tm_bg.dirty_count == 0 && tm_fg.dirty_count == 0 &&
          tm_mid.dirty_count == 0 && tm_tx.dirty_count == 0);
    get_fore_tile_info(6);
    CHECK(last_tile_info.tile == (6 << 12) && last_tile_info.color == 0x10);
    get_back_tile_info(5);
    CHECK(last_tile_info.tile == 0 && last_tile_info.color == 0);

    /* Next COP DMA 0x14 latches all four layers and marks only changed tiles dirty. */
    r2_cop_w(0x6fc - 0x400, 0x00);
    r2_cop_w(0x6fd - 0x400, 0x00);
    CHECK(tm_bg.dirty_count == 1 && tm_bg.last_dirty_tile == 5);
    CHECK(tm_fg.dirty_count == 1 && tm_fg.last_dirty_tile == 6);
    CHECK(tm_mid.dirty_count == 1 && tm_mid.last_dirty_tile == 7);
    CHECK(tm_tx.dirty_count == 1 && tm_tx.last_dirty_tile == 3);
    get_back_tile_info(5);
    CHECK(last_tile_info.tile == 0x011 && last_tile_info.color == 2);
    get_fore_tile_info(6);
    CHECK(last_tile_info.tile == ((6 << 12) | 0x022) && last_tile_info.color == 0x13);
    get_mid_tile_info(7);
    CHECK(last_tile_info.tile == ((1 << 12) | 0x033) && last_tile_info.color == 0x24);
    get_text_tile_info(3);
    CHECK(last_tile_info.tile == 0x044 && last_tile_info.color == 5);

    /* No-op DMA 0x14 when nothing changed must mark zero tiles dirty. */
    tm_bg.dirty_count = tm_mid.dirty_count = tm_fg.dirty_count = tm_tx.dirty_count = 0;
    r2_cop_w(0x6fc - 0x400, 0x00);
    r2_cop_w(0x6fd - 0x400, 0x00);
    CHECK(tm_bg.dirty_count == 0 && tm_fg.dirty_count == 0 &&
          tm_mid.dirty_count == 0 && tm_tx.dirty_count == 0);

    /* Save-state postload resynchronizes latched buffers and marks all layers dirty. */
    fore_ram[20] = 0x77; fore_ram[21] = 0x80;
    r2_tilemap_latched = 0;
    r2_sprites_cur_start = 0x0f40;
    r2_state_postload();
    CHECK(r2_tilemap_latched == 1);
    CHECK(tm_bg.all_dirty_count == 1 && tm_mid.all_dirty_count == 1 &&
          tm_fg.all_dirty_count == 1 && tm_tx.all_dirty_count == 1);
    get_fore_tile_info(10);
    CHECK(last_tile_info.tile == ((6 << 12) | 0x077) && last_tile_info.color == 0x18);

    /* Pre-DMA save state (r2_sprites_cur_start == 0) restores pass-through mode. */
    r2_sprites_cur_start = 0;
    r2_state_postload();
    CHECK(r2_tilemap_latched == 0);
    puts("PASS: COP DMA 0x14 tilemap latching, live-RAM isolation and postload resync");
    return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(
        Path(__file__).resolve().parents[1] / "src/drivers/raiden2.c"))
    parser.add_argument("--cop", default=None)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    source = sys.stdin.read() if args.source == "-" else Path(args.source).read_text()
    cop_path = Path(args.cop) if args.cop else (
        Path(__file__).resolve().parents[1] / "src/drivers/raiden2_cop.inc"
        if args.source == "-" else Path(args.source).with_name("raiden2_cop.inc")
    )
    cop_source = cop_path.read_text()

    # Validate real routing and VBLANK synchronization, not just stand-ins.
    map_text = source.split("static MEMORY_WRITE_START( raiden2_writemem )", 1)[1].split("MEMORY_END", 1)[0]
    entries = re.findall(r"\{\s*(0x[0-9a-f]+),\s*(0x[0-9a-f]+),\s*(\w+)", map_text)
    for address in (0x68e, 0x68f):
        handler = next(h for lo, hi, h in entries if int(lo, 16) <= address <= int(hi, 16))
        assert handler == "r2_cop_w", (hex(address), handler)
    assert re.search(r"case\s+0x68e:[^;]*buffer_spriteram_w", cop_source), "missing 0x68e latch in raiden2_cop.inc"
    assert re.search(r"case\s+0x14:[\s\S]*?r2_latch_tilemaps\s*\(\s*\)\s*;", cop_source), "missing DMA 0x14 tilemap latch"
    assert "MDRV_VBLANK_DURATION(DEFAULT_REAL_60HZ_VBLANK_DURATION)" in source
    assert "VIDEO_TYPE_RASTER | VIDEO_BUFFERS_SPRITERAM | VIDEO_UPDATE_AFTER_VBLANK" in source
    print("PASS: 0x068e routes via r2_cop_w (single 16-bit latch); DMA 0x14 and VBLANK sync enabled", flush=True)

    latch_start = source.index("static UINT8 r2_back_buf[0x800];")
    latch_end = source.index("#include \"raiden2_debug.h\"", latch_start)
    spr_start = source.index("static UINT16 r2_spr_word(")
    spr_end = source.index("VIDEO_START(raiden2)", spr_start)
    post_start = source.index("static void r2_state_postload(void)")
    post_end = source.index("static void r2_state_save_register(void)", post_start)

    with tempfile.TemporaryDirectory(prefix="raiden2-sprites-") as tmp:
        harness = Path(tmp) / "sprites.c"
        program = Path(tmp) / "sprites"
        harness.write_text(
            PREAMBLE
            + source[latch_start:latch_end]
            + cop_source
            + source[spr_start:spr_end]
            + source[post_start:post_end]
            + TESTS
        )
        command = shlex.split(args.cc) + ["-std=c99", "-O2", "-Wall", "-Wextra", "-Werror"]
        if args.sanitize:
            command += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        subprocess.run(command + [str(harness), "-o", str(program), "-lm"], check=True)
        return subprocess.run([str(program)]).returncode


if __name__ == "__main__":
    sys.exit(main())
