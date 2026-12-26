/***************************************************************************

  vidhrdw.c

  Functions to emulate the video hardware of the machine.


Graphics information:

0x00000 - 0xdfff    : Blocks of sprite data, each 0x80 bytes:
    Each 0x80 block is made up of 0x20 double words, their format is:
    Word: Sprite number (16 bits)
    Byte: Palette number (8 bits)
    Byte: Bit 0: X flip
          Bit 1: Y flip
          Bit 2: Automatic animation flag (4 tiles?)
          Bit 3: Automatic animation flag (8 tiles?)
          Bit 4: MSB of sprite number (confirmed, Karnov_r, Mslug). See note.
          Bit 5: MSB of sprite number (MSlug2)
          Bit 6: MSB of sprite number (Kof97)
          Bit 7: Unknown for now

    Each double word sprite is drawn directly underneath the previous one,
    based on the starting coordinates.

0x0e000 - 0x0ea00   : Front plane fix tiles (8*8), 2 bytes each

0x10000: Control for sprites banks, arranged in words

    Bit 0 to 3 - Y zoom LSB
    Bit 4 to 7 - Y zoom MSB (ie, 1 byte for Y zoom).
    Bit 8 to 11 - X zoom, 0xf is full size (no scale).
    Bit 12 to 15 - Unknown, probably unused

0x10400: Control for sprite banks, arranged in words

    Bit 0 to 5: Number of sprites in this bank (see note below).
    Bit 6 - If set, this bank is placed to right of previous bank (same Y-coord).
    Bit 7 to 15 - Y position for sprite bank.

0x10800: Control for sprite banks, arranged in words
    Bit 0 to 5: Unknown
    Bit 7 to 15 - X position for sprite bank.

Notes:

* If rom set has less than 0x10000 tiles then msb of tile must be ignored
(see Magician Lord).

***************************************************************************/

#include "driver.h"
#include "common.h"
#include "usrintrf.h"
#include "vidhrdw/generic.h"
#include "neogeo.h"
#include "state.h"

static UINT16 *neogeo_vidram16;
static UINT16 *neogeo_paletteram16;	/* pointer to 1 of the 2 palette banks */
static UINT16 *neogeo_palettebank[2]; /* 0x100*16 2 byte palette entries */
static INT32 neogeo_palette_index;
static UINT16 neogeo_vidram16_modulo;
static UINT16 neogeo_vidram16_offset;
static int high_tile;
static int vhigh_tile;
static int vvhigh_tile;
static int no_of_tiles;
static unsigned int no_of_tiles_mask;
static INT32 fix_bank;
static UINT16 neogeo_uploaded_palette[0x2000 >> 1];
static int neogeo_palette_uploaded_valid;
static UINT8 zoomx_lo_cnt[16];
static UINT8 zoomx_hi_cnt[16];
static UINT8 zoomx_norm_lo_sh[16][8];
static UINT8 zoomx_norm_hi_sh[16][8];
static UINT8 zoomx_flip_lo_sh[16][8];
static UINT8 zoomx_flip_hi_sh[16][8];


static UINT8 *memory_region_gfx4;
static UINT8 *memory_region_gfx3;

