#!/usr/bin/env python3
"""Host ASan/UBSan regression suite for P1 CPU optimizations:
1. SH-2 fast OP_ROM fetch (SH2_FETCH_OP) with WORD_XOR_BE, cross-bank delayed
   branches, cache-through mirror (0x20000000), I/O fallback (0x06100000),
   cache RAM fallback (0xc0000000), and BUSY_LOOP_HACKS.
2. ARM fast OP_ROM fetch (ARM_FETCH_OP) across ROM, RAM bank, and I/O fallback.
3. Musashi 68020 M68K_USE_64_BIT (MULU.L, MULS.L, DIVU.L, DIVS.L, ROXL.L, ROXR.L)
   comparing register outputs and CCR flags against exact reference math.
"""

import argparse
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


SH2_HARNESS = r"""
#include "driver.h"
#include "cpu/sh2/sh2.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

UINT8 *OP_ROM = NULL;
UINT8 *OP_RAM = NULL;
offs_t OP_MEM_MIN = 0;
offs_t OP_MEM_MAX = 0;
UINT8 opcode_entry = 0xff;
offs_t mem_amask = 0xffffffffU;
static UINT8 readmem_lookup_buf[1 << 18];
UINT8 *readmem_lookup = readmem_lookup_buf;
int activecpu = 0;

static UINT8 rom_mem[0x1000];
static UINT8 ram_mem[0x1000];
static UINT8 io_mem[0x100];
static UINT8 cache_mem[0x100];

static unsigned slow_word_reads = 0;
static unsigned setopbase_calls = 0;

void log_cb_dummy(enum retro_log_level level, const char *fmt, ...) { (void)level; (void)fmt; }
retro_log_printf_t log_cb = log_cb_dummy;

UINT32 cpunum_gettotalcycles(int cpunum) { (void)cpunum; return 0; }
double cycles_to_sec[MAX_CPU];
void cpuintrf_push_context(int cpunum) { (void)cpunum; }
void cpuintrf_pop_context(void) {}
double cpunum_get_clockscale(int cpunum) { (void)cpunum; return 1.0; }
mame_timer *timer_alloc(void (*callback)(int)) { (void)callback; return NULL; }
void timer_adjust(mame_timer *which, double duration, int param, double period)
{ (void)which; (void)duration; (void)param; (void)period; }
void state_save_register_UINT32(const char *m, int i, const char *n, UINT32 *v, unsigned s)
{ (void)m; (void)i; (void)n; (void)v; (void)s; }
void activecpu_set_op_base(unsigned val) { cpu_setopbase32bedw(val); }

#define CHECK(cond) do { if (!(cond)) { \
    fprintf(stderr, "SH2 FAIL line %d: %s\n", __LINE__, #cond); exit(1); } } while (0)

static void write_be16(UINT8 *buf, offs_t off, UINT16 val)
{
    *(data16_t *)&buf[WORD_XOR_BE(off)] = val;
}

static void write_be32(UINT8 *buf, offs_t off, UINT32 val)
{
    *(data32_t *)&buf[off] = val;
}

void cpu_setopbase32bedw(offs_t pc)
{
    offs_t a = pc & 0x07ffffffU;
    setopbase_calls++;
    if (a < sizeof(rom_mem))
    {
        opcode_entry = 1;
        OP_ROM = rom_mem;
        OP_RAM = rom_mem;
        OP_MEM_MIN = 0x00000000;
        OP_MEM_MAX = sizeof(rom_mem) - 1;
    }
    else if (a >= 0x06000000 && a < 0x06000000 + sizeof(ram_mem))
    {
        opcode_entry = 2;
        OP_ROM = ram_mem - 0x06000000;
        OP_RAM = ram_mem - 0x06000000;
        OP_MEM_MIN = 0x06000000;
        OP_MEM_MAX = 0x06000000 + sizeof(ram_mem) - 1;
    }
    else
    {
        /* Simulate mapped I/O handler: opcode_entry changes, OP_ROM/MIN/MAX unchanged */
        opcode_entry = 3;
    }
}

data8_t cpu_readmem32bedw(offs_t a) { (void)a; return 0; }
void cpu_writemem32bedw(offs_t a, data8_t v) { (void)a; (void)v; }
void cpu_writemem32bedw_word(offs_t a, data16_t v) { (void)a; (void)v; }
void cpu_writemem32bedw_dword(offs_t a, data32_t v) { (void)a; (void)v; }

data16_t cpu_readmem32bedw_word(offs_t a)
{
    slow_word_reads++;
    if (a >= 0xc0000000 && a < 0xc0000000 + sizeof(cache_mem))
        return *(data16_t *)&cache_mem[WORD_XOR_BE(a - 0xc0000000)];
    if (a >= 0x06100000 && a < 0x06100000 + sizeof(io_mem))
        return *(data16_t *)&io_mem[WORD_XOR_BE(a - 0x06100000)];
    if (a < sizeof(rom_mem))
        return *(data16_t *)&rom_mem[WORD_XOR_BE(a)];
    if (a >= 0x06000000 && a < 0x06000000 + sizeof(ram_mem))
        return *(data16_t *)&ram_mem[WORD_XOR_BE(a - 0x06000000)];
    return 0;
}

data32_t cpu_readmem32bedw_dword(offs_t a)
{
    if (a < sizeof(rom_mem))
        return *(data32_t *)&rom_mem[a];
    if (a >= 0x06000000 && a < 0x06000000 + sizeof(ram_mem))
        return *(data32_t *)&ram_mem[a - 0x06000000];
    return 0;
}

int main(void)
{
    memset(readmem_lookup_buf, 0, sizeof(readmem_lookup_buf));
    readmem_lookup[LEVEL1_INDEX(0x00000000, 32, 2)] = 1;
    readmem_lookup[LEVEL1_INDEX(0x06000000, 32, 2)] = 2;
    readmem_lookup[LEVEL1_INDEX(0x06100000, 32, 2)] = 3;

    /* Reset vector: PC=0x00000100, SP=0x06000f00 */
    write_be32(rom_mem, 0x000, 0x00000100);
    write_be32(rom_mem, 0x004, 0x06000f00);

    /* ROM @ 0x100:
     *   0x100: MOV #0x10, R0        (e010)
     *   0x102: ADD #0x05, R0        (7005) -> R0 = 0x15
     *   0x104: JMP @R1              (412b) -> jump to RAM bank 0x06000000
     *   0x106: ADD #0x01, R0 (slot) (7001) -> R0 = 0x16
     */
    write_be16(rom_mem, 0x100, 0xe010);
    write_be16(rom_mem, 0x102, 0x7005);
    write_be16(rom_mem, 0x104, 0x412b);
    write_be16(rom_mem, 0x106, 0x7001);

    /* RAM @ 0x06000000:
     *   0x000: ADD #0x10, R0        (7010) -> R0 = 0x26
     *   0x002: JMP @R2              (422b) -> jump to uncached mirror 0x20000200
     *   0x004: ADD #0x02, R0 (slot) (7002) -> R0 = 0x28
     */
    write_be16(ram_mem, 0x000, 0x7010);
    write_be16(ram_mem, 0x002, 0x422b);
    write_be16(ram_mem, 0x004, 0x7002);

    /* ROM @ 0x200 (reached via uncached mirror 0x20000200):
     *   0x200: ADD #0x20, R0        (7020) -> R0 = 0x48
     *   0x202: JMP @R3              (432b) -> jump to I/O fallback 0x06100000
     *   0x204: ADD #0x03, R0 (slot) (7003) -> R0 = 0x4b
     */
    write_be16(rom_mem, 0x200, 0x7020);
    write_be16(rom_mem, 0x202, 0x432b);
    write_be16(rom_mem, 0x204, 0x7003);

    /* I/O fallback @ 0x06100000:
     *   0x000: ADD #0x30, R0        (7030) -> R0 = 0x7b
     *   0x002: JMP @R4              (442b) -> jump to cache RAM 0xc0000000
     *   0x004: ADD #0x04, R0 (slot) (7004) -> R0 = 0x7f
     */
    write_be16(io_mem, 0x000, 0x7030);
    write_be16(io_mem, 0x002, 0x442b);
    write_be16(io_mem, 0x004, 0x7004);

    /* Cache RAM fallback @ 0xc0000000:
     *   0x000: ADD #0x01, R0        (7001) -> R0 = 0x80
     *   0x002: JMP @R5              (452b) -> jump back to ROM 0x00000300 (busy loop)
     *   0x004: NOP           (slot) (0009)
     */
    write_be16(cache_mem, 0x000, 0x7001);
    write_be16(cache_mem, 0x002, 0x452b);
    write_be16(cache_mem, 0x004, 0x0009);

    /* ROM @ 0x300: DT R6 / BF -2 / NOP / BRA -2 / NOP */
    write_be16(rom_mem, 0x300, 0x4610); /* DT R6 */
    write_be16(rom_mem, 0x302, 0x8bfd); /* BF -2 (back to 0x300) */
    write_be16(rom_mem, 0x304, 0x7005); /* ADD #5, R0 -> R0 = 0x85 */
    write_be16(rom_mem, 0x306, 0xaffe); /* BRA -2 (back to 0x306) */
    write_be16(rom_mem, 0x308, 0x0009); /* NOP */

    sh2_init();
    sh2_reset(NULL);
    sh2_set_reg(SH2_R1, 0x06000000);
    sh2_set_reg(SH2_R2, 0x20000200);
    sh2_set_reg(SH2_R3, 0x06100000);
    sh2_set_reg(SH2_R4, 0xc0000000);
    sh2_set_reg(SH2_R5, 0x00000300);
    sh2_set_reg(SH2_R6, 5);

    /* Run ROM (4 insns) + RAM (3 insns) + uncached mirror (3 insns) = 10 cycles */
    slow_word_reads = 0;
    sh2_execute(10);
    if (sh2_get_reg(SH2_R0) != 0x4b || sh2_get_reg(SH2_PC) != 0x06100000)
        fprintf(stderr, "SH2 debug: R0=%x PC=%x slow=%u setop=%u\n",
                sh2_get_reg(SH2_R0), sh2_get_reg(SH2_PC), slow_word_reads, setopbase_calls);
    CHECK(sh2_get_reg(SH2_R0) == 0x4b);
    CHECK(sh2_get_reg(SH2_PC) == 0x06100000);
    /* Every fetch in ROM, RAM bank, and uncached mirror must hit OP_ROM fast path */
    CHECK(slow_word_reads == 0);

    /* Now execute I/O fallback + cache RAM + ROM busy loop */
    sh2_execute(60);
    CHECK(sh2_get_reg(SH2_R0) == 0x85);
    CHECK(sh2_get_reg(SH2_R6) == 0);
    /* Only the 3 I/O ops + 3 cache RAM ops should have used slow_word_reads */
    CHECK(slow_word_reads == 6);

    sh2_exit();
    puts("PASS: SH-2 SH2_FETCH_OP fast path, WORD_XOR_BE, uncached mirror, I/O & cache RAM fallbacks");
    return 0;
}
"""


