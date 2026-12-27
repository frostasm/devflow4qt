# Design

How `devflow4qt run` works. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with Python 3.12 and CMake 3.21.4, 3.28.3 and 4.4.5.

## Context

`build.make()` configures and builds behind a lock, and a command adds its own steps with `Steps`, as `test` does. `run` needs two things that are not there yet: a program from the answer of CMake before the build, and a way to become this program.

## Modules

| Module | Task |
|---|---|
| `running.py` | new, the command `run`: its options, its steps, which program is meant, the messages about names |
| `cmake.py`, `cmake_commands.py` | `Model` also has the programs of the build, and the command that builds can name targets |
| `build.py` | a step that says what is built |
| `process.py` | `become()`: the process of the tool becomes a program |
| `output.py` | standard output that is kept for the program |
| `suggest.py`, `cli.py` | what stands after `--`, in the arguments and in offered commands |

## Decisions

### 1. The programs

`Model.programs` holds each target of the kind `EXECUTABLE` with its name, the path of its file and whether it has a rule for the installation. The path is the first of `artifacts`, counted from the build folder. A target without a file is left out: the reply need not have one. They are read in the same pass as the flags, and imported
programs and aliases are not among the targets of the reply (tried).

`Steps` gets a method `targets(chosen, model)`. `make()` calls it when the configured folder is accepted, and before it makes the command that builds, also in a dry run with a folder. It returns the targets to build, none for the default target, as in `build` and `test`. `run` chooses the program there and returns `("all", NAME)`. They
stand before the options for Ninja:

```text
cmake --build build/dev --target all app -- --quiet
```

`all` is the default target in Ninja and in the makefiles, and both are built in one go (tried). When a real run finds no such program, the method raises the refusal with 2, so nothing is built.

Rejected: a second command that only builds the program. It would do nothing in most runs, and the user would read three commands.

### 2. Which program

One name: the target with this name. No name: the only program. Else the message, with at most ten names:

| Case | Names |
|---|---|
| no name, several programs | those with a rule for the installation first, each group in the order of the alphabet |
| wrong name | similar ones, as `test` finds them; without a similar one as above |
| no program at all | none; the message says that an option of the project can switch programs on |

The name of a target can begin with a dash, and CMake would take `--target all --clean-first` for an option. Such a program is refused; in a dry run it counts as not known.

The file of a program can be outside of the build folder, where several builds write the same one. CMake can take a file of another build for its own, and `run` would start the Release program and call it Debug. Tried with CMake 4.4.5: so it is with Makefiles, with the linker gold, and with `CMAKE_LINK_DEPENDS_USE_LINKER=OFF`; with GNU ld and Ninja it links again, but not before CMake 3.31. The tool cannot tell these cases apart for certain, so a notice says it whenever the file is outside.

The offered command has the first of these names and the arguments of the program; without a program there is none. `_similar()` and `_some()` of `testing.py` move to a place for both commands. A detail says which program it is and why: the name of the user, or the only one of the project.

### 3. Standard output

In a real run, standard output is kept for the program before the tool prints its first line, a notice about the project among them: `dup()` keeps the own one, `dup2(2, 1)` takes its place. So CMake, Ninja, a build step and the installation of the programs need no change.

- The tool never gives it back to itself. When standard error cannot be written, `write()` of other commands tells it on standard output. Not with `run`, from its first line on: a mistake in the arguments ends the tool before standard output is kept, and nothing of the tool may get into the data of the user. Only `become()` gives it back, and takes it away again when the system refuses the program.
- `Output` knows that its command starts a program. `Output.short` then asks whether standard error is a terminal, in a real run and in a dry run, so both have the same commands.
- When no more files can be open, the run ends with 1 as for a pipe.

A dry run keeps nothing: its lines go to standard output, as for every command.

### 4. The process becomes the program

`become(args, line, output)` in `process.py` is called from `after_building()`, so still behind the lock. It does this, in this order (tried with a small copy, in a terminal, a pipe, under `nohup` and with signals at each place):

1. Prepare all that can fail in Python: the bytes of the arguments and the variables. Write out what the streams still hold, which would be lost, and then print the line, so that it is the last one.
2. Give standard output its place back.
3. Keep the mask of the signals, and block `SIGINT`, `SIGTERM` and `SIGHUP`. Give these signals their default, unless the caller ignores them, as `nohup` does with `SIGHUP`. `SIGPIPE` and `SIGXFSZ`, which Python ignores, get theirs too, and `SIGCHLD` what the caller had: `stop_by_signals()` keeps it. When one of the first three has come before, raise `Stopped` as everywhere.
4. Set the kept mask again, exactly as the caller had it. A signal that has come since 3 ends the process now, before the program starts.
5. `os.execve()` with the path as it is printed, the arguments, and the variables that the tool has got.

However it ends without the program, by a refusal, by `Stopped` or by another failure, it first puts back what it has changed: the handlers of the tool, the signals that Python ignores, the mask and the way of standard output. Only then something is printed, or a reader that has gone would end the tool by `SIGPIPE`.

