/* Native main executable of "Ember Mug.app".
 *
 * Runs the uv environment's Python *inside this process* (libpython embedded), so the process that
 * talks to CoreBluetooth is the signed app bundle itself. A bash launcher that spawns a bare python
 * gives macOS no app identity, and macOS then never shows the pairing "Connection Request" dialog.
 *
 * Compile-time defines (set by build_app.sh): PYTHON_BIN, PYTHON_LIB, PROJECT_DIR, LOG_FILE and APP_SCRIPT
 * (path of the script to run; when it is not defined, `-m ember_mug_app` is run instead).
 */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <mach-o/dyld.h>
#include <limits.h>

typedef int (*py_bytes_main_t)(int, char **);

int main(void) {
    freopen(LOG_FILE, "a", stdout);
    freopen(LOG_FILE, "a", stderr);
    setvbuf(stdout, NULL, _IOLBF, 0);
    setvbuf(stderr, NULL, _IOLBF, 0);
    chdir(PROJECT_DIR);
    char path[PATH_MAX];
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) != 0 || setenv("EMBER_MUG_LAUNCHER", path, 1))
        return 1;
    setenv("PYTHONUNBUFFERED", "1", 1);

    void *lib = dlopen(PYTHON_LIB, RTLD_NOW | RTLD_GLOBAL);
    if (!lib) {
        fprintf(stderr, "ember-launcher: cannot load %s: %s\n", PYTHON_LIB, dlerror());
        return 1;
    }
    py_bytes_main_t py_main = (py_bytes_main_t)dlsym(lib, "Py_BytesMain");
    if (!py_main) {
        fprintf(stderr, "ember-launcher: Py_BytesMain not found\n");
        return 1;
    }
    /* argv[0] is the venv's python so that site.py finds pyvenv.cfg and the venv's site-packages. */
#ifdef APP_SCRIPT
    char *argv[] = {PYTHON_BIN, "-u", APP_SCRIPT, NULL};
    return py_main(3, argv);
#else
    char *argv[] = {PYTHON_BIN, "-u", "-m", "ember_mug_app", NULL};
    return py_main(4, argv);
#endif
}
