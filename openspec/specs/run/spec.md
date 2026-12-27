# run Specification

## Purpose

One command that builds a project and starts a program of it. What holds for every command is in the capability `cli`, and how the project is built in the capability `build`.

## Requirements

### Requirement: Run
`devflow4qt run` SHALL configure and build the project as `devflow4qt build` does with the same options, and then start a program of this build. It SHALL accept every option of `build`. It SHALL build the default target and the
program that it starts, also when this one is not part of the default target. When configuring or building does not succeed, it SHALL NOT start a program, and SHALL end as `build` does.

#### Scenario: Program outside of the default target
- **WHEN** the only program of a project is marked with `EXCLUDE_FROM_ALL`, `devflow4qt run` has started it, a developer changes the text that it prints, and `devflow4qt run` runs again
- **THEN** both runs have built it, and the second one prints the new text

#### Scenario: Plugin of the project
- **WHEN** a program loads a plugin of the default target from the build folder, CMake knows no dependency between them, a developer changes the plugin, and `devflow4qt run` runs
- **THEN** the program loads the new plugin

#### Scenario: Error in the code
- **WHEN** a source file does not compile, the program is there from an earlier build, and `devflow4qt run` runs
- **THEN** no program is started, and the exit status is 1

### Requirement: Chosen program
The programs of a project SHALL be the executable targets that CMake has made rules for in this build folder, those of the tests too. `devflow4qt run NAME` SHALL start the target with exactly this name, and without a name the only program that there is.
A program whose name begins with a dash SHALL be refused with 2 and with this reason, because CMake would take the name for an option.

#### Scenario: Only program
- **WHEN** a project has a library and one program `example`, and `devflow4qt run` runs
- **THEN** `example` is started

#### Scenario: Another name of the file
- **WHEN** the target `gui` has the `OUTPUT_NAME` `My Player` and a `RUNTIME_OUTPUT_DIRECTORY` of its own, and `devflow4qt run gui` runs
- **THEN** this file is started

### Requirement: File of another build
When the file of the program is outside of the build folder, a notice before the start SHALL say that another build can have written it.

#### Scenario: File of two builds
- **WHEN** the file of the program is outside of the build folder, so that the builds `dev` and `release` write the same one, and `devflow4qt run` runs
- **THEN** a notice before the start says that another build can have written this file

### Requirement: No such program
When no program has the given name, or without a name there is none or more than one, the tool SHALL end with 2 after configuring and before building. The last line SHALL name at most ten programs, similar ones to a wrong name, otherwise first those that the project installs, and have the command for the first one that can be started.
It SHALL say that arguments of the program stand after `--` when a name is wrong, and that an option of the project can switch programs on when there is none.

#### Scenario: Several programs
- **WHEN** a project has the programs `app`, which it installs, and `a_test`, and `devflow4qt run -- notes.txt` runs
- **THEN** nothing is built or started, the exit status is 2, and the last line names `app` before `a_test`
- **AND** its command starts `app` with `notes.txt`

#### Scenario: Misspelled name
- **WHEN** `devflow4qt run guj` runs in a project with `gui`, `cli` and 100 programs of tests
- **THEN** nothing is built, the exit status is 2, and the last line names `guj`, `gui` and `--`, and at most ten programs

#### Scenario: Only a library
- **WHEN** a project builds only a library, and `devflow4qt run` runs
- **THEN** nothing is built, the exit status is 2, and the last line says that the project has no program

### Requirement: Arguments of the program
Everything after the first `--` SHALL go to the program unchanged and in this order. Before it, the options MAY stand on both sides of the name. When something else stands there, the tool SHALL end with 2, and the last line SHALL
say that arguments of the program stand after `--`, and have the command as it was meant, with every word in the order of the user and with `--dry-run` when it was given.

#### Scenario: Arguments
- **WHEN** `devflow4qt run app --preset release -- --preset 'my notes.txt' '' -- -j 2` runs
- **THEN** the build `release` is made, and the program gets exactly the six arguments `--preset`, `my notes.txt`, an empty one, `--`, `-j` and `2`

#### Scenario: Arguments without a name
- **WHEN** a project has one program, and `devflow4qt run -- --version` runs
- **THEN** the program gets `--version`

#### Scenario: Forgotten dashes
- **WHEN** `devflow4qt run app --file` or `devflow4qt run app notes.txt` runs
- **THEN** nothing is built, the exit status is 2, and the last line names `--`

#### Scenario: Repeated words
- **WHEN** `devflow4qt run -j 2 --dry-run app --width 2 -host 2` runs
- **THEN** the exit status is 2, and the command in the last line has the options `-j 2` and `--dry-run`, the name `app`, and after `--` the arguments `--width 2 -host 2`

### Requirement: Start of the program
The program SHALL start as if the user had typed its path in the shell: in the current folder of the caller, with the variables that the tool has got, and with the terminal, the standard streams and the other
open files of the caller, but none of the tool. A closed standard stream leads to nothing.
After a request to stop, the tool SHALL NOT start the program.

#### Scenario: Folder and variables
- **WHEN** a user stands beside the project `demo`, `CHANNEL=stable` is set, no variable names a display or a locale, the preset `nightly` sets `CHANNEL=nightly`, and `devflow4qt run --project demo --preset nightly -- notes.txt` runs
- **THEN** the build gets `nightly`, and the program gets `stable`, neither `QT_QPA_PLATFORM` nor `LC_CTYPE`, and finds `notes.txt` beside `demo`

