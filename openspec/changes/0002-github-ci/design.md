# Design

One job with a matrix, in which every group is a name and its command.

- A job for each group, written out: the same four steps of preparation would stand in the file four times.
- Groups inside of the full check, such as linters and tests: the whole check takes half a minute, and starting a job takes nearly as long.

`fail-fast` is off, so that one run shows every group that fails. A newer push does not cancel an older run: after a forced push only the older
one can still see a secret in the commits that were replaced.
