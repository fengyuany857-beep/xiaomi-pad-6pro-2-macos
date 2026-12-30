#!/usr/bin/env python3
"""Host test of package/LoginFirst.c: whose threads are raised, who waits, and that all of it is taken back once."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = r"""
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
struct proc;
typedef int wait_result_t, kern_return_t, boolean_t; typedef struct task *task_t; typedef struct thread *thread_t; typedef uint64_t user_addr_t;
#define KERN_SUCCESS 0
extern int PE_parse_boot_argn(const char *, void *, int);
extern int kernel_thread_start(void (*)(void *, wait_result_t), void *, thread_t *);
extern void thread_deallocate(thread_t);
extern char *proc_best_name(struct proc *); extern int proc_ppid(struct proc *);
extern thread_t current_thread(void);
"""
TEST = r"""
#include <assert.h>
#include <string.h>
#include "LoginFirst.c"
struct task {int background, sets; uint64_t threads[80]; int raised[80]; int count;};
struct proc {struct task task; const char *name; int pid, parent, gone;};
static struct proc procs[200];
static unsigned count, clock_ms, desktop_at, mode, given, started, waiting;
uint32_t liuqin_boot_screen_desktop_ms(void) {return clock_ms < desktop_at ? 0 : clock_ms - desktop_at + 1;}
task_t proc_task(struct proc *p) {return &p->task;} char *proc_best_name(struct proc *p) {return (char *)p->name;}
int proc_pid(struct proc *p) {return p->pid;} int proc_ppid(struct proc *p) {return p->parent;}
int fill_taskthreadlist(task_t t, void *to, int most, bool ids) {
	assert(ids); int n = 0;
	for (int i = 0; i < t->count && n < most; ++i) if (t->threads[i]) ((uint64_t *)to)[n++] = t->threads[i];
	return n * 8;
}
static int *of(task_t t, uint64_t id) {for (int i = 0; i < t->count; ++i) if (t->threads[i] == id) return &t->raised[i]; return NULL;}
int proc_thread_qos_add_override(task_t t, thread_t n, uint64_t id, int qos, boolean_t one, user_addr_t r, int type) {
	assert(!n && qos == 5 && one && r == Resource && type == 3); int *k = of(t, id); assert(k && !*k); *k = 1; return 0;
}
int proc_thread_qos_remove_override(task_t t, thread_t n, uint64_t id, user_addr_t r, int type) {
	assert(!n && r == Resource && type == 3); int *k = of(t, id); assert(k && *k == 1); *k = 0; return 0;
}
void proc_set_task_policy(task_t t, int category, int flavor, int value) {assert(category == 1 && flavor == 0x21 && t->background != value); t->background = value; ++t->sets;}
int proc_get_task_policy(task_t t, int category, int flavor) {assert(category == 1 && flavor == 0x21); return t->background;}
int PE_parse_boot_argn(const char *name, void *out, int size) {assert(!strcmp(name, "login-first") && size == 4); if (given) *(uint32_t *)out = mode; return given;}
int kernel_thread_start(void (*f)(void *, wait_result_t), void *c, thread_t *t) {(void)t; ++started; f(c, 0); return 0;}
void thread_deallocate(thread_t t) {(void)t;} kern_return_t thread_terminate(thread_t t) {(void)t; return 0;} thread_t current_thread(void) {return 0;}
void proc_iterate(unsigned flags, int (*f)(struct proc *, void *), void *c, int (*filter)(struct proc *, void *), void *d) {
	assert(flags == 5 && !filter && !d);
	for (unsigned i = 0; i < count; ++i) if (!procs[i].gone) assert(!f(&procs[i], c));
}
static struct proc *add(const char *name, int parent) {
	assert(count < 200);
	struct proc *p = &procs[count]; *p = (struct proc){.name = name, .pid = 100 + (int)count, .parent = parent}; ++count; return p;
}
static struct proc *agent, *extension, *finder, *geod, *homed, *own, *child, *cut, *sound;
static void (*story)(unsigned);
void IOSleep(unsigned ms) {
	clock_ms += ms; const uint32_t now = liuqin_boot_screen_desktop_ms();
	if (!now) {++waiting; assert(ms == WaitMs); for (unsigned i = 0; i < count; ++i) assert(&procs[i] == sound ? procs[i].task.background : !procs[i].task.sets);}
	else if (sound && now > 1) assert(!sound->task.background && sound->task.sets == 2);
	if (now && story) story(now);
}
static void login(unsigned now) {
	if (now >= 1000 && !homed) {
		assert(agent->task.raised[0] && agent->task.raised[1] && geod->task.background && !finder->task.sets && !finder->task.raised[0]);
		homed = add("homed", 1); own->task.background = 1;
		extension->task.threads[1] = 71; extension->task.count = 2;    // new ones of a program that runs
		child = add("helper", geod->pid); child->task.background = 1;  // it has the class from its parent
	}
	if (now >= 3000 && now < HoldMs) assert(extension->task.raised[1] && homed->task.background && cut->task.background);
	if (now >= 5000 && now < 5200) {extension->task.threads[0] = 0; cut->gone = 1;}   // one ended
	if (now > HoldMs + PassMs) for (int i = 0; i < 2; ++i) assert(!agent->task.raised[i] && (!extension->task.threads[i] || !extension->task.raised[i]));
}
static unsigned seen;
static void folders_first(unsigned now) {if (now > PassMs && now < HoldMs) for (unsigned i = 0; i < count; ++i) if (procs[i].task.raised[0]) seen |= 1u << i;}
static void begin(unsigned how, unsigned is_given) {memset(&first, 0, sizeof first); memset(procs, 0, sizeof procs); count = started = waiting = 0; clock_ms = 0; desktop_at = 60000; mode = how; given = is_given;}
int main(void) {
	begin(0, 1); liuqin_login_first_start(); assert(!started);
	begin(0, 0); story = login;
	agent = add("WallpaperAgent", 1); agent->task.threads[0] = 60; agent->task.threads[1] = 61; agent->task.count = 2;
	extension = add("WallpaperAerialsExtension", 1); extension->task.threads[0] = 70; extension->task.count = 1;
	finder = add("Finder", 1); finder->task.threads[0] = 80; finder->task.count = 1;
	geod = add("com.apple.geod", 1); own = add("taskpolicy", 1); cut = add("intelligencepla", 1); add("intelligence", 1); add("launchd", 0); sound = add("audiomxd", 1);
	liuqin_login_first_start();
	assert(started == 1 && waiting == 199 && first.raised == 4 && first.held == 3 && !first.missed);
	assert(!geod->task.background && geod->task.sets == 2 && !homed->task.background && homed->task.sets == 2 && !child->task.background);
	assert(own->task.background == 1 && !own->task.sets && !finder->task.sets && !procs[6].task.sets && !procs[7].task.sets);
	assert(clock_ms - desktop_at < HoldMs + PassMs + 2 * ReleaseMs + 1);   // the one that ended takes no time
	begin(1, 1); story = NULL; sound = NULL; add("audiomxd", 1); geod = add("com.apple.geod", 1); agent = add("WallpaperAgent", 1); agent->task.count = 80;
	for (int i = 0; i < 80; ++i) agent->task.threads[i] = 200 + (unsigned)i;
	liuqin_login_first_start(); assert(!geod->task.sets && first.raised == Threads);
	begin(2, 1); for (unsigned i = 0; i < 150; ++i) add("mdworker_shared", 1);
	liuqin_login_first_start(); assert(first.held == Held && first.missed && !first.raised);
	for (unsigned i = 0; i < 150; ++i) assert(!procs[i].task.background);
	begin(4, 1); sound = add("audiomxd", 1); add("Wallpaper", 1)->task.count = 1; liuqin_login_first_start(); assert(sound->task.sets >= 2);
	for (unsigned how = 8; how; how = how == 8 ? 7 : 0) {   // the programs of iCloud Drive's folders, with 8 and not without it
		begin(how, 1); sound = NULL; const unsigned wanted = how == 8 ? 3 : 1;
		static const char *const names[] = {"fileproviderd", "bird", "com.apple.CloudDocs.iCloudDriveF", "birdcage", "WallpaperAgent"};
		for (unsigned i = 0; i < 5; ++i) {struct proc *p = add(names[i], 1); p->task.threads[0] = 300 + i; p->task.count = 1;}
		seen = 0; story = folders_first; liuqin_login_first_start(); story = NULL;
		assert(first.raised == wanted && !first.held && seen == (how == 8 ? 7u : 16u));
		for (unsigned i = 0; i < 5; ++i) assert(!procs[i].task.raised[0] && !procs[i].task.sets);
	}
	puts("PASS: the threads of the wallpaper and of iCloud Drive's folders are raised, the others wait 20 s after the Dock's start, and all of it is taken back");
}
"""

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    for name in ('kern/task.h', 'kern/thread.h', 'pexpert/pexpert.h', 'sys/param.h', 'sys/proc.h', 'sys/systm.h'):
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text('#include "kernel.h"\n')
    (folder / 'kernel.h').write_text(KERNEL)
    (folder / 'test.c').write_text(TEST)
    subprocess.run(['cc', '-std=gnu11', '-g', '-Wall', '-Wextra', '-Wno-format', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', folder, '-I', ROOT / 'package', folder / 'test.c', '-o', folder / 'test'], check=True)
    subprocess.run([folder / 'test'], check=True)