ARM_HARNESS = r"""
#include "driver.h"
#include "cpu/arm/arm.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

UINT8 *OP_ROM = NULL;
UINT8 *OP_RAM = NULL;
offs_t OP_MEM_MIN = 0;
offs_t OP_MEM_MAX = 0;
UINT8 opcode_entry = 0xff;
offs_t mem_amask = 0x03ffffffU;
static UINT8 readmem_lookup_buf[1 << 16];
UINT8 *readmem_lookup = readmem_lookup_buf;
int activecpu = 0;

static UINT32 rom_mem[0x400];
static UINT32 ram_mem[0x400];
static UINT32 io_mem[0x40];

static unsigned slow_dword_reads = 0;

void log_cb_dummy(enum retro_log_level level, const char *fmt, ...) { (void)level; (void)fmt; }
retro_log_printf_t log_cb = log_cb_dummy;
void activecpu_set_op_base(unsigned val) { cpu_setopbase26ledw(val); }
void CLIB_DECL usrintf_showmessage(const char *text, ...) { (void)text; }
void state_save_register_UINT32(const char *m, int i, const char *n, UINT32 *v, unsigned s)
{ (void)m; (void)i; (void)n; (void)v; (void)s; }
void state_save_register_UINT8(const char *m, int i, const char *n, UINT8 *v, unsigned s)
{ (void)m; (void)i; (void)n; (void)v; (void)s; }

#define CHECK(cond) do { if (!(cond)) { \
    fprintf(stderr, "ARM FAIL line %d: %s\n", __LINE__, #cond); exit(1); } } while (0)

void cpu_setopbase26ledw(offs_t pc)
{
    offs_t a = pc & 0x03fffffcU;
    if (a < sizeof(rom_mem))
    {
        opcode_entry = 1;
        OP_ROM = (UINT8 *)rom_mem;
        OP_RAM = (UINT8 *)rom_mem;
        OP_MEM_MIN = 0x00000000;
        OP_MEM_MAX = sizeof(rom_mem) - 1;
    }
    else if (a >= 0x00100000 && a < 0x00100000 + sizeof(ram_mem))
    {
        opcode_entry = 2;
        OP_ROM = ((UINT8 *)ram_mem) - 0x00100000;
        OP_RAM = ((UINT8 *)ram_mem) - 0x00100000;
        OP_MEM_MIN = 0x00100000;
        OP_MEM_MAX = 0x00100000 + sizeof(ram_mem) - 1;
    }
    else
    {
        opcode_entry = 3;
    }
}

data8_t cpu_readmem26ledw(offs_t a) { (void)a; return 0; }
void cpu_writemem26ledw(offs_t a, data8_t v) { (void)a; (void)v; }
void cpu_writemem26ledw_dword(offs_t a, data32_t v) { (void)a; (void)v; }

data32_t cpu_readmem26ledw_dword(offs_t a)
{
    slow_dword_reads++;
    if (a >= 0x00200000 && a < 0x00200000 + sizeof(io_mem))
        return io_mem[(a - 0x00200000) >> 2];
    if (a < sizeof(rom_mem))
        return rom_mem[a >> 2];
    if (a >= 0x00100000 && a < 0x00100000 + sizeof(ram_mem))
        return ram_mem[(a - 0x00100000) >> 2];
    return 0;
}

int main(void)
{
    memset(readmem_lookup_buf, 0, sizeof(readmem_lookup_buf));
    readmem_lookup[LEVEL1_INDEX(0x00000000, 26, 2)] = 1;
    readmem_lookup[LEVEL1_INDEX(0x00100000, 26, 2)] = 2;
    readmem_lookup[LEVEL1_INDEX(0x00200000, 26, 2)] = 3;

    /* ROM @ 0x000:
     *   0x00: MOV R0, #0x10          (0xe3a00010)
     *   0x04: ADD R0, R0, #0x07      (0xe2800007) -> R0 = 0x17
     *   0x08: MOV R15, R1            (0xe1a0f001) -> jump to RAM 0x00100000
     */
    rom_mem[0] = 0xe3a00010U;
    rom_mem[1] = 0xe2800007U;
    rom_mem[2] = 0xe1a0f001U;

    /* RAM @ 0x00100000:
     *   0x00: ADD R0, R0, #0x20      (0xe2800020) -> R0 = 0x37
     *   0x04: MOV R15, R2            (0xe1a0f002) -> jump to I/O 0x00200000
     */
    ram_mem[0] = 0xe2800020U;
    ram_mem[1] = 0xe1a0f002U;

    /* I/O fallback @ 0x00200000:
     *   0x00: ADD R0, R0, #0x40      (0xe2800040) -> R0 = 0x77
     *   0x04: MOV R15, R3            (0xe1a0f003) -> jump back to ROM 0x00000020
     */
    io_mem[0] = 0xe2800040U;
    io_mem[1] = 0xe1a0f003U;

    /* ROM @ 0x020:
     *   0x20: ADD R0, R0, #0x08      (0xe2800008) -> R0 = 0x7f
     *   0x24: B .                    (0xeafffffe)
     */
    rom_mem[8] = 0xe2800008U;
    rom_mem[9] = 0xeafffffeU;

    arm_reset(NULL);
    arm_set_reg(ARM32_R1, 0x00100000);
    arm_set_reg(ARM32_R2, 0x00200000);
    arm_set_reg(ARM32_R3, 0x00000020);

    slow_dword_reads = 0;
    /* Step until PC enters I/O fallback at 0x00200000 */
    {
        int guard = 0;
        while ((arm_get_reg(ARM32_R15) & 0x03fffffcU) != 0x00200000 && guard++ < 20)
            arm_execute(1);
    }
    if (arm_get_reg(ARM32_R0) != 0x37 || (arm_get_reg(ARM32_R15) & 0x03fffffcU) != 0x00200000)
        fprintf(stderr, "ARM debug: R0=%x R15=%x slow=%u\n",
                arm_get_reg(ARM32_R0), arm_get_reg(ARM32_R15), slow_dword_reads);
    CHECK(arm_get_reg(ARM32_R0) == 0x37);
    CHECK((arm_get_reg(ARM32_R15) & 0x03fffffcU) == 0x00200000);
    CHECK(slow_dword_reads == 0);

    /* Execute I/O fallback (2 insns) + return to ROM */
    arm_execute(12);
    CHECK(arm_get_reg(ARM32_R0) == 0x7f);
    CHECK(slow_dword_reads == 2);

    arm_exit();
    puts("PASS: ARM ARM_FETCH_OP fast path across ROM/RAM and I/O fallback");
    return 0;
}
"""


