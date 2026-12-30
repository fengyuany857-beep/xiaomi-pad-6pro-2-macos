// SPDX-License-Identifier: BSD-2-Clause-Patent
// The parts of a macOS crash report (.ips: one line of JSON, then the report as JSON) that say why a process ended: the report's own
// first line, the exception and termination records, the message the process left ("asi") and the call stacks. No kernel calls:
// scripts/check-crash-report-log.py compiles it on a host. Of a resource report (.diag, plain text: a program that used too much of the
// processors, or hung) the lines that say what happened and the heaviest stack.
#ifndef LIUQIN_CRASH_REPORT_TEXT_H
#define LIUQIN_CRASH_REPORT_TEXT_H
#include <stddef.h>

typedef void (*CrashReportLine)(void *context, const char *part, const char *text, size_t length);

static inline size_t crash_report_find(const char *text, size_t length, size_t from, const char *what)
{
    size_t n = 0;
    while (what[n]) ++n;
    for (size_t at = from; n && at + n <= length; ++at) {
        size_t i = 0;
        while (i < n && text[at + i] == what[i]) ++i;
        if (i == n) return at;
    }
    return length;
}

// Up to limit bytes from at, in pieces of at most 150 without line ends or other control characters inside.
static inline void crash_report_emit(const char *text, size_t length, size_t at, size_t limit, const char *part, CrashReportLine line,
                                     void *context)
{
    const size_t end = limit < length - at ? at + limit : length;
    while (at < end) {
        while (at < end && (unsigned char)text[at] <= ' ') ++at;
        size_t n = 0;
        while (at + n < end && n < 150 && (unsigned char)text[at + n] >= ' ') ++n;
        if (n) line(context, part, text + at, n);
        at += n;
    }
}

static inline void crash_report_excerpt(const char *text, size_t length, CrashReportLine line, void *context)
{
    // The first value of each key, one line of the report at most (the report writes one top-level key per line).
    static const struct {const char *key, *part; size_t limit;} parts[] = {
        {"\"exception\" :", "exception", 450}, {"\"termination\" :", "termination", 600}, {"\"asi\" :", "message", 1500},
        {"\"vmRegionInfo\" :", "address", 450}, {"\"lastExceptionBacktrace\" :", "thrown at", 3000},
    };
    size_t first = 0;
    while (first < length && text[first] != '\n') ++first;
    crash_report_emit(text, first, 0, 450, "report", line, context);
    for (size_t i = 0; i < sizeof parts / sizeof parts[0]; ++i) {
        const size_t at = crash_report_find(text, length, first, parts[i].key);
        if (at == length) continue;
        size_t n = 0;
        while (at + n < length && text[at + n] != '\n') ++n;
        crash_report_emit(text, length, at, n < parts[i].limit ? n : parts[i].limit, parts[i].part, line, context);
    }
    // The thread that ended the process: its frames follow its registers.
    size_t at = crash_report_find(text, length, first, "\"triggered\":true");
    if (at < length) at = crash_report_find(text, length, at, "\"frames\":[");
    if (at < length) {
        const size_t n = crash_report_find(text, length, at, "}]") - at;
        crash_report_emit(text, length, at, n < 3600 ? n : 3600, "thread", line, context);
    }
}

static inline void resource_report_excerpt(const char *text, size_t length, CrashReportLine line, void *context)
{
    static const char *const facts[] = {"\nCommand:", "\nEvent:", "\nCPU:", "\nDuration:"};
    for (size_t i = 0; i < sizeof facts / sizeof facts[0]; ++i) {
        const size_t at = crash_report_find(text, length, 0, facts[i]);
        if (at == length) continue;
        const size_t n = crash_report_find(text, length, at + 1, "\n") - at;
        crash_report_emit(text, length, at, n < 300 ? n : 300, "report", line, context);
    }
    // Up to the next empty line; a deep stack ends with the frames that say what the program does.
    size_t at = crash_report_find(text, length, 0, "Heaviest stack");
    if (at == length) return;
    const size_t end = crash_report_find(text, length, at, "\n\n");
    crash_report_emit(text, length, at, end - at < 9000 ? end - at : 9000, "stack", line, context);
}
#endif
