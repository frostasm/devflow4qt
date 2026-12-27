# Decisions

What the requirements of the owner left open, decided with [docs/goal.md](../../../docs/goal.md). "Tried" means with CMake 3.21.4, 3.28.3 and 4.4.5. The status of all is `proposed` until the owner has read them.

| ID | Decision | Reason | Who | Undo |
|---|---|---|---|---|
| D01 | `run` builds the project first, and takes every option of `build` | as for `test`: an old program that runs without a word is the worse surprise | agent | hard: scripts rely on it |
| D02 | It builds the default target, and the named program besides, not the program alone | a plugin or a QML module that the program loads at run time is often no dependency of it in CMake, and would be an old one. The price is a longer build when something else has changed | agent | easy |
| D03 | A program has the name of its target, not that of its file | that is the name in `CMakeLists.txt` and for `cmake --build --target`. Two programs can have files of the same name in different folders | agent | hard |
| D04 | Without a name, the only program counts that no test starts | one program and many tests is the usual project. In a real library with 15 programs, 14 were tests. A list of 15 names would be the answer to a question that nobody has asked. With two programs the tool does not guess | agent | easy |
| D05 | Arguments of the program stand after `--`, and nothing else does | `cargo run` does the same. If everything after the name went to the program, `devflow4qt run app --preset release` would start the wrong build without a word | agent | hard |
| D06 | The program runs in the current folder of the caller, with the variables of the caller, also when the preset has an `environment` or there is no display | this is what happens when somebody types its path. CMake uses the `environment` of a preset for configuring and building only. `test` differs, as `ctest --preset` does | agent | easy |
| D07 | The tool becomes the program instead of starting it below itself | the terminal, Ctrl-C, Ctrl-Z, signals and the exit status are then right without any code, and nothing waits in memory. Tried: the number of the process stays, the lock is free, and a crash gives 139 in the shell. The price: nobody can say afterwards how long the program has run | agent | easy |
| D08 | What the build prints goes to standard error | `devflow4qt run > data.json` would otherwise mix the messages of CMake with the data. `cargo run` does the same | agent | easy |
| D09 | In `asan` the program gets no option of the sanitizers from the tool | a finding is on the screen of the user, who sees it. In `test` nobody would | agent | easy |
