## Purpose

One command that builds a project and starts a program of it. What holds for every command is in the capability `cli`, and how the project is built in the capability `build`.

## ADDED Requirements

### Requirement: Run
`devflow4qt run` SHALL configure and build the project as `devflow4qt build` does with the same options, and then start a program of this build. It SHALL accept every option of `build`. When configuring
or building does not succeed, it SHALL start no program and end as `build` does. Besides what `build` makes, it SHALL build a program that is not part of the default target when the user has named it.

#### Scenario: Program after a change
- **WHEN** a developer changes the text that a program prints, and `devflow4qt run` runs
- **THEN** the program is compiled again and prints the new text

#### Scenario: Error in the code
- **WHEN** a source file does not compile, the program is there from an earlier build, and `devflow4qt run` runs
- **THEN** the message of the compiler is shown, no program is started, the exit status is 1, and the last line begins with `devflow4qt:`

#### Scenario: Plugin of the project
- **WHEN** a program loads a plugin of the project at run time without a dependency in CMake, a developer changes the plugin, and `devflow4qt run` runs
- **THEN** the program loads the new plugin

#### Scenario: Program outside of the default target
- **WHEN** the program `bench` is marked with `EXCLUDE_FROM_ALL`, and `devflow4qt run bench` runs in a new build folder
- **THEN** `bench` is built and started

### Requirement: Chosen program
The programs to choose from SHALL be those that CMake builds for the build type of this folder, with the names of their targets. `devflow4qt run NAME` SHALL start the one with exactly this name. Without a
name the tool SHALL start the only program that no test starts.

#### Scenario: Only program
- **WHEN** a project has the program `app`, a library, and the program `tst_app` that is registered with `add_test()`, and `devflow4qt run` runs
- **THEN** `app` is started

#### Scenario: Program of a test
- **WHEN** `devflow4qt run tst_app` runs in the project of the first scenario
- **THEN** `tst_app` is started

#### Scenario: Another name of the file
- **WHEN** the target `gui` has the `OUTPUT_NAME` `My Player` and a `RUNTIME_OUTPUT_DIRECTORY` of its own, and `devflow4qt run gui` runs
- **THEN** this file is started

#### Scenario: Tests that are known only after the build
- **WHEN** a new clone has `app`, and `tst_app` whose tests `gtest_discover_tests()` finds after it was built, and `devflow4qt run` runs
- **THEN** the project is built, and `app` is started

### Requirement: No such program
When no program has the given name, or without a name none or more than one is left, the tool SHALL start nothing and name the programs that there are. It SHALL end with 2 before the build. Only when the
build can still change which programs are tests, it SHALL build first, and then end with 1.

#### Scenario: Several programs
- **WHEN** a project has the programs `gui` and `cli`, and `devflow4qt run` runs
- **THEN** nothing is built or started, the exit status is 2, and the last line names both and `devflow4qt run`

#### Scenario: Misspelled name
- **WHEN** `devflow4qt run guj` runs in a project with `gui` and `cli`
- **THEN** nothing is built, the exit status is 2, and the last line names `guj` and `gui`

#### Scenario: Library
- **WHEN** a project builds only a library, and `devflow4qt run` runs
- **THEN** nothing is built, the exit status is 2, and the last line says that the project has no program

#### Scenario: Programs that only the build can tell apart
- **WHEN** a new clone has the programs `gui`, `cli`, and `tst_app` whose tests `gtest_discover_tests()` finds after it was built, and `devflow4qt run` runs
- **THEN** the project is built, nothing is started, the exit status is 1, and the last line names `gui` and `cli` and not `tst_app`

### Requirement: Arguments of the program
Everything after `--` SHALL go to the program unchanged and in this order. An argument that the tool does not know before `--`, or a second name, SHALL end with 2, and the last line SHALL say that arguments of the program stand after `--`.

