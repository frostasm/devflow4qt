# Design

How `devflow4qt format` works. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with Python 3.12, clang-format 23.1.8, gersemi 0.30.0 and git 2.43.0.

## Context

`programs.find_programs()` installs a program of the tool and gives its path, `process.ask()` starts a program that changes nothing, `output.keep_output()` (from `run`) keeps standard output for something else than the lines of the tool. `format` needs three things that are not there yet: which files count, a result of the formatters that the tool can compare, and a safe way to replace a file.

## Modules

| Module | Task |
|---|---|
| `formatting.py` | new, the command `format`: its options, the order of the steps, the messages |
| `sources.py` | new: which files a run is about, what is left out and why, which settings file each file has |
| `formatters.py` | new: the types that both formatters share, and `at_once()`, which asks several programs at the same time |
| `clang_format.py`, `gersemi.py` | new: check settings, format, tell what is refused or left out |
| `temporary.py` | the private temporary folder, until now a part of `presets.py` |
| `replacing.py` | new: read a file, say why it cannot be replaced, replace it as a whole |
| `cli.py` | the new command, which hears whether `--` was given, and has no `--jobs`; a mark for a command whose standard output is its result, on which the help of `--dry-run` depends too |
| `programs.py`, `data/programs.json` | clang-format and gersemi, with the version of its parser for YAML |
| `qt_definitions.py` | new: writes the definitions of 6 for gersemi |
| `data/qt_commands.json`, `scripts/qt_commands.py` | new: flags and keywords of CMake commands of Qt, and the script that writes them (adr-0004) |
| `data/gersemi_settings.py` | new: a script that the Python of gersemi runs, and that prints a `.gersemirc` as JSON |
| `process.py` | `ask_bytes()`, and an error of its own for a program that gives no answer in time |

## Decisions

### 1. The order of a run

1. Arguments and the folder of the project. `--` with nothing behind it and no `PATH` before it ends here with 0.
2. Which files (2 below), then the settings file of each one. Everything that ends with 1, 2 or 3 because of a path or of git comes here, before anything is installed.
3. The formatters that are needed.
4. The settings files of this run, each once.
5. Read the files, then format; nothing in the project is written yet. A result that is equal to the file is forgotten at once.
6. For each changed file in the order of their names: why it cannot be replaced, or replace it and print its path.
7. Notices about what was left out, the numbers for each formatter, and the last line when something could not be formatted.

A dry run does the same, but in 6 it only asks why a file cannot be replaced: such a file is named on standard error and not on standard output. It leaves out 4 and 5 for a formatter that is not installed. What it cannot foresee, such as a full disk, it does not mention. When it cannot go on, such as without git, the last line says that a real run would fail, and the status is 0. For something that passes, such as settings that change meanwhile or a program that gives no answer in time, it says that this dry run could not find out what a real run does. `cli.py` does this for every command: only wrong arguments and settings end a dry run with 2, and only output that cannot be kept or written ends it with 1.

Between two files, everywhere, `stop_if_asked()` looks for a signal.

### 2. Which files

- The project and the root of its repository are resolved once. The root is the nearest folder with `.git`, the project itself included, so a submodule can be a project. No git is asked for it.
- A named path: all links in its folder are followed, `.` and `..` too, as the system does it: in `missing/../a.cpp` the folder is not there. The result is compared with the project and the root. Its last part is not followed: a link is left out. Only a link that stands outside of the project and leads to it, such as `"$PWD"` in a folder behind a link, is the project. An empty argument is a wrong one.
- What git names: a file below a folder that is a link now does not count. For this the real path of each folder is compared with its name, once for each folder. Only regular files count: the lists also name links, submodules and removed files (tried).
- A `.git` in a folder between the project and the file means another repository, also as a link that leads to nothing or to a closed place.
- Each of these questions about a folder has its own answer. When one of them cannot be answered, such as for a link to a closed place, the others still count.
- Two questions to git, because only files that it does not track are left out below a folder with a `CMakeCache.txt`:

  ```text
  git --literal-pathspecs ls-files -z --cached -- FOLDER...
  git --literal-pathspecs ls-files -z --others --exclude-standard -- FOLDER...
  ```

  They start in the folder of the project, without the variables of a hook, which `folder.py` knows already, and with `-c core.fsmonitor=false`: otherwise git starts the program that this setting names, also in a dry run (tried by a model). A third one only for a path that is not there: `git --literal-pathspecs ls-tree -z --name-only HEAD -- PATH`, when the index has neither this name nor one below it. It ends with 128 in a repository without a commit, but also for a damaged one. So `git rev-parse --verify --quiet HEAD` follows a failure: with 1 there is no commit yet, and the last commit has no files.
