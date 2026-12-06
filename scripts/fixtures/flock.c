/* Test the Linux shell branch on BSD using the same kernel flock semantics. */
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>

int main(int argc, char **argv) {
    if (argc != 3 || strcmp(argv[1], "-n") != 0) return 2;
    char *end = NULL;
    long fd = strtol(argv[2], &end, 10);
    if (!end || *end || fd < 0 || fd > 1024) return 2;
    if (flock((int)fd, LOCK_EX | LOCK_NB) == 0) return 0;
    return errno == EWOULDBLOCK ? 1 : 2;
}
