/* A library for LD_PRELOAD. It raises the signal whose number is in the variable
   RAISE_AT_DEFAULT just before the default of this signal is set. That is inside of
   `signal.signal()`, after Python has looked for signals the last time: without a mask,
   Python would lose such a signal. A script cannot raise one there. */

#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <stdlib.h>

int sigaction(int number, const struct sigaction *action, struct sigaction *old)
{
    int (*next)(int, const struct sigaction *, struct sigaction *) =
        dlsym(RTLD_NEXT, "sigaction");
    const char *wanted = getenv("RAISE_AT_DEFAULT");
    if (action && action->sa_handler == SIG_DFL && wanted && atoi(wanted) == number)
        raise(number);
    return next(number, action, old);
}
