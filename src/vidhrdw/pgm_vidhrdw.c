/*** Video *******************************************************************/
/* see drivers/pgm.c for notes on where improvements can be made */

#include "driver.h"
#include "includes/pgm.h"

extern data16_t *pgm_mainram, *pgm_bg_videoram, *pgm_tx_videoram, *pgm_videoregs, *pgm_rowscrollram;
static struct tilemap *pgm_tx_tilemap, *pgm_bg_tilemap;
static UINT16 *sprite_bitmap;
static data16_t *pgm_spritebufferram; /* buffered spriteram*/
static UINT8 sprite_row_dirty[224];
static int sprite_dirty_min_y = 224;
static int sprite_dirty_max_y = -1;

static INLINE unsigned pgm_popcount16(UINT16 x)
{
#if defined(__GNUC__) || defined(__clang__)
	return (unsigned)__builtin_popcount((unsigned)x);
#else
	x = (UINT16)((x & 0x5555U) + ((x >> 1) & 0x5555U));
	x = (UINT16)((x & 0x3333U) + ((x >> 2) & 0x3333U));
	x = (UINT16)((x & 0x0f0fU) + ((x >> 4) & 0x0f0fU));
	return (unsigned)((x + (x >> 8)) & 0x1fU);
#endif
}

static void pgm_clear_dirty_sprite_rows(void)
{
	int y;
	if (sprite_dirty_min_y > sprite_dirty_max_y)
		return;
	for (y = sprite_dirty_min_y; y <= sprite_dirty_max_y; y++)
	{
		if (sprite_row_dirty[y])
		{
			UINT64 *row64 = (UINT64 *)&sprite_bitmap[y * (448 + 32 + 32)];
			int i;
			for (i = 0; i < (448 + 32 + 32) / 4; i++)
				row64[i] = 0x0400040004000400ULL;
			sprite_row_dirty[y] = 0;
		}
	}
	sprite_dirty_min_y = 224;
	sprite_dirty_max_y = -1;
}

static INLINE void pgm_mark_sprite_row_dirty(int y)
{
	sprite_row_dirty[y] = 1;
	if (y < sprite_dirty_min_y) sprite_dirty_min_y = y;
	if (y > sprite_dirty_max_y) sprite_dirty_max_y = y;
}

/* Sprites - These are a pain! */


