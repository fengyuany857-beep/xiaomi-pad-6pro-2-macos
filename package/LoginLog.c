// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only in a start with the kernel log on the cable (usb=4): every second from the Dock's first start on, for 25 s, what the programs that
// build the desktop did.
//   LIUQIN LOGIN: 3000 ms: WindowServer 40/25, Dock 30/80/6, ...
// The first number is the time they ran, the second the time they were ready and waited for a core, in percent of one core over the
// second and over all their threads. The third, when there is one, is what they read from the disk, in MB. A program that does neither
// waits for another one. Programs of the same name count as one.
#include <sys/param.h>
#include <sys/proc.h>
#include <sys/resource.h>
#include <sys/systm.h>
#include <kern/clock.h>
#include <kern/task.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <string.h>

void liuqin_login_log_start(void);

extern uint32_t liuqin_boot_screen_desktop_ms(void);
extern task_t proc_task(struct proc *);
extern kern_return_t thread_terminate(thread_t);
extern void proc_iterate(unsigned, int (*)(struct proc *, void *), void *, int (*)(struct proc *, void *), void *);
extern int fill_task_rusage(task_t, rusage_info_current *);
extern int fill_task_io_rusage(task_t, rusage_info_current *);
extern void IOSleep(unsigned);

enum {LoginPassMs = 1000, LoginSeconds = 25, LoginWaitMs = 600000, Live = 1u << 0 | 1u << 2};
static const char *const login_programs[] = {
    "loginwindow", "WindowServer", "Dock", "Finder", "WallpaperAgent", "WallpaperAerialsExtension", "ControlCenter", "MenuBarAgent",
    "SystemUIServer", "WindowManager", "NotificationCenter", "launchd", "tccd", "cfprefsd", "lsd", "opendirectoryd", "distnoted",
    "iconservicesagent", "iconservicesd", "fontd", "trustd", "syspolicyd", "runningboardd", "launchservicesd", "coreservicesd",
    "containermanagerd", "secd", "securityd",
};
enum {Programs = sizeof login_programs / sizeof login_programs[0]};
struct login_use {uint64_t ran, ready, read;};
static struct login_state {
    struct login_use use[2][Programs];
    rusage_info_current one;
    unsigned at;
} login;

static int login_note(struct proc *p, void *context)
{
    struct login_state *s = context;
    const task_t task = proc_task(p);
    const char *name = proc_best_name(p);
    if (!task) return 0;
    for (unsigned i = 0; i < Programs; ++i) {
        if (strcmp(name, login_programs[i])) continue;
        memset(&s->one, 0, sizeof s->one);
        fill_task_rusage(task, &s->one);
        fill_task_io_rusage(task, &s->one);
        const uint64_t ran = s->one.ri_user_time + s->one.ri_system_time;
        struct login_use *u = &s->use[s->at][i];
        u->ran += ran;
        u->ready += s->one.ri_runnable_time > ran ? s->one.ri_runnable_time - ran : 0;   // the time it is runnable has its running in it
        u->read += s->one.ri_diskio_bytesread;
        break;
    }
    return 0;
}

static uint64_t since(uint64_t now, uint64_t then) {return now > then ? now - then : 0;}   // one of its name may have ended

static void login_show(const struct login_state *s, uint32_t ms, uint64_t passed)
{
    char line[400];
    size_t at = 0;
    for (unsigned i = 0; i < Programs; ++i) {
        const struct login_use *now = &s->use[s->at][i], *then = &s->use[!s->at][i];
        const uint64_t ran = since(now->ran, then->ran) * 100 / passed, ready = since(now->ready, then->ready) * 100 / passed,
                       read = since(now->read, then->read) >> 20;
        if (ran < 3 && ready < 3 && !read) continue;
        if (at + 64 > sizeof line) {printf("LIUQIN LOGIN: %u ms: %s,\n", ms, line); at = 0;}
        at += (size_t)snprintf(line + at, sizeof line - at, "%s%s %llu/%llu", at ? ", " : "", login_programs[i], ran, ready);
        if (read) at += (size_t)snprintf(line + at, sizeof line - at, "/%llu", read);
    }
    printf("LIUQIN LOGIN: %u ms: %s\n", ms, at ? line : "nothing");
}

static void login_worker(void *context, wait_result_t unused)
{
    struct login_state *s = context;
    (void)unused;
    uint64_t then = 0;
    unsigned shown = 0;
    for (unsigned waited = 0; waited < LoginWaitMs && shown < LoginSeconds; waited += LoginPassMs) {
        const uint64_t now = mach_absolute_time();
        s->at = !s->at;
        memset(s->use[s->at], 0, sizeof s->use[s->at]);
        proc_iterate(Live, login_note, s, NULL, NULL);
        const uint32_t ms = liuqin_boot_screen_desktop_ms();
        if (ms && then && now > then) {login_show(s, ms, now - then); ++shown;}
        then = now;
        IOSleep(LoginPassMs);
    }
    thread_terminate(current_thread());
}

void liuqin_login_log_start(void)
{
    uint32_t usb = 0;
    if (!PE_parse_boot_argn("usb", &usb, sizeof usb) || usb != 4) return;
    thread_t thread = NULL;
    if (kernel_thread_start(login_worker, &login, &thread) == KERN_SUCCESS) thread_deallocate(thread);
}
