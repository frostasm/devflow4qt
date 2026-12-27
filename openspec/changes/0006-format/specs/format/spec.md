## Purpose

One command that formats the source files of a project. What holds for every command is in the capability `cli`.

## ADDED Requirements

### Requirement: Format
`devflow4qt format` SHALL format the C, C++ and CMake files of the project with clang-format and gersemi, as the settings of the project say. It SHALL need neither Qt nor a compiler nor CMake, and SHALL install only the formatters that the run needs. It SHALL end with 0 when its
formatter has accepted every file that counts and the results are written, also when files have changed. It SHALL NOT claim that the code is correct.

#### Scenario: Both kinds
- **WHEN** a project has a `.clang-format` and a `.gersemirc`, `src/main.cpp` and `CMakeLists.txt` are not formatted, and `devflow4qt format` runs on a computer without Qt and without a compiler
- **THEN** both files are formatted as these settings say, and the exit status is 0

#### Scenario: Second run
- **WHEN** `devflow4qt format` has formatted this project, and runs again
- **THEN** no file is written, standard output is empty, and the exit status is 0

### Requirement: Files of the project
Without a `PATH` the tool SHALL format the files below the folder of the project that git tracks or would add, and whose names `docs/project-interface.md` lists. Links, submodules, other repositories in the project, and files that git does not track in a folder that CMake has
configured SHALL NOT count. When no file is left, the tool SHALL end with 2 and say that git may ignore the folder.

#### Scenario: New and generated files
- **WHEN** `src/new.cpp` is not yet added to git, `build/moc_main.cpp` is ignored by git, and `devflow4qt format` runs
- **THEN** the first one is formatted, and the second one is unchanged

#### Scenario: Build folder that git does not ignore
- **WHEN** a project has no `.gitignore`, `build/dev` was configured and has C++ files, and `devflow4qt format` runs
- **THEN** no file in `build/dev` is changed

#### Scenario: Submodule
- **WHEN** a submodule has C++ files, and `devflow4qt format` runs in the outer project
- **THEN** no file of the submodule is changed

#### Scenario: Unusual names
- **WHEN** files that are not formatted have names with a space, a line break, a dash at the beginning, `[1]` or bytes that are not UTF-8, and `devflow4qt format` runs
- **THEN** these files are formatted, and each has one line in the output

#### Scenario: Hook in a worktree
- **WHEN** a hook of git in a linked worktree, whose variables name the folder of git, starts `devflow4qt format --project app`
- **THEN** the files below `app/` in this worktree are formatted, and no others

### Requirement: Named files and folders
`devflow4qt format PATH ...` SHALL format only the named files, also when git ignores them, and the files of the project below the named folders. After `--` every argument SHALL be a path, and with nothing after it no file is formatted and the exit status is 0. An empty path, one that does not
exist and that git does not know either, and one outside of the project and of its git work tree SHALL lead to status 2 before a file is changed.

#### Scenario: Files of a commit
- **WHEN** `devflow4qt format src/a.cpp CMakeLists.txt` runs, and `src/b.cpp` is not formatted either
- **THEN** the two named files are formatted, and `src/b.cpp` is unchanged

#### Scenario: Folder
- **WHEN** `devflow4qt format .` runs in the folder `src/` of a project
- **THEN** the files below `src/` are formatted, and `CMakeLists.txt` of the project is unchanged

#### Scenario: Misspelled path
- **WHEN** `devflow4qt format src/a.cpp src/bb.cpp` runs, and nobody knows `src/bb.cpp`
- **THEN** no file is changed, the exit status is 2, and the last line names `src/bb.cpp`

#### Scenario: Empty list
- **WHEN** nothing has changed, and `git diff --name-only | xargs devflow4qt format --` runs
- **THEN** no file is changed, and the exit status is 0

### Requirement: Without a list of git
Named files SHALL be formatted without git and outside of a repository. When a run needs the files of a folder, the tool SHALL end with 2 outside of a repository and say that files can be named, with 3 when git is not installed, and with 1 below the message of git when git
refuses the repository. It SHALL then change no file.

#### Scenario: Archive without git
- **WHEN** a project was unpacked from an archive, and `devflow4qt format` and `devflow4qt format src/a.cpp` run outside of any repository
- **THEN** the first one changes nothing, ends with 2, and its last line says that files can be named; the second one formats the file and ends with 0

#### Scenario: Computer without git
- **WHEN** git is not installed, and `devflow4qt format` runs
- **THEN** no file is changed, the exit status is 3, and the last line names git

