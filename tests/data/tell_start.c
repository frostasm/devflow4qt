/* Tells on standard output how it was started, as JSON: `told_start()` reads it. It
   changes no signal, no stream and no variable, as a script would. It ends with the
   status in the variable TELL_STATUS, or with 0. */

#include <dirent.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Each byte is a letter of its own, so that bytes that are no text survive. */
static void tell(const char *bytes, size_t length)
{
    putchar('"');
    for (size_t i = 0; i < length; ++i) {
        unsigned char byte = (unsigned char)bytes[i];
        if (byte < ' ' || byte > '~' || byte == '"' || byte == '\\')
            printf("\\u%04x", byte);
        else
            putchar(byte);
    }
    putchar('"');
}

static void tell_file(const char *name, const char *path)
{
    static char content[4 * 1024 * 1024];
    FILE *file = fopen(path, "rb");
    if (!file)
        exit(99);
    size_t length = fread(content, 1, sizeof content, file);
    fclose(file);
    printf(", \"%s\": ", name);
    tell(content, length);
}

int main(void)
{
    char path[PATH_MAX];
    DIR *folder = opendir("/proc/self/fd");
    if (!folder)
        return 99;
    printf("{\"process\": %ld, \"files\": {", (long)getpid());
    const char *separator = "";
    for (struct dirent *entry; (entry = readdir(folder));) {
        ssize_t length = readlinkat(dirfd(folder), entry->d_name, path, sizeof path);
        if (length < 0 || atoi(entry->d_name) == dirfd(folder))
            continue; /* `.` and `..`, and the folder itself */
        printf("%s\"%s\": ", separator, entry->d_name);
        tell(path, (size_t)length);
        separator = ", ";
    }
    closedir(folder);
    printf("}, \"terminals\": [");
    separator = "";
    for (int number = 0; number < 3; ++number)
        if (isatty(number)) {
            printf("%s%d", separator, number);
            separator = ", ";
        }
    if (!getcwd(path, sizeof path))
        return 99;
    printf("], \"folder\": ");
    tell(path, strlen(path));
    tell_file("arguments", "/proc/self/cmdline");
    tell_file("variables", "/proc/self/environ");
    tell_file("state", "/proc/self/status");
    puts("}");
    const char *status = getenv("TELL_STATUS");
    return status ? atoi(status) : 0;
}