- It needs that the tool has one thread: another one could take a signal after the look in 3. The tool starts none.
- The lock and all pipes of the tool close by themselves, because Python opens them so. Files that the shell has opened for the program stay open, as in `app <(sort a.txt)`.
- The variables come from `/proc/self/environ`, because Python sets `LC_CTYPE` itself where there is no locale (tried), and the program would get it. An entry without a name or without `=` is left out, because `execve()` refuses it, and of two with the same name the first counts, as in Python. Without this file they are
  those of `os.environ`.
- A standard stream that the caller has closed leads to `/dev/null` in the program too, as in the tool. Without the tool it would be closed, and the first file that the program opens would get its number.
- When the system refuses the file, a `ToolError` names it and the reason, as for every program that cannot be started, and the run ends with 1.

Rejected: a child that the tool waits for. It would have to pass on signals, the terminal and stops with Ctrl-Z, and to turn a crash into a status. Nothing is gained but the duration.

### 5. The printed command

Before it stands the last line of `build`, with the folder, the build type and the Qt.

- In the folder of the project the line is short, as in the other commands: `build/dev/app notes.txt`. It begins with `./` when the shell would take the path for something else: without a `/` for a command, with a `=` for a variable (tried by a model).
- In another folder it changes into this one, in brackets, and both paths begin at the root: `(cd /home/user/demo/docs && /home/user/demo/build/dev/app notes.txt)`. A short `cd docs` would follow `CDPATH`.
- The current folder is read once, before configuring: a build step can remove it.

### 6. Arguments

`cli.py` divides the arguments at the first `--` already, for the names of `test`. What stands behind it goes to a place that the command names: the names for `test`, the arguments of the program for `run`. Before it, `run` takes one word. Another word or an unknown option ends with 2 and the hint that arguments of the program stand after
`--`. A similar option of the tool is named besides, not instead: `--help-all` is an option of many Qt programs and resembles `--help`.

The command that a mistake before `--` gets is the run of the user with these words behind `--`, each at its place in the command line, also one that comes twice or is the value of an option. It keeps `--dry-run`: whoever has asked for a dry run must not start a program by pasting it. All other offered commands leave it out as before.

`argparse` takes `-host` for `-h` and prints the help. For every command only `-h` alone is this option.

`suggest.Arguments` gets `behind`, the words after `--`. A line that removes a build folder ends with `build` in the place of `run`, without the name and these words.

### 7. A dry run

It takes the same way. The program is known when the folder keeps its settings, CMake has left its reply there, the run has no `-D`, and the reply has the program. Then the commands are those of a real run, that of the program among them.

Otherwise the command that builds is that of `build`, and a notice says what only a real run can find out: which program starts, and the `--target` with its name. A name that no reply confirms never gets into a command: with `run --dry-run install` the printed line would install the project. An unknown name is no error, because the project can
have changed since.

Before CMake is installed, a dry run with a preset of the project does not know the folder and takes a way of its own, `_foretell_preset()`. There `foretell()` gives the same notice.

### 8. The help

`run --help` says below the statuses of the tool that after the start of the program the status is its own.

## Tests

- **A process of its own.** Most tests call `main()` inside of pytest, and `execve()` would replace pytest. A fixture runs the tool as a process of its own and returns the same `Result`; standard input and further open files can be chosen. Refusals and dry runs still run inside.
- **Programs.** A target needs a real program. One in C tells its arguments, variables, folder, open files, streams, and which signals are ignored or blocked; a script would not do, because Python changes `LC_CTYPE` and `SIGPIPE` itself. It is compiled once for a session. The scenarios with changed sources compile their own.
- **Signals and the terminal** with `pty`, as in the tests of `process.py`.
- **All options together** with a table of PICT, made before the review of the code. The general rules of `tests/rules.py` hold for the commands of the build. For the program they are its arguments, its folder, its status, and that standard output has nothing of the tool.
- **CI:** the program of a sample project is started, with a real Qt also one with a window (`QT_QPA_PLATFORM=offscreen` of the caller).
- **Coverage** ends with the process, so the tests need the patch of `coverage` for `execve()`.
- `become()` changes signals and ends in another program: a mutation tester looks at it at once.
- `scripts/check_scenarios.py --change` has to know requirements that a change replaces: this one changes "Details of a run" of `cli`.

## Risks

- **A generator without `all`.** Those of Visual Studio and Xcode call it otherwise. They have several configurations, which `build` refuses.
- **A program that needs a variable to find its plugins or QML modules.** It fails as it does when it is started by hand. The help says that the variables of a preset are not for it.
- **CMake that runs again during the build.** It could give the program another path. `run` has configured just before, so this needs a file that changes in between; the run then ends with 1 and names the old path, or starts the old file.
- **Another system.** On Windows no process can become another one. The tool was not tested there; the design of `run` has to change for it.