- `shutil.which("git")` comes first, and its absolute path is started: a folder in `PATH` can be one below the current folder, and git starts in another one. Without git, a run that needs a folder ends with 3, and a named path that is not there with 2, because nothing shows that it was removed.
- Names are bytes: `ask()` gets a variant without decoding, and `os.fsdecode()` makes the paths. A set holds them, so each file counts once.
- When git fails, `Output.failure()` shows the command with its message, and the run ends with 1. So does a run in which git warns that it is `unable to access` a file, such as a `.gitignore` or the one of `core.excludesFile`: it then also names what this file would leave out, and ends with 0 (tried). git starts with `LC_ALL=C`, so that nobody has translated the warning. A `.gitignore` that is a link gives this warning too, but git never follows one in the work tree: its files are ignored for nobody, so this is only a notice.

### 3. Settings

`sources.py` looks for the settings files in the folder of a file and above it up to the root, and keeps the answer for each folder. A file without one is left out. The others fall into groups: the settings file and the language, which is C for `.c`, C++ for the other names, and CMake.

- clang-format: `clang-format --style=file:SETTINGS --dump-config --assume-filename=FOLDER/file.cpp`, or `file.c`, with the folder of the settings file. No such file has to be there (tried with 14, 18 and 23). It is `file.h` for a group with nothing but `.h`: a project in C can have settings only for C, and clang-format uses them for its headers (tried). It ends with 1 for a key that it does not know, and tells `DisableFormat: true`, for which the group is left out. The languages are asked apart, because one settings file can have a section for each (tried by a model). A real file would be the wrong one to ask: clang-format takes a header with `@interface` for Objective-C, and settings only for C++ refuse it (tried). Such a header is left out alone, by what clang-format says when it is formatted (D21). So is each file whose language the settings do not have. clang-format has two messages for it: `Unsuitable` at the end for the file of `--style=file:`, and `Configuration file(s) do(es) not support` at the beginning for inherited settings (tried with 14, 18 and 23) and in versions before 14.
- `--style=file:SETTINGS` names the file that `sources.py` has found. Without it, clang-format goes on upwards when the nearest file has no section for the language, also out of the repository: a header with `@interface` then got the style of a home folder (tried with 14 and 23). `InheritParentConfig` works all the same (tried with both). Versions before 14 do not know this form and look for the settings themselves.
- Right after 2 of the order, `sources.py` reads every place where a settings file can stand for the files of the run, and `.clang-format-ignore` too: in their folders and in all above them, because `InheritParentConfig` looks there. When all files are formatted, it does so once more, in a dry run too. Any difference ends the run with 1, and nothing in the project has changed: somebody has edited, added or removed one, or has switched to another branch, and some files would have the old form. The files that `definitions` names are not compared.
- gersemi, in this order:
  1. `gersemi_settings.py` reads the file once with `yaml.safe_load()` and prints JSON. It refuses what is no mapping, `definitions` or `extensions` that are no lists of strings, and `definitions` that are not there. When `extensions` is not empty, the group is left out.
  2. The tool writes this JSON into the temporary folder of 5, with absolute paths in `definitions`, counted from the folder in which the name `.gersemirc` stands. gersemi gets only this file from now on. So it never sees an extension, not even when somebody changes `.gersemirc` meanwhile, and it does not matter where a link leads.
  3. `gersemi --config JSON -` with an empty input and the definitions of 6: it refuses wrong values, and names keys that it does not know, still with status 0 (tried). So every line of its errors means status 2, except those about definitions that conflict (6).
  4. With `disable_formatting: true` the group is left out.

  The command above a message of gersemi is `gersemi --check` with the first file of the group, which finds `.gersemirc` itself. Above a message of our reader it is the reader: gersemi would say something else, and could load an extension.

Rejected: a search for words in `.gersemirc`. YAML has too many ways to write the same. Rejected: `--warnings-as-errors`, which also counts the warnings that the requirements allow.

### 4. clang-format

`clang-format --style=file:SETTINGS -- FILE` for each file at its own place, without `-i`. Its standard output is the result, as bytes. So its ignore file with absolute paths and what a settings file inherits are exactly those of the project, and it keeps foreign bytes and line ends (tried). Only a file with both kinds of line ends gets one of them, from clang-format as from gersemi (tried). The path is absolute: clang-format takes `@a.cpp` for a file with arguments, also behind `--` (tried).