void neogeo_set_lower_resolution( void )
{
	/* the neogeo has a display resolution of 320 pixels wide,
      however, a large amount of the software produced for the
      system expects the visible display width to be 304 pixels
      and displays garbage in the left and right most 8 pixel
      columns.

      this function changes the resolution of the games known
      to display garbage, thus hiding it.  this is done here
      as not to misrepresent the real neogeo resolution in the
      data output from MAME

      I don't like to do this, but I don't like the idea of the
      bug reports we'd get if we didn't
    */

	if (!strcmp(Machine->gamedrv->name,"nam1975") ||
		!strcmp(Machine->gamedrv->name,"tpgolf") ||
		!strcmp(Machine->gamedrv->name,"mahretsu") ||
		!strcmp(Machine->gamedrv->name,"ridhero") ||
		!strcmp(Machine->gamedrv->name,"ridheroh") ||
		!strcmp(Machine->gamedrv->name,"alpham2") ||
		!strcmp(Machine->gamedrv->name,"cyberlip") ||
		!strcmp(Machine->gamedrv->name,"superspy") ||
		!strcmp(Machine->gamedrv->name,"mutnat") ||
		!strcmp(Machine->gamedrv->name,"kotm") ||
		!strcmp(Machine->gamedrv->name,"kotmh") ||
		!strcmp(Machine->gamedrv->name,"burningf") ||
		!strcmp(Machine->gamedrv->name,"burningh") ||
		!strcmp(Machine->gamedrv->name,"lbowling") ||
		!strcmp(Machine->gamedrv->name,"gpilots") ||
		!strcmp(Machine->gamedrv->name,"joyjoy") ||
		!strcmp(Machine->gamedrv->name,"quizdais") ||
		!strcmp(Machine->gamedrv->name,"lresort") ||
		!strcmp(Machine->gamedrv->name,"legendos") ||
		!strcmp(Machine->gamedrv->name,"2020bb") ||
		!strcmp(Machine->gamedrv->name,"2020bba") ||
		!strcmp(Machine->gamedrv->name,"2020bbh") ||
		!strcmp(Machine->gamedrv->name,"socbrawl") ||
		!strcmp(Machine->gamedrv->name,"roboarmy") ||
		!strcmp(Machine->gamedrv->name,"roboarma") ||
		!strcmp(Machine->gamedrv->name,"fbfrenzy") ||
		!strcmp(Machine->gamedrv->name,"kotm2") ||
		!strcmp(Machine->gamedrv->name,"sengoku2") ||
		!strcmp(Machine->gamedrv->name,"bstars2") ||
		!strcmp(Machine->gamedrv->name,"aof") ||
		!strcmp(Machine->gamedrv->name,"ssideki") ||
		!strcmp(Machine->gamedrv->name,"kof94") ||
		!strcmp(Machine->gamedrv->name,"aof2") ||
		!strcmp(Machine->gamedrv->name,"aof2a") ||
		!strcmp(Machine->gamedrv->name,"savagere") ||
		!strcmp(Machine->gamedrv->name,"kof95") ||
		!strcmp(Machine->gamedrv->name,"kof95a") ||
		!strcmp(Machine->gamedrv->name,"samsho3") ||
		!strcmp(Machine->gamedrv->name,"samsho3a") ||
		!strcmp(Machine->gamedrv->name,"fswords") ||
		!strcmp(Machine->gamedrv->name,"aof3") ||
		!strcmp(Machine->gamedrv->name,"aof3k") ||
		!strcmp(Machine->gamedrv->name,"kof96") ||
		!strcmp(Machine->gamedrv->name,"kof96h") ||
		!strcmp(Machine->gamedrv->name,"kizuna") ||
		!strcmp(Machine->gamedrv->name,"kof97") ||
		!strcmp(Machine->gamedrv->name,"kof97a") ||
		!strcmp(Machine->gamedrv->name,"kof97pls") ||
		!strcmp(Machine->gamedrv->name,"kog") ||
		!strcmp(Machine->gamedrv->name,"irrmaze") ||
		!strcmp(Machine->gamedrv->name,"mslug2") ||
		!strcmp(Machine->gamedrv->name,"kof98") ||
		!strcmp(Machine->gamedrv->name,"kof98k") ||
		!strcmp(Machine->gamedrv->name,"kof98n") ||
		!strcmp(Machine->gamedrv->name,"mslugx") ||
		!strcmp(Machine->gamedrv->name,"kof99") ||
		!strcmp(Machine->gamedrv->name,"kof99a") ||
		!strcmp(Machine->gamedrv->name,"kof99e") ||
		!strcmp(Machine->gamedrv->name,"kof99n") ||
		!strcmp(Machine->gamedrv->name,"kof99p") ||
		!strcmp(Machine->gamedrv->name,"mslug3") ||
		!strcmp(Machine->gamedrv->name,"mslug3n") ||
		!strcmp(Machine->gamedrv->name,"kof2000") ||
		!strcmp(Machine->gamedrv->name,"kof2000n") ||
		!strcmp(Machine->gamedrv->name,"zupapa") ||
		!strcmp(Machine->gamedrv->name,"kof2001") ||
		!strcmp(Machine->gamedrv->name,"kof2001h") ||
		!strcmp(Machine->gamedrv->name,"cthd2003") ||
		!strcmp(Machine->gamedrv->name,"ct2k3sp") ||
		!strcmp(Machine->gamedrv->name,"kof2002") ||
		!strcmp(Machine->gamedrv->name,"kf2k2pls") ||
		!strcmp(Machine->gamedrv->name,"kf2k2pla") ||
		!strcmp(Machine->gamedrv->name,"kf2k2mp") ||
		!strcmp(Machine->gamedrv->name,"kf2k2mp2") ||
		!strcmp(Machine->gamedrv->name,"kof10th") ||
		!strcmp(Machine->gamedrv->name,"kf2k5uni") ||
		!strcmp(Machine->gamedrv->name,"kf10thep") ||
		!strcmp(Machine->gamedrv->name,"kof2k4se") ||
		!strcmp(Machine->gamedrv->name,"mslug5") ||
		!strcmp(Machine->gamedrv->name,"ms5plus") ||
		!strcmp(Machine->gamedrv->name,"svcpcb") ||
		!strcmp(Machine->gamedrv->name,"svc") ||
		!strcmp(Machine->gamedrv->name,"svcboot") ||
		!strcmp(Machine->gamedrv->name,"svcplus") ||
		!strcmp(Machine->gamedrv->name,"svcplusa") ||
		!strcmp(Machine->gamedrv->name,"svcsplus") ||
		!strcmp(Machine->gamedrv->name,"samsho5") ||
		!strcmp(Machine->gamedrv->name,"samsho5h") ||
		!strcmp(Machine->gamedrv->name,"samsho5b") ||
		!strcmp(Machine->gamedrv->name,"kf2k3pcb") ||
		!strcmp(Machine->gamedrv->name,"kof2003") ||
		!strcmp(Machine->gamedrv->name,"kf2k3bl") ||
		!strcmp(Machine->gamedrv->name,"kf2k3bla") ||
		!strcmp(Machine->gamedrv->name,"kf2k3pl") ||
		!strcmp(Machine->gamedrv->name,"kf2k3upl") ||
		!strcmp(Machine->gamedrv->name,"samsh5sp") ||
		!strcmp(Machine->gamedrv->name,"samsh5sh") ||
		!strcmp(Machine->gamedrv->name,"samsh5sn") ||
		!strcmp(Machine->gamedrv->name,"ncombat") ||
		!strcmp(Machine->gamedrv->name,"ncombata") ||
		!strcmp(Machine->gamedrv->name,"crsword") ||
		!strcmp(Machine->gamedrv->name,"ncommand") ||
		!strcmp(Machine->gamedrv->name,"wh2") ||
		!strcmp(Machine->gamedrv->name,"wh2j") ||
		!strcmp(Machine->gamedrv->name,"aodk") ||
		!strcmp(Machine->gamedrv->name,"mosyougi") ||
		!strcmp(Machine->gamedrv->name,"overtop") ||
		!strcmp(Machine->gamedrv->name,"twinspri") ||
		!strcmp(Machine->gamedrv->name,"zintrckb") ||
		!strcmp(Machine->gamedrv->name,"spinmast") ||
		!strcmp(Machine->gamedrv->name,"wjammers") ||
		!strcmp(Machine->gamedrv->name,"karnovr") ||
		!strcmp(Machine->gamedrv->name,"strhoop") ||
		!strcmp(Machine->gamedrv->name,"ghostlop") ||
		!strcmp(Machine->gamedrv->name,"magdrop2") ||
		!strcmp(Machine->gamedrv->name,"magdrop3") ||
		!strcmp(Machine->gamedrv->name,"gururin") ||
		!strcmp(Machine->gamedrv->name,"miexchng") ||
		!strcmp(Machine->gamedrv->name,"panicbom") ||
		!strcmp(Machine->gamedrv->name,"neobombe") ||
		!strcmp(Machine->gamedrv->name,"minasan") ||
		!strcmp(Machine->gamedrv->name,"bakatono") ||
		!strcmp(Machine->gamedrv->name,"turfmast") ||
		!strcmp(Machine->gamedrv->name,"mslug") ||
		!strcmp(Machine->gamedrv->name,"zedblade") ||
		!strcmp(Machine->gamedrv->name,"viewpoin") ||
		!strcmp(Machine->gamedrv->name,"quizkof") ||
		!strcmp(Machine->gamedrv->name,"pgoal") ||
		!strcmp(Machine->gamedrv->name,"shocktro") ||
		!strcmp(Machine->gamedrv->name,"shocktra") ||
		!strcmp(Machine->gamedrv->name,"shocktr2") ||
		!strcmp(Machine->gamedrv->name,"lans2004") ||
		!strcmp(Machine->gamedrv->name,"galaxyfg") ||
		!strcmp(Machine->gamedrv->name,"wakuwak7") ||
		!strcmp(Machine->gamedrv->name,"pbobbl2n") ||
		!strcmp(Machine->gamedrv->name,"pnyaa") ||
		!strcmp(Machine->gamedrv->name,"marukodq") ||
		!strcmp(Machine->gamedrv->name,"gowcaizr") ||
		!strcmp(Machine->gamedrv->name,"sdodgeb") ||
		!strcmp(Machine->gamedrv->name,"tws96") ||
		!strcmp(Machine->gamedrv->name,"preisle2") ||
		!strcmp(Machine->gamedrv->name,"fightfev") ||
		!strcmp(Machine->gamedrv->name,"fightfva") ||
		!strcmp(Machine->gamedrv->name,"popbounc") ||
		!strcmp(Machine->gamedrv->name,"androdun") ||
		!strcmp(Machine->gamedrv->name,"puzzledp") ||
		!strcmp(Machine->gamedrv->name,"neomrdo") ||
		!strcmp(Machine->gamedrv->name,"goalx3") ||
		!strcmp(Machine->gamedrv->name,"neodrift") ||
		!strcmp(Machine->gamedrv->name,"puzzldpr") ||
		!strcmp(Machine->gamedrv->name,"flipshot") ||
		!strcmp(Machine->gamedrv->name,"ctomaday") ||
		!strcmp(Machine->gamedrv->name,"ganryu") ||
		!strcmp(Machine->gamedrv->name,"bangbead") ||
		!strcmp(Machine->gamedrv->name,"mslug4") ||
		!strcmp(Machine->gamedrv->name,"ms4plus") ||
		!strcmp(Machine->gamedrv->name,"jockeygp") ||
		!strcmp(Machine->gamedrv->name,"vliner") ||
		!strcmp(Machine->gamedrv->name,"vlinero"))
				set_visible_area(1*8,39*8-1,Machine->visible_area.min_y,Machine->visible_area.max_y);
}

