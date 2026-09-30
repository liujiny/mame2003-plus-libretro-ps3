# PS3 PGM memory changes

KOV loads large PGM graphics regions. The PS3 path reduces its memory peak
without changing the decoded pixels:

- The sprite colour buffer is allocated at its required size (42 MiB for
  KOV), rather than at the legacy 64 MiB power-of-two address span.
- An empty background workspace is released before sprite expansion and
  recreated afterward. The packed sprite source is released after expansion.
- Text and background graphics use raw layouts backed by their regions,
  avoiding a second decoded copy.
- Allocation failures are checked before the buffers are used. The legacy
  sprite address mask remains in effect; padding reads return zero.

The PS3 build also avoids optional RetroArch notification widgets when the
system memory query reports less than 32 MiB available at widget startup.
This guard is in the frontend (`driver.c`), not the MAME core. It leaves the
display and menu drivers enabled.

In the 2026-09-25 real-PS3 test, `kov.zip` reached gameplay and at least
frame 600. That run's settings had notification widgets already disabled,
so it does not independently verify the automatic 32 MiB guard. The run
did confirm that the core's PGM low-memory path remained playable.

The kernel's available-memory figure is not equivalent to the largest
available libc heap block. The diagnostic logging implementation used to
find the hang has been removed from the active source; archived test logs
and packages are historical artifacts, not part of normal builds.