The tool has read the file before clang-format does, and 7 notices every change since then, but not that another file has stood there for a moment. So a new result counts only when clang-format makes the same of the bytes that the tool has read: with the same style and `--assume-filename=FILE`, from a temporary file at its standard input. Another answer means that the file has changed meanwhile. 14, 18 and 23 give the same for a path and for the input (tried), also without a line end, with `\0` and with a byte order mark.

- Nothing for a file that is not empty: it is left out. The usual reason is `.clang-format-ignore`, which the notice names as such, because a file with only spaces and no line end gives nothing too (tried). This works in 18 as well, which has no `--list-ignored`. An editor can empty a file before it writes: when the file has changed since it was read, it is refused.
- A status other than 0, or no answer in 60 seconds: the file is refused. The message is there already, and `Output.failure()` shows it below the command, which changes nothing and can be pasted. When clang-format cannot be started, the run ends with 1 before anything in the project changes.
- As many at the same time as the tool has processors, at most eight, in a `ThreadPoolExecutor`. 400 files of 3.6 kB take 8.4 s one after the other and 3.1 s with four (tried on a busy computer). A thread only calls `ask()` or `ask_bytes()` without a lock and returns a value: `write()` and a keeper work only in the main thread (tried by a model). After a signal each thread kills its own program, and the main thread waits for all of them.

Rejected: a copy of the sources and their settings, formatted with `-i` in one process. It was faster, but absolute patterns and inherited settings do not work in a copy, and a run that fails can leave a damaged one. Rejected: only the content at standard input with `--assume-filename`. Then 18 does not look at `.clang-format-ignore` (tried).

### 5. gersemi

It starts in 0.1 to 0.2 s, and its standard output turns line ends of Windows into those of Linux, but not `-i` (tried). So it formats copies with `-i`, all files of a group in one process.

- The copies stand in a private temporary folder, flat, with the names `0001`, `0002` and so on. They are written from what the tool has read. gersemi starts in this folder and gets only these names, so also thousands of them fit into a command. The result does not depend on the name (tried). Nothing takes such a file for a source, not even when `TMPDIR` is in the project and a killed run has left it, so the file with the definitions of 6 has no suffix either. gersemi looks at ignore files only when it is asked to.
- `--config` gets the JSON of 3 with one more file in `definitions`, that of 6. So there is one place for all settings, and keys of another version pass through.
- A result counts only from a run that ended with 0. When a run of several files fails, all copies are written anew, and each file gets a process of its own, as many at the same time as in 4: gersemi writes into the file, and a failed write can leave a shorter file that is still valid. A file whose own run fails is refused. When a copy cannot be written, the run ends with 1 before anything in
  the project changes, and the message names the temporary folder. The same holds when gersemi has failed and the copy is another one than before: it changes no file that it does not accept, so there was no room for its result.
- An empty result of a file that was not empty is not taken over: the file is left out.
- For a refused file the message is that of its own run, with the path of the file in place of the copy. The command above it is `gersemi --check` for the file itself, without `--config`: it finds `.gersemirc` and gives the same message, also after the temporary folder is gone. A test pastes it. The same command stands above the message of a gersemi that does not work at the settings, because those of 3 are gone then.
- Commands that gersemi does not know: `unknown command 'NAME'` in its warnings, which become one notice. When another version says it in other words, the notice is missing, and nothing else.
- `XDG_CACHE_HOME` leads to the temporary folder, because gersemi makes its folder there also with `--no-cache` (seen). A printed command does not name this variable. The variables of the caller for Python, such as `PYTHONVERBOSE`, are taken away: they would change what gersemi says.

### 6. Definitions of Qt

`data/qt_commands.json` has for each command its flags, its keywords with one value and those with several. `scripts/qt_commands.py` writes it from installed Qts, as adr-0004 wants it: it lets CMake include the files of Qt with a `cmake_parse_arguments()` of its own that prints what it gets, and calls each command. When a command gives its arguments to an internal function, the script knows the name of this function, and asks it too. The file says from which versions of Qt it comes, and
a test with a real Qt runs the script again.

The commands are those of the "CMake Command Reference" of Qt 6.8 and 6.10 and `qt_add_shaders`. A command without keywords is there too: otherwise gersemi would call a command of Qt unknown, as a trial with a real project showed. Commands only for Android and iOS and those that only a deployment script calls are not. The names with `qt6_` are added by the code.

For each group the tool writes one file of functions into the temporary folder. gersemi picks one of two definitions by the path of the file (tried). So the question of 3.3 has both: for each command that gersemi calls "conflicting", ours is left out of this group.