#### Scenario: File of the shell
- **WHEN** `devflow4qt run app -- <(echo text)` runs in bash
- **THEN** the program reads `text` from the file that it gets as its argument

#### Scenario: Questions of the program
- **WHEN** a program reads its standard input and asks whether it is a terminal, and `devflow4qt run` runs in a terminal and with a pipe
- **THEN** it gets the lines that are typed or piped, also when a build step reads its input, and the true answer

#### Scenario: Stopped before the start
- **WHEN** the tool gets `SIGTERM` during the last build step
- **THEN** the program is not started, and the exit status is 1

### Requirement: Process of the program
The process of the tool SHALL become the program, with the signals as the caller has set them. Those that Python ignores itself, such as `SIGPIPE`, SHALL get their default.

#### Scenario: Ctrl-C
- **WHEN** a program catches `SIGINT`, saves its data and ends with 0, and a user presses Ctrl-C while it runs
- **THEN** it has saved its data once, and the exit status is 0

#### Scenario: Request to terminate
- **WHEN** the process of `devflow4qt run` gets `SIGTERM` while the program runs
- **THEN** the program gets this signal, and when it has ended, no process of the tool is left

#### Scenario: Reader that has gone
- **WHEN** a program that changes no signal writes lines without an end, and `devflow4qt run | head -n 1` runs
- **THEN** the program ends by `SIGPIPE`, as it does without the tool

#### Scenario: Build beside the program
- **WHEN** the program of `devflow4qt run` is running, a developer changes its source, and `devflow4qt build` runs for the same folder
- **THEN** the second command is not refused, and the program goes on

### Requirement: Exit status of the program
When the system has started the program, its end SHALL be that of the command, a status as well as a signal, and the tool SHALL print nothing after it. When the system refuses to start the file, the tool SHALL end with 1, and the last line SHALL name the
file and the reason.

#### Scenario: Status
- **WHEN** a program prints nothing and ends with 3, and `devflow4qt run --verbose` runs
- **THEN** the exit status is 3, and the printed command of the program is the last line of the output

#### Scenario: Crash
- **WHEN** a program crashes with a segmentation fault, and a shell has started `devflow4qt run` itself
- **THEN** the shell reports the fault as if the program had been started alone

#### Scenario: File that the system refuses
- **WHEN** a build step replaces the program with a file that the system cannot start, and `devflow4qt run` runs
- **THEN** the exit status is 1, and the last line names the file and the reason

### Requirement: Output of the steps before
In a real run, all that is printed before the program starts SHALL go to standard error, so that standard output has only what the program prints, and nothing when it is not started. The rule of `build` for the length of its output SHALL then look at standard error.
The last line of `build` SHALL stand before the printed command of the program.

#### Scenario: Output into a file
- **WHEN** a program prints `{"a": 1}`, a build step prints a text, and `devflow4qt run > data.json` runs in a new build folder
- **THEN** `data.json` has only the line of the program, and standard error has the text, the line with the build folder and the Qt, and then the command of the program

#### Scenario: Errors into a file
- **WHEN** a project with 50 source files is built for the first time with `devflow4qt run 2> build.log` in a terminal
- **THEN** `build.log` has no line for each file

### Requirement: Dry run of the program
A dry run SHALL print the commands that build the default target and the program, and then the command of the program, when the last configuring of the folder tells which program it is and the run has no `-D`. It knows the project only as this configuring has left it. Otherwise it SHALL say
that only a real run can find out the program, and the last line SHALL NOT promise that a program starts.

#### Scenario: Known program
- **WHEN** `devflow4qt build` has run, the program `app` is not part of the default target, and `devflow4qt run --dry-run app -- 'a b'` runs in `docs/` of the project
- **THEN** the lines on standard output, pasted into a shell in the folder of the project, build `app` and start it in `docs/` with this argument

#### Scenario: New clone
- **WHEN** `devflow4qt run --dry-run` runs in a new clone, or with `-DWITH_GUI=OFF` in a build folder
- **THEN** no command of a program is printed, a notice says that only a real run can find out the program, and the exit status is 0

### Requirement: Folder that has to be removed
Where `build` shows a command that removes the build folder and builds again, `run` SHALL show the same one, which starts no program: the program could need a file that is removed. Every other command that `run` shows SHALL keep the name and the arguments of the program. When a sign of them cannot stand in the line of a message, such as a newline, there is no command.

#### Scenario: Another Qt
- **WHEN** `build/dev` was built with another Qt, and `devflow4qt run --qt-path FOLDER app -- build/dev/notes.txt` runs
- **THEN** the exit status is 2, and the shown command ends with `devflow4qt build` and its options

### Requirement: Help of the command
The help SHALL say what a user cannot see before the start: which program starts without a name, that options before `--` belong to the tool, that `run` ends only when the program ends and then with its status, that the program gets neither the variables of a preset nor a platform for a computer without a display,
and that `UBSAN_OPTIONS=halt_on_error=1` ends a program in `asan` at its first finding of undefined behavior.

#### Scenario: Help
- **WHEN** a user reads `devflow4qt run --help`
- **THEN** it names `--`, `QT_QPA_PLATFORM=offscreen` and `UBSAN_OPTIONS=halt_on_error=1`, and has an example with arguments of the program