static void pgm_drawsprite(int wide, int high, int xpos, int ypos, int palt, int boffset, int flip)
{
	int xcnt, ycnt, xdrawpos, ydrawpos;

	const data8_t *bdata = memory_region(REGION_GFX4);
	size_t bdatasize = memory_region_length(REGION_GFX4) - 1;
	const data8_t *adata = pgm_sprite_a_region;
	size_t adatasize = pgm_sprite_a_region_allocate - 1;
	size_t colourbytes = pgm_sprite_a_region_size;
	UINT16 palt_base = (UINT16)(palt * 32);

	data16_t *dest;
	data16_t msk;
	data32_t aoffset;
	int yflip = flip & 0x02;
	int xflip = flip & 0x01;

	aoffset = (bdata[(boffset+3) & bdatasize] << 24) |
	          (bdata[(boffset+2) & bdatasize] << 16) |
	          (bdata[(boffset+1) & bdatasize] << 8)  |
	          (bdata[(boffset+0) & bdatasize] << 0);
	aoffset = (aoffset >> 2) * 3;
	boffset += 4; /* because the first dword is the a data offset */

	for (ycnt = 0; ycnt < high; ycnt++)
	{
		int row_wrote = 0;
		ydrawpos = ypos + (yflip ? (high - 1 - ycnt) : ycnt);

		/* Off-screen vertically: advance aoffset & boffset via popcount without pixel loops */
		if (ydrawpos < 0 || ydrawpos >= 224)
		{
			for (xcnt = 0; xcnt < wide; xcnt++)
			{
				msk = (data16_t)((bdata[(boffset+0) & bdatasize] << 8) | bdata[(boffset+1) & bdatasize]);
				if (msk != 0xffff)
					aoffset += pgm_popcount16((UINT16)~msk);
				boffset += 2;
			}
			continue;
		}

		for (xcnt = 0; xcnt < wide; xcnt++)
		{
			int bx = xflip ? (wide - 1 - xcnt) : xcnt;
			msk = (data16_t)((bdata[(boffset+0) & bdatasize] << 8) | bdata[(boffset+1) & bdatasize]);
			boffset += 2;

			if (msk == 0xffff)
				continue;

			xdrawpos = xpos + (bx * 16) + 32;
			if (xdrawpos <= 0 || xdrawpos >= 448 + 32)
			{
				aoffset += pgm_popcount16((UINT16)~msk);
				continue;
			}

			dest = &sprite_bitmap[xdrawpos + (448 + 32 + 32) * ydrawpos];
			row_wrote = 1;

			{
				size_t ao = aoffset & adatasize;
				int fast = (ao + 16 <= colourbytes) && (ao + 16 <= adatasize + 1);
				if (!xflip)
				{
					if (fast)
					{
						const data8_t *ap = adata + ao;
						if (!(msk & 0x0100)) { dest[0]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0200)) { dest[1]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0400)) { dest[2]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0800)) { dest[3]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x1000)) { dest[4]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x2000)) { dest[5]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x4000)) { dest[6]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x8000)) { dest[7]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0001)) { dest[8]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0002)) { dest[9]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0004)) { dest[10] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0008)) { dest[11] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0010)) { dest[12] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0020)) { dest[13] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0040)) { dest[14] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0080)) { dest[15] = *ap++ + palt_base; aoffset++; }
					}
					else
					{
						if (!(msk & 0x0100)) { dest[0]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0200)) { dest[1]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0400)) { dest[2]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0800)) { dest[3]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x1000)) { dest[4]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x2000)) { dest[5]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x4000)) { dest[6]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x8000)) { dest[7]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0001)) { dest[8]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0002)) { dest[9]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0004)) { dest[10] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0008)) { dest[11] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0010)) { dest[12] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0020)) { dest[13] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0040)) { dest[14] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0080)) { dest[15] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
					}
				}
				else
				{
					if (fast)
					{
						const data8_t *ap = adata + ao;
						if (!(msk & 0x0100)) { dest[15] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0200)) { dest[14] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0400)) { dest[13] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0800)) { dest[12] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x1000)) { dest[11] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x2000)) { dest[10] = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x4000)) { dest[9]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x8000)) { dest[8]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0001)) { dest[7]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0002)) { dest[6]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0004)) { dest[5]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0008)) { dest[4]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0010)) { dest[3]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0020)) { dest[2]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0040)) { dest[1]  = *ap++ + palt_base; aoffset++; }
						if (!(msk & 0x0080)) { dest[0]  = *ap++ + palt_base; aoffset++; }
					}
					else
					{
						if (!(msk & 0x0100)) { dest[15] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0200)) { dest[14] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0400)) { dest[13] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0800)) { dest[12] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x1000)) { dest[11] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x2000)) { dest[10] = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x4000)) { dest[9]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x8000)) { dest[8]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0001)) { dest[7]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0002)) { dest[6]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0004)) { dest[5]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0008)) { dest[4]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0010)) { dest[3]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0020)) { dest[2]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0040)) { dest[1]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
						if (!(msk & 0x0080)) { dest[0]  = pgm_sprite_colour(adata, adatasize, colourbytes, aoffset) + palt_base; aoffset++; }
					}
				}
			}
		}

		if (row_wrote)
			pgm_mark_sprite_row_dirty(ydrawpos);
	}
}

static UINT16 *pgm_sprite_source;

