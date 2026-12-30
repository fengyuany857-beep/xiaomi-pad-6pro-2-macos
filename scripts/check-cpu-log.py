#!/usr/bin/env python3
"""Host test of package/CpuLog.c: the shares it prints, a program that changes its name or its number, and one that ended;
and the sums of a minute."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = r"""
#pragma once
#include <stddef.h>
#include <stdint.h>
typedef size_t vm_size_t, vm_offset_t; typedef int wait_result_t, kern_return_t;
typedef struct task {uint64_t user, system;} *task_t;
typedef struct thread *thread_t;
struct recount_times_mach {uint64_t rtm_user, rtm_system;};
struct recount_usage {int unused;};
struct recount_processor {uint64_t idle;};
typedef struct processor {struct recount_processor pr_recount;} *processor_t;
#define PROCESSOR_NULL ((processor_t)0)
#define KERN_SUCCESS 0
extern task_t kernel_task;
extern struct recount_times_mach recount_task_times(task_t);
extern void recount_processor_usage(struct recount_processor *, struct recount_usage *, uint64_t *);
extern processor_t cpu_to_processor(int);
extern uint64_t mach_absolute_time(void);
extern int PE_parse_boot_argn(const char *, void *, int);
extern int kernel_thread_start(void (*)(void *, wait_result_t), void *, thread_t *);
extern void thread_deallocate(thread_t), thread_terminate(thread_t);
extern thread_t current_thread(void);
extern size_t strlcpy(char *, const char *, size_t);
"""
TEST = r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
#define printf said
static int said(const char *, ...);
#include "CpuLog.c"
#undef printf
struct proc {int pid; struct task task; const char *name; int gone;};
static struct proc procs[3000];
static struct task own; task_t kernel_task = &own;
static struct processor cores[8];
static uint64_t now = 1000;
static unsigned pass, argument, started, lines, count = 4;
static char line[600], sums[4000]; static unsigned minutes; static char names[60][24];
static int said(const char *format, ...) {va_list v; va_start(v, format); vsnprintf(line, sizeof line, format, v); va_end(v); ++lines;
	if (strstr(line, "this minute") || strstr(line, "CPU:   and")) {++minutes; assert(strlen(line) < 420); if (pass < 37) strcat(sums, line);}
	return 0;}
struct recount_times_mach recount_task_times(task_t t) {return (struct recount_times_mach){t->user, t->system};}
void recount_processor_usage(struct recount_processor *p, struct recount_usage *u, uint64_t *idle) {u->unused = 0; *idle = p->idle;}
processor_t cpu_to_processor(int core) {return core < 7 ? &cores[core] : PROCESSOR_NULL;}
uint64_t mach_absolute_time(void) {return now;}
int PE_parse_boot_argn(const char *name, void *out, int size) {assert(!strcmp(name, "usb") && size == 4); *(uint32_t *)out = argument; return 1;}
int kernel_thread_start(void (*f)(void *, wait_result_t), void *c, thread_t *t) {(void)t; ++started; f(c, 0); return 0;}
void thread_deallocate(thread_t t) {(void)t;} void thread_terminate(thread_t t) {(void)t;} thread_t current_thread(void) {return 0;}
size_t strlcpy(char *to, const char *from, size_t size) {return (size_t)snprintf(to, size, "%s", from);}
int proc_pid(struct proc *p) {return p->pid;} task_t proc_task(struct proc *p) {return &p->task;}
char *proc_best_name(struct proc *p) {return (char *)p->name;}
void *IOMallocAligned(vm_size_t size, vm_offset_t to) {(void)to; return malloc(size);} void IOFreeAligned(void *p, vm_size_t size) {(void)size; free(p);}
void proc_iterate(unsigned flags, int (*f)(struct proc *, void *), void *c, int (*filter)(struct proc *, void *), void *d) {
	assert(flags == 5 && !filter && !d);
	for (unsigned i = 0; i < count; ++i) if (!procs[i].gone) assert(!f(&procs[i], c));
}
void IOSleep(unsigned ms) {
	assert(ms == 5000); ++pass; now += 1000;   // a pass is 1000 ticks long here: ten ticks are one per cent of a core
	switch (pass) {
	case 1:
		assert(!lines);                         // nothing to compare with yet
		own.system += 350; procs[1].task.user += 600; procs[1].task.system += 100; procs[2].task.user += 1500; procs[2].name = "mds";
		procs[3].task.user += 5;                // below one per cent
		for (int i = 0; i < 7; ++i) cores[i].pr_recount.idle += 500;
		break;
	case 2:
		assert(!strcmp(line, "LIUQIN CPU: 450 of 800 %: kernel 35, mds 150, WindowServer 70\n"));
		procs[1].gone = 1; procs[2].task.user = 40; procs[2].name = "new";   // the number 7 is another program's now
		for (int i = 0; i < 7; ++i) cores[i].pr_recount.idle += 1000;
		break;
	case 3:
		assert(!strcmp(line, "LIUQIN CPU: 100 of 800 %: kernel 0, new 9\n"));
		count = 3000;                           // more programs than there is room for, and more than are shown
		for (unsigned i = 4; i < 3000; ++i) procs[i] = (struct proc){(int)(100 + i), {i, 0}, i % 2 ? "aVeryLongNameOfAProgramIndeed" : "same", 0};
		for (unsigned i = 40; i < 60; ++i) procs[i].task.user = 5000;
		break;
	case 4: {
		unsigned commas = 0; for (const char *c = line; *c; ++c) commas += *c == ',';
		assert(commas == 10 && strstr(line, "aVeryLongNameOfAPro 500") && strstr(line, "same 500") && line[strlen(line) - 1] == '\n');
		count = 0;
		break; }
	case 5: assert(strstr(line, "kernel 0\n")); break;
	case 12: assert(lines == 11); break;
	case 13:                                    // after the first minute: 1000 ticks a pass, 12 passes, 200 ticks a second
		assert(lines == 13 && minutes == 1);
		assert(!strncmp(sums, "LIUQIN CPU: this minute ", 24) && strstr(sums, "ended programs ") && strstr(sums, ", kernel 1,"));
		assert(strstr(sums, " aVeryLongNameOfAPro ") && strstr(sums, " mds 7") && !strstr(sums, "small"));
		assert(strstr(sums, "aVeryLongNameOfAPro ") < strstr(sums, " mds 7"));
		sums[0] = 0; count = 60;                // sixty names: more than one line
		for (unsigned i = 0; i < 60; ++i) {snprintf(names[i], sizeof names[i], "program number %u", i); procs[i] = (struct proc){(int)(5000 + i), {1000 + i, 0}, names[i], 0};}
		break;
	case 25: {
		unsigned seen = 0; for (const char *c = sums; (c = strstr(c, "program number ")); ++c) ++seen;
		assert(minutes > 3 && seen == 60 && strstr(sums, "s: ended programs ") && strstr(sums, "CPU:   and program number "));
		sums[0] = 0; count = 0; break; }
	case 37: assert(!strcmp(sums, "LIUQIN CPU: this minute 480 s: ended programs 480, kernel 0\n")); break;
	}
}
int main(void) {
	procs[0] = (struct proc){0, {9, 9}, "kernel_task", 0}; procs[1] = (struct proc){5, {100, 0}, "WindowServer", 0};
	procs[2] = (struct proc){7, {50, 50}, "xpcproxy", 0}; procs[3] = (struct proc){2055, {1, 0}, "small", 0};
	liuqin_cpu_log_start(); assert(!started);    // no cable log, no thread
	argument = 4; liuqin_cpu_log_start(); assert(started == 1 && pass == 121 && lines - minutes == 120 && minutes >= 11);
	puts("PASS: shares of a core, renamed, replaced, ended and too many programs; it stops after ten minutes");
}
"""

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    for name in ('kern/clock.h', 'kern/processor.h', 'kern/recount.h', 'kern/task.h', 'kern/thread.h', 'pexpert/pexpert.h'):
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text('#include "kernel.h"\n')
    (folder / 'kernel.h').write_text(KERNEL)
    (folder / 'test.c').write_text(TEST)
    subprocess.run(['cc', '-std=gnu11', '-g', '-Wall', '-Wextra', '-Wno-format', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', folder, '-I', ROOT / 'package', folder / 'test.c', '-o', folder / 'test'], check=True)
    subprocess.run([folder / 'test'], check=True)
