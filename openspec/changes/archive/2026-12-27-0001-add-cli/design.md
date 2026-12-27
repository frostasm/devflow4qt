# Design

What every command shares: the command line, finding the project, the programs of the tool, starting and stopping them, and the output. The command
`build` is the first user of it and has a design of its own in `0003-build`. What is marked "tried" was tried on Ubuntu 24.04 with uv 0.11.16, CMake 4.4.5 and Ninja 1.13.0.

## Context

- Only the standard library of Python 3.12 (adr-0001). Four exit statuses (adr-0002). Versions are data in JSON (adr-0004). uv installs the programs into the
  folder of data (adr-0006).
- The goal decides what the requirements leave open: nothing of the user is lost, never a wrong success, a project works as it is, one simple way.

## Modules

| Module in `src/devflow4qt/` | What it does | What it knows nothing about |
|---|---|---|
| `cli.py` | the arguments, the help, the choice of the command, the last line and the exit status | CMake, Qt |
| `output.py` | notices, details, printed commands, `ToolError` | commands |
| `project.py` | the folder of the project | uv, CMake |
| `programs.py` | path and version of each program, what `pyproject.toml` and `uv.lock` say about it, and its installation with uv | what the program is for |
| `process.py` | a command as data, its text for a shell, its start, its end | what the command does |
| `keeper.py` | a small program of its own that holds a started program and everything below it | everything else; it cannot even import the package |
| `data/programs.json` | the versions of the programs | |

`build.py` and the modules of `0003-build` stand on top. No module imports `cli.py`. Only `output.py` writes to the standard streams, besides
argparse with its help and the keeper, which can import nothing of the package.

## Decisions

### 1. An error is an exception with a status

`ToolError(message, status)` ends a command. `cli.main()` catches it, writes `devflow4qt: <message>` as the last line and returns the status. The message says what is
wrong and what helps. An unexpected exception keeps its traceback: that is a fault of the tool, and nobody should mistake it for one of the project.

- Notices are `devflow4qt: notice: …`, details `devflow4qt: detail: …`. Printed commands carry no mark, so that a whole line can be pasted.
- Python writes a line of standard error at once. Before a program starts, both streams are flushed, so in a pipe a command stands before the output of its program.
- When the output cannot be written for another reason, such as a full disk, the status is 1 and never the 120 of Python. A standard stream that the caller has closed leads to `/dev/null` from the start, so that no other file gets its number.
- When nobody reads the output any more, as in `devflow4qt build 2>&1 | head -1` or after the terminal was closed, writing fails with `BrokenPipeError` or `EIO`. The tool then stops as after a signal, without a message, and leads both streams to
  `/dev/null`, so that Python does not complain when it ends. It does not watch for a reader that has gone while the tool writes nothing.
- When a reader is there but takes nothing, a write waits as long as the reader wants. After a request to stop it waits for a second at most; then this stream leads to `/dev/null`, and only the last line can be missing. A timer wakes each
  write every second for this. The signal of the timer is unblocked meanwhile, because a caller can have blocked it (tried). Asking `poll()` is not enough: a terminal can say that it is ready, and then take only a part of a line (tried).
- `cli.py` prints the notice for a system that was not tested, once in every run of a command that builds, tests or checks.

### 2. argparse with three changes

- `allow_abbrev=False` in every parser.
- `error()` writes the usage and then a last line `devflow4qt: … See devflow4qt build --help`, because the line of argparse begins with `devflow4qt build:`.
- Unknown arguments are collected with `parse_known_args()`, and the message names the option that they begin or resemble (`difflib`).
  An option that stands before the command gets a message with the right order.

`add_common()` adds what several commands share: `--project`, `--jobs`, `--dry-run`, `--verbose`. A test compares the help of every command with the arguments of its parser.

### 3. The project is found by reading `CMakeLists.txt` with a small lexer

The lexer knows comments, bracket comments, quoted and bracket arguments and the depth of parentheses, and yields the names of commands at depth 0. `project` in any case counts.
A regular expression would count a comment or an argument. Nothing of CMake runs.

The search goes from the current folder up to the first one with `.git`, a folder or, in a worktree, a file. `--project` skips it.

### 4. A folder for each program and version

`<folder of data>/programs/cmake-4.4.5/`, made with

```sh
mkdir -p DATA && uv pip install --directory DATA --python PYTHON --only-binary :all: --link-mode copy --target DATA/programs/cmake-4.4.5.PID.tmp cmake==4.4.5 && mv -T DATA/programs/cmake-4.4.5.PID.tmp DATA/programs/cmake-4.4.5
```