extern unsigned int neogeo_frame_counter;

int neogeo_fix_bank_type;


/*
    X zoom table - verified on real hardware
            8         = 0
        4   8         = 1
        4   8  c      = 2
      2 4   8  c      = 3
      2 4   8  c e    = 4
      2 4 6 8  c e    = 5
      2 4 6 8 a c e   = 6
    0 2 4 6 8 a c e   = 7
    0 2 4 6 89a c e   = 8
    0 234 6 89a c e   = 9
    0 234 6 89a c ef  = A
    0 234 6789a c ef  = B
    0 234 6789a cdef  = C
    01234 6789a cdef  = D
    01234 6789abcdef  = E
    0123456789abcdef  = F
*/
static char zoomx_draw_tables[16][16] =
{
	{ 0,0,0,0,0,0,0,0,1,0,0,0,0,0,0,0 },
	{ 0,0,0,0,1,0,0,0,1,0,0,0,0,0,0,0 },
	{ 0,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0 },
	{ 0,0,1,0,1,0,0,0,1,0,0,0,1,0,0,0 },
	{ 0,0,1,0,1,0,0,0,1,0,0,0,1,0,1,0 },
	{ 0,0,1,0,1,0,1,0,1,0,0,0,1,0,1,0 },
	{ 0,0,1,0,1,0,1,0,1,0,1,0,1,0,1,0 },
	{ 1,0,1,0,1,0,1,0,1,0,1,0,1,0,1,0 },
	{ 1,0,1,0,1,0,1,0,1,1,1,0,1,0,1,0 },
	{ 1,0,1,1,1,0,1,0,1,1,1,0,1,0,1,0 },
	{ 1,0,1,1,1,0,1,0,1,1,1,0,1,0,1,1 },
	{ 1,0,1,1,1,0,1,1,1,1,1,0,1,0,1,1 },
	{ 1,0,1,1,1,0,1,1,1,1,1,0,1,1,1,1 },
	{ 1,1,1,1,1,0,1,1,1,1,1,0,1,1,1,1 },
	{ 1,1,1,1,1,0,1,1,1,1,1,1,1,1,1,1 },
	{ 1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1 }
};



