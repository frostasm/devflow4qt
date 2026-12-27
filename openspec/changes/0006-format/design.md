# Design

How `devflow4qt format` works. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with Python 3.12, clang-format 23.1.8, gersemi 0.30.0 and git 2.43.0.

## Context

`programs.find_programs()` installs a program of the tool and gives its path, `process.ask()` starts a program that changes nothing, and `Output` prints commands, notices and the last line. `format` needs three things that are not there yet: which files count, a result of the formatters that the tool can compare, and a safe way to replace a file.

## Modules

| Module | Task |
|---|---|
| `formatting.py` | new, the command `format`: its options, the order of the steps, the messages |
| `sources.py` | new: which files a run is about, what is left out and why, which settings file each file has |
| `formatters.py` | new: a mirror of files and settings, clang-format and gersemi in it, the files that they refuse |
| `replacing.py` | new: read a file with what identifies it, and replace it as a whole |
| `programs.py`, `data/programs.json` | clang-format and gersemi, whose version needs that of its parser for YAML beside it |
| `data/qt_commands.json` | new: flags and keywords of CMake commands of Qt (adr-0004) |
| `data/gersemi_settings.py` | new: a script that the Python of gersemi runs, and that prints a `.gersemirc` as JSON |
| `process.py` | `ask()` can return bytes |
| `output.py` | a command with a result of its own on standard output |

## Decisions

### 1. The order of a run

1. Arguments and the folder of the project.
2. Which files (2 below), then the settings file of each one. Everything that ends with 2 or 3 because of a path or of git comes here, before anything is installed.
3. The formatters that are needed.
4. The settings files of this run, each once.
5. Format in a mirror, compare.
6. Replace the changed files in the order of their names; print each path as soon as its file is replaced.
7. Notices about what was left out, the numbers for each formatter, and the last line when something could not be formatted.

A dry run does the same without 6, and prints the paths only. It leaves out 4 and 5 for a formatter that is not installed.

### 2. Which files

- A named path is resolved with all links in its folder, but not in its last part. Then it is in the project, or in its repository, or outside. The root of the repository is the nearest folder above the project with `.git`; no git is asked for it, so the answer does not depend on git. A `.git` between the project and the file means another repository.
- git is asked only for folders, and for a path that is not there. `git ls-files -z --cached --deduplicate` and `git ls-files -z --others --exclude-standard`, both with `--literal-pathspecs`, start in the folder of the project without the variables of a hook, which `folder.py` knows already. Two questions, because only files that git does not track are left out below a
  folder with a `CMakeCache.txt`. For a path that is not there: `git ls-files -z` and `git ls-tree -z HEAD`.
- Names are bytes: `ask()` gets a variant without decoding, and `os.fsdecode()` makes the paths. Only regular files count: the lists also name links, submodules and removed files (tried).
- When git fails, `Output.failure()` shows the command with its message, and the run ends with 1.

### 3. Settings

`sources.py` looks for the settings files in the folder of a file and above it up to the root, and keeps the answer for each folder. The files of a run fall into groups: formatter and settings file. A file without one is left out.

- clang-format: `clang-format --dump-config --assume-filename=FOLDER/x.cpp` ends with 1 for a key that it does not know (tried). When the settings are only for C, this name fails and `x.c` does not, so a second question follows a first one that failed. `DisableFormat: true` in the answer means that the whole group is left out.
- gersemi: `gersemi_settings.py` reads the file with the YAML of gersemi and prints JSON. So the tool knows `definitions`, `extensions` and `disable_formatting` before gersemi starts, and gersemi never sees `extensions`. Then gersemi gets an empty input with these settings: it names keys that it does not know, wrong values and double definitions, all without a file of the project (tried).

Rejected: a search for words in `.gersemirc`. YAML has too many ways to write the same.

### 4. The mirror

The formatters work on copies: a temporary folder in which every file of the run and every settings file on its way up to `/` stands at its own absolute path. The formatters write there with `-i`. Then the tool compares each copy with what it has read.

