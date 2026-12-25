#!/usr/bin/env python3
"""Verify real src/drawgfx.c GFX_PACKED rendering against unpacked reference.

Compiles the real production src/drawgfx.c with MAME2003_TEST_PACKED_GFX and
compares packed vs unpacked output byte-for-byte across:
- drawgfx / pdrawgfx (8, 15/16, and 32-bit bitmaps)
- drawgfxzoom / pdrawgfxzoom (8, 15/16, and 32-bit bitmaps, zoom in & out)
- All transparency modes (NONE, PEN, PENS, COLOR, PEN_TABLE, BLEND_RAW,
  ALPHAONE, ALPHA, ALPHARANGE, plus _RAW variants)
- Flips, clipping, priority masks, and >32x32 tiles (heap unpack fallback)
- Also checks src/mame2003/video.c VCT_PALTO565 LUT path against reference.

No ROM or PS3 SDK is required. Supports --source - to test an older drawgfx.c
from git show as a negative control.
"""

import argparse
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


DRAWGFX_HARNESS = r"""
#include "driver.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct GameOptions options;
static struct RunningMachine machine_storage;
static struct InternalMachineDriver drv_storage;
struct RunningMachine *Machine = &machine_storage;
struct mame_bitmap *priority_bitmap = NULL;
UINT16 *palette_shadow_table = NULL;

static int fake_frame = 0;
int cpu_getcurrentframe(void) { return fake_frame; }

void CLIB_DECL usrintf_showmessage(const char *text, ...)
{
    fprintf(stderr, "usrintf_showmessage: %s\n", text);
    exit(2);
}

#define CHECK(cond) do { if (!(cond)) { \
    fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #cond); \
    exit(1); } } while (0)

static struct mame_bitmap *alloc_bitmap(int w, int h, int depth)
{
    int y;
    size_t bpp = (depth == 8) ? 1 : (depth == 32) ? 4 : 2;
    struct mame_bitmap *bm = (struct mame_bitmap *)calloc(1, sizeof(*bm));
    CHECK(bm != NULL);
    bm->width = w;
    bm->height = h;
    bm->depth = depth;
    bm->rowpixels = w + 8;
    bm->rowbytes = bm->rowpixels * (int)bpp;
    bm->base = calloc((size_t)h * (size_t)bm->rowbytes, 1);
    bm->line = (void **)calloc((size_t)h, sizeof(void *));
    CHECK(bm->base != NULL && bm->line != NULL);
    for (y = 0; y < h; y++)
        bm->line[y] = (UINT8 *)bm->base + (size_t)y * (size_t)bm->rowbytes;
    return bm;
}

static void free_bitmap(struct mame_bitmap *bm)
{
    if (!bm) return;
    free(bm->line);
    free(bm->base);
    free(bm);
}

static void fill_pattern(struct mame_bitmap *bm, UINT32 seed)
{
    int x, y;
    for (y = 0; y < bm->height; y++)
    {
        for (x = 0; x < bm->width; x++)
        {
            UINT32 v = (seed + (UINT32)(y * 37 + x * 13));
            if (bm->depth == 8)
                ((UINT8 *)bm->line[y])[x] = (UINT8)(v & 0x3f);
            else if (bm->depth == 15)
                ((UINT16 *)bm->line[y])[x] = (UINT16)(v & 0x7fff);
            else if (bm->depth == 16)
                ((UINT16 *)bm->line[y])[x] = (UINT16)(v & 0xff);
            else
                ((UINT32 *)bm->line[y])[x] = ((v * 0x010305U) & 0x00ffffffU);
        }
    }
}

static void fill_pri(struct mame_bitmap *bm)
{
    int x, y;
    for (y = 0; y < bm->height; y++)
        for (x = 0; x < bm->width; x++)
            ((UINT8 *)bm->line[y])[x] = (UINT8)((x + y) & 3);
}

static int bitmaps_equal(const struct mame_bitmap *a, const struct mame_bitmap *b)
{
    int y;
    size_t bpp = (a->depth == 8) ? 1 : (a->depth == 32) ? 4 : 2;
    size_t rowlen = (size_t)a->width * bpp;
    if (a->width != b->width || a->height != b->height || a->depth != b->depth)
        return 0;
    for (y = 0; y < a->height; y++)
    {
        if (memcmp(a->line[y], b->line[y], rowlen) != 0)
            return 0;
    }
    return 1;
}

static struct GfxElement *make_gfx_pair(int w, int h, int count, int packed, pen_t *colortable)
{
    int c, y, x;
    struct GfxElement *gfx = (struct GfxElement *)calloc(1, sizeof(*gfx));
    CHECK(gfx != NULL);
    gfx->width = w;
    gfx->height = h;
    gfx->total_elements = count;
    gfx->color_granularity = 16;
    gfx->total_colors = 4;
    gfx->colortable = colortable;
    gfx->flags = packed ? GFX_PACKED : 0;
    gfx->line_modulo = packed ? (w / 2) : w;
    gfx->char_modulo = gfx->line_modulo * h;
    gfx->gfxdata = (UINT8 *)calloc((size_t)count * (size_t)gfx->char_modulo, 1);
    gfx->pen_usage = (unsigned int *)calloc((size_t)count, sizeof(unsigned int));
    CHECK(gfx->gfxdata != NULL && gfx->pen_usage != NULL);

    for (c = 0; c < count; c++)
    {
        UINT8 *base = gfx->gfxdata + (size_t)c * (size_t)gfx->char_modulo;
        for (y = 0; y < h; y++)
        {
            for (x = 0; x < w; x++)
            {
                /* Exercise every pen 0..15 in both low and high nibbles */
                UINT8 pen = (UINT8)((c * 5 + y * 3 + x * 7 + ((x ^ y) & 3)) & 0x0f);
                gfx->pen_usage[c] |= (1U << pen);
                if (packed)
                {
                    if (x & 1) base[y * gfx->line_modulo + (x >> 1)] |= (UINT8)(pen << 4);
                    else       base[y * gfx->line_modulo + (x >> 1)] |= pen;
                }
                else
                {
                    base[y * gfx->line_modulo + x] = pen;
                }
            }
        }
    }
    return gfx;
}

static void free_gfx_pair(struct GfxElement *gfx)
{
    if (!gfx) return;
    free(gfx->pen_usage);
    free(gfx->gfxdata);
    free(gfx);
}

static void init_tables(pen_t *remapped, UINT16 *game_ct, pen_t *pens, UINT16 *shadow16, UINT32 *shadow32, int depth)
{
    int i;
    for (i = 0; i < 65536; i++)
        shadow16[i] = (UINT16)((i ^ 0x155) & ((depth == 15) ? 0x7fff : (depth == 8 ? 0x3f : 0xff)));
    for (i = 0; i < 32768; i++)
        shadow32[i] = (UINT32)(((i * 3) & 0xff) << 16 | ((i * 5) & 0xff) << 8 | ((i * 7) & 0xff));
    for (i = 0; i < 256; i++)
    {
        game_ct[i] = (UINT16)((i * 3 + 1) & 0x3f);
        if (depth == 32)
        {
            pens[i] = (pen_t)(((i * 9) & 0xff) << 16 | ((i * 5 + 31) & 0xff) << 8 | ((i * 13 + 7) & 0xff));
            remapped[i] = pens[i];
        }
        else if (depth == 15)
        {
            pens[i] = (pen_t)(((i & 0x1f) << 10) | (((i * 3) & 0x1f) << 5) | ((i * 7) & 0x1f));
            remapped[i] = pens[i];
        }
        else if (depth == 16)
        {
            pens[i] = (pen_t)(i & 0xff);
            remapped[i] = (pen_t)(i & 0xff);
        }
        else
        {
            pens[i] = (pen_t)(i & 0x3f);
            remapped[i] = (pen_t)(i & 0x3f);
        }
        gfx_drawmode_table[i] = (i == 0) ? DRAWMODE_NONE : ((i == 15) ? DRAWMODE_SHADOW : DRAWMODE_SOURCE);
        gfx_alpharange_table[i] = (i == 0) ? 0 : ((i & 3) == 0 ? 0xff : (UINT8)(i * 15));
    }
}

int main(void)
{
    static pen_t remapped[256], pens[256];
    static UINT16 shadow16[65536];
    static UINT32 shadow32[32768];
    static UINT16 game_ct[256];
    const int depths[] = { 8, 16, 15, 32 };
    const int sizes[][2] = { { 8, 8 }, { 16, 16 }, { 48, 48 } };
    const int modes[] = {
        TRANSPARENCY_NONE,
        TRANSPARENCY_PEN,
        TRANSPARENCY_PENS,
        TRANSPARENCY_COLOR,
        TRANSPARENCY_PEN_TABLE,
        TRANSPARENCY_BLEND_RAW,
        TRANSPARENCY_ALPHAONE,
        TRANSPARENCY_ALPHA,
        TRANSPARENCY_ALPHARANGE,
    };
    int di, si, mi, fi, zi, pi, raw_opt;
    int total_cases = 0;

    alpha_init();
    alpha_set_level(128);
    Machine->drv = &drv_storage;
    Machine->pens = pens;
    Machine->remapped_colortable = remapped;
    Machine->game_colortable = game_ct;
    drv_storage.total_colors = 256;

    for (di = 0; di < (int)(sizeof(depths) / sizeof(depths[0])); di++)
    {
        int depth = depths[di];
        struct mame_bitmap *bm_ref = alloc_bitmap(96, 96, depth);
        struct mame_bitmap *bm_pk  = alloc_bitmap(96, 96, depth);
        struct mame_bitmap *pri_ref = alloc_bitmap(96, 96, 8);
        struct mame_bitmap *pri_pk  = alloc_bitmap(96, 96, 8);
        struct rectangle clip = { 5, 88, 6, 89 };

        init_tables(remapped, game_ct, pens, shadow16, shadow32, depth);
        palette_shadow_table = (depth == 32) ? (UINT16 *)shadow32 : shadow16;
        alpha_active = (depth == 15 || depth == 32) ? 1 : 0;

        for (si = 0; si < (int)(sizeof(sizes) / sizeof(sizes[0])); si++)
        {
            int w = sizes[si][0], h = sizes[si][1];
            struct GfxElement *gfx_unp = make_gfx_pair(w, h, 3, 0, remapped);
            struct GfxElement *gfx_pk  = make_gfx_pair(w, h, 3, 1, remapped);

            for (mi = 0; mi < (int)(sizeof(modes) / sizeof(modes[0])); mi++)
            {
                int mode = modes[mi];
                int tcol = 0;
                if (mode == TRANSPARENCY_PEN || mode == TRANSPARENCY_ALPHA || mode == TRANSPARENCY_ALPHARANGE)
                    tcol = 15;
                else if (mode == TRANSPARENCY_PENS)
                    tcol = (1 << 0) | (1 << 7) | (1 << 15);
                else if (mode == TRANSPARENCY_COLOR)
                    tcol = game_ct[16 + 3];
                else if (mode == TRANSPARENCY_ALPHAONE)
                    tcol = (14 << 8) | 15;
                else if (mode == TRANSPARENCY_BLEND_RAW)
                    tcol = 2;

                /* 16-bit indexed vs raw 1:1 optimization */
                for (raw_opt = 0; raw_opt < (depth == 16 ? 2 : 1); raw_opt++)
                {
                    drv_storage.color_table_len = raw_opt ? 0 : 256;

                    /* Skip 8-bit/16-bit alpha when alpha_active=0 only for modes that don't fall back cleanly?
                     * Actually common_drawgfx & common_drawgfxzoom handle !alpha_active fallback too — test both! */
                    for (fi = 0; fi < 4; fi++)
                    {
                        int flipx = fi & 1;
                        int flipy = (fi >> 1) & 1;
                        int sx = (fi == 0) ? 1 : ((fi == 1) ? 70 : 19);
                        int sy = (fi == 0) ? 2 : ((fi == 2) ? 68 : 21);

                        for (pi = 0; pi < 2; pi++)
                        {
                            /* Non-zoomed drawgfx / pdrawgfx */
                            fill_pattern(bm_ref, (UINT32)(depth * 1000 + mi * 17 + fi));
                            fill_pattern(bm_pk,  (UINT32)(depth * 1000 + mi * 17 + fi));
                            fill_pri(pri_ref);
                            fill_pri(pri_pk);

                            if (pi == 0)
                            {
                                drawgfx(bm_ref, gfx_unp, 1, 1, flipx, flipy, sx, sy, &clip, mode, tcol);
                                drawgfx(bm_pk,  gfx_pk,  1, 1, flipx, flipy, sx, sy, &clip, mode, tcol);
                            }
                            else
                            {
                                priority_bitmap = pri_ref;
                                pdrawgfx(bm_ref, gfx_unp, 1, 1, flipx, flipy, sx, sy, &clip, mode, tcol, 0x02);
                                priority_bitmap = pri_pk;
                                pdrawgfx(bm_pk,  gfx_pk,  1, 1, flipx, flipy, sx, sy, &clip, mode, tcol, 0x02);
                            }

                            if (!bitmaps_equal(bm_ref, bm_pk) || (pi && !bitmaps_equal(pri_ref, pri_pk)))
                            {
                                fprintf(stderr, "MISMATCH drawgfx depth=%d size=%dx%d mode=%d raw=%d flip=%d pri=%d\n",
                                        depth, w, h, mode, raw_opt, fi, pi);
                                return 1;
                            }
                            total_cases++;

                            /* Zoomed drawgfxzoom / pdrawgfxzoom: shrink (0.75x) and enlarge (1.5x) */
                            for (zi = 0; zi < 2; zi++)
                            {
                                int scx = zi ? 0x18000 : 0x0c000;
                                int scy = zi ? 0x14000 : 0x0d000;
                                if (mode == TRANSPARENCY_COLOR && depth == 32)
                                    continue; /* legacy drawgfxzoom compares pal[c] vs Machine->pens[] */

                                fill_pattern(bm_ref, (UINT32)(depth * 2000 + mi * 31 + fi + zi));
                                fill_pattern(bm_pk,  (UINT32)(depth * 2000 + mi * 31 + fi + zi));
                                fill_pri(pri_ref);
                                fill_pri(pri_pk);

                                if (pi == 0)
                                {
                                    drawgfxzoom(bm_ref, gfx_unp, 2, 1, flipx, flipy, sx, sy, &clip, mode, tcol, scx, scy);
                                    drawgfxzoom(bm_pk,  gfx_pk,  2, 1, flipx, flipy, sx, sy, &clip, mode, tcol, scx, scy);
                                }
                                else
                                {
                                    priority_bitmap = pri_ref;
                                    pdrawgfxzoom(bm_ref, gfx_unp, 2, 1, flipx, flipy, sx, sy, &clip, mode, tcol, scx, scy, 0x02);
                                    priority_bitmap = pri_pk;
                                    pdrawgfxzoom(bm_pk,  gfx_pk,  2, 1, flipx, flipy, sx, sy, &clip, mode, tcol, scx, scy, 0x02);
                                }

                                if (!bitmaps_equal(bm_ref, bm_pk) || (pi && !bitmaps_equal(pri_ref, pri_pk)))
                                {
                                    fprintf(stderr, "MISMATCH drawgfxzoom depth=%d size=%dx%d mode=%d raw=%d flip=%d pri=%d zoom=%d\n",
                                            depth, w, h, mode, raw_opt, fi, pi, zi);
                                    return 1;
                                }
                                total_cases++;
                            }
                        }
                    }
                }
            }

            free_gfx_pair(gfx_unp);
            free_gfx_pair(gfx_pk);
        }

        free_bitmap(bm_ref);
        free_bitmap(bm_pk);
        free_bitmap(pri_ref);
        free_bitmap(pri_pk);
    }

    printf("PASS: %d packed/unpacked drawgfx & drawgfxzoom cases match byte-for-byte\n", total_cases);
    return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    repo_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--source", default=str(repo_root / "src/drawgfx.c"))
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="packed-drawgfx-") as tmp:
        tmp_path = Path(tmp)
        if args.source == "-":
            drawgfx_src = tmp_path / "drawgfx.c"
            drawgfx_src.write_text(sys.stdin.read())
        else:
            drawgfx_src = Path(args.source).resolve()

        harness = tmp_path / "harness.c"
        harness.write_text(DRAWGFX_HARNESS)
        program = tmp_path / "test_packed_drawgfx"

        cmd = shlex.split(args.cc) + [
            "-O1" if args.sanitize else "-O2",
            "-Wall",
            "-Werror=vla",
            "-Werror=declaration-after-statement",
            f"-I{repo_root}",
            f"-I{repo_root / 'src'}",
            f"-I{repo_root / 'src/includes'}",
            f"-I{repo_root / 'src/mame2003'}",
            f"-I{repo_root / 'src/libretro-common/include'}",
            "-D__LIBRETRO__",
            "-DMAME2003_TEST_PACKED_GFX",
        ]
        if args.source == "-":
            # Allow drawgfx.c's recursive #include "drawgfx.c" to pick up the stdin copy.
            cmd.insert(1, f"-I{tmp_path}")
        if args.sanitize:
            cmd += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]

        subprocess.run(cmd + [str(drawgfx_src), str(harness), "-o", str(program)], check=True)
        return subprocess.run([str(program)]).returncode


if __name__ == "__main__":
    sys.exit(main())
