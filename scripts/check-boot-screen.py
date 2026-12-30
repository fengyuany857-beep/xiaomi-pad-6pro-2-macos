#!/usr/bin/env python3
"""Host check of the start screen: what BootScreen.h draws, how the kernel goes on where the firmware stopped, and when the display
driver's own methods (patches/gopframebuffer/0003) let macOS have the panel.

--preview FILE writes what the code itself drew, turned the way the tablet is held (needs Pillow)."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCREEN = ROOT / 'firmware/Platforms/Xiaomi/liuqinPkg/Drivers/BootScreenDxe'
PATCH = ROOT / 'patches/gopframebuffer/0003-hold-the-start-screen.patch'

DRAW = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define PE_parse_boot_argn(name, out, size) (*(out) = argument, 1)
static uint32_t argument;
static uint64_t now = 1000000;
#define mach_absolute_time() now
#define absolutetime_to_nanoseconds(ticks, out) (*(out) = (ticks) * 125 / 3)
#include "BootScreen.c"
enum {STRIDE = BS_HEIGHT + 8, GUARD = 0x12345678};
static unsigned pixels[STRIDE * BS_WIDTH + 64];
int main(int count, char **names) {
	const struct bs_panel p = {pixels, STRIDE};
	for (unsigned i = 0; i < sizeof pixels / 4; ++i) pixels[i] = GUARD;
	assert(bs_shown(&p) == -1);
	// Off, or another panel: nothing is touched.
	assert(!liuqin_boot_screen_begin(pixels, STRIDE, BS_HEIGHT, BS_WIDTH));
	argument = 1;
	assert(!liuqin_boot_screen_begin(pixels, STRIDE, BS_WIDTH, BS_HEIGHT) && pixels[0] == GUARD);
	bs_draw(&p);
	assert(bs_shown(&p) == 0);
	// 10 s of firmware, then the kernel: never back, never over its part.
	unsigned at = 0, before = 0;
	for (int i = 0; i < 200; ++i) {before = at; at = bs_step(&p, at, BS_FIRMWARE, 50); assert(at >= before && at <= BS_FIRMWARE);}
	const int firmware = bs_shown(&p);
	assert(firmware == (int)(at >> 8) && firmware > BS_BAR_WIDTH / 4);
	assert(liuqin_boot_screen_begin(pixels, STRIDE, BS_HEIGHT, BS_WIDTH) && bs_shown(&p) == firmware);
	for (int i = 0; i < 280; ++i) liuqin_boot_screen_step(100, false);
	const int kernel = bs_shown(&p);
	assert(kernel > firmware + BS_BAR_WIDTH / 4 && kernel <= BS_KERNEL >> 8);
	if (count > 1) {FILE *f = fopen(names[1], "wb"); fwrite(pixels, 4, STRIDE * BS_WIDTH, f); fclose(f);}
	for (int i = 0; i < 6000; ++i) liuqin_boot_screen_step(100, false);
	assert(bs_shown(&p) == BS_KERNEL >> 8);
	liuqin_boot_screen_step(100, true);
	assert(bs_shown(&p) == BS_BAR_WIDTH);
	// Only the 1800 columns of the picture were written, and it stands in the middle.
	for (unsigned x = 0; x < BS_WIDTH; ++x) for (unsigned y = BS_HEIGHT; y < STRIDE; ++y) assert(pixels[x * STRIDE + y] == GUARD);
	for (unsigned i = STRIDE * BS_WIDTH; i < sizeof pixels / 4; ++i) assert(pixels[i] == GUARD);
	assert(BS_LOGO_X * 2 + BS_LOGO_WIDTH - BS_WIDTH <= 1 && BS_LOGO_X * 2 + BS_LOGO_WIDTH - BS_WIDTH >= -1);
	// Without the firmware's picture the kernel draws its own.
	for (unsigned i = 0; i < STRIDE * BS_WIDTH; ++i) pixels[i] = 0;
	assert(liuqin_boot_screen_begin(pixels, STRIDE, BS_HEIGHT, BS_WIDTH) && bs_shown(&p) == 0);
	// The Dock's first start, not its later ones.
	native_boot_screen_exec("DockHelper");
	assert(!liuqin_boot_screen_desktop_ms());
	native_boot_screen_exec("Dock");
	now += 24000 * 500; assert(liuqin_boot_screen_desktop_ms() == 501);
	native_boot_screen_exec("Dock"); assert(liuqin_boot_screen_desktop_ms() == 501);
	printf("PASS: the picture, and the bar from %d to %d of %d columns\n", firmware, kernel, BS_BAR_WIDTH);
}
"""

