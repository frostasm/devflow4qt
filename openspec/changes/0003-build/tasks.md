# Tasks

`0001-add-cli` and `0003-build` are implemented together, in the order of these numbers, which both lists share. In every task the tests come first and fail before their code is there. Each scenario
gets a test that starts the command and carries its name as a mark.

## 5. Reading CMake and Qt

- [x] 5.1 Cache, log and file API
- [x] 5.2 A Qt, the comparison of two, `~/Qt`, what names a Qt

## 6. The build folder

- [x] 6.1 Whom it belongs to, its record, reserved places
- [x] 6.2 The lock

## 7. A build without presets

- [x] 7.1 The flow of the design for `dev` and `release`
- [x] 7.2 Scenario: First build
- [x] 7.3 Scenario: Nothing has changed
- [x] 7.4 Scenario: Changing between both ways
- [x] 7.5 Scenario: Error in CMakeLists.txt
- [x] 7.6 Scenario: Build of the tool
- [x] 7.7 Scenario: Option of a project
- [x] 7.8 Scenario: Misspelled option
- [x] 7.9 Scenario: Not a variable
- [x] 7.10 Scenario: Built without Qt 6
- [x] 7.11 Scenario: Build type of the project

## 8. Output and help

- [x] 8.1 Short and full output, the help with its examples
- [x] 8.2 Scenario: Short in a pipe
- [x] 8.3 Scenario: Output of a build step
- [x] 8.4 Scenario: Error in a pipe
- [x] 8.5 Scenario: Everything in a pipe
- [x] 8.6 Scenario: Progress in a terminal
- [x] 8.7 Scenario: Another build program

## 10. Presets

- [x] 10.1 The questions to CMake
- [x] 10.2 Scenario: Preset of the project
- [x] 10.3 Scenario: Variable of a preset
- [x] 10.4 Scenario: Secret in a preset
- [x] 10.5 Scenario: Preset with a name of the tool
- [x] 10.6 Scenario: Preset for another system
- [x] 10.7 Scenario: Presets without dev
- [x] 10.8 Scenario: Changed preset
- [x] 10.9 Scenario: Unknown name
- [x] 10.10 Scenario: Presets that CMake refuses
- [x] 10.11 Scenario: Several configurations

## 11. Folders that are not used

- [x] 11.1 The refusals, without a change in the folder
- [x] 11.2 Scenario: Folder of another project
- [x] 11.3 Scenario: Folder with other files
- [x] 11.4 Scenario: File system without locks
- [x] 11.5 Scenario: Reserved folder
- [x] 11.6 Scenario: Interrupted at first
- [x] 11.7 Scenario: Project that was moved
- [x] 11.8 Scenario: Two at the same time

## 12. The Qt of a new folder

- [x] 12.1 `--qt-path`, handing over, comparing after configuring
- [x] 12.2 Scenario: Qt named by the user
- [x] 12.3 Scenario: Project for Qt 5 and 6
- [x] 12.4 Scenario: Qt of the system
- [x] 12.5 Scenario: Qt of the system by name
- [x] 12.6 Scenario: Other libraries of the caller
- [x] 12.7 Scenario: Two names for a Qt
- [x] 12.8 Scenario: Folder without a Qt
- [x] 12.9 Scenario: Variable without a Qt
- [x] 12.10 Scenario: Named Qt too old
- [x] 12.11 Scenario: Named Qt that is not needed
- [x] 12.12 Scenario: Two Qts in one build

## 13. Something is missing

- [x] 13.1 The proofs from the log, the retry with `-U`
- [x] 13.2 Scenario: No Qt found
- [x] 13.3 Scenario: Qt too old
- [x] 13.4 Scenario: No Qt anywhere
- [x] 13.5 Scenario: No compiler
- [x] 13.6 Scenario: Module of Qt
- [x] 13.7 Scenario: Other library
- [x] 13.8 Scenario: Other failure after a missing Qt
- [x] 13.9 Scenario: Again after a failure

## 14. The Qt of an existing folder

- [x] 14.1 The comparison before and after configuring, the cache that is put back
- [x] 14.2 The combinations that PICT chooses
- [x] 14.3 Scenario: Another Qt
- [x] 14.4 Scenario: Preset with a new Qt
- [x] 14.5 Scenario: Changed by plain CMake
- [x] 14.6 Scenario: Another variable
- [x] 14.7 Scenario: Link to the same Qt
- [x] 14.8 Scenario: Link to another Qt
- [x] 14.9 Scenario: Folder that plain CMake has made
- [x] 14.10 Scenario: Project that asks for more
- [x] 14.11 Scenario: Qt that is gone
- [x] 14.12 Scenario: Folder around other builds

## 15. Settings and sanitizers

- [x] 15.1 `asan`, and what is missing in a build
- [x] 15.2 Scenario: Sanitizers
- [x] 15.3 Scenario: Folder of plain CMake
- [x] 15.4 Scenario: Flags of the project
- [x] 15.5 Scenario: Folder of the tool
- [x] 15.6 Scenario: Correction after a failure

## 16. Stopping a build

- [x] 16.1 Tests on the command line
- [x] 16.2 Scenario: After an abrupt end

## 17. Dry run and details

- [x] 17.1 The same flow without a change
- [x] 17.2 Scenario: Dry run of a preset without CMake

## 18. Real Qt, CI and documents

- [x] 18.1 Tests with the mark `qt`, two groups in the CI
- [x] 18.2 `README.md`, `CHANGELOG.md`, `DEVELOPMENT.md`
- [x] 18.3 Scenario: Library with a QML module
- [x] 18.4 Scenario: Installed program

## 19. After the trial

- [x] 19.1 General rules for all options, with a table of PICT
- [x] 19.2 Scenario: Variable that a preset sets too
- [x] 19.3 Scenario: Named Qt that is not needed any more