M68K_HARNESS = r"""
#include "driver.h"
#include "cpu/m68000/m68k.h"
#include "cpu/m68000/m68kcpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if !M68K_USE_64_BIT
#error "Expected M68K_USE_64_BIT to be enabled on 64-bit host"
#endif

UINT8 *OP_ROM = NULL;
UINT8 *OP_RAM = NULL;
offs_t OP_MEM_MIN = 0;
offs_t OP_MEM_MAX = 0x0000ffffU;
UINT8 opcode_entry = 0;
offs_t mem_amask = 0x0000ffffU;
static UINT8 readmem_lookup_buf[1 << 16];
UINT8 *readmem_lookup = readmem_lookup_buf;
int activecpu = 0;
struct m68k_memory_interface m68k_memory_intf;
offs_t encrypted_opcode_start[MAX_CPU];
offs_t encrypted_opcode_end[MAX_CPU];

static UINT8 mem[0x10000];

void log_cb_dummy(enum retro_log_level level, const char *fmt, ...) { (void)level; (void)fmt; }
retro_log_printf_t log_cb = log_cb_dummy;
void activecpu_set_op_base(unsigned val) { (void)val; }
void state_save_register_UINT32(const char *m, int i, const char *n, UINT32 *v, unsigned s)
{ (void)m; (void)i; (void)n; (void)v; (void)s; }
void state_save_register_UINT16(const char *m, int i, const char *n, UINT16 *v, unsigned s)
{ (void)m; (void)i; (void)n; (void)v; (void)s; }
void state_save_register_UINT8(const char *m, int i, const char *n, UINT8 *v, unsigned s)
{ (void)m; (void)i; (void)n; (void)v; (void)s; }
void CLIB_DECL usrintf_showmessage(const char *text, ...) { (void)text; }
void state_save_register_int(const char *m, int i, const char *n, int *v)
{ (void)m; (void)i; (void)n; (void)v; }
void state_save_register_func_postload(void (*f)(void)) { (void)f; }
void state_save_register_func_presave(void (*f)(void)) { (void)f; }

static data8_t read8_cb(offs_t a) { return mem[a & 0xffff]; }
static data16_t read16_cb(offs_t a) { return *(data16_t *)&mem[a & 0xfffe]; }
static data32_t read32_cb(offs_t a)
{
    data32_t hi = read16_cb(a);
    data32_t lo = read16_cb(a + 2);
    return (hi << 16) | lo;
}
static void write8_cb(offs_t a, data8_t v) { mem[a & 0xffff] = v; }
static void write16_cb(offs_t a, data16_t v) { *(data16_t *)&mem[a & 0xfffe] = v; }
static void write32_cb(offs_t a, data32_t v)
{
    write16_cb(a, (data16_t)(v >> 16));
    write16_cb(a + 2, (data16_t)(v & 0xffff));
}
static void changepc_cb(offs_t pc) { (void)pc; }

#define CHECK(cond) do { if (!(cond)) { \
    fprintf(stderr, "M68K FAIL line %d: %s\n", __LINE__, #cond); exit(1); } } while (0)

static void run_one(UINT16 op1, UINT16 op2, int has_op2,
                    UINT32 d0, UINT32 d1, UINT32 d2, UINT16 sr_in,
                    UINT32 *o0, UINT32 *o1, UINT32 *o2, UINT16 *sr_out)
{
    static UINT32 pc = 0x1000;
    pc += 8;
    if (pc >= 0x7000) pc = 0x1000;
    write16_cb(pc, op1);
    if (has_op2) write16_cb(pc + 2, op2);
    m68k_set_reg(M68K_REG_SR, sr_in);
    m68k_set_reg(M68K_REG_D0, d0);
    m68k_set_reg(M68K_REG_D1, d1);
    m68k_set_reg(M68K_REG_D2, d2);
    m68k_set_reg(M68K_REG_PC, pc);
    m68k_execute(1);
    *o0 = m68k_get_reg(NULL, M68K_REG_D0);
    *o1 = m68k_get_reg(NULL, M68K_REG_D1);
    *o2 = m68k_get_reg(NULL, M68K_REG_D2);
    *sr_out = (UINT16)m68k_get_reg(NULL, M68K_REG_SR);
}

int main(void)
{
    UINT32 d0, d1, d2;
    UINT16 sr;
    int s, xbit;

    memset(&m68k_memory_intf, 0, sizeof(m68k_memory_intf));
    m68k_memory_intf.opcode_xor = 0;
    m68k_memory_intf.read8 = read8_cb;
    m68k_memory_intf.read16 = read16_cb;
    m68k_memory_intf.read32 = read32_cb;
    m68k_memory_intf.write8 = write8_cb;
    m68k_memory_intf.write16 = write16_cb;
    m68k_memory_intf.write32 = write32_cb;
    m68k_memory_intf.changepc = changepc_cb;

    OP_ROM = mem;
    OP_RAM = mem;
    /* Reset SP=0x8000, PC=0x1000 */
    write32_cb(0, 0x00008000);
    write32_cb(4, 0x00001000);

    m68k_init();
    m68k_set_cpu_type(M68K_CPU_TYPE_68020);
    m68k_pulse_reset();

    /* 1. MULU.L D0, D1:D2 (64-bit unsigned: op=0x4c00, ext=(2<<12)|(1<<10)|1 = 0x2401) */
    run_one(0x4c00, 0x2401, 1, 0x12345678U, 0, 0x9abcdef0U, 0x2700, &d0, &d1, &d2, &sr);
    {
        unsigned long long p = 0x12345678ULL * 0x9abcdef0ULL;
        CHECK(d1 == (UINT32)(p >> 32) && d2 == (UINT32)(p & 0xffffffffU));
        CHECK((sr & 0x0f) == 0x00); /* N=0, Z=0, V=0, C=0 */
    }

    /* 2. MULU.L D0, D2 (32-bit unsigned with overflow: ext=(2<<12) = 0x2000) */
    run_one(0x4c00, 0x2000, 1, 0x10000U, 0, 0x10000U, 0x2700, &d0, &d1, &d2, &sr);
    CHECK(d2 == 0x00000000U);
    CHECK((sr & 0x0f) == 0x06); /* Z=1, V=1 */

    /* 3. MULS.L D0, D1:D2 (64-bit signed negative: ext=(2<<12)|(1<<11)|(1<<10)|1 = 0x2c01) */
    run_one(0x4c00, 0x2c01, 1, 0xfffffff6U /* -10 */, 0, 0x10000000U, 0x2700, &d0, &d1, &d2, &sr);
    {
        long long p = -10LL * (long long)0x10000000;
        CHECK(d1 == (UINT32)((unsigned long long)p >> 32));
        CHECK(d2 == (UINT32)((unsigned long long)p & 0xffffffffU));
        CHECK((sr & 0x0f) == 0x08); /* N=1, Z=0, V=0, C=0 */
    }

    /* 4. MULS.L D0, D2 (32-bit signed overflow: ext=0x2800) */
    run_one(0x4c00, 0x2800, 1, 0x80000000U, 0, 0x00000002U, 0x2700, &d0, &d1, &d2, &sr);
    CHECK(d2 == 0x00000000U);
    CHECK((sr & 0x0f) == 0x06); /* Z=1, V=1 */

    /* 5. DIVU.L D0, D1:D2 (64/32 unsigned: op=0x4c40, ext=(2<<12)|(1<<10)|1 = 0x2401) */
    run_one(0x4c40, 0x2401, 1, 0x00000010U, 0x00000005U, 0x12345679U, 0x2700, &d0, &d1, &d2, &sr);
    {
        unsigned long long num = (5ULL << 32) | 0x12345679ULL;
        CHECK(d2 == (UINT32)(num / 16ULL));
        CHECK(d1 == (UINT32)(num % 16ULL));
        CHECK((sr & 0x0f) == 0x00);
    }

    /* 6. DIVU.L overflow (quotient > 0xffffffff -> V=1, D1/D2 unchanged) */
    run_one(0x4c40, 0x2401, 1, 0x00000002U, 0x00000005U, 0x12345678U, 0x2700, &d0, &d1, &d2, &sr);
    CHECK((sr & 0x02) != 0); /* V=1 */

    /* 7. DIVS.L D0, D1:D2 (64/32 signed: ext=0x2c01) */
    run_one(0x4c40, 0x2c01, 1, 0xfffffff9U /* -7 */, 0xffffffffU, 0xfffff000U /* -4096 */, 0x2700, &d0, &d1, &d2, &sr);
    CHECK(d2 == 585U && (INT32)d1 == -1);
    CHECK((sr & 0x0f) == 0x00);

    /* 8. ROXL.L and ROXR.L (33-bit rotate through X flag via D1 shift count) */
    for (xbit = 0; xbit < 2; xbit++)
    {
        for (s = 0; s < 35; s++)
        {
            UINT32 init_v = 0x89abcdefU;
            unsigned long long cur33 = ((unsigned long long)xbit << 32) | init_v;
            int eff = s % 33;
            unsigned long long want_l = eff ? (((cur33 << eff) | (cur33 >> (33 - eff))) & 0x1ffffffffULL) : cur33;
            unsigned long long want_r = eff ? (((cur33 >> eff) | (cur33 << (33 - eff))) & 0x1ffffffffULL) : cur33;

            /* ROXL.L D1, D0: 1110 rrr 1 10 1 10 rrr => 0xe3b0 (D1=cnt, D0=dst) */
            run_one(0xe3b0, 0, 0, init_v, (UINT32)s, 0, (UINT16)(0x2700 | (xbit ? 0x10 : 0)), &d0, &d1, &d2, &sr);
            CHECK(d0 == (UINT32)(want_l & 0xffffffffU));
            CHECK(((sr >> 4) & 1) == (int)((want_l >> 32) & 1));
            CHECK((sr & 1) == (int)((want_l >> 32) & 1));

            /* ROXR.L D1, D0: 1110 rrr 0 10 1 10 rrr => 0xe2b0 (D1=cnt, D0=dst) */
            run_one(0xe2b0, 0, 0, init_v, (UINT32)s, 0, (UINT16)(0x2700 | (xbit ? 0x10 : 0)), &d0, &d1, &d2, &sr);
            CHECK(d0 == (UINT32)(want_r & 0xffffffffU));
            CHECK(((sr >> 4) & 1) == (int)((want_r >> 32) & 1));
            CHECK((sr & 1) == (int)((want_r >> 32) & 1));
        }
    }

    puts("PASS: M68K 64-bit MULU.L, MULS.L, DIVU.L, DIVS.L, ROXL.L & ROXR.L match reference");
    return 0;
}
"""


