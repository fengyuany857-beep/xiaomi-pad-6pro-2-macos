// SPDX-License-Identifier: BSD-2-Clause-Patent
// The desktop comes first when somebody signs in. macOS starts about 250 programs in the first 25 s after the password and all eight cores are
// taken for a minute and a half. The programs that draw the wallpaper do it on threads of the lowest class: on 0.1.17 (2026-12-29) they were
// ready for 19 s and ran for less than one, and the desktop stood there with a black background for the last 8 of them. login-first=, all of it when it
// is not given:
//   1  the threads of the wallpaper's programs count as ones the user waits for, for the first HoldMs
//   2  programs that index, learn, back up and report wait: those of `later' that run in the first HoldMs are background tasks (what taskpolicy -b
//      does), and get their own class back one after the other, one in ReleaseMs
//   8  as 1, for the programs of iCloud Drive's folders. Finder asks fileproviderd for them when it starts, waits 5 s, and takes no answer for "Desktop &
//      Documents Folders is off". On 0.2.3 (2026-12-30) the answer took more than 16 s, and Finder had not corrected itself half a minute later
// From the Dock's first start, once in a start of macOS. All of it is taken back.
//   4  before that, at the login page, audiomxd is a background task: it asks the signed-in user's audioaccessoryd for something, there is no
//      user, and it asks again at once, about 190 times a second. With configd and logd, which it keeps busy, that took 1.7 cores for as long as
//      nobody signed in (0.1.17, 2026-12-29)
#include <sys/param.h>
#include <sys/proc.h>
#include <sys/systm.h>
#include <kern/task.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <string.h>

void liuqin_login_first_start(void);

struct proc;
extern uint32_t liuqin_boot_screen_desktop_ms(void);
extern task_t proc_task(struct proc *);
extern int proc_pid(struct proc *);
extern kern_return_t thread_terminate(thread_t);
extern void proc_iterate(unsigned, int (*)(struct proc *, void *), void *, int (*)(struct proc *, void *), void *);
extern int fill_taskthreadlist(task_t, void *, int, bool);
extern int proc_thread_qos_add_override(task_t, thread_t, uint64_t, int, boolean_t, user_addr_t, int);
extern int proc_thread_qos_remove_override(task_t, thread_t, uint64_t, user_addr_t, int);
extern void proc_set_task_policy(task_t, int, int, int);
extern int proc_get_task_policy(task_t, int, int);
extern void IOSleep(unsigned);

enum {
    AllLive = 1u << 0 | 1u << 2,
    External = 1, DarwinBg = 0x21,                       // TASK_POLICY_EXTERNAL, TASK_POLICY_DARWIN_BG (kern/policy_internal.h)
    UserInitiated = 5, Explicit = 3, Resource = 0x4c51,  // THREAD_QOS_USER_INITIATED, ..._PTHREAD_EXPLICIT_OVERRIDE, a number of our own
    WaitMs = 300, QuietEvery = 10, PassMs = 200, HoldMs = 20000, ReleaseMs = 400,
    Threads = 64, Raised = 448, Held = 128,
};
// Nothing here draws the desktop, and no program that does is known to wait for one of these. mobileassetd and photolibraryd are left out because a
// wallpaper can come from them, triald because any program may ask it.
static const char *const later[] = {
    "BiomeAgent", "CacheDeleteExtension", "ContextStoreAgent", "IntelligencePlatformComputeService", "ReportCrash", "ReportMemoryException",
    "STExtractionService", "SetStoreUpdateService", "SubmitDiagInfo", "amsengagementd", "analyticsd", "assistantd", "axassetsd", "biomesyncd",
    "cloudd", "com.apple.geod", "corespotlightd", "deleted", "duetexpertd", "financed", "homed", "homeenergyd", "hybridsearchd",
    "intelligenceflowd", "intelligenceplatformd", "knowledge-agent", "knowledgeconstructiond", "mdbulkimport", "mdsync", "mdworker_shared",
    "mediaanalysisd", "milod", "mlhostd", "modelcatalogd", "modelmanagerd", "naturallanguaged", "newsd", "parsecd",
    "photoanalysisd", "proactived", "promotedcontentd", "routined", "searchpartyuseragent", "siriactionsd", "siriknowledged",
    "softwareupdated", "spotlightknowledged", "spotlightknowledged.updater", "studentd", "suggestd", "swcd",
};
static const char *const folders[] = {"bird", "com.apple.CloudDocs.iCloudDriveFileProvider", "fileproviderd"};
static struct login_first {
    uint32_t mode;
    unsigned raised, held, released, missed;
    bool lives;   // the one that is released
    uint64_t thread[Raised], list[Threads];
    int program[Held];   // process numbers
} first;

static bool named(const char *name, const char *wanted)   // a process keeps 32 characters of its name at most, an old one 16
{
    const size_t kept = strlen(name);
    return !strcmp(name, wanted) || ((kept == 15 || kept == 16 || kept == 31 || kept == 32) && !strncmp(name, wanted, kept));
}

static bool goes_first(const struct login_first *s, const char *name)
{
    if (s->mode & 1 && !strncmp(name, "Wallpaper", 9)) return true;
    for (unsigned i = 0; s->mode & 8 && i < sizeof folders / sizeof folders[0]; ++i)
        if (named(name, folders[i])) return true;
    return false;
}