#### Scenario: Arguments
- **WHEN** `devflow4qt run app -- --file 'my notes.txt' '' -- -j 2` runs
- **THEN** the program gets exactly the six arguments `--file`, `my notes.txt`, an empty one, `--`, `-j` and `2`

#### Scenario: Arguments without a name
- **WHEN** a project has one program, and `devflow4qt run -- --version` runs
- **THEN** the program gets `--version`

#### Scenario: Forgotten dashes
- **WHEN** `devflow4qt run app --file notes.txt` runs
- **THEN** nothing is built, the exit status is 2, and the last line has `--`

### Requirement: Place of the program
The program SHALL run as if the user had typed its path in the same shell: in the current folder of the caller, with the variables of the caller as they were, with the same terminal and the same standard input, output and error, and with no other
open file of the tool. It SHALL take the place of the tool, so that every signal reaches it directly, and the tool SHALL leave nothing running beside it.

#### Scenario: Current folder
- **WHEN** a user stands in `docs/` of the project, and runs `devflow4qt run -- notes.txt`
- **THEN** the program finds `docs/notes.txt`

#### Scenario: Variables
- **WHEN** a preset sets `CHANNEL=nightly` in its `environment`, there is no display, and `devflow4qt run --preset` runs with it
- **THEN** the program gets neither `CHANNEL` nor `QT_QPA_PLATFORM` from the tool

#### Scenario: Questions of the program
- **WHEN** a program reads its standard input and asks whether it is a terminal, and `devflow4qt run` runs in a terminal and with a pipe
- **THEN** it gets the lines that are typed or piped, and the true answer

#### Scenario: Ctrl-C
- **WHEN** a program catches `SIGINT`, saves its data and ends with 0, and a user presses Ctrl-C while it runs
- **THEN** it has saved its data once, and the exit status is 0

#### Scenario: Request to terminate
- **WHEN** the process of `devflow4qt run` gets `SIGTERM` or `SIGKILL` while the program runs
- **THEN** the program gets this signal, and no process of the tool is left

#### Scenario: Build beside the program
- **WHEN** the program of `devflow4qt run` is still running, and `devflow4qt build` runs for the same folder
- **THEN** the project is built

### Requirement: Exit status of the program
Once the program has been started, the exit status SHALL be that of the program, and the shell SHALL see its end by a signal as it does without the tool. The tool SHALL print nothing after its start, also with `--verbose`. When the program cannot be started, the tool SHALL end with 1 and say why.

#### Scenario: Status
- **WHEN** a program ends with 42, and `devflow4qt run` runs
- **THEN** the exit status is 42, and the last line of the output is from the program

#### Scenario: Crash
- **WHEN** a program crashes with a segmentation fault, and `devflow4qt run` runs in a shell
- **THEN** the shell reports the fault as if the program had been started alone

#### Scenario: Program for another computer
- **WHEN** the file of the program cannot be run on this computer, and `devflow4qt run` runs
- **THEN** the exit status is 1, and the last line names the file and the reason

### Requirement: Output of the program
What the tool, CMake, the build program and the compiler print SHALL go to standard error, so that standard output has only what the program prints.

#### Scenario: Output into a file
- **WHEN** a program prints `{"a": 1}`, the build prints a warning, and `devflow4qt run > data.json` runs in a new build folder
- **THEN** `data.json` has only the line of the program, and the warning is on the screen

### Requirement: Dry run of the program
A dry run SHALL print the line of the program after those of `build` when the last configuring of the folder tells which one it is. Otherwise it SHALL say that only a real run can find out the program, and end with 0.

#### Scenario: Known program
- **WHEN** the project was built, and `devflow4qt run --dry-run app -- --file 'a b'` runs in a folder below the project
- **THEN** the last line on standard output, pasted into a shell in the folder of the project, starts the program with these arguments in this folder

#### Scenario: New clone
- **WHEN** `devflow4qt run --dry-run` runs in a new clone
- **THEN** the lines of `build` are printed, a notice says that only a real run can find out the program, and nothing is changed
