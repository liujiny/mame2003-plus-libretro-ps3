#ifndef MAME2003_PGM_H
#define MAME2003_PGM_H

/* The host-only switch exercises the PS3 allocation path without PS3 SDK
 * headers. Other targets keep their existing graphics layouts. */
#if defined(__PS3__) || defined(MAME2003_TEST_PGM_LOW_MEMORY)
#define PGM_LOW_MEMORY 1
#else
#define PGM_LOW_MEMORY 0
#endif

extern data8_t *pgm_sprite_a_region;
extern size_t pgm_sprite_a_region_allocate; /* legacy power-of-two address span */
extern size_t pgm_sprite_a_region_size;     /* actual decoded colour bytes */
extern int pgm_gfx_init_ok;

static INLINE data8_t pgm_sprite_colour(const data8_t *data, size_t mask,
                                       size_t size, data32_t offset)
{
	offset &= mask;
#if PGM_LOW_MEMORY
	/* Do not change the hardware/legacy address wrap to modulo(size).
	 * The old power-of-two padding was uninitialised, not ROM data. */
	if (offset >= size)
		return 0;
#endif
	return data[offset];
}

#endif
