## MODIFIED Requirements

### Requirement: Details of a run
Every command SHALL accept `--verbose`. It SHALL add to standard error, as far as the command uses and knows them, the project, the preset,
the Qt, and the path and version of each program, and say where each choice comes from. When a program ends whose command was
printed, its status and duration SHALL follow, except for the program of the project in `run`. The details SHALL NOT show variables of the environment, which can be secrets; the printed
commands name those that the tool changes.

#### Scenario: Origin of a choice
- **WHEN** `devflow4qt build --verbose` runs in a project whose `uv.lock` fixes `cmake==4.4.4` for the group `dev`, and in one that names no version
- **THEN** standard error says that CMake 4.4.4 comes from `uv.lock` in the first run, and that CMake comes from the tool in the second
- **AND** it names the folder of the project, the Qt, and the preset or that there is none

#### Scenario: Status and duration
- **WHEN** a build step waits two seconds and then fails, and `devflow4qt build --verbose` runs
- **THEN** standard error says that the build with CMake ended with a status other than 0 after two seconds or more
- **AND** the last line still begins with `devflow4qt:`, no detail is on standard output, and the exit status is 1

#### Scenario: Details of a dry run
- **WHEN** `devflow4qt build --dry-run --verbose` runs on a computer without Qt and without the programs of the tool
- **THEN** standard error says which details only a real run can find out, and invents no path, status or duration

#### Scenario: Secret in the environment
- **WHEN** a variable of the caller holds a token that no program of the build prints, and `devflow4qt build --verbose` runs
- **THEN** the details are shown, and neither standard output nor standard error holds the token

#### Scenario: Everything in a file
- **WHEN** a source file does not compile, and a user starts the line with which the help of `build` shows how to save a run in a file
- **THEN** the file holds the printed commands, the details, the message of the compiler and the last line, and the exit status is 1