/******************************************************************************/

static void set_palettebank_on_postload(void)
{
	int i;

	neogeo_paletteram16 = neogeo_palettebank[neogeo_palette_index];

	for (i = 0; i < 0x2000 >> 1; i++)
	{
		UINT16 newword = neogeo_paletteram16[i];
		int r,g,b;

		neogeo_uploaded_palette[i] = newword;

		r = ((newword >> 7) & 0x1e) | ((newword >> 14) & 0x01);
		g = ((newword >> 3) & 0x1e) | ((newword >> 13) & 0x01);
		b = ((newword << 1) & 0x1e) | ((newword >> 12) & 0x01);

		r = (r << 3) | (r >> 2);
		g = (g << 3) | (g >> 2);
		b = (b << 3) | (b >> 2);

		palette_set_color(i, r, g, b);
	}
	neogeo_palette_uploaded_valid = 1;
}

static void register_savestate(void)
{
	state_save_register_int   ("video", 0, "neogeo_palette_index",    &neogeo_palette_index);
	state_save_register_UINT16("video", 0, "neogeo_palettebank[0]",   neogeo_palettebank[0],    0x2000/2);
	state_save_register_UINT16("video", 0, "neogeo_palettebank[1]",   neogeo_palettebank[1],    0x2000/2);
	state_save_register_UINT16("video", 0, "neogeo_vidram16",         neogeo_vidram16,          0x20000/2);
	state_save_register_UINT16("video", 0, "neogeo_vidram16_modulo",  &neogeo_vidram16_modulo,  1);
	state_save_register_UINT16("video", 0, "neogeo_vidram16_offset",  &neogeo_vidram16_offset,  1);
	state_save_register_int   ("video", 0, "fix_bank",                &fix_bank);

	state_save_register_func_postload(set_palettebank_on_postload);
}

/******************************************************************************/

VIDEO_START( neogeo_mvs )
{
	int zx, k;
	no_of_tiles=Machine->gfx[2]->total_elements;
	no_of_tiles_mask = (no_of_tiles > 0 && (no_of_tiles & (no_of_tiles - 1)) == 0)
		? (unsigned int)(no_of_tiles - 1) : 0u;
	if (no_of_tiles>0x10000) high_tile=1; else high_tile=0;
	if (no_of_tiles>0x20000) vhigh_tile=1; else vhigh_tile=0;
	if (no_of_tiles>0x40000) vvhigh_tile=1; else vvhigh_tile=0;

	for (zx = 0; zx < 16; zx++)
	{
		UINT8 lc = 0, hc = 0;
		for (k = 0; k < 8; k++)
		{
			if (zoomx_draw_tables[zx][k])
			{
				zoomx_norm_lo_sh[zx][lc] = (UINT8)(k * 4);
				zoomx_flip_lo_sh[zx][lc] = (UINT8)((7 - k) * 4);
				lc++;
			}
			if (zoomx_draw_tables[zx][k + 8])
			{
				zoomx_norm_hi_sh[zx][hc] = (UINT8)(k * 4);
				zoomx_flip_hi_sh[zx][hc] = (UINT8)((7 - k) * 4);
				hc++;
			}
		}
		zoomx_lo_cnt[zx] = lc;
		zoomx_hi_cnt[zx] = hc;
	}

	neogeo_palettebank[0] = NULL;
	neogeo_palettebank[1] = NULL;
	neogeo_vidram16 = NULL;

	neogeo_palettebank[0] = auto_malloc(0x2000);

	neogeo_palettebank[1] = auto_malloc(0x2000);

	/* 0x20000 bytes even though only 0x10c00 is used */
	neogeo_vidram16 = auto_malloc(0x20000);
	memset(neogeo_vidram16,0,0x20000);

	neogeo_paletteram16 = neogeo_palettebank[0];
	neogeo_palette_index = 0;
	neogeo_palette_uploaded_valid = 0;
	neogeo_vidram16_modulo = 1;
	neogeo_vidram16_offset = 0;
	fix_bank = 0;

	memory_region_gfx4  = memory_region(REGION_GFX4);
	memory_region_gfx3  = memory_region(REGION_GFX3);

	neogeo_set_lower_resolution();
	register_savestate();

	return 0;
}

