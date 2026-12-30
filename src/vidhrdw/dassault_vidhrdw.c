/***************************************************************************

   Desert Assault Video emulation - Bryan McPhail, mish@tendril.co.uk

****************************************************************************/

#include "driver.h"
#include "vidhrdw/generic.h"
#include "deco16ic.h"

/******************************************************************************/

static void dassault_drawsprites(struct mame_bitmap *bitmap, int pf_priority)
{
	int x,y,sprite,colour,multi,fx,fy,inc,flash,mult;
	int offs, bank;
	const data16_t *spritebase;
	const struct rectangle *vis = &Machine->visible_area;
	const int cur_frame_odd = cpu_getcurrentframe() & 1;
	const int flipped = flip_screen;
	const int pri_mode = pf_priority & 3;
	const int bank1_pmask = (pri_mode == 1) ? 16 : 64;
	static const UINT8 bank0_pmask_lut[4] = { 128, 32, 8, 1 };

	/* Have to loop over the two sprite sources */
	for (bank=0; bank<2; bank++)
	{
		const struct GfxElement *gfx;
		const UINT32 spr_mask = 1u << bank;

		/* Draw the main spritebank after the other one */
		if (bank==0)
		{
			spritebase=buffered_spriteram16;
			gfx=Machine->gfx[3];
		}
		else
		{
			spritebase=buffered_spriteram16_2;
			gfx=Machine->gfx[4];
		}

		for (offs = 0x800-4;offs >= 0; offs -= 4)
		{
			int trans, pmask, y_top, y_bot;
			data16_t word_y, word_x;

			sprite = spritebase[offs+1] & 0x7fff;
			if (!sprite) continue;

			word_y = spritebase[offs];
			flash = word_y & 0x1000;
			if (flash && cur_frame_odd) continue;

			word_x = spritebase[offs+2];
			x = word_x & 0x01ff;
			y = word_y & 0x01ff;
			if (x >= 320) x -= 512;
			if (y >= 256) y -= 512;
			x = 304 - x;
			y = 240 - y;

			multi = (1 << ((word_y & 0x0600) >> 9)) - 1;	/* 1x, 2x, 4x, 8x height */

			if (flipped) {
				y = 240 - y;
				x = 304 - x;
				mult = 16;
				y_top = y;
				y_bot = y + mult * multi + 15;
			}
			else {
				mult = -16;
				y_top = y + mult * multi;
				y_bot = y + 15;
			}

			/* Cull completely off-screen sprite columns before entering deco16_pdrawgfx */
			if (x > vis->max_x || x + 15 < vis->min_x || y_bot < vis->min_y || y_top > vis->max_y)
				continue;

			/* Alpha on chip 2 only */
			trans = (bank == 1 && (word_x & 0xc000)) ? TRANSPARENCY_ALPHA : TRANSPARENCY_PEN;
			colour = (word_x >> 9) & 0x1f;
			if (word_y & 0x8000) colour += 32;

			fx = word_y & 0x2000;
			fy = word_y & 0x4000;

			sprite &= ~multi;
			if (fy)
				inc = -1;
			else
			{
				sprite += multi;
				inc = 1;
			}

			if (flipped) {
				fx = !fx;
				fy = !fy;
			}

			/* Priority */
			if (bank == 0)
				pmask = bank0_pmask_lut[word_x >> 14];
			else
				pmask = bank1_pmask;

			while (multi >= 0)
			{
				int sy = y + mult * multi;
				if (sy <= vis->max_y && sy + 15 >= vis->min_y)
				{
					deco16_pdrawgfx(bitmap, gfx,
							sprite - multi * inc,
							colour,
							fx, fy,
							x, sy,
							vis, trans, 0, pmask, spr_mask, 1);
				}

				multi--;
			}
		}
	}
}

/******************************************************************************/

static int dassault_bank_callback(const int bank)
{
	return ((bank>>4)&0xf)<<12;
}

VIDEO_START( dassault )
{
	if (deco16_2_video_init(0))
		return 1;

	deco16_set_tilemap_bank_callback(0,dassault_bank_callback);
	deco16_set_tilemap_bank_callback(1,dassault_bank_callback);
	deco16_set_tilemap_bank_callback(2,dassault_bank_callback);
	deco16_set_tilemap_bank_callback(3,dassault_bank_callback);

	alpha_set_level(0x80);

	return 0;
}

/******************************************************************************/

VIDEO_UPDATE( dassault )
{
	/* Update tilemaps */
	flip_screen_set( deco16_pf12_control[0]&0x80 );
	deco16_pf12_update(deco16_pf1_rowscroll,deco16_pf2_rowscroll);
	deco16_pf34_update(deco16_pf3_rowscroll,deco16_pf4_rowscroll);

	/* Draw playfields/update priority bitmap */
	deco16_clear_sprite_priority_bitmap();
	fillbitmap(priority_bitmap,0,&Machine->visible_area);
	if (!(deco16_pf34_control[5] & 0x8000))
		fillbitmap(bitmap,Machine->pens[3072],&Machine->visible_area);
	deco16_tilemap_4_draw(bitmap,cliprect,TILEMAP_IGNORE_TRANSPARENCY,0);

	/* The middle playfields can be swapped priority-wise */
	if ((deco16_priority&3)==0) {
		deco16_tilemap_2_draw(bitmap,cliprect,0,2);
		deco16_tilemap_3_draw(bitmap,cliprect,0,16);
	} else if ((deco16_priority&3)==1) {
		deco16_tilemap_3_draw(bitmap,cliprect,0,2);
		deco16_tilemap_2_draw(bitmap,cliprect,0,64);
	} else if ((deco16_priority&3)==3) {
		deco16_tilemap_3_draw(bitmap,cliprect,0,2);
		deco16_tilemap_2_draw(bitmap,cliprect,0,16);
	} else {
		/* Unused */
	}

	/* Draw sprites - two sprite generators, with selectable priority */
	dassault_drawsprites(bitmap,deco16_priority);
	deco16_tilemap_1_draw(bitmap,cliprect,0,0);
}
