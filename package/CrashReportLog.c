// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only in a start with the kernel log on the cable (usb=4): the crash reports macOS wrote on the data volume, in short, into that log.
// The system says there only that a process ended; why is in the report. The same for its reports of programs that used too much of the
// processors (.diag). Read only. Each report is named once; the excerpt
// (CrashReportText.h) is of the newest one of a program. The first look comes when the desktop is there, 100 s after the start.
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/dirent.h>
#include <sys/fcntl.h>
#include <sys/kauth.h>
#include <sys/proc.h>
#include <sys/uio.h>
#include <sys/vnode.h>
#include <sys/vnode_if.h>
#include <IOKit/IOLib.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include "CrashReportText.h"

void liuqin_crash_report_log_start(void);

enum {MaxReports = 192, NameSize = 120, PathSize = 256, ReadSize = 768 * 1024, DirSize = 8192, Rounds = 1000};
struct report {char name[NameSize]; uint32_t home;};   // home: 0 the system's folder, else 1 + its index in homes
struct state {
    struct report report[MaxReports];
    char homes[4][64];
    char path[PathSize], buffer[DirSize];
    uint32_t count, homeCount;
};

static void folder(const struct state *s, uint32_t home, char *out, size_t size)
{
    if (home) snprintf(out, size, "/Users/%s/Library/Logs/DiagnosticReports", s->homes[home - 1]);
    else strlcpy(out, "/Library/Logs/DiagnosticReports", size);
}

// Calls entry for every name in a folder. A folder that is not there has none.
static void each(struct state *s, const char *path, uint32_t home, void (*entry)(struct state *, uint32_t, const struct dirent *))
{
    vfs_context_t ctx = vfs_context_kernel();
    vnode_t dir = NULLVP;
    if (vnode_open(path, FREAD | O_DIRECTORY, 0, 0, &dir, ctx)) return;
    off_t offset = 0;
    for (int eof = 0, rounds = 0; !eof && rounds < 256; ++rounds) {
        uio_t uio = uio_create(1, offset, UIO_SYSSPACE, UIO_READ);
        if (!uio) break;
        uio_addiov(uio, CAST_USER_ADDR_T(s->buffer), DirSize);
        int count = 0;
        const int error = VNOP_READDIR(dir, uio, 0, &eof, &count, ctx);
        const size_t got = DirSize - (size_t)uio_resid(uio);
        offset = uio_offset(uio);
        uio_free(uio);
        if (error || !got) break;
        for (size_t at = 0; at + offsetof(struct dirent, d_name) < got;) {
            const struct dirent *d = (const struct dirent *)(const void *)(s->buffer + at);
            if (d->d_reclen < offsetof(struct dirent, d_name) || at + d->d_reclen > got) {eof = 1; break;}
            at += d->d_reclen;
            if (d->d_ino && d->d_name[0] != '.' && offsetof(struct dirent, d_name) + d->d_namlen <= d->d_reclen) entry(s, home, d);
        }
    }
    vnode_close(dir, FREAD, ctx);
}

static void addHome(struct state *s, uint32_t unused, const struct dirent *d)
{
    (void)unused;
    if (d->d_type != DT_DIR || d->d_namlen >= sizeof s->homes[0] || s->homeCount >= 4 || !strncmp(d->d_name, "Shared", 7)) return;
    for (uint32_t i = 0; i < s->homeCount; ++i) if (!strncmp(s->homes[i], d->d_name, sizeof s->homes[0])) return;
    strlcpy(s->homes[s->homeCount++], d->d_name, sizeof s->homes[0]);
}

static int isResource(const char *name)
{
    const size_t n = strnlen(name, NameSize);
    return n > 5 && !strncmp(name + n - 5, ".diag", 5);
}