static void pgm_drawsprites(int priority)
{
	/* ZZZZ Zxxx xxxx xxxx
	   zzzz z-yy yyyy yyyy
	   -ffp pppp Pvvv vvvv
	   vvvv vvvv vvvv vvvv
	   wwww wwwh hhhh hhhh
	*/

	/* const UINT16 *finish = pgm_spritebufferram+0xa00; */
	const UINT16 *finish = pgm_spritebufferram+(0xa00/2);

	/* clear only rows touched by the previous sprite pass */
	pgm_clear_dirty_sprite_rows();

	while( pgm_sprite_source<finish )
	{
		int xpos = pgm_sprite_source[0] & 0x07ff;
		int ypos = pgm_sprite_source[1] & 0x03ff;
/*		int xzom = (pgm_sprite_source[0] & 0xf800) >> 11;*/
/*		int yzom = (pgm_sprite_source[1] & 0xf800) >> 11;*/
		int palt = (pgm_sprite_source[2] & 0x1f00) >> 8;
		int flip = (pgm_sprite_source[2] & 0x6000) >> 13;
		int boff = ((pgm_sprite_source[2] & 0x007f) << 16) | (pgm_sprite_source[3] & 0xffff);
		int wide = (pgm_sprite_source[4] & 0x7e00) >> 9;/* Killing Blade*/
		int high = pgm_sprite_source[4] & 0x01ff;
		int pri = (pgm_sprite_source[2] & 0x0080) >>  7;

		boff *= 2;
		if (xpos > 0x3ff) xpos -=0x800;
		if (ypos > 0x1ff) ypos -=0x400;

		if (high == 0) break; /* is this right? */

		if ((priority == 1) && (pri == 0)) break;

		pgm_drawsprite(wide, high, xpos, ypos, palt, boff, flip);

		pgm_sprite_source += 5;
	}
}

/* TX Layer */

WRITE16_HANDLER( pgm_tx_videoram_w )
{
	if (pgm_tx_videoram[offset] != data)
	{
		pgm_tx_videoram[offset] = data;
		tilemap_mark_tile_dirty(pgm_tx_tilemap,offset/2);
	}
}

static void get_pgm_tx_tilemap_tile_info(int tile_index)
{

/* 0x904000 - 0x90ffff is the Text Overlay Ram (pgm_tx_videoram)
	each tile uses 4 bytes, the tilemap is 64x128?

   the layer uses 4bpp 8x8 tiles from the 'T' roms
   colours from 0xA01000 - 0xA017FF

   scroll registers are at 0xB05000 (Y) and 0xB06000 (X)

	---- ---- ffpp ppp- nnnn nnnn nnnn nnnn

	n = tile number
	p = palette
	f = flip
*/
	int tileno,colour,flipyx; /*,game;*/

	tileno = pgm_tx_videoram[tile_index *2] & 0xffff;
	colour = (pgm_tx_videoram[tile_index*2+1] & 0x3e) >> 1;
	flipyx = (pgm_tx_videoram[tile_index*2+1] & 0xc0) >> 6;;

	if (tileno > 0xbfff) { tileno -= 0xc000 ; tileno += 0x20000; } /* not sure about this */

	SET_TILE_INFO(0,tileno,colour,TILE_FLIPYX(flipyx))
}

/* BG Layer */

WRITE16_HANDLER( pgm_bg_videoram_w )
{
	if (pgm_bg_videoram[offset] != data)
	{
		pgm_bg_videoram[offset] = data;
		tilemap_mark_tile_dirty(pgm_bg_tilemap,offset/2);
	}
}

static void get_pgm_bg_tilemap_tile_info(int tile_index)
{
	/* pretty much the same as tx layer */

	int tileno,colour,flipyx;

	tileno = pgm_bg_videoram[tile_index *2] & 0xffff;
	if (tileno > 0x7ff) tileno+=0x1000; /* Tiles 0x800+ come from the GAME Roms */
	colour = (pgm_bg_videoram[tile_index*2+1] & 0x3e) >> 1;
	flipyx = (pgm_bg_videoram[tile_index*2+1] & 0xc0) >> 6;;

	SET_TILE_INFO(1,tileno,colour,TILE_FLIPYX(flipyx))
}



/*** Video - Start / Update ****************************************************/

