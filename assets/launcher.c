// CalWeave launcher: embeds the Python interpreter in-process (like py2app), so the
// running process IS this binary - correct app name/icon in the menu bar settings,
// tab switcher and TCC permission prompts. Reads ../Resources/launch.conf (lines:
// libpython, script, config, project-dir, pythonpath, pythonhome); paths live in the
// conf file so this binary - and its cdhash/TCC identity - never changes.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <dlfcn.h>
#include <wchar.h>
#include <mach-o/dyld.h>

typedef void (*Py_Initialize_t)(void);
typedef int (*PyRun_SimpleString_t)(const char *);
typedef void (*Py_SetProgramName_t)(const wchar_t *);

static void logmsg(const char *logpath, const char *msg) {
    int fd = open(logpath, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { write(fd, msg, strlen(msg)); write(fd, "\n", 1); close(fd); }
}

// escape a string for embedding in a python single-quoted literal
static void py_escape(const char *in, char *out, size_t outsz) {
    size_t j = 0;
    for (const char *p = in; *p && j < outsz - 2; p++) {
        if (*p == '\'' || *p == '\\') out[j++] = '\\';
        out[j++] = *p;
    }
    out[j] = 0;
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
    char *lines[7] = {0};
    char buf[4096];
    int n = 0;
    while (n < 7 && fgets(buf, sizeof(buf), f)) {
        buf[strcspn(buf, "\r\n")] = 0;
        lines[n++] = strdup(buf);
    }
    fclose(f);
    if (n < 6) { logmsg(logpath, "[app] launch.conf incomplete"); return 78; }
    char *libpython = lines[0], *script = lines[1], *cfg = lines[2], *proj = lines[3];
    char *pythonpath = lines[4], *pythonhome = lines[5];

    setenv("PYTHONUNBUFFERED", "1", 1);
    setenv("CALENDAR_AGENDA_APP", "1", 1);  // permissions belong to the app, not to python
    if (pythonpath[0]) setenv("PYTHONPATH", pythonpath, 1);
    if (pythonhome[0]) setenv("PYTHONHOME", pythonhome, 1);
    if (lines[6] && lines[6][0]) setenv("CALWEAVE_PYTHON", lines[6], 1);
    chdir(proj);

    // stdout/stderr -> log
    int fd = open(logpath, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { dup2(fd, 1); dup2(fd, 2); close(fd); }

    void *py = dlopen(libpython, RTLD_NOW | RTLD_GLOBAL);
    if (!py) { logmsg(logpath, "[app] libpython not found - reinstall calweave (brew reinstall calweave)"); return 78; }
    Py_Initialize_t Py_Initialize_p = (Py_Initialize_t)dlsym(py, "Py_Initialize");
    PyRun_SimpleString_t PyRun_SimpleString_p = (PyRun_SimpleString_t)dlsym(py, "PyRun_SimpleString");
    Py_SetProgramName_t Py_SetProgramName_p = (Py_SetProgramName_t)dlsym(py, "Py_SetProgramName");
    if (!Py_Initialize_p || !PyRun_SimpleString_p) { logmsg(logpath, "[app] libpython symbols missing"); return 78; }

    if (Py_SetProgramName_p) {
        wchar_t wprog[4096];
        mbstowcs(wprog, libpython, 4095);
        Py_SetProgramName_p(wprog);
    }
    Py_Initialize_p();

    char esc_script[4096], esc_cfg[4096];
    py_escape(script, esc_script, sizeof(esc_script));
    py_escape(cfg, esc_cfg, sizeof(esc_cfg));
    char code[16384];
    snprintf(code, sizeof(code),
        "import runpy, sys, os\n"
        "sys.argv = ['%s', '--config', '%s', '--with-server']\n"
        "sys.path.insert(0, os.path.dirname('%s'))\n"
        "runpy.run_path('%s', run_name='__main__')\n",
        esc_script, esc_cfg, esc_script, esc_script);
    int rc = PyRun_SimpleString_p(code);
    return rc == 0 ? 0 : 1;
}