HOLD = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
typedef uint64_t addr64_t; typedef int IOReturn;
enum {kIOReturnSuccess, kIOReturnError, kIODirectionOut, kIOMapAnywhere = 1, kIOMapReadOnly = 2, kIOMapCopybackCache = 4};
#define OSSafeReleaseNULL(p) do {if (p) {(p)->release(); (p) = nullptr;}} while (0)
#define IOLog(...) snprintf(logged, sizeof logged, __VA_ARGS__)
static char logged[400];
struct OSObject {int refs = 1; void retain() {++refs;} void release() {assert(--refs > 0 || true);} };
struct IOMemoryMap : OSObject {uint64_t at, length; uint64_t getVirtualAddress() {return at;} uint64_t getLength() {return length;}
	uint64_t getPhysicalAddress() {return 0xb8000000;}};
struct IOMemoryDescriptor : OSObject {
	std::vector<unsigned char> bytes; int wired = 0; bool refuse = false; IOMemoryMap view;
	IOReturn prepare(int) {if (refuse) return kIOReturnError; ++wired; return kIOReturnSuccess;}
	void complete() {assert(--wired >= 0);}
	IOMemoryMap *map(int) {assert(wired); view.at = (uint64_t)bytes.data(); view.length = bytes.size(); return &view;}
};
struct IOTimerEventSource : OSObject {
	typedef void (*Action)(OSObject *, IOTimerEventSource *); uint32_t ms = 0;
	static IOTimerEventSource *timerEventSource(OSObject *, Action) {static IOTimerEventSource one; one.ms = 0; return &one;}
	void setTimeoutMS(uint32_t v) {ms = v;} void cancelTimeout() {ms = 0;}
};
struct IOWorkLoop {IOReturn addEventSource(IOTimerEventSource *) {return 0;} void removeEventSource(IOTimerEventSource *) {}};
struct PE_Video {uint64_t v_baseAddr, v_rowBytes, v_width, v_height;};
static int PE_current_console(PE_Video *v) {*v = {0xb8000000, 1800 * 4, 1800, 2880}; return 0;}
static void flush_dcache64(addr64_t, unsigned, bool) {}
static bool native_legacy_prepare_scanout() {return true;}
static int native_legacy_turned = 1, shown; static const void *shownFrom; static unsigned steps; static bool full, available = true;
static uint8_t *halfTable() {return nullptr;}
static int copy(volatile void *, uint64_t, uint64_t, uint32_t w, uint32_t h, const void *from, uint64_t, uint64_t, const uint32_t *, const uint32_t *,
	int, const uint8_t *, uint32_t) {assert(w == 2880 && h == 1800); ++shown; shownFrom = from; return 1;}
static int (*native_legacy_blit_turned)(volatile void *, uint64_t, uint64_t, uint32_t, uint32_t, const void *, uint64_t, uint64_t, const uint32_t *,
	const uint32_t *, int, const uint8_t *, uint32_t) = copy, (*native_legacy_blit_scaled)(volatile void *, uint64_t, uint64_t, uint32_t, uint32_t,
	const void *, uint64_t, uint64_t, const uint32_t *, const uint32_t *, int, const uint8_t *, uint32_t) = copy;
extern "C" bool liuqin_boot_screen_begin(volatile uint32_t *, uint64_t, uint32_t, uint32_t) {return available;}
static uint32_t desktop;
extern "C" uint32_t liuqin_boot_screen_desktop_ms(void) {return desktop;}
extern "C" void liuqin_boot_screen_step(uint32_t, bool done) {assert(!full); ++steps; full = done;}
// The GPU: what it still draws is not in the surface yet.
struct IOMemoryDescriptor; static IOMemoryDescriptor *drawing; static std::vector<unsigned char> drawn; static bool hung; static uint64_t clockUs;
extern "C" bool liuqin_gpu_surface_ready(const void *, uint32_t ms) {
	if (hung) {clockUs += ms * 1000; return false;}
	if (drawing) {drawing->bytes = drawn; drawing = nullptr; clockUs += 15000;}
	return true;
}
static uint64_t nowUs() {return clockUs += 300000;}

struct NativeLegacyDisplay : OSObject {
	IOWorkLoop loop; IOMemoryMap boot, *bootMapping = &boot; bool primary = true, transferred = false, shadowValid = true;
	IOWorkLoop *getWorkLoop() {return &loop;}
#include "methods.inc"
};