/******************************************************************************/

static void swap_palettes(void)
{
	int i;
	const UINT16 *src = neogeo_paletteram16;
	int valid = neogeo_palette_uploaded_valid;

	for (i = 0; i < 0x2000 >> 1; i++)
	{
		UINT16 newword = src[i];
		int r,g,b;

		if (valid && newword == neogeo_uploaded_palette[i])
			continue;
		neogeo_uploaded_palette[i] = newword;

		r = ((newword >> 7) & 0x1e) | ((newword >> 14) & 0x01);
		g = ((newword >> 3) & 0x1e) | ((newword >> 13) & 0x01);
		b = ((newword << 1) & 0x1e) | ((newword >> 12) & 0x01);

		r = (r << 3) | (r >> 2);
		g = (g << 3) | (g >> 2);
		b = (b << 3) | (b >> 2);

		palette_set_color(i, r, g, b);
	}
	neogeo_palette_uploaded_valid = 1;
}

static void neogeo_setpalbank(int n)
{
	if (neogeo_palette_index != n)
	{
		neogeo_palette_index = n;
		neogeo_paletteram16 = neogeo_palettebank[n];
		swap_palettes();
	}
}

WRITE16_HANDLER( neogeo_setpalbank0_16_w )
{
	neogeo_setpalbank(0);
}

WRITE16_HANDLER( neogeo_setpalbank1_16_w )
{
	neogeo_setpalbank(1);
}

READ16_HANDLER( neogeo_paletteram16_r )
{
	offset &=0xfff; // mirrored

	return neogeo_paletteram16[offset];
}

WRITE16_HANDLER( neogeo_paletteram16_w )
{
	UINT16 oldword, newword;
	int r,g,b;

	offset &=0xfff; // mirrored

	oldword = newword = neogeo_paletteram16[offset];
	COMBINE_DATA(&newword);

	if (oldword == newword)
		return;

	neogeo_paletteram16[offset] = newword;
	neogeo_uploaded_palette[offset] = newword;

	r = ((newword >> 7) & 0x1e) | ((newword >> 14) & 0x01);
	g = ((newword >> 3) & 0x1e) | ((newword >> 13) & 0x01) ;
	b = ((newword << 1) & 0x1e) | ((newword >> 12) & 0x01) ;

	r = (r << 3) | (r >> 2);
	g = (g << 3) | (g >> 2);
	b = (b << 3) | (b >> 2);

	palette_set_color(offset, r, g, b);
}

/******************************************************************************/

WRITE16_HANDLER( neogeo_vidram16_offset_w )
{
	COMBINE_DATA(&neogeo_vidram16_offset);
}

READ16_HANDLER( neogeo_vidram16_data_r )
{
	return neogeo_vidram16[neogeo_vidram16_offset];
}

WRITE16_HANDLER( neogeo_vidram16_data_w )
{
	COMBINE_DATA(&neogeo_vidram16[neogeo_vidram16_offset]);
	neogeo_vidram16_offset = (neogeo_vidram16_offset & 0x8000)	/* gururin fix */
			| ((neogeo_vidram16_offset + neogeo_vidram16_modulo) & 0x7fff);
}

/* Modulo can become negative , Puzzle Bobble Super Sidekicks and a lot */
/* of other games use this */
WRITE16_HANDLER( neogeo_vidram16_modulo_w )
{
	COMBINE_DATA(&neogeo_vidram16_modulo);
}

READ16_HANDLER( neogeo_vidram16_modulo_r )
{
	return neogeo_vidram16_modulo;
}


WRITE16_HANDLER( neo_board_fix_16_w )
{
	fix_bank = 1;
}

WRITE16_HANDLER( neo_game_fix_16_w )
{
	fix_bank = 0;
}

/******************************************************************************/


static INLINE UINT32 neogeo_read_le32(const UINT8 *p)
{
#ifdef MSB_FIRST
#if defined(__GNUC__) && (defined(__powerpc__) || defined(__PPC__) || defined(__powerpc64__) || defined(__PPU__))
	UINT32 v;
	__asm__ ("lwbrx %0, 0, %1" : "=r"(v) : "r"(p), "m"(*(const UINT32 *)p));
	return v;
#else
	return ((UINT32)p[0]) | ((UINT32)p[1] << 8) | ((UINT32)p[2] << 16) | ((UINT32)p[3] << 24);
#endif
#else
	return *(const UINT32 *)p;
#endif
}

