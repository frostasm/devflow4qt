# Decisions

What the requirements of the owner left open, decided with [docs/goal.md](../../../docs/goal.md). Two models of different families, Opus 5.6 and GPT 6.3 Astra, have reviewed them; "tried" means
with CMake and CTest 4.4.5 and Qt 6.8.3. The status of all is `proposed` until the owner has read them.

| ID | Decision | Reason | Who | Undo |
|---|---|---|---|---|
| D01 | `test` builds the project first, and takes every option of `build` | testing an old program without a word is the worse surprise. A build with nothing to do takes one or two seconds | agent | hard: scripts rely on it |
| D02 | A name is an exact name, not an expression, and every given name has to exist | with `ctest -R io` the tests `io.fast` and `audio` run too, and one misspelled name of two would go unnoticed. Several tests of one name in different folders run all | agent | hard |
| D03 | A name or a label that no test has ends with 2 before the build only when configuring alone decides which tests there are, otherwise with 1 after it | CTest ends with 0 and "No tests were found!!!". adr-0002 says that 2 is found before anything is built. Tried: after an earlier build the list of `gtest_discover_tests()` is an old one, so it must not decide | both models, extended by the agent | easy |
| D04 | A project without tests does not end with 0, and neither does a run in which no chosen test has passed | an agent would report that all is well. Tried: when a test is skipped and only its fixture passes, CTest says "100% tests passed" | agent, one model | easy |
| D05 | Into a pipe or a file, the lines of CTest about the start and the success of a test are left out without `--verbose` | CTest prints two lines for each test and has no option against it | agent | easy |
| D06 | With the sanitizer for undefined behavior a finding makes the test fail, also in a preset of the project | tried: with an overflow of a signed number CTest says "Passed" and does not show the message, so nobody learns of it. In a real project one was hidden in this way | agent, extended by one model | easy |
| D07 | Without a display the build and the tests get `QT_QPA_PLATFORM=offscreen` | tried: Qt ends with an abort and advises to install a package, which does not help. A build can start test programs too, to find their tests. `devflow4qt build` does not set it, because its job is not to run anything | agent, extended by one model | easy |
| D08 | Test presets are not used | `--preset` means a preset for configuring, as for `build`. The printed command can be extended | agent | easy |
| D09 | The jobs follow the capability `cli`: `-j` counts for the build and for CTest, and without it each keeps its variables and its default, which for CTest is one test after the other | tests that disturb each other would fail for no visible reason | agent | easy |
| D10 | After more than ten failures the last line has the command of the whole run and no names | tried: CTest calls an expression of 3000 names too big and then ends with 0 | one model | easy |
| D11 | `--verbose` shows what CTest prints with `-V`, also the variables that the project itself sets for a test | plain CTest does the same, and the values already stand in files of the build folder | agent | easy |
| D12 | CTest gets the build type of the folder with `-C` | tried: without it CTest neither lists nor runs a test that is registered for `Release`, also in a Release folder, and says nothing | both models, tried by the agent | easy |
| D13 | A list of tests that this configuring has not written does not count | tried: when tests are switched off, their list stays in the folder, and CTest goes on running the old ones | one model, tried by the agent | easy |
| D14 | When such an old list is in a folder below the build folder, the run ends with 2 and offers the line that removes the file | tried: CTest runs the old tests together with the new ones. The tool removes no file that it has not made, and a notice beside a result with wrong tests would be overlooked | one model, tried by the agent | easy |
| D15 | Names or labels that are together above 20 000 bytes are refused with 2 | tried: CTest calls 59 000 bytes "too big" and ends with 0. The other ways need a file or numbers, which make the printed command useless | both models | easy |
| D16 | `test` needs a CMake of 3.21 or later, `build` does not | only since then CTest writes a result for each test. Without it the tool would have to guess from the output. Only a project that fixes an older version is affected | both models | easy |
