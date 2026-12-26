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

- [ ] 8.1 Short and full output, the help with its examples
- [ ] 8.2 Scenario: Overview
- [ ] 8.3 Scenario: Nothing is left out
- [ ] 8.4 Scenario: Notice
- [ ] 8.5 Scenario: Linux on arm64

## 9. Projects, programs and the environment

- [ ] 9.1 Tests on the command line
- [ ] 9.2 Scenario: Subfolder
- [ ] 9.3 Scenario: Example that is a project of its own
- [ ] 9.4 Scenario: Worktree in another checkout
- [ ] 9.5 Scenario: Project only in a comment
- [ ] 9.6 Scenario: No project
- [ ] 9.7 Scenario: Unusual path
- [ ] 9.8 Scenario: One of several projects
- [ ] 9.9 Scenario: No call of its own
- [ ] 9.10 Scenario: Folder without a project
- [ ] 9.11 Scenario: First build on a computer
- [ ] 9.12 Scenario: Without the network
- [ ] 9.13 Scenario: Interrupted installation
- [ ] 9.14 Scenario: Two installations at the same time
- [ ] 9.15 Scenario: Version of the project
- [ ] 9.16 Scenario: Version without a lock file
- [ ] 9.17 Scenario: Lock file that does not fit
- [ ] 9.18 Scenario: Member of a workspace
- [ ] 9.19 Scenario: Lock file that does not matter
- [ ] 9.20 Scenario: Programs cannot be downloaded
- [ ] 9.21 Scenario: Computer without uv
- [ ] 9.22 Scenario: Environment of another project
- [ ] 9.23 Scenario: Ninja of plain CMake
- [ ] 9.24 Scenario: Ninja of an earlier version

## 16. Stopping a build

- [ ] 16.1 Tests on the command line
- [ ] 16.2 Scenario: Interrupted build
- [ ] 16.3 Scenario: Program that ignores the request
- [ ] 16.4 Scenario: Closed terminal
- [ ] 16.5 Scenario: Closed terminal with nohup

## 17. Dry run and details

- [ ] 17.1 The same flow without a change
- [ ] 17.2 Scenario: Examples are accepted
- [ ] 17.3 Scenario: Origin of a choice
- [ ] 17.4 Scenario: Status and duration
- [ ] 17.5 Scenario: Details of a dry run
- [ ] 17.6 Scenario: Secret in the environment
- [ ] 17.7 Scenario: Everything in a file
- [ ] 17.8 Scenario: Dry run on a new computer
- [ ] 17.9 Scenario: Dry run with a wrong setting
