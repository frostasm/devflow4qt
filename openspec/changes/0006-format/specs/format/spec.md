## Purpose

One command that formats the source files of a project. What holds for every command is in the capability `cli`.

## ADDED Requirements

### Requirement: Format
`devflow4qt format` SHALL format the C and C++ files of the project with clang-format and its CMake files with gersemi, as the settings of the project say. It SHALL need neither Qt nor a compiler nor CMake, and SHALL install only the
formatters that the run needs. When every file that it was asked for is formatted afterwards, it SHALL end with 0, also when it has changed some.

#### Scenario: Both kinds
- **WHEN** a project has a `.clang-format` and a `.gersemirc`, `src/main.cpp` and `CMakeLists.txt` are not formatted, and `devflow4qt format` runs on a computer without Qt and without a compiler
- **THEN** both files are formatted as these settings say, and the exit status is 0

#### Scenario: Second run
- **WHEN** `devflow4qt format` runs a second time
- **THEN** no file is written, and the exit status is 0

#### Scenario: Only C++
- **WHEN** a project has only a `.clang-format`, and `devflow4qt format` runs for the first time on a computer
- **THEN** clang-format is installed, and gersemi is not

### Requirement: Files of the project
Without a `PATH` the tool SHALL format the files below the folder of the project that git tracks or would add, and whose name says that they are C, C++ or CMake. Symbolic links, submodules and other repositories in the project SHALL NOT count. Without a git
repository the tool SHALL end with 2 and say that files can be named.

#### Scenario: New and generated files
- **WHEN** `src/new.cpp` is not yet added to git, `build/moc_main.cpp` is ignored by git, and `devflow4qt format` runs
- **THEN** the first one is formatted, and the second one is unchanged

#### Scenario: Submodule
- **WHEN** a submodule has C++ files, and `devflow4qt format` runs in the outer project
- **THEN** no file of the submodule is changed

#### Scenario: Unusual names
- **WHEN** the names of files have a space, a line break, a dash at the beginning, `[1]` or bytes that are not UTF-8, and `devflow4qt format` runs
- **THEN** these files are formatted, and no other file is

#### Scenario: Removed file
- **WHEN** a file that git tracks was removed from the disk, and `devflow4qt format` runs
- **THEN** the other files are formatted, and the exit status is 0

#### Scenario: Archive without git
- **WHEN** a project was unpacked from an archive, and `devflow4qt format` runs outside of any git repository
- **THEN** nothing is changed, the exit status is 2, and the last line says that files can be named

### Requirement: Named files and folders
`devflow4qt format PATH ...` SHALL format only the named files and, as without a `PATH`, the files below the named folders. A named file SHALL count also when git ignores it or there is no git. When a path does not exist or is outside of the project,
the tool SHALL end with 2 before it changes a file.

#### Scenario: Files of a commit
- **WHEN** `devflow4qt format src/a.cpp CMakeLists.txt` runs, and `src/b.cpp` is not formatted either
- **THEN** the two named files are formatted, and `src/b.cpp` is unchanged

#### Scenario: Folder
- **WHEN** `devflow4qt format .` runs in the folder `src/` of a project
- **THEN** the files below `src/` are formatted, and `CMakeLists.txt` of the project is unchanged

#### Scenario: Misspelled path
- **WHEN** `devflow4qt format src/a.cpp src/bb.cpp` runs, and `src/bb.cpp` does not exist
- **THEN** no file is changed, the exit status is 2, and the last line names `src/bb.cpp`

### Requirement: Settings of the project
A file SHALL be formatted only when its formatter has a settings file in the folder of the file or in one above it, up to the root of the git work tree, or of the project when there is no git. The nearest one SHALL count. When the project has no settings
of any formatter, the tool SHALL end with 2 and name the files that it has looked for. When a formatter cannot read a settings file, the tool SHALL end with 2, name this file, and change nothing.

#### Scenario: Settings outside of the project
- **WHEN** only the home folder above the repository has a `.clang-format`, and `devflow4qt format` runs
- **THEN** no C++ file is changed

#### Scenario: Folder with settings of its own
- **WHEN** `third_party/.clang-format` says `DisableFormat: true`, and `devflow4qt format` runs
- **THEN** the C++ files below `third_party/` are unchanged, and the others are formatted

#### Scenario: No settings at all
- **WHEN** a project has neither a `.clang-format` nor a `.gersemirc`, and `devflow4qt format` runs
- **THEN** nothing is changed, the exit status is 2, and the last line names both files

#### Scenario: Broken settings
- **WHEN** `.clang-format` has a key that clang-format does not know, and `devflow4qt format` runs
- **THEN** no file is changed, not even one of CMake, the message of clang-format is shown, the exit status is 2, and the last line names `.clang-format`