static INLINE void neogeo_draw_row_fast(UINT16 *bm, const UINT8 *fspr,
		const pen_t *paldata, int flipx, int zx)
{
	if (zx == 0x0f)
	{
		if (flipx)
		{
			UINT32 w = neogeo_read_le32(fspr + 4);
			if (w)
			{
				UINT32 c;
				c = (w >> 28) & 0xf; if (c) bm[ 0] = (UINT16)paldata[c];
				c = (w >> 24) & 0xf; if (c) bm[ 1] = (UINT16)paldata[c];
				c = (w >> 20) & 0xf; if (c) bm[ 2] = (UINT16)paldata[c];
				c = (w >> 16) & 0xf; if (c) bm[ 3] = (UINT16)paldata[c];
				c = (w >> 12) & 0xf; if (c) bm[ 4] = (UINT16)paldata[c];
				c = (w >>  8) & 0xf; if (c) bm[ 5] = (UINT16)paldata[c];
				c = (w >>  4) & 0xf; if (c) bm[ 6] = (UINT16)paldata[c];
				c = (w      ) & 0xf; if (c) bm[ 7] = (UINT16)paldata[c];
			}
			w = neogeo_read_le32(fspr);
			if (w)
			{
				UINT32 c;
				c = (w >> 28) & 0xf; if (c) bm[ 8] = (UINT16)paldata[c];
				c = (w >> 24) & 0xf; if (c) bm[ 9] = (UINT16)paldata[c];
				c = (w >> 20) & 0xf; if (c) bm[10] = (UINT16)paldata[c];
				c = (w >> 16) & 0xf; if (c) bm[11] = (UINT16)paldata[c];
				c = (w >> 12) & 0xf; if (c) bm[12] = (UINT16)paldata[c];
				c = (w >>  8) & 0xf; if (c) bm[13] = (UINT16)paldata[c];
				c = (w >>  4) & 0xf; if (c) bm[14] = (UINT16)paldata[c];
				c = (w      ) & 0xf; if (c) bm[15] = (UINT16)paldata[c];
			}
		}
		else
		{
			UINT32 w = neogeo_read_le32(fspr);
			if (w)
			{
				UINT32 c;
				c = (w      ) & 0xf; if (c) bm[ 0] = (UINT16)paldata[c];
				c = (w >>  4) & 0xf; if (c) bm[ 1] = (UINT16)paldata[c];
				c = (w >>  8) & 0xf; if (c) bm[ 2] = (UINT16)paldata[c];
				c = (w >> 12) & 0xf; if (c) bm[ 3] = (UINT16)paldata[c];
				c = (w >> 16) & 0xf; if (c) bm[ 4] = (UINT16)paldata[c];
				c = (w >> 20) & 0xf; if (c) bm[ 5] = (UINT16)paldata[c];
				c = (w >> 24) & 0xf; if (c) bm[ 6] = (UINT16)paldata[c];
				c = (w >> 28) & 0xf; if (c) bm[ 7] = (UINT16)paldata[c];
			}
			w = neogeo_read_le32(fspr + 4);
			if (w)
			{
				UINT32 c;
				c = (w      ) & 0xf; if (c) bm[ 8] = (UINT16)paldata[c];
				c = (w >>  4) & 0xf; if (c) bm[ 9] = (UINT16)paldata[c];
				c = (w >>  8) & 0xf; if (c) bm[10] = (UINT16)paldata[c];
				c = (w >> 12) & 0xf; if (c) bm[11] = (UINT16)paldata[c];
				c = (w >> 16) & 0xf; if (c) bm[12] = (UINT16)paldata[c];
				c = (w >> 20) & 0xf; if (c) bm[13] = (UINT16)paldata[c];
				c = (w >> 24) & 0xf; if (c) bm[14] = (UINT16)paldata[c];
				c = (w >> 28) & 0xf; if (c) bm[15] = (UINT16)paldata[c];
			}
		}
	}
	else
	{
		unsigned int lc = zoomx_lo_cnt[zx];
		unsigned int hc = zoomx_hi_cnt[zx];
		unsigned int i;

		if (flipx)
		{
			if (lc)
			{
				UINT32 w = neogeo_read_le32(fspr + 4);
				if (w)
				{
					const UINT8 *sh = zoomx_flip_lo_sh[zx];
					for (i = 0; i < lc; i++)
					{
						UINT32 c = (w >> sh[i]) & 0xf;
						if (c) bm[i] = (UINT16)paldata[c];
					}
				}
				bm += lc;
			}
			if (hc)
			{
				UINT32 w = neogeo_read_le32(fspr);
				if (w)
				{
					const UINT8 *sh = zoomx_flip_hi_sh[zx];
					for (i = 0; i < hc; i++)
					{
						UINT32 c = (w >> sh[i]) & 0xf;
						if (c) bm[i] = (UINT16)paldata[c];
					}
				}
			}
		}
		else
		{
			if (lc)
			{
				UINT32 w = neogeo_read_le32(fspr);
				if (w)
				{
					const UINT8 *sh = zoomx_norm_lo_sh[zx];
					for (i = 0; i < lc; i++)
					{
						UINT32 c = (w >> sh[i]) & 0xf;
						if (c) bm[i] = (UINT16)paldata[c];
					}
				}
				bm += lc;
			}
			if (hc)
			{
				UINT32 w = neogeo_read_le32(fspr + 4);
				if (w)
				{
					const UINT8 *sh = zoomx_norm_hi_sh[zx];
					for (i = 0; i < hc; i++)
					{
						UINT32 c = (w >> sh[i]) & 0xf;
						if (c) bm[i] = (UINT16)paldata[c];
					}
				}
			}
		}
	}
}

