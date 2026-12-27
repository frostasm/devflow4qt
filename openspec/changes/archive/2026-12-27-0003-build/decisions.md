# Decisions

What the requirements of the owner left open, decided with [docs/goal.md](../../../../docs/goal.md). Two models of different families, Opus 5.6 and GPT 6.2 Sol, answered the
questions on their own; "both" means that they agreed. D16 to D48 come from their reviews of the requirements, the design and the plan and from trials with CMake 4.4.5, D49 and D50 from the trial with users and a table of all options. The status of all is
`proposed` until the owner has read them; D32 is accepted (2026-12-26).

| ID | Decision | Reason | Who | Undo |
|---|---|---|---|---|
| D01 | `--qt-path FOLDER` chooses the Qt of a new folder. Without it CMake decides, and the tool names others that it sees in `~/Qt` | the tool guesses nothing, and a Qt that nobody expected is named | both | hard: name of an option, planned for `setup qt` too |
| D02 | Another Qt for an existing folder is refused, and nothing is removed | nothing of the user is lost unasked | both | easy |
| D03 | This refusal ends with 2 | adr-0002: the arguments do not fit, found before anything is built | agent; the models said 2 and 1 | hard: a status is a promise |
| D04 | Another Qt means another folder or minor version, not an update of the patch version in the same folder | patch versions fit each other in both directions; otherwise every update of the system would cost a build folder | agent; the models differed | easy |
| D05 | When only a variable of the environment names another Qt, the folder keeps its own | plain CMake does the same, and a global variable may not block every build. The last line names the Qt | both; they wanted a notice, which would come in every run | easy |
| D06 | `--preset NAME`, `dev` without it; every usable configure preset of a project | a project works as it is; the word is that of CMake | both | hard: name of an option |
| D07 | `-D NAME=VALUE` as in CMake | a project without presets can switch its options without a new file | both | hard: name of an option |
| D08 | Configure in every run | a changed preset would otherwise not count, and the build would report a wrong success. Measured: 0.6 to 1.0 s for a project with 14 tests | both | easy |
| D09 | No option for a single target | nobody has needed it, and the printed command can be extended | both | easy |
| D10 | Everything in a terminal, no progress in a pipe | an agent goes around a tool with long output, a person goes back to CMake when nothing moves | both | easy |
| D11 | 3 only when it is certain that a compiler or Qt is missing, otherwise 1. A missing module of Qt is 1 | adr-0002 | both | hard: a status is a promise |
| D12 | A build preset with the same name is not used | it could name fewer targets, and "built" would mean less than it says | agent; the models differed, this is the simpler way | easy |
| D13 | A second run in the same folder ends at once with 1 | simpler than waiting, and it says what is going on | agent; the models differed, this is the simpler way | medium |
| D14 | A folder with several configurations is not built | a rare case gets a clear message; otherwise `release` could be a Debug build | both | easy |
| D15 | An existing folder keeps its settings, and a notice says so | a folder of plain CMake is not changed unasked | both | easy |
| D16 | When CMake takes another Qt than `--qt-path`, nothing is built | tried: CMake goes on searching when the named Qt is too old, and builds with another one without a word | both | easy |
| D17 | A project that gets along without Qt 6 is built, and the last line says that it has none | a project works as it is. One model wanted to refuse it | agent, the simpler way | easy |
| D18 | The variables of a preset count for the build too, not only for configuring | without them a build step can miss what it needs, and the user would go back to CMake | one model | easy |
| D19 | Presets that CMake cannot read stop also a build of the tool | the file is wrong, and nobody can tell what the user wanted | one model | easy |
| D20 | After a rename of the project its build folder is refused, with the command that removes it | CMake refuses such a folder too | one model | easy |
| D21 | The tool shows a command that removes a build folder, but never starts it, and shows it only for a folder in the project that holds no other build folder | nothing of the user is lost unasked. `rm -r build` would also remove `build/release` | both | easy |
| D22 | `~/Qt` is searched only for a Qt of this computer, on Linux on x64 `gcc_64` | the installer puts Qt for Android and WebAssembly there too | one model | easy |
| D23 | A preset and `-D` name a Qt also with `CMAKE_PREFIX_PATH`, the variables of the caller never | tried: CMake keeps the old Qt of a folder when a team changes the preset, without a word. A variable of the caller is for everything on the computer (D05) | both | easy |
| D24 | The Qt is compared again after configuring, with its modules. Another one ends with 1 | tried: when a project asks for more than its Qt offers, CMake takes another one for a part of it | both | easy |
| D25 | A folder stays new until it was configured with a Qt that the tool accepts, and keeps its variables until then | a first try that failed must not cost a `-D`, nor decide the Qt | both | easy |
| D26 | A named Qt that does not fit ends with 1 in every case | one reason, one status, no matter what else is on the computer | both | hard: a status is a promise |
| D27 | A preset can use `build/` itself while other builds are in it | common in projects, and `build` makes `build/dev` there | one model | easy |
| D28 | A value that a preset takes from a variable of the caller is printed as `$NAME` | the log of a CI would show a token otherwise; the pasted line still does the same | one model | easy |
| D29 | When the tool is killed, its programs are stopped too | otherwise Ninja goes on unseen, and a new run would have to wait for it or disturb it | agent; the models only asked for a refusal | medium |
| D30 | In a pipe the messages that CMake calls `STATUS` are left out, also those of a project; `--verbose` shows them | CMake writes its progress with the same level. One model wanted to pass on those of a project | agent, the simpler way | easy |
| D31 | A build of the tool without its build type or its sanitizers is reported, no matter who removed them | tried: a project that sets `CMAKE_CXX_FLAGS` itself loses the sanitizers, and the user would trust a build that finds nothing | both | easy |
| D32 | The folder of data has one folder for each program and version, not one for each set | accepted by the owner, now in adr-0006: projects share what is the same, and the packages below two programs cannot contradict each other | agent | easy |
| D33 | `asan` uses GCC unless the caller has named a compiler, with `CC`, `CXX` or `-D` | who has chosen a compiler wants it here too | agent | easy |
| D34 | When CMake changes the Qt of a folder, the tool puts the cache of before back | otherwise a try of another branch would make the folder useless for ever, although nobody has changed it by hand. `-D` of this run is lost, and the message says so | one model | easy |
| D35 | The run path that the tool switches on wins over a default that a project writes only into the cache | CMake has no way to give a default that is weaker than this one; a plain `set()` of the project still wins | agent | easy |
| D36 | On a file system without locks the tool goes on with a notice; the requirement says so now | a rare case gets a message. Two models wanted to refuse the folder; then the tool would be of no use there | agent, the simpler way | easy |
| D37 | Two Qts in one build are refused, also when nobody has named one | such a build mixes headers and libraries of two versions, and may even start | one model | easy |
| D38 | After a failed first run the tool configures from scratch with the same options, instead of clearing single variables | a retry is then the same as a first run, and nothing of the user is lost. Clearing by pattern had removed variables of the user | both had found faults of the old way; this one is the agent's | easy |
| D39 | `-DQt6_DIR` or `-DQt6_ROOT` that leads to no Qt 6 is an error; in a preset it is not | tried: CMake takes another Qt without a word. A preset can be written for another computer, and works there with plain CMake | one model found the case, the agent decided | easy |
| D40 | No command that removes a build folder is shown when a build of `ExternalProject` is in it | the tool cannot tell it from a build that somebody has made by hand, and nothing may get lost | one model | easy |
| D41 | The tool does not look at `qt_standard_project_setup(REQUIRES)` itself | tried: Qt 6.4 does not know this argument and builds the project without a word, as with plain CMake. The scenario "Module of Qt" says now that CMake stops because of it | agent | easy |
| D42 | Before CMake is installed, a dry run prints no command for a preset; the notice has it with the word FOLDER | tried: the command without its folder, pasted for a preset that names none, makes files beside the sources | agent | easy |
| D43 | `--verbose` tells status and duration only of the printed commands | the tool also asks CMake, uv and Ninja short questions, which nobody sees and which would only be noise | agent | easy |
| D44 | A command that removes a build folder is shown only for a build of this project, without files that git knows and without folders that the tool keeps for itself | a cache that somebody had copied into `docs/` was enough for `rm -r docs`; found by a reviewer. In doubt, also when git gives no answer, the message says to choose another folder | one model, extended by the agent | easy |
| D45 | The options of a failed run do not count for a variable that the preset sets, and a notice names those that count again | a preset sets its own values in every run, so also after a failure; and nobody should wonder where an option comes from | both | easy |
| D46 | After a refused Qt the variables of a failed run of plain CMake stay | they can be many, and the tool cannot give them again. The names of other Qts are removed from the cache one by one instead | one model; it changes an earlier decision of the agent | easy |
| D47 | With a CMake below 4.0 the values in the environment of a preset can be seen in the output | that CMake prints them itself and has no option against it, so plain CMake does the same. Refusing it would exclude every project that names CMake 3 | agent; one model wanted to refuse such a run | easy |
| D48 | A dry run starts no build program that the project names, and does not ask uv what a requirement leads to on this computer | it promises to change nothing, and to need no network. The output says what only a real run can find out | agent; one model wanted the second answer from uv | easy |
| D49 | A notice names a `-D` whose variable the preset sets to another value: it counts for this run only | otherwise the value of a `-D` stays in the folder, and nothing told that a preset takes it back. The notice does not show the value of the preset | agent, after the trial with users | easy |
| D50 | A named Qt that the project does not take is refused with 1 also in a folder that already has this Qt | the user has asked for something that did not happen; without the option the same build goes on. The tool did so before, the requirements only spoke of a new folder | agent, after the table of all options | easy |