### Requirement: What is left out
A notice SHALL say which files the tool has left out and why: those of a kind for which the project has no settings, those that a `.clang-format-ignore` names, and named files that are links or of another kind. For more than ten files with the same reason their
number SHALL be enough. A file that is left out SHALL NOT change the exit status.

#### Scenario: Kind without settings
- **WHEN** a project has a `.clang-format` but no `.gersemirc`, and `devflow4qt format` runs
- **THEN** the C++ files are formatted, a notice says that the CMake files are left out because there is no `.gersemirc`, and the exit status is 0

#### Scenario: Ignored by clang-format
- **WHEN** `.clang-format-ignore` names `src/table.cpp`, and `devflow4qt format src/table.cpp` runs
- **THEN** the file is unchanged, a notice names it and `.clang-format-ignore`, and the exit status is 0

#### Scenario: Changed files of all kinds
- **WHEN** `devflow4qt format README.md src/a.cpp qml/Main.qml` runs
- **THEN** `src/a.cpp` is formatted, a notice names the other two files, and the exit status is 0

### Requirement: Whole files
The tool SHALL write a file only when its content changes, and SHALL replace it as a whole: whenever the tool ends, also by force, the file has either the old content or the new one. The new file SHALL have the permissions of the old one. A file that
nobody may write, or that has changed since the formatter read it, SHALL stay as it is and count as one that cannot be formatted.

#### Scenario: Stopped in the middle
- **WHEN** `devflow4qt format` is killed while it formats many files
- **THEN** each file is complete, with its old or its new content

#### Scenario: Permissions
- **WHEN** an executable `tools/setup.cmake` with the mode 751 is formatted
- **THEN** it still has this mode

#### Scenario: Write-protected file
- **WHEN** `src/a.cpp` has the mode 444 and is not formatted, and `devflow4qt format` runs
- **THEN** it is unchanged, the other files are formatted, the exit status is 1, and the output names `src/a.cpp`

#### Scenario: Edited at the same time
- **WHEN** an editor saves a file after the formatter has read it and before the tool writes it
- **THEN** the file has the content of the editor, the output names it, and the exit status is 1

### Requirement: Files that cannot be formatted
A file that its formatter refuses SHALL NOT keep the others from being formatted. The tool SHALL show the message of the formatter below a command that shows it again and changes nothing, name every such file, and end with 1.

#### Scenario: Error in a CMake file
- **WHEN** a parenthesis is missing in `cmake/a.cmake`, and `devflow4qt format` runs
- **THEN** `cmake/a.cmake` is unchanged, all other files are formatted, the message of gersemi is shown, the exit status is 1, and the last line names `cmake/a.cmake`

### Requirement: Result
Standard output SHALL have the path of every changed file, one in each line, from the current folder. Standard error SHALL say at the end, for each formatter, how many files it has looked at and how many of them were changed. With
`--dry-run` the same files SHALL be named and none changed; when a formatter is not installed yet, the tool SHALL say that only a real run can find them out.

#### Scenario: Names for another command
- **WHEN** two of ten C++ files are not formatted, and `devflow4qt format` runs in the folder `src/`
- **THEN** standard output has exactly the paths of these two files, each as it is reached from `src/`, and standard error has the numbers 2 and 10

#### Scenario: Look first
- **WHEN** two files are not formatted, and `devflow4qt format --dry-run` runs with the formatters installed
- **THEN** standard output has the lines that a real run would have, no file is changed, and the exit status is 0

#### Scenario: Look first on a new computer
- **WHEN** the formatters are not installed, and `devflow4qt format --dry-run` runs
- **THEN** nothing is installed, the output has the command that would install them and says that only a real run can find out which files change, and the exit status is 0

### Requirement: Commands of Qt in CMake files
Calls of the CMake commands of Qt, such as `qt_add_qml_module()`, SHALL be formatted with one keyword in each line, unless `.gersemirc` has definitions of its own. A notice SHALL name the other commands that gersemi does not know: their calls stay as they are.

#### Scenario: QML module
- **WHEN** a `CMakeLists.txt` has a call of `qt_add_qml_module()` with `URI`, `VERSION` and `QML_FILES` in one long line, and `devflow4qt format` runs
- **THEN** each of these keywords begins a line with its values, and no notice names this command

#### Scenario: Function of the project
- **WHEN** a `CMakeLists.txt` calls `my_add_plugin()`, which gersemi does not know, and `devflow4qt format` runs
- **THEN** this call is unchanged, the rest of the file is formatted, a notice names `my_add_plugin` and `definitions` in `.gersemirc`, and the exit status is 0
