# format Specification

## Purpose

One command that formats the source files of a project. What holds for every command is in the capability `cli`.

## Requirements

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
Without a `PATH` the tool SHALL format the files on the disk below the folder of the project that git tracks or would add, and whose names `docs/project-interface.md` lists. Links, submodules, other repositories, and files that git does not track below a folder with a `CMakeCache.txt` SHALL NOT count.
When git names no file with such a name, the tool SHALL end with 2 and say that git may ignore the folder.

#### Scenario: New and generated files
- **WHEN** `src/new.cpp` is not yet added to git, `build/moc_main.cpp` is ignored by git, and `devflow4qt format` runs
- **THEN** the first one is formatted, and the second one is unchanged

#### Scenario: Build folder that git does not ignore
- **WHEN** a project has no `.gitignore`, `build/dev` was configured and has C++ files that git does not track, and `devflow4qt format` runs
- **THEN** no file in `build/dev` is changed, and a notice has their names or their number, and names `.gitignore`

#### Scenario: Data of the tool in the project
- **WHEN** a CI sets `XDG_DATA_HOME` to a folder of the project, which no `.gitignore` names, and `devflow4qt format` runs twice
- **THEN** no file of the installed programs is changed or named

#### Scenario: Submodule
- **WHEN** a submodule has C++ files, and `devflow4qt format` runs in the outer project
- **THEN** no file of the submodule is changed

#### Scenario: Unusual names
- **WHEN** files that are not formatted have names with a space, a line break, a dash at the beginning, `[1]` or bytes that are not UTF-8, and `devflow4qt format` runs
- **THEN** these files are formatted, and each has one line in the output

#### Scenario: Hook in a worktree
- **WHEN** a hook of git in a linked worktree, whose variables name the folder of git, starts `devflow4qt format --project app`
- **THEN** the files below `app/` in this worktree are formatted, and no others

#### Scenario: Removed file
- **WHEN** a file that git tracks was removed from the disk, and `devflow4qt format` runs
- **THEN** the other files are formatted, and the exit status is 0

### Requirement: Named files and folders
`devflow4qt format PATH ...` SHALL format only the named files, also when git ignores them, and the files of the project below the named folders, each file once. After `--` every argument SHALL be a path; with `--` and no path at all, no file is formatted and the exit status is 0. Links in the folder of a path
SHALL be followed before the tool decides where the path is.

#### Scenario: Files of a commit
- **WHEN** `devflow4qt format src/a.cpp CMakeLists.txt` runs, and `src/b.cpp` is not formatted either
- **THEN** the two named files are formatted, and `src/b.cpp` is unchanged

#### Scenario: Folder
- **WHEN** `devflow4qt format .` runs in the folder `src/` of a project
- **THEN** the files below `src/` are formatted, and `CMakeLists.txt` of the project is unchanged

#### Scenario: Empty list
- **WHEN** nothing has changed, and `git diff --name-only | xargs devflow4qt format --` runs
- **THEN** no file is changed, and the exit status is 0

### Requirement: Wrong paths
A path that is empty, that is outside of the project and of its git work tree, or that does not exist SHALL lead to status 2 before a file of the project is changed. A path that git has in its index or in the last commit SHALL count as removed instead.

#### Scenario: Misspelled path
- **WHEN** `devflow4qt format src/a.cpp src/bb.cpp` runs, and `src/bb.cpp` is neither on the disk nor known to git
- **THEN** no file is changed, the exit status is 2, and the last line names `src/bb.cpp`

#### Scenario: Link to a folder of somebody else
- **WHEN** `external` is a link to a folder outside of the repository, and `devflow4qt format external/a.cpp` runs
- **THEN** no file is changed, and the exit status is 2

### Requirement: Without a list of git
Named files that exist SHALL be formatted without git. A folder is in a repository when it or one above it has `.git`. When a run needs the files of a folder, the tool SHALL end with 2 outside of a repository and say that files can be named, with 3 when git is not installed, and with 1 when git refuses the
repository or cannot read a file with names to ignore. It SHALL then name what git says, and change no file of the project.

#### Scenario: Archive without git
- **WHEN** a project was unpacked from an archive, and `devflow4qt format` and `devflow4qt format src/a.cpp` run outside of any repository
- **THEN** the first one changes nothing, ends with 2, and its last line says that files can be named; the second one formats the file and ends with 0

#### Scenario: Computer without git
- **WHEN** git is not installed, and `devflow4qt format` runs in a repository
- **THEN** no file is changed, the exit status is 3, and the last line names git

### Requirement: Settings of the project
A file SHALL count only when its formatter has a settings file in the folder of the file or in one above it, up to the root of the git work tree, or of the project outside of a repository. The nearest one SHALL count. When no file of a run without a `PATH` has settings, the tool SHALL end with 2 and
say which file switches which formatter on.

#### Scenario: Settings outside of the repository
- **WHEN** only the home folder above the repository has a `.clang-format`, and `devflow4qt format` runs
- **THEN** nothing is changed, the exit status is 2, and the last line names `.clang-format` and `.gersemirc`