static const uint32_t all[4] = {0, 0, 2880, 1800};
struct Frame {OSObject surface; IOMemoryDescriptor memory; Frame() {memory.bytes.assign(2880 * 1800 * 4, 0);}
	void fill(unsigned from, unsigned to, uint32_t color) {uint32_t *p = (uint32_t *)memory.bytes.data();
		for (unsigned i = from * 2880; i < to * 2880; ++i) p[i] = color;}
	void picture(unsigned from, unsigned to) {uint32_t *p = (uint32_t *)memory.bytes.data();
		for (unsigned y = from; y < to; ++y) for (unsigned x = 0; x < 2880; ++x) p[y * 2880 + x] = 0xff000000u | (x / 24) << 16 | (y / 24) << 8 | 3;}
	bool idle() {return !memory.wired && memory.refs == 1 && surface.refs == 1;}};
static bool offer(NativeLegacyDisplay &d, Frame &f) {return d.holdFrame(&f.surface, &f.memory, 2880 * 4, all, all, 2880, 1800, false);}
static unsigned run(NativeLegacyDisplay &d, unsigned limit) {
	unsigned ms = 0;
	while (d.screenHeld && ms < limit) {ms += d.screenTimer->ms; if (desktop) desktop += d.screenTimer->ms; d.screenTick();}
	return ms;
}
static void start(NativeLegacyDisplay &d) {shown = 0; steps = 0; full = false; desktop = 0; d.startBootScreen(); assert(d.screenHeld);}
int main() {
	static Frame black, dock, gray, page, dark, half, typing;
	dock.picture(0, 50); dock.picture(1200, 1800);      // a menu bar, a Dock and a window over black: a third of the screen, as in start 34
	gray.fill(0, 1800, 0xff303030); gray.picture(1200, 1800);
	page.picture(0, 1800);
	dark.picture(0, 1800); {uint32_t *p = (uint32_t *)dark.memory.bytes.data(); for (unsigned i = 0; i < 2880 * 1800; ++i) p[i] = 0xff000000u | ((p[i] >> 3) & 0x0f0f0f);}
	half.picture(0, 1800); {uint32_t *p = (uint32_t *)half.memory.bytes.data(); for (unsigned i = 0; i < 2880 * 1800; ++i) p[i] = 0xff000000u | ((p[i] >> 1) & 0x7f7f7f);}
	typing.picture(0, 1000); typing.fill(1000, 1800, 0xff101010);
	{   // the login page, then the desktop
		NativeLegacyDisplay d; start(d);
		assert(run(d, 60000) >= 60000 && steps == 600 && !shown);   // no frame at all
		assert(offer(d, black) && offer(d, dock) && black.idle() && dock.memory.wired == 1);
		run(d, 3000); assert(d.screenHeld && !shown);
		assert(offer(d, page));
		unsigned ms = run(d, 10000);
		assert(!d.screenHeld && shown == 1 && full && shownFrom == page.memory.bytes.data() && ms >= 400 && ms <= 1000 && page.idle() && dock.idle());
		// Until the Dock starts the frames take their own way: a page, one plain color, a page with a dark keyboard over its lower part.
		assert(!d.awaitsPage() && !offer(d, page) && !offer(d, gray) && !offer(d, typing) && !offer(d, page) && page.idle() && typing.idle());
		// Then the login page stays while the desktop is black, without the bar, until its picture is there.
		const unsigned before = steps;
		desktop = 1; assert(d.awaitsPage() && !offer(d, page) && page.idle());
		assert(offer(d, gray)); run(d, 4000); assert(offer(d, dock)); run(d, 9000); assert(d.screenHeld && shown == 1);
		assert(offer(d, page)); ms = run(d, 5000);
		assert(!d.screenHeld && shown == 2 && ms <= 600 && steps == before && page.idle() && gray.idle());
		desktop = 60000; assert(!d.awaitsPage() && !offer(d, dock) && dock.idle());   // a full black window later is no matter
		d.stopBootScreen();
	}
	{   // the desktop comes without its picture, and windows cover more than half of the black (0.1.17)
		static Frame bare, night, terminal; bare.picture(0, 1000); bare.fill(1000, 1800, 0xff000000);
		night.picture(0, 1200); night.fill(1200, 1800, 0xff000000); terminal.picture(0, 1250); terminal.fill(1250, 1800, 0xff000000);
		NativeLegacyDisplay d; start(d);
		offer(d, page); run(d, 5000); assert(shown == 1 && !d.screenHeld);
		desktop = 9000; assert(!offer(d, page) && offer(d, bare)); run(d, 8000); assert(d.screenHeld && shown == 1);
		assert(offer(d, page)); const unsigned ms = run(d, 5000);
		assert(!d.screenHeld && shown == 2 && ms <= 600 && bare.idle() && page.idle());
		assert(!offer(d, terminal) && terminal.idle());   // the desktop is up: a black window is a window
		d.stopBootScreen();
		NativeLegacyDisplay e; start(e);   // a picture that is a third black itself
		offer(e, night); run(e, 5000); assert(shown == 1 && !e.screenHeld);
		desktop = 1; assert(!offer(e, night) && night.idle());
		e.stopBootScreen();
		NativeLegacyDisplay f; start(f);   // it never comes: the limit
		offer(f, page); run(f, 5000); desktop = 1; assert(offer(f, bare)); run(f, 60000);
		assert(!f.screenHeld && shown == 2 && desktop >= 40000 && desktop <= 40400 && bare.idle());
		f.stopBootScreen();
	}
	{   // the password is accepted: the page fades, the screen is black before and after the Dock's start, and once more with the desktop
		NativeLegacyDisplay d; start(d);
		offer(d, page); run(d, 5000); assert(shown == 1);
		assert(!offer(d, page) && !offer(d, half) && offer(d, dark) && strstr(logged, "held"));
		run(d, 200); assert(d.screenHeld && offer(d, black) && dark.idle());
		run(d, 3000); assert(d.screenHeld && shown == 1);
		desktop = 1; assert(offer(d, black)); run(d, 8000); assert(d.screenHeld && shown == 1);   // no limit of the login's any more
		assert(offer(d, page)); run(d, 600); assert(!d.screenHeld && shown == 2 && black.idle());
		assert(!d.awaitsPage() && !offer(d, page) && offer(d, black));
		run(d, 200); assert(d.screenHeld && !offer(d, page) && !d.screenHeld && shown == 2 && black.idle() && page.idle());   // back at once
		assert(!offer(d, gray) && offer(d, black)); const unsigned ms = run(d, 60000);            // it stays black: a program over the whole screen
		assert(ms >= 5000 && ms <= 5300 && shown == 3 && !offer(d, black) && black.idle() && d.desktopUp);
	}
	{   // 15 s after the Dock's start nothing is looked at any more, or 15 s after the last dark frame, 90 s at the most
		NativeLegacyDisplay d; start(d); offer(d, page); run(d, 5000); desktop = 1; offer(d, black); offer(d, page); run(d, 600);
		assert(shown == 2 && !offer(d, page) && !d.desktopUp); desktop = 15002; assert(!offer(d, black) && d.desktopUp && black.idle());
		NativeLegacyDisplay e; start(e); offer(e, page); run(e, 5000); desktop = 1; offer(e, black); offer(e, page); run(e, 600);
		for (desktop = 14000; desktop < 90000; desktop += 14000) assert(offer(e, black) && !offer(e, page) && !e.desktopUp && page.idle() && black.idle());
		assert(desktop > 90000 && !offer(e, black) && e.desktopUp && strstr(logged, "every frame"));
		NativeLegacyDisplay f; start(f); offer(f, page); run(f, 5000); desktop = 1; offer(f, black); offer(f, page); run(f, 600);
		desktop = 14000; assert(offer(f, black) && !offer(f, page)); desktop = 20000; assert(offer(f, black));   // a black program, opened later
		const unsigned ms = run(f, 60000); assert(ms >= 1500 && ms <= 1700 && f.desktopUp && !offer(f, black) && black.idle());
	}
	{   // the GPU still draws the frame that comes: it is judged by what it will be, not by what was in the surface before
		NativeLegacyDisplay d; start(d); offer(d, page); run(d, 5000); assert(shown == 1);
		static Frame again; again.picture(0, 1800);
		drawing = &again.memory; drawn = black.memory.bytes; assert(offer(d, again) && !drawing);   // a page before, black now
		run(d, 300); desktop = 1; offer(d, page); run(d, 600); assert(!d.screenHeld && d.desktopSeen);
		static Frame fresh; drawing = &fresh.memory; drawn = page.memory.bytes; assert(!offer(d, fresh) && !drawing && fresh.idle());   // and the other way round
		assert(d.drawingUs >= 15000 && !d.looksLate);
		hung = true; assert(!offer(d, black) && black.idle() && d.looksLate == 1); hung = false;      // it does not get done: not this driver's matter
	}
	{   // no Dock follows, as when the tablet is shut down from the login page: 20 s, and then no more
		NativeLegacyDisplay d; start(d); offer(d, page); run(d, 5000); assert(offer(d, black)); const unsigned ms = run(d, 60000);
		assert(ms >= 20000 && ms <= 20300 && shown == 2 && !offer(d, black) && black.idle());
	}
	{   // a page that goes to a much darker one and stays there
		NativeLegacyDisplay d; start(d); offer(d, page); run(d, 5000); assert(offer(d, dark)); const unsigned ms = run(d, 60000);
		assert(ms <= 600 && shown == 2 && !offer(d, dark));
	}
	{   // automatic login: the start screen stays until the desktop has its picture, 17 s after the Dock
		NativeLegacyDisplay d; start(d);
		offer(d, black); run(d, 3700); desktop = 1; offer(d, dock); run(d, 16800); assert(d.screenHeld && !shown);
		offer(d, page); run(d, 5000); assert(shown == 1 && shownFrom == page.memory.bytes.data() && !d.awaitsPage() && !offer(d, black));
	}
	{   // a dark picture is one, too; a desktop of one color comes after 5 s, a black one 40 s after the Dock
		NativeLegacyDisplay d; start(d);
		offer(d, dark); run(d, 5000); assert(shown == 1 && shownFrom == dark.memory.bytes.data());
		desktop = 1; offer(d, gray); unsigned ms = run(d, 60000);
		assert(ms >= 5000 && ms <= 5500 && shown == 2 && !d.awaitsPage());
		NativeLegacyDisplay e; start(e); offer(e, page); run(e, 5000); desktop = 1; offer(e, dock); ms = run(e, 60000);
		assert(ms >= 39500 && ms <= 40500 && shown == 2 && shownFrom == dock.memory.bytes.data() && !e.awaitsPage());
	}
	{   // a black login page after 40 s, without the Dock
		NativeLegacyDisplay d; start(d); offer(d, black); const unsigned ms = run(d, 60000);
		assert(ms >= 40000 && ms <= 40500 && shown == 1);
	}
	{   // no page for 40 s, but no frame to hold either: over
		NativeLegacyDisplay d; start(d); offer(d, page); run(d, 5000); desktop = 40001;
		assert(!d.awaitsPage() && !offer(d, black) && d.desktopUp);
	}
	{   // memory that cannot be wired: the frame before it stays the kept one
		NativeLegacyDisplay d; start(d);
		offer(d, page); black.memory.refuse = true; assert(offer(d, black)); black.memory.refuse = false;
		run(d, 5000); assert(shown == 1 && shownFrom == page.memory.bytes.data());
	}
	{   // stopped while a frame is kept; and a board without a start screen
		NativeLegacyDisplay d; start(d);
		offer(d, page); d.stopBootScreen(); assert(!d.screenHeld && page.idle());
		available = false; d.startBootScreen(); assert(!d.screenHeld && !d.screenTimer && !offer(d, page));
	}
	puts("PASS: black and half-built frames are held at the start, from the password to the desktop and while it settles; pages are shown, one color after 5 s");
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview', type=Path)
    args = parser.parse_args()
    added = [line[1:] for line in PATCH.read_text().splitlines() if line.startswith('+') and not line.startswith('+++')]
    first = next(i for i, line in enumerate(added) if 'enum : uint32_t {kHoldTickMs' in line)
    last = next(i for i in range(first, len(added)) if added[i] == '#endif')
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / 'pexpert').mkdir()
        (folder / 'pexpert/pexpert.h').write_text('')
        (folder / 'kern').mkdir()
        (folder / 'kern/clock.h').write_text('')
        (folder / 'draw.c').write_text(DRAW)
        (folder / 'hold.cpp').write_text(HOLD)
        (folder / 'methods.inc').write_text('\n'.join(added[first:last]).replace('__asm__ volatile("dsb sy" ::: "memory");', ''))
        flags = ['-g', '-O1', '-Wall', '-Wextra', '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-I', folder]
        raw = folder / 'panel.raw'
        subprocess.run(['cc', '-std=gnu11', *flags, '-I', SCREEN, '-I', ROOT / 'package', folder / 'draw.c', '-o', folder / 'draw'], check=True)
        subprocess.run([folder / 'draw', raw], check=True)
        subprocess.run(['c++', '-std=c++17', '-Wno-address', *flags, folder / 'hold.cpp', '-o', folder / 'hold'], check=True)
        subprocess.run([folder / 'hold'], check=True)
        if args.preview:
            from PIL import Image
            panel = Image.frombytes('RGB', (1808, 2880), raw.read_bytes(), 'raw', 'BGRX').crop((0, 0, 1800, 2880))
            panel.rotate(90, expand=True).save(args.preview)


if __name__ == '__main__':
    main()