- One process for many files: 500 CMake files take 0.3 s, 2000 C++ files 3.5 s on slow processors (tried). With standard output each file needs a process of its own, 0.1 s and more for gersemi.
- Line ends stay: gersemi keeps those of Windows in a file, but not on standard output (tried).
- A file for which formatting is switched off is simply unchanged, where standard output would be empty (tried).
- clang-format finds `.clang-format`, `_clang-format` and `.clang-format-ignore` as it would in the project, also what it inherits. An empty `.clang-format-ignore` at the top of the mirror keeps one of `/tmp` out.
- gersemi gets its settings with `--config`: the JSON of 3 without `definitions` and `extensions`, because it checks these paths even when others are given (tried). `--definitions` has those of the project, with their paths resolved from the folder of `.gersemirc`, and those of the tool.
- When clang-format or gersemi fails, the group is divided into halves until the refused files are known: both can be asked again for files that are formatted already. For one file among 500 these are about 18 short runs. The messages name the mirror, so they are not shown: clang-format or gersemi is started again with the refused files at their own place, with `--dry-run` or `--check`, and this
  command is printed.
- What `.clang-format-ignore` leaves out tells `clang-format --list-ignored`. 18.1.3 does not have it: the notice then says that this version cannot tell it.
- An empty copy of a file that was not empty is not taken over; the file counts as left out.

Rejected: writing in the project with a copy to go back to. After `kill -9` nobody would go back. Rejected: standard output, for the first three points.

The command lines of clang-format can be longer than the system allows: the files go in parts of at most 100,000 bytes of names. Nothing runs at the same time but the workers of gersemi: a project with 5000 files needs some seconds, and this only for all of them.

### 5. Definitions of Qt

`data/qt_commands.json` has for each command its flags, its keywords with one value and those with several. The first list: `qt_add_executable`, `qt_add_library`, `qt_add_plugin`, `qt_add_qml_module`, `qt_add_resources`, `qt_add_translations`, `qt_add_dbus_interfaces`, `qt_add_ui`, `qt_generate_deploy_app_script`, `qt_generate_deploy_qml_app_script`,
`qt_standard_project_setup`, `qt_policy`, and the same with `qt6_`. A test compares it with the documentation in the source: the keywords come from `cmake_parse_arguments()` in the CMake files of an installed Qt, for those tests that have one.

The tool writes one file with a function for each command into the temporary folder. gersemi picks one of two definitions by the path of the file, not by the order of the arguments (tried). So the question of 3 is asked with both; for each command that gersemi names as defined twice, the tool leaves its own out.

### 6. Replacing a file

`replacing.py` reads a file once, before the mirror is made: its content, and device, inode, mode, owner, group and number of names from the open file. To replace it:

1. Open it again without following a link, and compare content and the rest. Something else: "it has changed meanwhile".
2. Refuse when the user may not write it, or when it has a second name.
3. Write a new file in the same folder, `.devflow4qt-XXXXXXXX`, with owner, group, extended attributes (which hold the access lists) and mode of the old one. When the system refuses one of them, the reason is named and the new file removed.
4. `os.replace()`.

A signal is only noted, as everywhere, and looked at between two files, so 1 to 4 always end. Between 1 and 4 an editor can still save: this gap stays (D06). There is no `fsync()`: a file is safe when the tool is killed, but not when the power fails, as with an editor that does the same.

### 7. Output

`Output` learns that a command has a result of its own: then `command()` prints to standard error in a dry run too, and `result()` prints a path to standard output. `Output.failure()` stays. The paths are counted from the current folder with `os.path.relpath()`, so they can begin with `../`. A name with a control character is quoted by `shlex.quote()` after an escape of this character,
as `shown()` does it in messages.

`tests/rules.py` says that a dry run has only commands on standard output: this rule gets its counterpart for a command with a result.

### 8. Programs

- `programs.json` gets `clang-format`, `gersemi` and `pyyaml`. The requirements of gersemi are both packages; from `uv.lock` the lines of both count.
- gersemi has a part that is compiled for one minor version of Python, so its folder is `gersemi-0.30.0-py3.12`. It starts with the Python of the tool: `python -P -m gersemi` with `PYTHONPATH` only for this process. Without `-P` a `yaml.py` in the current folder would run (tried). The current folder is the mirror anyway.
- gersemi gets `--no-cache`: its cache says "clean" for a file with an old time (tried).
- `_installed_version()` compares names as Python packages do: the folder of clang-format is spelled `clang_format-23.1.8.dist-info`.

## Risks

- A version of the project that is much older than ours can lack an option. The options used are `-i`, `--dry-run`, `--dump-config` and `--assume-filename` of clang-format, which are old (`--dry-run` is the newest; not tried below 18), and `-i`, `--check`, `--config`, `--definitions` and `--no-cache` of gersemi. A test runs with the oldest version that has a wheel for Python 3.12.
- `/tmp` in memory: the mirror needs as much as the source files of the project, and is removed at the end, also after a signal.