#### Scenario: Language without settings
- **WHEN** the `.clang-format` of the repository has only a section for C, the one of the home folder above it has no section, and `devflow4qt format` runs in a project with `a.c` and `b.cpp`
- **THEN** `a.c` is formatted as the project says, `b.cpp` is unchanged, a notice names it, and the exit status is 0

#### Scenario: Project in a larger repository
- **WHEN** the project is the folder `apps/editor` of a repository that has a `.clang-format` in its root, and `devflow4qt format` runs in the project
- **THEN** the C++ files of the project are formatted as this file says, and those of other folders are unchanged

#### Scenario: Code of others
- **WHEN** `third_party/` has a `.clang-format` with `DisableFormat: true` and a `.gersemirc` with `disable_formatting: true`, and `devflow4qt format` runs
- **THEN** all files below `third_party/` are unchanged, the others are formatted, and the exit status is 0

### Requirement: Wrong settings
Before the tool changes a file of the project, it SHALL see whether the formatters can read the settings of all files of this run. When one cannot, or does not know a key in them, the tool SHALL show what is wrong, end with 2, and name the settings file, the version of the formatter, and how a project
chooses another version.

#### Scenario: Broken settings
- **WHEN** `src/.clang-format` has a key that clang-format does not know, and `devflow4qt format` runs
- **THEN** no file is changed, not even one of CMake, the message of clang-format is shown, the exit status is 2, and the last line names `src/.clang-format` and the version of clang-format

#### Scenario: Settings that change meanwhile
- **WHEN** somebody switches to a branch with another `.clang-format` while clang-format looks at the files
- **THEN** no file is changed by the tool, the exit status is 1, and the last line names `.clang-format`

#### Scenario: Settings that this run does not need
- **WHEN** `.gersemirc` is broken, and `devflow4qt format src/a.cpp` runs
- **THEN** the file is formatted, and the exit status is 0

#### Scenario: Misspelled exclusion
- **WHEN** `third_party/.gersemirc` has `disable_formating: true`, about which gersemi itself only warns, and `devflow4qt format` runs
- **THEN** no file is changed, the exit status is 2, and the last line names `third_party/.gersemirc`

### Requirement: What is left out
A notice SHALL say what the tool has left out and why: files without settings, files that the settings of a formatter leave out or do not cover, and named paths that are links, of another kind, removed, outside of the project or in another repository, or folders in which no file counts. For more than ten files with the
same reason their number SHALL be enough. What is left out SHALL NOT change the exit status. When nothing is left to format, the last line SHALL say so.

#### Scenario: Kind without settings
- **WHEN** a project has a `.clang-format` but no `.gersemirc`, and `devflow4qt format` runs for the first time on a computer
- **THEN** the C++ files are formatted, a notice says that the CMake files are left out because there is no `.gersemirc`, gersemi is not installed, and the exit status is 0

#### Scenario: Ignored by clang-format
- **WHEN** `.clang-format-ignore` names `src/table.cpp`, and `devflow4qt format src/table.cpp` runs
- **THEN** the file is unchanged, a notice names it and `.clang-format-ignore`, and the exit status is 0

#### Scenario: Changed files of all kinds
- **WHEN** `app/src/old.cpp` was removed with `git rm`, and `devflow4qt format --project app README.md app/src/old.cpp app/src/a.cpp app/Main.qml` runs in the root of the repository
- **THEN** `app/src/a.cpp` is formatted, a notice names the other three files, and the exit status is 0

#### Scenario: Folder without a file that counts
- **WHEN** the folder `qml` has only QML files, and `devflow4qt format qml` runs
- **THEN** a notice names `qml` and says that no file in it counts, and the exit status is 0

#### Scenario: Extension of gersemi
- **WHEN** `.gersemirc` names `extensions: [./format.py]`, and `devflow4qt format` runs, also with `--dry-run`
- **THEN** `format.py` is not run, the CMake files are left out, a notice says that gersemi would run it as a program, and the C++ files are handled as usual

### Requirement: Whole files
The tool SHALL write a file only when its content changes, and SHALL replace it as a whole, with the permissions of the old one. Also when the tool is killed, the file has either the old content or the new one, and at most a temporary file is left that no later run takes for a source.
A file that would change SHALL count as one that cannot be formatted when the user may not write it, when it has changed since the formatter read it, or when it would lose its owner or a second name.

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
The tool itself SHALL change no byte: the line ends `\n` and `\r\n`, a byte order mark and bytes that are not UTF-8 SHALL stay, whatever the language of the caller is, unless the settings of the project ask for something else. In a file with both of these line ends or another one the formatter decides. When a formatter gives nothing for a file that is not empty, the file SHALL stay as it is and count
as left out.

#### Scenario: Files from Windows
- **WHEN** a `CMakeLists.txt` and a `src/a.cpp` that are not formatted have line ends of Windows and a comment in Ukrainian, and `devflow4qt format` runs with `LC_ALL=C`
- **THEN** both are formatted, still have these line ends, and their comments are unchanged