### Requirement: Settings of the project
A file SHALL count only when its formatter has a settings file in the folder of the file or in one above it, up to the root of the git work tree, or of the project outside of a repository. The nearest one SHALL count. When no file of a run without a `PATH` has settings, the tool SHALL end with 2 and
say which file switches which formatter on.

#### Scenario: Settings outside of the repository
- **WHEN** only the home folder above the repository has a `.clang-format`, and `devflow4qt format` runs
- **THEN** nothing is changed, the exit status is 2, and the last line names `.clang-format` and `.gersemirc`

#### Scenario: Project in a larger repository
- **WHEN** the project is the folder `apps/editor` of a repository that has a `.clang-format` in its root, and `devflow4qt format` runs in the project
- **THEN** the C++ files of the project are formatted as this file says, and those of other folders are unchanged

#### Scenario: Code of others
- **WHEN** `third_party/` has a `.clang-format` with `DisableFormat: true` and a `.gersemirc` with `disable_formatting: true`, and `devflow4qt format` runs
- **THEN** all files below `third_party/` are unchanged, and the others are formatted

### Requirement: Wrong settings
Before the tool changes a file, it SHALL see whether the formatters can read the settings of all files of this run. When one cannot, the tool SHALL show its message, end with 2, and name the settings file, the version of the formatter, and how a project chooses another version. What a
formatter only warns about SHALL be shown once.

#### Scenario: Broken settings
- **WHEN** `src/.clang-format` has a key that clang-format does not know, and `devflow4qt format` runs
- **THEN** no file is changed, not even one of CMake, the message of clang-format is shown, the exit status is 2, and the last line names `src/.clang-format` and the version of clang-format

#### Scenario: Settings that this run does not need
- **WHEN** `.gersemirc` is broken, and `devflow4qt format src/a.cpp` runs
- **THEN** the file is formatted, and the exit status is 0

### Requirement: What is left out
A notice SHALL say which files the tool has left out and why: those without settings, those that a `.clang-format-ignore` names, and named files that are links, of another kind, removed, outside of the project or in another repository. For more than ten files with the same reason their
number SHALL be enough. When all files are left out, the last line SHALL say that nothing was formatted. The exit status SHALL stay 0.

#### Scenario: Kind without settings
- **WHEN** a project has a `.clang-format` but no `.gersemirc`, and `devflow4qt format` runs for the first time on a computer
- **THEN** the C++ files are formatted, a notice says that the CMake files are left out because there is no `.gersemirc`, gersemi is not installed, and the exit status is 0

#### Scenario: Ignored by clang-format
- **WHEN** `.clang-format-ignore` names `src/table.cpp`, and `devflow4qt format src/table.cpp` runs
- **THEN** the file is unchanged, a notice names it and `.clang-format-ignore`, and the exit status is 0

#### Scenario: Changed files of all kinds
- **WHEN** `src/old.cpp` was removed with `git rm`, and `devflow4qt format --project app README.md app/src/old.cpp app/src/a.cpp app/Main.qml` runs in the root of the repository
- **THEN** `app/src/a.cpp` is formatted, a notice names the other three files, and the exit status is 0

### Requirement: Whole files
The tool SHALL write a file only when its content changes, and SHALL replace it as a whole: also when the tool is killed, the file has either the old content or the new one. The new file SHALL have the permissions of the old one. A file that has changed when the tool looks at it right before
it writes, that the user may not write, or whose owner or second name would get lost SHALL stay as it is and count as one that cannot be formatted.

#### Scenario: Stopped in the middle
- **WHEN** `devflow4qt format` is killed while it formats many files
- **THEN** each file is complete, with its old or its new content

#### Scenario: Permissions
- **WHEN** an executable `tools/setup.cmake` with the mode 751 is formatted
- **THEN** it still has this mode

#### Scenario: Write-protected files
- **WHEN** `src/a.cpp` and `src/b.cpp` have the mode 444, only `src/a.cpp` is not formatted, and `devflow4qt format` runs
- **THEN** both are unchanged, the other files are formatted, the exit status is 1, and the output names `src/a.cpp` and not `src/b.cpp`

#### Scenario: Edited at the same time
- **WHEN** an editor saves a file after the formatter has read it and before the tool looks at it again
- **THEN** the file has the content of the editor, the output names it, and the exit status is 1

### Requirement: Nothing but the format
The tool SHALL keep every byte that the formatter does not change on purpose: line ends, a byte order mark, and bytes that are not UTF-8, whatever the language of the caller is. It SHALL NOT take an empty answer of a formatter for the content of a file.