VIDEO_START( pgm )
{
	if (!pgm_gfx_init_ok)
	{
		log_cb(RETRO_LOG_ERROR, LOGPRE "PGM: graphics initialisation failed; aborting load\n");
		return 1;
	}
	pgm_tx_tilemap= tilemap_create(get_pgm_tx_tilemap_tile_info,tilemap_scan_rows,TILEMAP_TRANSPARENT, 8, 8,64,32);
	if (!pgm_tx_tilemap) return 1;
	tilemap_set_transparent_pen(pgm_tx_tilemap,15);

/*	pgm_bg_tilemap = tilemap_create(get_pgm_bg_tilemap_tile_info,tilemap_scan_rows,TILEMAP_TRANSPARENT, 32, 32,64,64); */
	pgm_bg_tilemap = tilemap_create(get_pgm_bg_tilemap_tile_info,tilemap_scan_rows,TILEMAP_TRANSPARENT, 32, 32,64,16);
	if (!pgm_bg_tilemap) return 1;
	tilemap_set_transparent_pen(pgm_bg_tilemap,31);
/*	tilemap_set_scroll_rows(pgm_bg_tilemap,64*32); */
	tilemap_set_scroll_rows(pgm_bg_tilemap,16*32);

	pgm_spritebufferram = auto_malloc (0xa00);
	if (!pgm_spritebufferram) return 1;
	memset(pgm_spritebufferram, 0, 0xa00);

	sprite_bitmap		= auto_malloc((448+32+32) * 224 * sizeof(UINT16));
	if (!sprite_bitmap) return 1;
	{
		int i;
		for (i = 0; i < (448+32+32) * 224; i++)
			sprite_bitmap[i] = 0x400;
	}
	memset(sprite_row_dirty, 0, sizeof(sprite_row_dirty));
	sprite_dirty_min_y = 224;
	sprite_dirty_max_y = -1;

	return 0;
}

static void pgm_copy_dirty_sprite_rows(struct mame_bitmap *bitmap)
{
	int y;
	if (sprite_dirty_min_y > sprite_dirty_max_y)
		return;
	for (y = sprite_dirty_min_y; y <= sprite_dirty_max_y; y++)
	{
		if (sprite_row_dirty[y])
			draw_scanline16(bitmap, 0, y, 448, &sprite_bitmap[y * (448+32+32)+32], Machine->pens, 0x400);
	}
}

VIDEO_UPDATE( pgm )
{
	int y;

	fillbitmap(bitmap,get_black_pen(),&Machine->visible_area);

	pgm_sprite_source = pgm_spritebufferram;
	pgm_drawsprites(1);

	/* copy only touched sprite rows to the screen */
	pgm_copy_dirty_sprite_rows(bitmap);

	tilemap_set_scrolly(pgm_bg_tilemap,0, pgm_videoregs[0x2000/2]);

	for (y = 0; y < 224; y++)
		/*tilemap_set_scrollx(pgm_bg_tilemap,(y+pgm_videoregs[0x2000/2])&0x7ff, pgm_videoregs[0x3000/2]+pgm_rowscrollram[y]); */
        tilemap_set_scrollx(pgm_bg_tilemap,(y+pgm_videoregs[0x2000/2])&0x1ff, pgm_videoregs[0x3000/2]+pgm_rowscrollram[y]);
	
	tilemap_draw(bitmap,cliprect,pgm_bg_tilemap,0,0);

	pgm_drawsprites(0);
	/* copy only touched sprite rows to the screen */
	pgm_copy_dirty_sprite_rows(bitmap);

	tilemap_set_scrolly(pgm_tx_tilemap,0, pgm_videoregs[0x5000/2]);
	tilemap_set_scrollx(pgm_tx_tilemap,0, pgm_videoregs[0x6000/2]); /* Check*/
	tilemap_draw(bitmap,cliprect,pgm_tx_tilemap,0,0);
}

VIDEO_EOF( pgm )
{
	/* first 0xa00 of main ram = sprites, seems to be buffered, DMA? */
	memcpy(pgm_spritebufferram,pgm_mainram,0xa00);
}