#### Scenario: Comment in an old encoding
- **WHEN** a comment in `src/a.cpp` has the byte `0xFF`, and `devflow4qt format` runs
- **THEN** the file is formatted, and the comment still has this byte

### Requirement: Files that cannot be formatted
A file that its formatter refuses, or that cannot be read or replaced, SHALL stay as it is and SHALL NOT keep the others from being formatted. The tool SHALL say why. For the message of a formatter it SHALL print a command before it that shows the message again and changes nothing. It SHALL end with 1, and the
last line SHALL name at most ten such files.

#### Scenario: Error in a CMake file
- **WHEN** a parenthesis is missing in `cmake/a.cmake`, and `devflow4qt format` runs
- **THEN** `cmake/a.cmake` is unchanged, all other files are formatted, the message of gersemi is shown, the exit status is 1, and the last line names `cmake/a.cmake`

#### Scenario: The message again
- **WHEN** a user pastes the printed command into a shell in the folder of the project
- **THEN** the same message is shown, and no file is changed

### Requirement: Result
Standard output SHALL have the path of every file that was replaced, or that somebody else has given the same content meanwhile, one in each line, as it is reached from the current folder, in the order of the paths in the project; a name with a line break is quoted. Standard error SHALL say for each formatter that was used its version, how many files it has looked at, and how many
of them have changed.

#### Scenario: Reader that has seen enough
- **WHEN** two files are not formatted, and `devflow4qt format | head -n 0` runs
- **THEN** both are formatted, and the last line on standard error says so

#### Scenario: Two of ten
- **WHEN** two of ten C++ files are not formatted, and `devflow4qt format` runs in the folder `src/`
- **THEN** standard output has exactly the paths of these two files, each as it is reached from `src/`, and standard error has the version of clang-format and the numbers 2 and 10

### Requirement: Look first
With `--dry-run` standard output SHALL have only the paths of the files that a real run would replace. The tool SHALL name the files that a real run could not format or replace, and say that it would fail. It SHALL say what only a real run can find out, such as which files a formatter would change that is
not installed yet.

#### Scenario: Preview
- **WHEN** two files are not formatted, and `devflow4qt format --dry-run` runs with the formatters installed
- **THEN** standard output has the lines that a real run would have, no file is changed, and the exit status is 0

#### Scenario: Preview on a new computer
- **WHEN** clang-format is installed and gersemi is not, and `devflow4qt format --dry-run` runs in a project with settings for both
- **THEN** standard output names the C++ files that would change, standard error has the command that would install gersemi and says that only a real run can tell which CMake files change, and the exit status is 0

#### Scenario: Preview of a failure
- **WHEN** a parenthesis is missing in `cmake/a.cmake`, `src/a.cpp` is not formatted, and `devflow4qt format --dry-run` runs
- **THEN** standard output has only `src/a.cpp`, standard error names `cmake/a.cmake` and says that a real run would fail, and the exit status is 0

### Requirement: Commands of Qt in CMake files
gersemi SHALL know the arguments of the CMake commands of Qt for which the tool brings definitions. The `definitions` of a `.gersemirc` SHALL count beside them, and SHALL win for a command that both define. Unless the project has switched this warning of gersemi off, a notice SHALL name at most ten of the
other commands that gersemi does not know, and say that `definitions` in `.gersemirc` can describe them.

#### Scenario: QML module
- **WHEN** a `CMakeLists.txt` has a call of `qt_add_qml_module()` with `URI`, `VERSION` and `QML_FILES` in one line of 150 characters, `.gersemirc` is empty, and `devflow4qt format` runs
- **THEN** each of these keywords begins a line with its values, and no notice names this command

#### Scenario: Function of the project
- **WHEN** a `CMakeLists.txt` calls `my_add_plugin()`, which gersemi does not know, and `devflow4qt format` runs
- **THEN** the arguments of this call are unchanged, the rest of the file is formatted, a notice names `my_add_plugin` and `definitions`, and the exit status is 0

#### Scenario: Definitions of the project
- **WHEN** `.gersemirc` then names a file with the definition of `my_add_plugin()`, and `devflow4qt format` runs again
- **THEN** this call and those of `qt_add_qml_module()` are both formatted by their keywords, and no notice names a command

#### Scenario: Another definition of a command of Qt
- **WHEN** a file that `definitions` names defines `qt_add_qml_module()` with a keyword `EXTRA` that the definition of the tool does not have, and `devflow4qt format` runs
- **THEN** a long call has `EXTRA` at the beginning of a line, and no message says that a command is defined twice

### Requirement: Help of the command
The help of `format` SHALL say which kinds of files count and that QML does not, that files of others which git tracks count too and how the settings of both formatters leave a folder out, that files should not be edited meanwhile, and that `--dry-run` is no check: it ends with 0 also when files would change.
It SHALL show how to format only the files that differ from the last commit.

#### Scenario: Changed files
- **WHEN** a project below the root of its repository has a changed, a staged, a new, a removed and an untouched C++ file, one of them with a space in its name, none of them formatted, and a user pastes the line of the help for changed files
- **THEN** all but the untouched one that are on the disk are formatted, and the exit status is 0
