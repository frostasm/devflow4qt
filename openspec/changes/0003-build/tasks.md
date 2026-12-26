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

- [ ] 7.1 The flow of the design for `dev` and `release`
- [ ] 7.2 Scenario: First build
- [ ] 7.3 Scenario: Nothing has changed
- [ ] 7.4 Scenario: Changing between both ways
- [ ] 7.5 Scenario: Error in CMakeLists.txt
- [ ] 7.6 Scenario: Build of the tool
- [ ] 7.7 Scenario: Option of a project
- [ ] 7.8 Scenario: Misspelled option
- [ ] 7.9 Scenario: Not a variable
- [ ] 7.10 Scenario: Built without Qt 6
- [ ] 7.11 Scenario: Build type of the project

## 8. Output and help

- [ ] 8.1 Short and full output, the help with its examples
- [ ] 8.2 Scenario: Short in a pipe
- [ ] 8.3 Scenario: Output of a build step
- [ ] 8.4 Scenario: Error in a pipe
- [ ] 8.5 Scenario: Everything in a pipe
- [ ] 8.6 Scenario: Progress in a terminal
- [ ] 8.7 Scenario: Another build program

## 10. Presets

- [ ] 10.1 The questions to CMake
- [ ] 10.2 Scenario: Preset of the project
- [ ] 10.3 Scenario: Variable of a preset
- [ ] 10.4 Scenario: Secret in a preset
- [ ] 10.5 Scenario: Preset with a name of the tool
- [ ] 10.6 Scenario: Preset for another system
- [ ] 10.7 Scenario: Presets without dev
- [ ] 10.8 Scenario: Changed preset
- [ ] 10.9 Scenario: Unknown name
- [ ] 10.10 Scenario: Presets that CMake refuses
- [ ] 10.11 Scenario: Several configurations

## 11. Folders that are not used

- [ ] 11.1 The refusals, without a change in the folder
- [ ] 11.2 Scenario: Folder of another project
- [ ] 11.3 Scenario: Folder with other files
- [ ] 11.4 Scenario: File system without locks
- [ ] 11.5 Scenario: Reserved folder
- [ ] 11.6 Scenario: Interrupted at first
- [ ] 11.7 Scenario: Project that was moved
- [ ] 11.8 Scenario: Two at the same time

## 12. The Qt of a new folder

- [ ] 12.1 `--qt-path`, handing over, comparing after configuring
- [ ] 12.2 Scenario: Qt named by the user
- [ ] 12.3 Scenario: Project for Qt 5 and 6
- [ ] 12.4 Scenario: Qt of the system
- [ ] 12.5 Scenario: Qt of the system by name
- [ ] 12.6 Scenario: Other libraries of the caller
- [ ] 12.7 Scenario: Two names for a Qt
- [ ] 12.8 Scenario: Folder without a Qt
- [ ] 12.9 Scenario: Variable without a Qt
- [ ] 12.10 Scenario: Named Qt too old
- [ ] 12.11 Scenario: Named Qt that is not needed
- [ ] 12.12 Scenario: Two Qts in one build

## 13. Something is missing

- [ ] 13.1 The proofs from the log, the retry with `-U`
- [ ] 13.2 Scenario: No Qt found
- [ ] 13.3 Scenario: Qt too old
- [ ] 13.4 Scenario: No Qt anywhere
- [ ] 13.5 Scenario: No compiler
- [ ] 13.6 Scenario: Module of Qt
- [ ] 13.7 Scenario: Other library
- [ ] 13.8 Scenario: Other failure after a missing Qt
- [ ] 13.9 Scenario: Again after a failure

## 14. The Qt of an existing folder

- [ ] 14.1 The comparison before and after configuring, the cache that is put back
- [ ] 14.2 The combinations that PICT chooses
- [ ] 14.3 Scenario: Another Qt
- [ ] 14.4 Scenario: Preset with a new Qt
- [ ] 14.5 Scenario: Changed by plain CMake
- [ ] 14.6 Scenario: Another variable
- [ ] 14.7 Scenario: Link to the same Qt
- [ ] 14.8 Scenario: Link to another Qt
- [ ] 14.9 Scenario: Folder that plain CMake has made
- [ ] 14.10 Scenario: Project that asks for more
- [ ] 14.11 Scenario: Qt that is gone
- [ ] 14.12 Scenario: Folder around other builds

## 15. Settings and sanitizers

- [ ] 15.1 `asan`, and what is missing in a build
- [ ] 15.2 Scenario: Sanitizers
- [ ] 15.3 Scenario: Folder of plain CMake
- [ ] 15.4 Scenario: Flags of the project
- [ ] 15.5 Scenario: Folder of the tool
- [ ] 15.6 Scenario: Correction after a failure

## 16. Stopping a build

- [ ] 16.1 Tests on the command line
- [ ] 16.2 Scenario: After an abrupt end

## 17. Dry run and details

- [ ] 17.1 The same flow without a change
- [ ] 17.2 Scenario: Dry run of a preset without CMake

## 18. Real Qt, CI and documents

- [ ] 18.1 Tests with the mark `qt`, two groups in the CI
- [ ] 18.2 `README.md`, `CHANGELOG.md`, `DEVELOPMENT.md`
- [ ] 18.3 Scenario: Library with a QML module
- [ ] 18.4 Scenario: Installed program