def run_test(name, sources, harness_code, repo_root, cc, sanitize):
    with tempfile.TemporaryDirectory(prefix=f"cpu-p1-{name}-") as tmp:
        tmp_path = Path(tmp)
        h = tmp_path / "harness.c"
        exe = tmp_path / f"test_{name}"
        h.write_text(harness_code)
        cmd = shlex.split(cc) + [
            "-O1" if sanitize else "-O2",
            "-Wall",
            "-Werror=vla",
            "-Werror=declaration-after-statement",
            f"-I{repo_root}",
            f"-I{repo_root / 'src'}",
            f"-I{repo_root / 'src/includes'}",
            f"-I{repo_root / 'src/cpu/m68000'}",
            f"-I{repo_root / 'src/mame2003'}",
            f"-I{repo_root / 'src/libretro-common/include'}",
            "-D__LIBRETRO__",
            "-DHAS_M68000=1",
            "-DHAS_M68010=1",
            "-DHAS_M68EC020=1",
            "-DHAS_M68020=1",
        ]
        if sanitize:
            cmd += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        subprocess.run(cmd + [str(repo_root / s) for s in sources] + [str(h), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[1]

    run_test("sh2", ["src/cpu/sh2/sh2.c"], SH2_HARNESS, repo_root, args.cc, args.sanitize)
    run_test("arm", ["src/cpu/arm/arm.c"], ARM_HARNESS, repo_root, args.cc, args.sanitize)
    run_test(
        "m68k",
        [
            "src/cpu/m68000/m68kcpu.c",
            "src/cpu/m68000/m68kopac.c",
            "src/cpu/m68000/m68kopdm.c",
            "src/cpu/m68000/m68kopnz.c",
            "src/cpu/m68000/m68kops.c",
        ],
        M68K_HARNESS,
        repo_root,
        args.cc,
        args.sanitize,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
