/* Native executable fixture: process identity checks must not trust argv text. */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "--version") == 0) {
        const char *status = getenv("MOCK_VERSION_EXIT");
        puts("rustfs test fixture");
        return status ? atoi(status) : 0;
    }
    if (argc != 2 || strcmp(argv[1], "server") != 0) return 90;
    const char *volume = getenv("RUSTFS_VOLUMES");
    const char *access = getenv("RUSTFS_ACCESS_KEY");
    const char *secret = getenv("RUSTFS_SECRET_KEY");
    struct stat data, current, expected;
    const char *pkgvar = getenv("SYNOPKG_PKGVAR");
    if (!volume || !access || !*access || !secret || !*secret || !pkgvar ||
        stat(volume, &data) || !S_ISDIR(data.st_mode) || stat(".", &current) ||
        stat(pkgvar, &expected) || current.st_dev != expected.st_dev ||
        current.st_ino != expected.st_ino) return 91;
    const char *names[] = {"ADDRESS", "CONSOLE_ADDRESS", "ACCESS_KEY", "SECRET_KEY"};
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        char actual_name[64], expected_name[64];
        snprintf(actual_name, sizeof(actual_name), "RUSTFS_%s", names[i]);
        snprintf(expected_name, sizeof(expected_name), "MOCK_EXPECT_%s", names[i]);
        const char *actual_value = getenv(actual_name);
        const char *expected_value = getenv(expected_name);
        if (expected_value && (!actual_value || strcmp(actual_value, expected_value) != 0)) return 92;
    }
    printf("mock service started (PID %ld)\n", (long)getpid());
    fflush(stdout);
    if (getenv("MOCK_CRASH")) {
        struct timespec delay = {1, 500000000};
        nanosleep(&delay, NULL);
        puts("simulated bind failure");
        return 42;
    }
    /* The test process group owns and terminates every fixture it launches. */
    sleep(60);
    return 0;
}
