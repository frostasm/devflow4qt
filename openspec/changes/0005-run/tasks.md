# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark.

## 1. What is there to build on

- [ ] 1.1 `Model.programs` in `cmake.py`
- [ ] 1.2 `Steps.targets()` in `build.make()`, without a change for `build` and `test`
- [ ] 1.3 `Arguments.behind`, what stands after `--` in `cli.py`, and the line that removes a folder
- [ ] 1.4 One place for similar names and for lists of at most ten

## 2. The process becomes the program

- [ ] 2.1 Standard output that leads to standard error, and back
- [ ] 2.2 `process.become()`: signals, streams, variables, open files, a file that the system refuses

## 3. The command

- [ ] 3.1 `running.py`: options, the chosen program, the printed command, the help
- [ ] 3.2 Scenario: Program outside of the default target
- [ ] 3.3 Scenario: Plugin of the project
- [ ] 3.4 Scenario: Error in the code
- [ ] 3.5 Scenario: Only program
- [ ] 3.6 Scenario: Another name of the file
- [ ] 3.7 Scenario: Several programs
- [ ] 3.8 Scenario: Misspelled name
- [ ] 3.9 Scenario: Only a library
- [ ] 3.10 Scenario: Arguments
- [ ] 3.11 Scenario: Arguments without a name
- [ ] 3.12 Scenario: Forgotten dashes
- [ ] 3.13 Scenario: Help
- [ ] 3.14 Scenario: Another Qt

## 4. The program as if it was started alone

- [ ] 4.1 Scenario: Folder and variables
- [ ] 4.2 Scenario: File of the shell
- [ ] 4.3 Scenario: Questions of the program
- [ ] 4.4 Scenario: Ctrl-C
- [ ] 4.5 Scenario: Request to terminate
- [ ] 4.6 Scenario: Reader that has gone
- [ ] 4.7 Scenario: Stopped before the start
- [ ] 4.8 Scenario: Build beside the program
- [ ] 4.9 Scenario: Status
- [ ] 4.10 Scenario: Crash
- [ ] 4.11 Scenario: File that the system refuses
- [ ] 4.12 Scenario: Output into a file
- [ ] 4.13 Scenario: Errors into a file

## 5. A dry run

- [ ] 5.1 Scenario: Known program
- [ ] 5.2 Scenario: New clone

## 6. Documents and wider tests

- [ ] 6.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`
- [ ] 6.2 A table of PICT with all options, and the general rules for a program that has started
- [ ] 6.3 A sample project in the CI whose program is started, one with a window
