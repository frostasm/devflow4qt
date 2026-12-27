# Design

How `devflow4qt run` works. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with Python 3.12 and CMake 3.21.4, 3.28.3 and 4.4.5.

## Context

`build.make()` configures and builds behind a lock, and a command adds its own steps with `Steps`, as `test` does. `run` needs two things that are not there yet: a program from the answer of CMake before the build, and a way to become this program.

## Modules

| Module | Task |
|---|---|
| `running.py` | new, the command `run`: its options, its steps, which program is meant, the messages about names |
| `cmake.py` | `Model` also has the programs of the build |
| `build.py` | a step that says what is built |
| `process.py` | `become()`: the process of the tool becomes a program |
| `output.py` | standard output that leads to standard error until the program starts |
| `suggest.py`, `cli.py` | what stands after `--`, in the arguments and in offered commands |

## Decisions

### 1. The programs

`Model.programs` holds each target of the kind `EXECUTABLE` with its name, the path of its file and whether it has a rule for the installation. The path is the first of `artifacts`, counted from the build folder. Imported programs and aliases are not among the targets of the reply (tried), and neither are programs that CMake makes for itself: these have
`isGeneratorProvided`, and are left out.

`Steps` gets a method `targets(model)`, which `make()` calls after configuring and before it makes the command that builds, also in a dry run. It returns what is built, nothing for the default target. `run` chooses the program there and returns `("all", NAME)`:

```text
cmake --build build/dev --target all app
```

`all` is the default target in Ninja and in the makefiles, and both are built in one go (tried). When the program is not there, the method raises the refusal with 2, so nothing is built. Without a model, which only a dry run can have, or with a `-D` there, the name of the user counts without a look, and without a name the default target is
all that is known.

Rejected: a second command that only builds the program. It would do nothing in most runs, and the user would read three commands.

### 2. Which program

One name: the target with this name. No name: the only program. Else the message, with at most ten names:

| Case | Names |
|---|---|
| no name, several programs | those with a rule for the installation first, each group in the order of the alphabet |
| wrong name | similar ones, as `test` finds them; without a similar one as above |

The offered command has the first of these names and the arguments of the program. `_similar()` and `_some()` of `testing.py` move to a place for both commands.

### 3. Standard output

At the start of a real run, `running.py` leads standard output to standard error, for the tool and for every program that it starts: `dup()` keeps the own one, `dup2(2, 1)` takes its place. So CMake, Ninja, a build step and the installation of the programs need no change, and `Output.short`, which asks whether standard output is a terminal, asks the
right stream. Before the program starts, the own one gets its place back. When no program starts, nothing was written to it.

A dry run changes nothing here: its lines go to standard output, as for every command.

### 4. The process becomes the program

`become(command, output)` in `process.py` is called from `after_building()`, so still behind the lock. It does this, in this order (tried with a small copy, in a terminal, a pipe, under `nohup` and with signals at each place):

1. Print the command, and write out what the streams still hold: it would be lost.
2. Block `SIGINT`, `SIGTERM` and `SIGHUP`. When one has come before, raise `Stopped` as everywhere.
3. Give these signals their default, unless the caller ignores them, as `nohup` does with `SIGHUP`. `SIGPIPE` and `SIGXFSZ`, which Python ignores, get theirs too, and `SIGCHLD` what the caller had.
4. Give standard output its place back, and take the block away. A signal that has come since 2 ends the process now, before the program starts.
5. `os.execve()` with the path as it is printed, the arguments, and the variables that the tool has got.

- The lock and all pipes of the tool close by themselves, because Python opens them so. Files that the shell has opened for the program stay open, as in `app <(sort a.txt)`.
- The variables come from `/proc/self/environ`, because Python sets `LC_CTYPE` itself where there is no locale (tried), and the program would get it. Without this file they are those of `os.environ`.
- When the system refuses the file, `become()` raises a `ToolError` with the file and the reason, and the run ends with 1.

Rejected: a child that the tool waits for. It would have to pass on signals, the terminal and stops with Ctrl-Z, and to turn a crash into a status. Nothing is gained but the duration.

### 5. The printed command

`Command.text()` is a line for the folder of the project. The program runs in the folder of the caller, so when this is another one, the line changes into it, in brackets, and has the path from the root: `(cd docs && /home/user/demo/build/dev/app notes.txt)`. In the folder of the project it is short, as in the other commands: `build/dev/app notes.txt`. The path always has a `/`, and the program is started
with exactly the words of the line. Before it stands the last line of `build`, with the folder, the build type and the Qt.

### 6. Arguments

`cli.py` divides the arguments at the first `--` already, for the names of `test`. What stands behind it goes to a place that the command names: the names for `test`, the arguments of the program for `run`. Before it, `run` takes one word. Another word, or an unknown option that resembles none of the tool, ends with 2 and the hint that arguments of the program stand after `--`.

`suggest.Arguments` gets `behind`, the words after `--`. A line that removes a build folder ends with `build` in the place of `run`, without the name and these words.

### 7. A dry run

It takes the same way. The program is known when the folder keeps its settings, CMake has left its reply there, and the run has no `-D`. Then its line follows the two of `build`. Otherwise a notice says that only a real run can find out which program starts, also when the last configuring has no such program: the project can have changed.

## Tests

- Programs are scripts where a compiler adds nothing: a target needs a real one, so the projects have a small `main.c`, compiled once for a module of tests. A program tells its arguments, variables, folder, open files and streams.
- Signals and the terminal with `pty`, as in the tests of `process.py`.
- A table of PICT with all options, made before the review of the code. The rules for the last line do not hold for a program that has started; there the rules are its arguments, its folder, its status and an empty standard output before it.
- In the CI the program of a sample project is started, with a real Qt also one with a window (`QT_QPA_PLATFORM=offscreen` of the caller).
- `become()` changes signals and ends in another program: a mutation tester looks at it at once.

## Risks

- **A generator without `all`.** Those of Visual Studio and Xcode call it otherwise. They have several configurations, which `build` refuses.
- **A program that needs a variable to find its plugins or QML modules.** It fails as it does when it is started by hand. The help says that the variables of a preset are not for it.
- **Another system.** On Windows no process can become another one. The tool was not tested there; the design of `run` has to change for it.