This is also the line that the tool prints; it does the first and the last step itself, the last one with `os.rename()` after it has seen that the program is in the folder.

- A folder with its final name is complete. An interrupted installation leaves only a folder `.tmp`, which a later installation removes when it is older than a day. It knows it by the whole name, `cmake-` or `ninja-` with the version, which begins with a digit, or the digest, and the number of the process, and leaves everything else alone.
- Two installations at the same time each make their own; the second `rename` fails because the folder is there, and its copy is removed. No lock is needed.
- `--directory` keeps the uv settings of the project out, not those of the user, such as a mirror. `--link-mode copy` makes the folder independent of the cache of uv, also when a user has chosen symbolic links.
- The tool starts the real programs in the packages, `cmake/data/bin/cmake` and `bin/ninja` or in older packages `ninja/data/bin/ninja`. The file `bin/cmake` is a script of Python, which would depend on the Python of the caller.
- One folder for each program, as adr-0006 says: a project that names only its own CMake shares Ninja with the others, and the packages below two programs cannot contradict each other.

uv itself is the one that `UV` names, which uv sets for the programs that it starts, or else the one in `PATH`. It is only looked for when something has to be installed or the project
names a version. Without it the status is 3.

### 5. Versions of the project come from uv, not from reading `uv.lock`

1. `tomllib` reads the group `dev` of the `pyproject.toml` beside `CMakeLists.txt`, with `include-group`. When it names none of the needed programs, nothing else happens, so a wrong lock file does not matter.
2. A lock file is `uv.lock` in the same folder, or beside the nearest `pyproject.toml` above that has `[tool.uv.workspace]`. Without one the version of the tool is used, with a notice.
3. `uv export --locked --only-group dev --no-emit-project --no-hashes …` gives the fixed versions. It installs nothing and makes no `.venv/` (tried); `UV_PYTHON_DOWNLOADS=never` keeps it from loading a Python, and `UV_FROZEN`, `UV_NO_DEV` and
   `UV_NO_GROUP` of the caller are removed, because they would refuse `--locked` or hide the group without a word (tried). When it fails, its message is
   shown and the status is 2.
4. The lines of a needed program go to `uv pip install`, with their markers, so uv decides which one is for this computer. With one line without a marker the folder has the name of its version. Otherwise it ends with a digest of the lines, the version of
   Python and the kind of computer, because uv can choose another one elsewhere, or none. When no line is for this computer, the package is missing in the result, and the version of the tool is used, with a notice.

Reading `uv.lock` directly was rejected: its format belongs to uv, and markers and workspaces would have to be understood too.

### 6. A command is data

`Command` holds the arguments, the variables that it changes and the folder where it starts, which is that of the project. `Command.text()` gives the line for a POSIX shell, and `run()` starts exactly this. So the printed line cannot differ from
what happens.

The value of a changed variable is a list of parts: a text, or a reference to a variable of the caller. The tool knows the parts, because it has put them together, as in `CXXFLAGS="$CXXFLAGS -g"`; for a preset CMake tells them
(`0003-build`, decision 1). A reference is printed as `"$NAME"` and never as its value. So a token of the caller cannot get into the line, however short it is, and in the shell of the caller the line does the same.

Rejected: looking for the values of the caller in the finished value. It misses a short token, and finds `$PWD` or `$VIRTUAL_ENV` where only the text is the same.

Changed variables are always printed with `env NAME='value' … cmake …`. Without `env` a shell would use a changed variable already for the next one: in `TEST=new OTHER="$TEST" cmake` OTHER is not the value of the caller (tried by a reviewer).

### 7. A keeper holds each program

Ninja puts every job into a process group of its own, so a signal to the group of Ninja does not reach the compilers (tried). `run()` therefore starts

```text
devflow4qt ── keeper.py (python -I -S, a session of its own) ── cmake ── ninja ── compilers
```

The keeper starts the program with `/dev/null` as its input, waits for its end and passes on its status. It also reads a pipe whose other end only the tool holds. When this end closes, the keeper ends its session: SIGTERM to every process in it, also to those that
appear later, SIGKILL after 30 seconds, and it looks every 0.1 seconds until none is left. It counts neither itself nor processes that have ended and wait for their parent. A process of another user, as below `sudo`, cannot be stopped and is left out.

