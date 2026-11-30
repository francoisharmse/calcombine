// CalWeave launcher: reads ../Resources/launch.conf (lines: python, script, config,
// project-dir, optional pythonpath, optional pythonhome), then execs python. Being a
// real Mach-O binary makes macOS treat this process as the .app bundle, and because
// paths live in the conf file the binary - and its cdhash/TCC identity - never changes.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <mach-o/dyld.h>

static void logmsg(const char *logpath, const char *msg) {
    int fd = open(logpath, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { write(fd, msg, strlen(msg)); write(fd, "\n", 1); close(fd); }
}

int main(int argc, char **argv) {
    char exe[4096];
    uint32_t size = sizeof(exe);
    if (_NSGetExecutablePath(exe, &size) != 0) { fprintf(stderr, "no exe path\n"); return 78; }

    char conf[4096], logpath[4096];
    char *macos = strrchr(exe, '/');
    if (macos) *macos = 0;
    char *contents = strrchr(exe, '/');
    if (contents) *contents = 0;
    snprintf(conf, sizeof(conf), "%s/Resources/launch.conf", exe);

    const char *home = getenv("HOME");
    snprintf(logpath, sizeof(logpath), "%s/Library/Logs/calendar-agenda.log", home ? home : "/tmp");

    FILE *f = fopen(conf, "r");
    if (!f) { logmsg(logpath, "[app] launch.conf missing - reinstall calweave app"); return 78; }
    char *lines[6] = {0};
    char buf[4096];
    int n = 0;
    while (n < 6 && fgets(buf, sizeof(buf), f)) {
        buf[strcspn(buf, "\r\n")] = 0;
        lines[n++] = strdup(buf);
    }
    fclose(f);
    if (n < 4) { logmsg(logpath, "[app] launch.conf incomplete"); return 78; }
    char *py = lines[0], *script = lines[1], *cfg = lines[2], *proj = lines[3];

    if (access(py, X_OK) != 0) {
        logmsg(logpath, "[app] python not found - reinstall calweave (brew reinstall calweave)");
        return 78;
    }
    setenv("PYTHONUNBUFFERED", "1", 1);
    setenv("CALENDAR_AGENDA_APP", "1", 1);  // permissions belong to the app, not to python
    if (lines[4] && lines[4][0]) setenv("PYTHONPATH", lines[4], 1);
    if (lines[5] && lines[5][0]) setenv("PYTHONHOME", lines[5], 1);
    chdir(proj);

    int fd = open(logpath, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { dup2(fd, 1); dup2(fd, 2); close(fd); }

    char *args[] = { py, script, "--config", cfg, "--with-server", NULL };
    execv(py, args);
    logmsg(logpath, "[app] exec failed");
    return 78;
}
