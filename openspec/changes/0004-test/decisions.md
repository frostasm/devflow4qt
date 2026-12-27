# Decisions

What the requirements of the owner left open, decided with [docs/goal.md](../../../docs/goal.md). The status of all is `proposed` until the owner has read them.

| ID | Decision | Reason | Who | Undo |
|---|---|---|---|---|
| D01 | `test` builds the project first, and takes every option of `build` | testing an old program without a word is the worse surprise. A build with nothing to do takes one or two seconds | agent | hard: scripts rely on it |
| D02 | A name is exactly one test, not an expression | with `ctest -R io` the tests `io.fast` and `audio` run too. The names stand in the output and are copied from there | agent | hard |
| D03 | A name or a label that no test has ends with 2 before the build and with 1 after it | CTest ends with 0 and "No tests were found!!!". adr-0002 says that 2 is found before anything is built; tests of `gtest_discover_tests()` are only known afterwards | agent | easy |
| D04 | A project without tests does not end with 0 | an agent would report that all tests pass | agent | easy |
| D05 | Into a pipe or a file, tests that passed are left out without `--verbose` | CTest prints two lines for each test and has no option against it | agent | easy |
| D06 | In the build `asan` a finding of the sanitizers makes the test fail | tried: with an overflow of a signed number CTest says "Passed" and does not show the message, so nobody learns of it. In a real project one was hidden in this way | agent | easy |
| D07 | Without a display the tests get `QT_QPA_PLATFORM=offscreen` | tried: Qt ends with an abort and advises to install a package, which does not help. The variable stands in the printed command | agent | easy |
| D08 | Test presets are not used | `--preset` means a preset for configuring, as for `build`. The printed command can be extended | agent | easy |
| D09 | Without `-j` the tests run one after the other, as CTest does it | the capability `cli` says so for every command, and tests that disturb each other would fail for no visible reason | agent | easy |