static void addReport(struct state *s, uint32_t home, const struct dirent *d)
{
    const size_t n = d->d_namlen;
    if (d->d_type != DT_REG || n < 6 || n >= NameSize || s->count >= MaxReports) return;
    if (strncmp(d->d_name + n - 4, ".ips", 4) && strncmp(d->d_name + n - 5, ".diag", 5)) return;
    for (uint32_t i = 0; i < s->count; ++i)
        if (s->report[i].home == home && !strncmp(s->report[i].name, d->d_name, NameSize)) return;
    struct report *r = &s->report[s->count++];
    strlcpy(r->name, d->d_name, NameSize);
    r->home = home;
}

// "Safari-2026-12-26-150640.ips", "audiomxd_2026-12-26-150640_name.cpu_resource.diag": the length of the program's name.
static size_t program(const char *name)
{
    size_t n = 0;
    while (name[n] && !((name[n] == '-' || name[n] == '_') && name[n + 1] == '2' && name[n + 2] == '0')) ++n;
    return n;
}

static void line(void *context, const char *part, const char *text, size_t length)
{
    (void)context;
    IOLog("LIUQIN REPORT: %s: %.*s\n", part, (int)length, text);
    IOSleep(4);   // the log's ring is emptied at the cable's pace
}

static void show(struct state *s, const struct report *r)
{
    vfs_context_t ctx = vfs_context_kernel();
    vnode_t file = NULLVP;
    folder(s, r->home, s->path, PathSize);
    strlcat(s->path, "/", PathSize);
    strlcat(s->path, r->name, PathSize);
    int error = vnode_open(s->path, FREAD | O_NOFOLLOW, 0, 0, &file, ctx);
    if (error) {IOLog("LIUQIN REPORT: %s: not opened (%d)\n", r->name, error); return;}
    char *text = IOMallocData(ReadSize);
    int resid = ReadSize;
    if (text) error = vn_rdwr(UIO_READ, file, text, ReadSize, 0, UIO_SYSSPACE, IO_NOAUTH, vfs_context_ucred(ctx), &resid, vfs_context_proc(ctx));
    if (text && !error && resid >= 0 && resid < ReadSize) {
        IOLog("LIUQIN REPORT: ---- %s (%d bytes)\n", r->name, ReadSize - resid);
        (isResource(r->name) ? resource_report_excerpt : crash_report_excerpt)(text, (size_t)(ReadSize - resid), line, NULL);
    } else {
        IOLog("LIUQIN REPORT: %s: not read (%d)\n", r->name, error);
    }
    if (text) IOFreeData(text, ReadSize);
    vnode_close(file, FREAD, ctx);
}

static void worker(void *context, wait_result_t unused)
{
    (void)context; (void)unused;
    IOSleep(100 * 1000);
    struct state *s = IOMallocData(sizeof *s);   // names and numbers only
    if (!s) thread_terminate(current_thread());
    bzero(s, sizeof *s);
    for (unsigned round = 0; round < Rounds; ++round, IOSleep(20 * 1000)) {
        const uint32_t before = s->count;
        each(s, "/Users", 0, addHome);
        for (uint32_t home = 0; home <= s->homeCount; ++home) {
            folder(s, home, s->path, PathSize);
            each(s, s->path, home, addReport);
        }
        for (uint32_t i = before; i < s->count; ++i) {IOLog("LIUQIN REPORT: found %s\n", s->report[i].name); IOSleep(4);}
        for (uint32_t i = before; i < s->count; ++i) {
            // Names sort by time within a program: only the newest of those found together is shown.
            const struct report *r = &s->report[i];
            const size_t n = program(r->name);
            int newest = 1;
            for (uint32_t k = before; k < s->count && newest; ++k)
                newest = k == i || program(s->report[k].name) != n || strncmp(s->report[k].name, r->name, n) ||
                         strncmp(s->report[k].name, r->name, NameSize) <= 0;
            if (newest) show(s, r);
        }
    }
    IOFreeData(s, sizeof *s);
    thread_terminate(current_thread());
}

void liuqin_crash_report_log_start(void)
{
    uint32_t usb = 0;
    if (!PE_parse_boot_argn("usb", &usb, sizeof usb) || usb != 4) return;
    thread_t thread = NULL;
    if (kernel_thread_start(worker, NULL, &thread) == KERN_SUCCESS) thread_deallocate(thread);
}
