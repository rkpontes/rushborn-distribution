#include <limits.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char *argv[]) {
    (void)argc;
    const char *bootstrap = "/Rushborn-arm64";

    char executable[PATH_MAX];
    uint32_t size = sizeof(executable);
    if (_NSGetExecutablePath(executable, &size) != 0) {
        fputs("Rushborn: cannot locate the installer executable\n", stderr);
        return 1;
    }
    char *filename = strrchr(executable, '/');
    if (filename == NULL ||
        (size_t)(filename - executable) + strlen(bootstrap) >= sizeof(executable)) {
        fputs("Rushborn: invalid installer executable path\n", stderr);
        return 1;
    }
    strcpy(filename, bootstrap);
    argv[0] = executable;
    execv(executable, argv);
    perror("Rushborn: cannot start the installer");
    return 1;
}
