// CalWeave launcher: reads paths from ../Resources/launch.conf (4 lines:
// python, script, config, project-dir), then execs python. Being a real Mach-O
// binary (not a script) makes macOS treat this process as the .app bundle for
// TCC permissions, and because paths live in the conf file the binary - and
// thus its cdhash / TCC identity - never changes across rebuilds or upgrades.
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

    // conf at <bundle>/Contents/Resources/launch.conf; exe is Contents/MacOS/CalWeave
    char conf[4096], logpath[4096];
    char *macos = strrchr(exe, '/');            // strip "CalWeave"
    if (macos) *macos = 0;
    char *contents = strrchr(exe, '/');         // strip "MacOS"
    if (contents) *contents = 0;
    snprintf(conf, sizeof(conf), "%s/Resources/launch.conf", exe);

    const char *home = getenv("HOME");
    snprintf(logpath, sizeof(logpath), "%s/Library/Logs/calendar-agenda.log", home ? home : "/tmp");

    FILE *f = fopen(conf, "r");
    if (!f) { logmsg(logpath, "[app] launch.conf missing - reinstall calweave app"); return 78; }
    char *lines[4] = {0};
    char buf[4096];
    for (int i = 0; i < 4; i++) {
        if (!fgets(buf, sizeof(buf), f)) { fclose(f); logmsg(logpath, "[app] launch.conf incomplete"); return 78; }
        buf[strcspn(buf, "\r\n")] = 0;
        lines[i] = strdup(buf);
    }
    fclose(f);
    char *py = lines[0], *script = lines[1], *cfg = lines[2], *proj = lines[3];

    if (access(py, X_OK) != 0) {
        logmsg(logpath, "[app] python not found - reinstall calweave (brew reinstall calweave)");
        return 78;
    }
    setenv("PYTHONUNBUFFERED", "1", 1);
    setenv("CALENDAR_AGENDA_APP", "1", 1);  // permissions belong to the app, not to python
    chdir(proj);

    // stdout/stderr -> log
    int fd = open(logpath, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { dup2(fd, 1); dup2(fd, 2); close(fd); }

    char *args[] = { py, script, "--config", cfg, "--with-server", NULL };
    execv(py, args);
    logmsg(logpath, "[app] exec failed");
    return 78;
}
