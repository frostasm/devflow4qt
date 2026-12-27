# Tasks

`0001-add-cli` and `0003-build` are implemented together, in the order of these numbers, which both lists share. In every task the tests come first and fail before their code is there. Each scenario
gets a test that starts the command and carries its name as a mark.

## 1. Output, errors and arguments

- [x] 1.1 `ToolError`, notices, details and printed commands
- [x] 1.2 A parser without shortened options that names a similar one
- [x] 1.3 Scenario: Version

## 2. The project

- [x] 2.1 A lexer for the names of commands in `CMakeLists.txt`
- [x] 2.2 The search up to `.git`, and `--project`

## 3. Starting and stopping programs

- [x] 3.1 A command as data and its text for a shell
- [x] 3.2 The keeper, its session and its end

## 4. Programs of the tool

- [x] 4.1 The installation with uv into the folder of data
- [x] 4.2 Versions from `uv.lock`

## 7. A build without presets

- [x] 7.1 Scenario: Unknown command
- [x] 7.2 Scenario: Shortened option
- [x] 7.3 Scenario: Error in the code
- [x] 7.4 Scenario: Failed program
- [x] 7.5 Scenario: Option and variable
- [x] 7.6 Scenario: Wrong number
- [x] 7.7 Scenario: Copying a command
- [x] 7.8 Scenario: Reading through a pipe

## 8. Output and help

- [x] 8.1 Short and full output, the help with its examples
- [x] 8.2 Scenario: Overview
- [x] 8.3 Scenario: Nothing is left out
- [x] 8.4 Scenario: Notice
- [x] 8.5 Scenario: Linux on arm64

## 9. Projects, programs and the environment

- [x] 9.1 Tests on the command line
- [x] 9.2 Scenario: Subfolder
- [x] 9.3 Scenario: Example that is a project of its own
- [x] 9.4 Scenario: Worktree in another checkout
- [x] 9.5 Scenario: Project only in a comment
- [x] 9.6 Scenario: No project
- [x] 9.7 Scenario: Unusual path
- [x] 9.8 Scenario: One of several projects
- [x] 9.9 Scenario: No call of its own
- [x] 9.10 Scenario: Folder without a project
- [x] 9.11 Scenario: First build on a computer
- [x] 9.12 Scenario: Without the network
- [x] 9.13 Scenario: Interrupted installation
- [x] 9.14 Scenario: Two installations at the same time
- [x] 9.15 Scenario: Version of the project
- [x] 9.16 Scenario: Version without a lock file
- [x] 9.17 Scenario: Lock file that does not fit
- [x] 9.18 Scenario: Member of a workspace
- [x] 9.19 Scenario: Lock file that does not matter
- [x] 9.20 Scenario: Programs cannot be downloaded
- [x] 9.21 Scenario: Computer without uv
- [x] 9.22 Scenario: Environment of another project
- [x] 9.23 Scenario: Ninja of plain CMake
- [x] 9.24 Scenario: Ninja of an earlier version

## 16. Stopping a build

- [x] 16.1 Tests on the command line
- [x] 16.2 Scenario: Interrupted build
- [x] 16.3 Scenario: Program that ignores the request
- [x] 16.4 Scenario: Closed terminal
- [x] 16.5 Scenario: Closed terminal with nohup

## 17. Dry run and details

- [x] 17.1 The same flow without a change
- [x] 17.2 Scenario: Examples are accepted
- [x] 17.3 Scenario: Origin of a choice
- [x] 17.4 Scenario: Status and duration
- [x] 17.5 Scenario: Details of a dry run
- [x] 17.6 Scenario: Secret in the environment
- [x] 17.7 Scenario: Everything in a file
- [x] 17.8 Scenario: Dry run on a new computer
- [x] 17.9 Scenario: Dry run with a wrong setting