/******************************************************************************/

static void neogeo_draw_sprite_span(int sx, int min_spriteline, int zx, int zy,
		int offs, int fullmode, UINT16 **line, int y_start, int y_end,
		const struct GfxElement *gfx)
{
	const UINT8 *zoomy_rom = memory_region_gfx4 + (zy << 8);
	const unsigned int *pen_usage = gfx->pen_usage;
	const pen_t *colortable = gfx->colortable;
	const UINT16 *spr_ram = &neogeo_vidram16[offs];
	const UINT8 *gfx3 = memory_region_gfx3;
	const unsigned int tile_mask = no_of_tiles_mask;
	const unsigned int tile_count = (unsigned int)no_of_tiles;
	const unsigned int anim_cnt = neogeo_frame_counter;
	const int ht = high_tile, vht = vhigh_tile, vvht = vvhigh_tile;
	const int full_zy = (fullmode && zy) ? (zy + 1) : 0;
	const int full_period = full_zy << 1;
	int prev_tile = -1;
	int skip_tile = 1;
	int cached_flipx = 0;
	int cached_flipy = 0;
	const UINT8 *cached_fspr = NULL;
	const pen_t *cached_pal = NULL;
	int scan;

	for (scan = y_start; scan <= y_end; scan++)
	{
		int drawn_lines = (scan - min_spriteline) & 0x1ff;
		int zoom_line = drawn_lines & 0xff;
		int invert = 0;
		UINT8 zy_byte;
		int tile, yoffs;

		if (drawn_lines & 0x100)
		{
			zoom_line ^= 0xff;
			invert = 1;
		}
		if (full_zy)
		{
			if (zoom_line >= full_period)
				zoom_line %= full_period;
			if (zoom_line >= full_zy)
			{
				zoom_line = full_period - 1 - zoom_line;
				invert ^= 1;
			}
		}

		zy_byte = zoomy_rom[zoom_line];
		yoffs = zy_byte & 0x0f;
		tile = zy_byte >> 4;
		if (invert)
		{
			tile ^= 0x1f;
			yoffs ^= 0x0f;
		}

		if (tile != prev_tile)
		{
			unsigned int tileno = spr_ram[tile << 1];
			unsigned int tileatr = spr_ram[(tile << 1) + 1];

			if (  ht && (tileatr & 0x10)) tileno += 0x10000;
			if ( vht && (tileatr & 0x20)) tileno += 0x20000;
			if (vvht && (tileatr & 0x40)) tileno += 0x40000;

			if (tileatr & 0x08) tileno = (tileno & ~7u) | (anim_cnt & 7u);
			else if (tileatr & 0x04) tileno = (tileno & ~3u) | (anim_cnt & 3u);

			if (tile_mask) tileno &= tile_mask;
			else if (tileno >= tile_count) tileno %= tile_count;

			prev_tile = tile;
			skip_tile = ((pen_usage[tileno] & ~1u) == 0);
			if (!skip_tile)
			{
				cached_fspr = gfx3 + ((size_t)tileno << 7);
				cached_pal = &colortable[(tileatr >> 8) << 4];
				cached_flipx = tileatr & 0x01;
				cached_flipy = (tileatr & 0x02) ? 0x0f : 0;
			}
		}

		if (!skip_tile)
		{
			yoffs ^= cached_flipy;
			neogeo_draw_row_fast(line[scan] + sx, cached_fspr + (yoffs << 3),
					cached_pal, cached_flipx, zx);
		}
	}
}

