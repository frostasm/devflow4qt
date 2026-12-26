# Decisions

What the requirements of the owner left open, decided with [docs/goal.md](../../../docs/goal.md). Two models of different families, Opus 5.6 and GPT 6.2 Sol, answered the
questions on their own; "both" means that they agreed. The status of all is `proposed` until the owner has read them.

| ID | Decision | Reason | Who | Undo |
|---|---|---|---|---|
| D01 | `--qt-path FOLDER` chooses the Qt of a new folder. Without it CMake decides, and the tool names others that it sees in `~/Qt` | the tool guesses nothing, and a Qt that nobody expected is named | both | hard: name of an option, planned for `setup qt` too |
| D02 | Another Qt for an existing folder is refused, and nothing is removed | nothing of the user is lost unasked | both | easy |
| D03 | This refusal ends with 2 | adr-0002: the arguments do not fit, found before anything is built | agent; the models said 2 and 1 | hard: a status is a promise |
| D04 | Another Qt means another folder or minor version, not an update of the patch version in the same folder | Ninja sees the changed headers itself | agent; the models differed | easy |
| D05 | When only a variable of the environment names another Qt, the folder keeps its own, with a notice | plain CMake does the same, and a global variable may not block every build | both | easy |
| D06 | `--preset NAME`, `dev` without it; every usable configure preset of a project | a project works as it is; the word is that of CMake | both | hard: name of an option |
| D07 | `-D NAME=VALUE` as in CMake | a project without presets can switch its options without a new file | both | hard: name of an option |
| D08 | Configure in every run | a changed preset would otherwise not count, and the build would report a wrong success. Measured: 0.6 to 1.0 s for a project with 14 tests | both | easy |
| D09 | No option for a single target | nobody has needed it, and the printed command can be extended | both | easy |
| D10 | Everything in a terminal, only commands, warnings, errors and one last line in a pipe | an agent goes around a tool with long output, a person goes back to CMake when nothing moves | both | easy |
| D11 | 3 only when a compiler or Qt is missing for certain, otherwise 1 | adr-0002 | both | hard: a status is a promise |
| D12 | A build preset with the same name is not used | it could name fewer targets, and "built" would mean less than it says | agent; the models differed, this is the simpler way | easy |
| D13 | A second build in the same folder ends at once with 1 | simpler than waiting, and it says what is going on | agent; the models differed, this is the simpler way | medium |
| D14 | A preset with several configurations in one folder is refused | a rare case gets a clear message; otherwise `release` could be a Debug build | both | easy |
| D15 | An existing folder keeps its settings, and the last line names the build type | a folder of plain CMake is not changed unasked, and the difference can be seen | one model | easy |