### 7. Replacing a file

`replacing.py` reads a file once, before a formatter sees it: what `fstat()` says, then its content. It opens it without following a link and without waiting, as a pipe with this name would do, and refuses what is no regular file, and a file whose folder is behind a link now: it was chosen before an installation that can take a while, and a switch of the branch can put a link in the place of a folder. Two functions use this, and the second one asks the first:

- **why not**, for both kinds of run: a file that has changed or gone since it was read, by its status and by its content; no write bit or no right to write, also as `root`; a second name; a folder in which the user may not write; an owner or a group that the user cannot give to a new file.
- **replace**: write a new file completely in the same folder, `.devflow4qt-XXXXXXXX`, first readable only for the user. Give it the owner and the group, then the extended attributes of the old one, which hold the access lists. They are read only now, so there is a look before they are given: those of another file could open the content to somebody. What is equal is not set, what only the new one has is removed, and a file system without them has none. On macOS Python does not know these attributes, so they get lost there. The mode comes last, and the new file is closed without an error. Then ask for the old file again without following a link, and call `os.replace()` when device, inode, size, and the times of the last change of content and of status are still the same, to the nanosecond. The last one changes with a write, also one that is taken back, and with every change of rights, access lists and names. Two writes can have the same time, and a program that has the file in its memory can change it without a new one, so the content is compared too, between two such looks. If the old file has the new content meanwhile, there is nothing to do. Otherwise it stays, and the message says so. On every way out but the last one the new file is removed, unless its folder has got another name meanwhile.

A signal is only noted, as everywhere, so this always ends. After the last look an editor can still save: this gap stays (D06), but it is as short as it can be. There is no `fsync()`: the promise is about a tool that is killed, not about a power failure.

Rejected: descriptors of the folder for each step, a lock for the project and a copy to go back to. Nobody but the user changes the folders of the project meanwhile, and a file of another folder has another inode. Rejected: a list of attributes that a source must not have. What the user cannot give to the new file is a reason why it cannot be replaced.

### 8. Output

`cli.py` calls `keep_output()` before the first line of `format`, in a dry run too, and never lets a line of the tool go to standard output when standard error is broken. Then the lines of the tool and the output of an installation lead to standard error, and `Output.result()` writes the paths to the kept standard output. The path of a file is there also when somebody else has given it the same new content meanwhile, such as a second run: it has changed since this run began. The paths are counted from the current folder with `os.path.relpath()`. When the reader of these paths is gone, as with `format | grep -q .` in a script, the run goes on without them: otherwise only the first file would be formatted, and nobody would hear of it. Other output still stops the tool then. `EIO` means a terminal that is gone only for a device; for a file it is an error of the disk, and the run ends with 1. A name that cannot be printed, such as one with a line break or with bytes that are not UTF-8, is quoted as `shown()` does it.

`tests/rules.py` is about builds. `format` gets a sequence of its own, `tests/format_rules.py`, which shares the checks of output, secrets and an unchanged project: the preview changes nothing and names what the real run then changes, only files that count change, the second run writes nothing, a printed command changes nothing.

### 9. Programs

- `programs.json` names the versions of clang-format, gersemi and PyYAML. The folder of gersemi is named by a digest of all requirements, as for a lock with markers: it holds the version of Python too, for which gersemi is compiled, and that of the parser. From `uv.lock` the lines of gersemi and of PyYAML count.
- gersemi starts with the Python of the tool: `python -P -m gersemi --no-cache` with `PYTHONPATH` only for this process. Without `-P` a `yaml.py` in the current folder would run (tried).
- The folder `programs/` in the folder of data, which only the tool uses, gets a `.gitignore` with `*`, unless one is there. Some CIs keep only what is in the project, so this folder can be there, and the modules of the installed CMake would be files that git would add. `sources.py` leaves this folder out besides, also when git lists it: pasted lines and a cache of an older version have no `.gitignore`.
- A dry run without uv cannot know the versions in a `uv.lock`. The programs that it names then have no version, and `VERSION` stands for it in their path. So no command asks them, and none prints their installation.
- `_installed_version()` compares names as Python packages do: the folder of clang-format is spelled `clang_format-23.1.8.dist-info`.
- Of clang-format only `--dump-config` and a file are used, so an old version that a project has fixed works too, without an ignore file before 18. gersemi before 0.28.0 needs more packages than PyYAML: such a version of the project ends with 2 (D20). A lock without PyYAML gets that of the tool. A test runs with the oldest version of both that has a wheel for Python 3.12.