static void neogeo_draw_s_layer(struct mame_bitmap *bitmap, const struct rectangle *cliprect)
{
	unsigned int *pen_usage;
	struct GfxElement *gfx=Machine->gfx[fix_bank]; /* Save constant struct dereference */

	/* Save some struct de-refs */
	pen_usage=gfx->pen_usage;

	/* Character foreground */
	/* thanks to Mr K for the garou & kof2000 banking info */
	{
		int y,x;
		int banked;
		int garouoffsets[32];

		banked = (fix_bank == 0 && Machine->gfx[0]->total_elements > 0x1000) ? 1 : 0;

		/* Build line banking table for Garou & MS3 before starting render */
		if (banked && neogeo_fix_bank_type == 1)
		{
			int garoubank = 0;
			int k = 0;
			y = 0;
			while (y < 32)
			{
				if (neogeo_vidram16[(0xea00>>1)+k] == 0x0200 && (neogeo_vidram16[(0xeb00>>1)+k] & 0xff00) == 0xff00)
				{
					garoubank = neogeo_vidram16[(0xeb00>>1)+k] & 3;
					garouoffsets[y++] = garoubank;
				}
				garouoffsets[y++] = garoubank;
				k += 2;
			}
		}

		if (banked)
		{
			for (y=cliprect->min_y / 8; y <= cliprect->max_y / 8; y++)
			{
				for (x = 0; x < 40; x++)
				{
					int byte1 = neogeo_vidram16[(0xe000 >> 1) + y + 32 * x];
					int byte2 = byte1 >> 12;
					byte1 = byte1 & 0xfff;

					switch (neogeo_fix_bank_type)
					{
						case 1:
							/* Garou, MSlug 3 */
							byte1 += 0x1000 * (garouoffsets[(y-2)&31] ^ 3);
							break;
						case 2:
							byte1 += 0x1000 * (((neogeo_vidram16[(0xea00 >> 1) + ((y-1)&31) + 32 * (x/6)] >> (5-(x%6))*2) & 3) ^ 3);
							break;
					}


					if ((pen_usage[byte1] & ~1) == 0) continue;

					drawgfx(bitmap,gfx,
							byte1,
							byte2,
							0,0,
							x*8,y*8,
							cliprect,TRANSPARENCY_PEN,0);
				}
			}
		} //Banked
		else
		{
			for (y=cliprect->min_y / 8; y <= cliprect->max_y / 8; y++)
			{
				for (x = 0; x < 40; x++)
				{
					int byte1 = neogeo_vidram16[(0xe000 >> 1) + y + 32 * x];
					int byte2 = byte1 >> 12;
					byte1 = byte1 & 0xfff;

					if ((pen_usage[byte1] & ~1) == 0) continue;

					drawgfx(bitmap,gfx,
							byte1,
							byte2,
							0,0,
							x*8,y*8,
							cliprect,TRANSPARENCY_PEN,0);
							//x = x +8;
				}
			}
		} // Not banked
	}

}

VIDEO_UPDATE( neogeo )
{
	int sx = 0, sy = 0, my = 0, zx = 0x0f, zy = 0xff;
	int count;
	int t1, t2, t3;
	char fullmode = 0;
	UINT16 **line = (UINT16 **)bitmap->line;
	const struct GfxElement *gfx = Machine->gfx[2];
	const int min_y = cliprect->min_y;
	const int max_y = cliprect->max_y;

	fillbitmap(bitmap,Machine->pens[4095],cliprect);

	/* Process Sprite List once per frame (sprite-outer, scanline-inner).
	 * Preserves exact 0..383 painter's order at every pixel while eliminating
	 * 224x redundant sprite-header decoding and out-of-range scanline checks. */
	if (min_y <= max_y)
	{
		const UINT16 *vram_z  = &neogeo_vidram16[0x10000 >> 1];
		const UINT16 *vram_y  = &neogeo_vidram16[0x10400 >> 1];
		const UINT16 *vram_x  = &neogeo_vidram16[0x10800 >> 1];

		for (count = 0; count < (0x300 >> 1); count++)
		{
			int min_spriteline, max_spriteline;

			t3 = vram_z[count];
			t1 = vram_y[count];

			/* If this bit is set this new column is placed next to last one */
			if (t1 & 0x40)
			{
				sx += zx + 1;
				if (sx >= 0x1F0)
					sx -= 0x200;

				/* Get new zoom for this column */
				zx = (t3 >> 8) & 0x0f;
			}
			else /* nope it is a new block */
			{
				/* Sprite scaling */
				t2 = vram_x[count];
				zx = (t3 >> 8) & 0x0f;
				zy = t3 & 0xff;

				sx = (t2 >> 7);
				if (sx >= 0x1F0)
					sx -= 0x200;

				/* Number of tiles in this strip */
				my = t1 & 0x3f;

				sy = 0x200 - (t1 >> 7);

				if (my > 0x20)
				{
					my = 0x20;
					fullmode = 1;
				}
				else
					fullmode = 0;
			}

			/* No point doing anything if tile strip is 0 or completely off-screen */
			if (my == 0 || sx >= 320 || sx <= -16)
				continue;

			min_spriteline = sy & 0x1ff;
			max_spriteline = (sy + (my << 4)) & 0x1ff;

			if (my == 0x20)
			{
				neogeo_draw_sprite_span(sx, min_spriteline, zx, zy, count << 6,
						fullmode, line, min_y, max_y, gfx);
			}
			else if (min_spriteline < max_spriteline)
			{
				int y0 = (min_y > min_spriteline) ? min_y : min_spriteline;
				int y1 = (max_y < max_spriteline - 1) ? max_y : (max_spriteline - 1);
				if (y0 <= y1)
					neogeo_draw_sprite_span(sx, min_spriteline, zx, zy, count << 6,
							fullmode, line, y0, y1, gfx);
			}
			else if (min_spriteline > max_spriteline)
			{
				if (min_y < max_spriteline)
				{
					int y1 = (max_y < max_spriteline - 1) ? max_y : (max_spriteline - 1);
					if (min_y <= y1)
						neogeo_draw_sprite_span(sx, min_spriteline, zx, zy, count << 6,
								fullmode, line, min_y, y1, gfx);
				}
				if (max_y >= min_spriteline)
				{
					int y0 = (min_y > min_spriteline) ? min_y : min_spriteline;
					if (y0 <= max_y)
						neogeo_draw_sprite_span(sx, min_spriteline, zx, zy, count << 6,
								fullmode, line, y0, max_y, gfx);
				}
			}
		}
	}
	neogeo_draw_s_layer(bitmap,cliprect);
}