#### Scenario: Files from Windows
- **WHEN** a `CMakeLists.txt` and a `src/a.cpp` that are not formatted have line ends of Windows and a comment in Ukrainian, and `devflow4qt format` runs with `LC_ALL=C`
- **THEN** both are formatted, still have these line ends, and their comments are unchanged

#### Scenario: Comment in an old encoding
- **WHEN** a comment in `src/a.cpp` has the byte `0xFF`, and `devflow4qt format` runs
- **THEN** the file is formatted, and the comment still has this byte

### Requirement: Files that cannot be formatted
A file that its formatter refuses SHALL stay as it is and SHALL NOT keep the others from being formatted. The tool SHALL print a command that shows the message of the formatter again and changes nothing, then the message. It SHALL end with 1, and the last line SHALL name at most ten such files.

#### Scenario: Error in a CMake file
- **WHEN** a parenthesis is missing in `cmake/a.cmake`, and `devflow4qt format` runs
- **THEN** `cmake/a.cmake` is unchanged, all other files are formatted, the message of gersemi is shown, the exit status is 1, and the last line names `cmake/a.cmake`

#### Scenario: The message again
- **WHEN** a user pastes the printed command into a shell in the folder of the project
- **THEN** the same message is shown, and no file is changed

### Requirement: Result
Standard output SHALL have the path of every file that was replaced, one in each line, from the current folder and in the order of the names; a name with a line break is quoted. Standard error SHALL say for each formatter that was used its version, how many files it has looked at, and how many
of them have changed.

#### Scenario: Two of ten
- **WHEN** two of ten C++ files are not formatted, and `devflow4qt format` runs in the folder `src/`
- **THEN** standard output has exactly the paths of these two files, each as it is reached from `src/`, and standard error has the version of clang-format and the numbers 2 and 10

### Requirement: Look first
With `--dry-run` standard output SHALL have only the paths of the files that a real run would replace. The tool SHALL say for which files only a real run can find this out: those whose formatter is not installed yet, those that the formatter refuses, and CMake files whose `.gersemirc` names
extensions, because gersemi runs them as programs.

#### Scenario: Preview
- **WHEN** two files are not formatted, and `devflow4qt format --dry-run` runs with the formatters installed
- **THEN** standard output has the lines that a real run would have, no file is changed, and the exit status is 0

#### Scenario: Preview on a new computer
- **WHEN** clang-format is installed and gersemi is not, and `devflow4qt format --dry-run` runs in a project with settings for both
- **THEN** standard output names the C++ files that would change, standard error has the command that would install gersemi and says that only a real run can tell which CMake files change, and the exit status is 0

#### Scenario: Extension of gersemi
- **WHEN** `.gersemirc` names `extensions: [./format.py]`, and `devflow4qt format --dry-run` runs
- **THEN** `format.py` is not run, and the output says that only a real run can tell which CMake files change

### Requirement: Commands of Qt in CMake files
gersemi SHALL know the arguments of the CMake commands of Qt for which the tool brings definitions. The `definitions` of a `.gersemirc` SHALL count beside them, and SHALL win for a command that both define. Unless the project has switched this warning of gersemi off, a notice SHALL name
at most ten of the other commands that gersemi does not know, and say that `definitions` in `.gersemirc` can describe them.

#### Scenario: QML module
- **WHEN** a `CMakeLists.txt` has a call of `qt_add_qml_module()` with `URI`, `VERSION` and `QML_FILES` in a line that is longer than the settings allow, and `devflow4qt format` runs
- **THEN** each of these keywords begins a line with its values, and no notice names this command

#### Scenario: Function of the project
- **WHEN** a `CMakeLists.txt` calls `my_add_plugin()`, which gersemi does not know, and `devflow4qt format` runs
- **THEN** the arguments of this call are unchanged, the rest of the file is formatted, a notice names `my_add_plugin` and `definitions`, and the exit status is 0

#### Scenario: Definitions of the project
- **WHEN** `.gersemirc` then names a file with the definition of `my_add_plugin()`, and `devflow4qt format` runs again
- **THEN** this call and those of `qt_add_qml_module()` are both formatted by their keywords, and no notice names a command

### Requirement: Help of the command
The help of `format` SHALL say which kinds of files count and that QML does not, that files of others which git tracks count too and how the settings of both formatters leave a folder out, and that a file which an editor saves in the very moment of the replacement can get lost. It SHALL
show how to format only the files that git calls changed.

#### Scenario: Changed files
- **WHEN** a user pastes the line of the help for changed files, in a project with a changed, a removed and an untouched C++ file, one with a space in its name
- **THEN** only the changed files are formatted, and the exit status is 0
