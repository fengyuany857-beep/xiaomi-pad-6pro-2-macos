#!/usr/bin/env python3
"""Host test of package/LoginLog.c: who ran, who waited for a core, who read; two programs of one name, one that ended, and when it stops."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = r"""
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
struct proc;
typedef int wait_result_t, kern_return_t; typedef struct task *task_t; typedef struct thread *thread_t;
typedef struct {uint64_t ri_user_time, ri_system_time, ri_runnable_time, ri_diskio_bytesread;} rusage_info_current;
#define KERN_SUCCESS 0
extern void proc_iterate(unsigned, int (*)(struct proc *, void *), void *, int (*)(struct proc *, void *), void *);
extern uint64_t mach_absolute_time(void);
extern int PE_parse_boot_argn(const char *, void *, int);
extern int kernel_thread_start(void (*)(void *, wait_result_t), void *, thread_t *);
extern void thread_deallocate(thread_t); extern kern_return_t thread_terminate(thread_t);
extern const char *proc_best_name(struct proc *);
extern thread_t current_thread(void);
"""
TEST = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdlib.h>
#define printf said
static int said(const char *, ...);
#include "LoginLog.c"
#undef printf
struct task {uint64_t user, system, waited, bytes;};
struct proc {struct task task; const char *name; int gone;};
static struct proc procs[40];
static uint64_t now = 1000;
static unsigned pass, count = 5, lines, started, argument, dock;
static char line[600];
static int said(const char *format, ...) {va_list v; va_start(v, format); vsnprintf(line, sizeof line, format, v); va_end(v); ++lines; assert(strlen(line) < 430); return 0;}
uint32_t liuqin_boot_screen_desktop_ms(void) {return dock;}
task_t proc_task(struct proc *p) {return &p->task;} const char *proc_best_name(struct proc *p) {return p->name;}
int fill_task_rusage(task_t t, rusage_info_current *r) {r->ri_user_time = t->user; r->ri_system_time = t->system; r->ri_runnable_time = t->user + t->system + t->waited; return 0;}
int fill_task_io_rusage(task_t t, rusage_info_current *r) {r->ri_diskio_bytesread = t->bytes; return 0;}
uint64_t mach_absolute_time(void) {return now;}
int PE_parse_boot_argn(const char *name, void *out, int size) {assert(!strcmp(name, "usb") && size == 4); *(uint32_t *)out = argument; return 1;}
int kernel_thread_start(void (*f)(void *, wait_result_t), void *c, thread_t *t) {(void)t; ++started; f(c, 0); return 0;}
void thread_deallocate(thread_t t) {(void)t;} kern_return_t thread_terminate(thread_t t) {(void)t; return 0;} thread_t current_thread(void) {return 0;}
void proc_iterate(unsigned flags, int (*f)(struct proc *, void *), void *c, int (*filter)(struct proc *, void *), void *d) {
	assert(flags == 5 && !filter && !d);
	for (unsigned i = 0; i < count; ++i) if (!procs[i].gone) assert(!f(&procs[i], c));
}
void IOSleep(unsigned ms) {
	assert(ms == 1000); ++pass; now += 1000;
	switch (pass) {
	case 5: assert(!lines); dock = 1; procs[0].task.user += 300; procs[0].task.system += 100; procs[0].task.waited += 250;
		procs[1].task.waited += 700; procs[2].task.waited += 200; procs[3].task.bytes += 5 << 20; procs[4].task.user += 900; break;
	case 6: assert(!strcmp(line, "LIUQIN LOGIN: 1 ms: WindowServer 40/25, Dock 0/0/5, cfprefsd 0/90\n")); procs[1].gone = 1; dock = 1001; break;
	case 7: assert(!strcmp(line, "LIUQIN LOGIN: 1001 ms: nothing\n"));    // one of two ended: less than before is nothing
		for (unsigned i = 0; i < Programs; ++i) procs[i] = (struct proc){{1000000, 0, 1000000, 100ull << 20}, login_programs[i], 0};
		count = Programs; lines = 0; break;
	case 8: assert(lines == 3 && strstr(line, "securityd ")); count = 0; break;
	}
}
int main(void) {
	procs[0].name = "WindowServer"; procs[1].name = procs[2].name = "cfprefsd"; procs[3].name = "Dock"; procs[4].name = "mds";
	liuqin_login_log_start(); assert(!started);                              // no cable log, no thread
	argument = 4; liuqin_login_log_start(); assert(started == 1 && pass == 5 + LoginSeconds);
	dock = 0; pass = 100; login = (struct login_state){0}; liuqin_login_log_start(); assert(pass == 700);   // nobody signs in for ten minutes
	puts("PASS: what the desktop's programs ran, waited for a core and read, from the Dock's start for 25 s");
}
"""

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    for name in ('kern/clock.h', 'kern/task.h', 'kern/thread.h', 'pexpert/pexpert.h', 'sys/param.h', 'sys/proc.h', 'sys/resource.h', 'sys/systm.h'):
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text('#include "kernel.h"\n')
    (folder / 'kernel.h').write_text(KERNEL)
    (folder / 'test.c').write_text(TEST)
    subprocess.run(['cc', '-std=gnu11', '-g', '-Wall', '-Wextra', '-Wno-format', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', folder, '-I', ROOT / 'package', folder / 'test.c', '-o', folder / 'test'], check=True)
    subprocess.run([folder / 'test'], check=True)