static void raise_threads(struct login_first *s, task_t task)
{
    const int count = fill_taskthreadlist(task, s->list, Threads, true) / (int)sizeof s->list[0];
    for (int i = 0; i < count; ++i) {
        unsigned k = 0;
        while (k < s->raised && s->thread[k] != s->list[i]) ++k;
        if (k < s->raised) continue;
        if (s->raised == Raised) {++s->missed; return;}
        if (!proc_thread_qos_add_override(task, NULL, s->list[i], UserInitiated, true, Resource, Explicit)) s->thread[s->raised++] = s->list[i];
    }
}

static int pass(struct proc *p, void *context)
{
    struct login_first *s = context;
    const task_t task = proc_task(p);
    const int pid = proc_pid(p);
    const char *name = proc_best_name(p);
    if (!task || !pid) return 0;
    if (goes_first(s, name)) raise_threads(s, task);
    if (!(s->mode & 2)) return 0;
    for (unsigned i = 0; i < sizeof later / sizeof later[0]; ++i) {
        if (!named(name, later[i])) continue;
        if (proc_get_task_policy(task, External, DarwinBg)) return 0;   // by us, or by somebody else, who then ends it
        if (s->held == Held) {++s->missed; return 0;}
        s->program[s->held++] = pid;
        proc_set_task_policy(task, External, DarwinBg, 1);
        return 0;
    }
    return 0;
}

static int lower(struct proc *p, void *context)
{
    struct login_first *s = context;
    const task_t task = proc_task(p);
    if (!task || !goes_first(s, proc_best_name(p))) return 0;
    const int count = fill_taskthreadlist(task, s->list, Threads, true) / (int)sizeof s->list[0];
    for (int i = 0; i < count; ++i)
        for (unsigned k = 0; k < s->raised; ++k)
            if (s->thread[k] == s->list[i]) proc_thread_qos_remove_override(task, NULL, s->list[i], Resource, Explicit);
    return 0;
}

// The next one gets its class back. One that a held program started itself has the class from it and may not be in the list: those go last.
static int release(struct proc *p, void *context)
{
    struct login_first *s = context;
    const task_t task = proc_task(p);
    if (!task || proc_pid(p) != s->program[s->released]) return 0;
    proc_set_task_policy(task, External, DarwinBg, 0);
    s->lives = true;
    return 0;
}

static int release_rest(struct proc *p, void *context)
{
    struct login_first *s = context;
    const task_t task = proc_task(p);
    if (!task || !proc_get_task_policy(task, External, DarwinBg)) return 0;
    const int parent = proc_ppid(p);
    for (unsigned i = 0; i < s->held; ++i)
        if (parent == s->program[i]) {proc_set_task_policy(task, External, DarwinBg, 0); break;}
    return 0;
}

static int audio(struct proc *p, void *context)   // in the background while nobody has signed in
{
    const int wanted = *(const int *)context;
    const task_t task = proc_task(p);
    if (task && !strcmp(proc_best_name(p), "audiomxd") && proc_get_task_policy(task, External, DarwinBg) != wanted)
        proc_set_task_policy(task, External, DarwinBg, wanted);
    return 0;
}

static void desktop_first(struct login_first *s)
{
    while (liuqin_boot_screen_desktop_ms() < HoldMs) {
        proc_iterate(AllLive, pass, s, NULL, NULL);
        IOSleep(PassMs);
    }
    if (s->raised) proc_iterate(AllLive, lower, s, NULL, NULL);
    printf("LIUQIN LOGIN: the desktop came first: %u threads of the wallpaper's and the folders' programs, %u programs waited, %u did not fit\n",
           s->raised, s->held, s->missed);
    for (; s->released < s->held; ++s->released) {
        s->lives = false;
        proc_iterate(AllLive, release, s, NULL, NULL);
        if (s->lives) IOSleep(ReleaseMs);
    }
    if (s->held) proc_iterate(AllLive, release_rest, s, NULL, NULL);
    printf("LIUQIN LOGIN: all programs have their own class again, %u ms after the Dock's start\n", liuqin_boot_screen_desktop_ms());
}

static void worker(void *context, wait_result_t unused)
{
    struct login_first *s = context;
    int quiet = 1;
    (void)unused;
    for (unsigned n = 0; !liuqin_boot_screen_desktop_ms(); ++n) {
        if (s->mode & 4 && n % QuietEvery == 0) proc_iterate(AllLive, audio, &quiet, NULL, NULL);
        IOSleep(WaitMs);
    }
    quiet = 0;
    if (s->mode & 4) proc_iterate(AllLive, audio, &quiet, NULL, NULL);
    if (s->mode & 11) desktop_first(s);
    thread_terminate(current_thread());
}

void liuqin_login_first_start(void)
{
    thread_t thread = NULL;
    first.mode = 15;
    PE_parse_boot_argn("login-first", &first.mode, sizeof first.mode);
    if (!(first.mode & 15)) return;
    if (kernel_thread_start(worker, &first, &thread) == KERN_SUCCESS) thread_deallocate(thread);
}