- **It is sure only after two looks in a row that found nobody.** A process can start another one and end between the list of the processes and the look at itself (tried by a reviewer).
- **A request to stop wins over a success** that comes at the same moment. An error of the keeper itself ends the session too.
- **It ends its session also when the program has failed.** A closed output kills Ninja, and CMake ends with 1, but the compilers would go on (tried). After a success nothing is touched, as with plain CMake.
- **All ways to stop are one.** Ctrl-C, SIGTERM and SIGHUP make the tool close the pipe and wait for the keeper. A tool that is killed closes the pipe too, because the system does it.
- **A handler in the tool only notes the signal, closes the pipe of the running keeper and limits the time of writing (1).** An exception out of the handler could hit `Popen()` after the process exists and before the tool knows it (tried by a reviewer). Only the timer of a write raises one, and no process is being started there. The handler knows the pipe before
  the keeper starts. `run()` looks at the note before the start and after the end, and only there raises `Stopped`. From the first signal on all three are ignored until the tool has ended, so a second Ctrl-C changes nothing.
- The tool sets SIGCHLD to its default. When the caller ignores it, Python would give 0 for a program that has failed (tried).
- **The keeper treats SIGTERM, SIGINT and SIGHUP like the end of the pipe**, since `pkill -f devflow4qt` or the end of a container reaches it too. It uses handlers and not `SIG_IGN`, which the program would inherit, and
  unblocks these signals and SIGCHLD, because a caller can have blocked them. A signal that was ignored
  from the start, as SIGHUP under `nohup`, stays ignored in both.
- **When the keeper itself is killed**, the tool sees a status that no program has passed on, and ends the session with the same code.
- A terminal sends Ctrl-C only to the tool, since the keeper has a session of its own. Progress is still shown: Ninja only asks whether its output is a terminal (tried).
- A process that has moved into another session, such as the server of a compiler cache, is not touched, as the requirements say.
- The processes of a session come from `/proc/*/stat`; without `/proc`, on a system that the tool was not tested on, `ps` tells them.
- `-I -S` ignores the Python variables of the caller, which the program still gets. The start takes about 40 ms (measured).

Rejected:

- `start_new_session=True` without a keeper: after SIGKILL to the tool Ninja would go on unseen, and the lock of a folder would be free meanwhile.
- The process tree by parents: a process whose parent has ended is lost.
- `PR_SET_PDEATHSIG` through `ctypes`: it reaches only the first process.
- cgroups or `systemd-run`: not everywhere, such as in a container.

Known limits, accepted: Ctrl-Z stops only the tool while Ninja goes on. A build step cannot open `/dev/tty`, so git cannot ask for a password there; CMake shows the message of git.
A Ninja that writes into a full pipe which nobody empties only notes SIGTERM, so it ends after the 30 seconds (tried).

### 8. Questions run without a keeper

A question is a start whose output the tool reads and the user does not see, such as `uv export`. It changes nothing, so nobody has to wait for its end. It runs in a session of its own, and the tool looks every 0.1 seconds. After a minute, or at once after a request to stop, the tool kills everything in this session.
After a minute the status is 1 with the name of the program. A keeper would cost each run 0.1 seconds; without one, a question goes on to its own end when the tool itself is killed.

It is not printed. When it fails, the tool prints a command that shows the same failure, and then the error output of the program. What the question wrote to standard output is not shown, because an older CMake lists the variables of a preset there.

### 9. A dry run takes the same way

There is one flow. `run()` prints and starts; in a dry run it prints to standard output and starts nothing. Questions are asked when their program is there, and only of the programs of the tool, uv and git. A build program that the project names is not started, not even for its version. What stays unknown is written to standard error as
`devflow4qt: notice: only a real run can find out …`. So a dry run cannot forget a step that a real run has, and it never prints a guess as a fact.

Its status is 1 only when it cannot do its own work, such as when a question gets no answer or the output cannot be written. The details of `--verbose` tell status and duration only of printed commands: nobody sees the questions.

## Tests

- The data folder of the tests is a temporary one, into which the tool installs its programs once for all tests. So the installation is tested too, and the development needs no new package.
- Most projects of the tests have `LANGUAGES NONE`, which CMake configures in 0.02 seconds, and small stand-ins for Qt: a folder with `Qt6Config.cmake` and a version. Only what needs a compiler or a real Qt uses one.
- Stopping is tested with a build step that ignores SIGTERM. The time of 30 seconds is an argument of the keeper, so a test can use a shorter one.

## Risks

- A new package of CMake or Ninja can move its program. Then the tool says that the package has no program at the known places; the test of the installation notices it with every new version in `programs.json`.
- `uv export` can print a new kind of line. Lines that do not begin with the name of a needed program are skipped.
