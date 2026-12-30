// SPDX-License-Identifier: BSD-2-Clause-Patent
// The kernel's part of the start screen (boot-screen=1): the logo and the bar that the firmware drew stay on the panel until macOS has a
// page to show. The display driver (patches/gopframebuffer/0003-hold-the-start-screen.patch) calls this from its work loop, asks when to
// end it and shows the page.
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <kern/clock.h>
#include <pexpert/pexpert.h>
#include "BootScreen.h"

static struct bs_panel panel;
static unsigned position;
static uint64_t desktop_began;   // absolute time of the Dock's first start, which is where a login begins to build the desktop

// Every exec, from bsd/kern/kern_exec.c. The core's reference link stubs optional hooks by the prefix native_.
void native_boot_screen_exec(const char *name) {
  if (!desktop_began && !strcmp(name, "Dock")) desktop_began = mach_absolute_time();
}

uint32_t liuqin_boot_screen_desktop_ms(void) {
  if (!desktop_began) return 0;
  uint64_t ns = 0;
  absolutetime_to_nanoseconds(mach_absolute_time() - desktop_began, &ns);
  return ns / 1000000 < 0xffffffffu ? (uint32_t)(ns / 1000000) + 1 : 0xffffffffu;
}

bool liuqin_boot_screen_begin(volatile uint32_t *pixels, uint64_t stride, uint32_t width, uint32_t height) {
  uint32_t wanted = 0;
  if (!PE_parse_boot_argn("boot-screen", &wanted, sizeof(wanted)) || !wanted || width != BS_HEIGHT || height != BS_WIDTH) return false;
  panel.pixels = pixels;
  panel.stride = (unsigned)stride;
  int shown = bs_shown(&panel);
  if (shown < 0) {   // a firmware without the start screen
    bs_draw(&panel);
    shown = 0;
  }
  position = (unsigned)shown << 8;
  return true;
}

// MS after the last call. DONE fills the bar.
void liuqin_boot_screen_step(uint32_t ms, bool done) {
  if (done) {
    bs_bar(&panel, 0, BS_BAR_WIDTH, BS_DONE);
    position = BS_FULL;
  } else {
    position = bs_step(&panel, position, BS_KERNEL, ms * 8 / 14);   // the kernel's part takes about 28 s
  }
}
