# To do

Ideas for later. Nothing here is decided or promised for a version.

## Builds in a git worktree

A new worktree starts without `.venv/`, `build/` and `.qt`, because each folder of a project has its own.

- How a new worktree gets ready to build with as few steps as possible, and with the Qt that the main folder uses.
- What a build folder outside of the project, named by a preset, means for several worktrees of one repository.

## ccache

A compiler cache would help most where the same files are compiled again: in a new build folder, after a change of the branch, or
in another worktree.

- Whether the tool installs ccache and switches it on for the builds of the daily work, or only names the variable of CMake,
  `CMAKE_CXX_COMPILER_LAUNCHER`.
- `check` has to stay without it. In two cases ccache returned a stored success for code that GCC rejects: a comparison that a
  macro hid before, and a new header that hides another one of the same name.
- ccache 4.9.1 does not cache `-fprofile-update=atomic`, so a build for coverage may gain nothing.

## Change the Qt of a project

For the requirements of `setup qt`. A change to a Qt that is already installed should take one command and no download, both with
`--qt-path FOLDER` and with `--qt-version VERSION`.

- `--qt-version` looks for this version in `~/Qt`, the usual place of the official installer, before it downloads one.
- The plan names the build folders that were made with the old Qt, and offers to remove them after the one question that it asks
  anyway. Otherwise `build` stops there, and the user has to remove them by hand.

## A list of the tests

For `test`. Two of four people who tried the command wanted to see which tests a project has without running them, such as with
`devflow4qt test --list`. Today `--verbose` names them in a run, and a wrong name gets similar ones as an answer. To decide:

- Whether it builds first. CTest knows the tests after configuring, but a test framework can add some only while the project is built.
- Whether standard output then has only the names, one in each line, so that a script can read them.

## When CMake does not tell everything

For the requirements of `setup qt`, which asks CMake for the needs of a project
([adr-0005](decisions/0005-cmake-tells-which-qt-a-project-needs.md)).

- What the command says when the question ends early. Proposal: what it has found, why the question ended, and the options
  `--qt-version` and `--qt-modules`.
- Which version it offers when a project names none. Proposal: the newest one with long-term support.
- How it asks a project that CMake 4 refuses because of an old `cmake_minimum_required`. The variable
  `CMAKE_POLICY_VERSION_MINIMUM` helps.

## QML in `format`

`qmlformat` comes with Qt. Tried with 6.4.2, 6.8.3 and 6.10.1: it can lose a file when it is stopped, drops a byte order mark, replaces bytes that are not UTF-8 without a word, and moves `id:` and some comments. 6.4.2 writes
`pragma ComponentBehavior: Bound` without its value. Its settings differ in each version, and unknown ones are ignored. To decide before it can follow:

- Which version of Qt formats, so that two developers with two versions of Qt do not change the same lines back and forth.
- How the tool sees that the meaning of a file is the same afterwards.

## Another version of the tool than the project names

For the requirements of `check`. A project can name the version of the tool in `pyproject.toml` or as the `rev` of its
hooks, while the user starts another one. That one can bring another clang-format or clang-tidy, and then the result differs from
that of the CI or of a hook. `format` names the versions of its programs in every run.

- Whether the tool says so. Proposal: a warning on standard error, and the command goes on.
- Where it reads the version. The standard library of Python reads TOML, such as `uv.lock`, but not the YAML of
  `.pre-commit-config.yaml`.

## Settings of a project

For the requirements of `check`. The tool has no file for settings: it uses the files that a project has anyway, and options. `check` may be
the first command that needs more, such as a threshold for the coverage or a step that a project does not want.

- Whether a file is needed at all. A step runs only when the project has the settings of its program, which may be enough.
- Its name. Proposal: `devflow4qt.toml` in the folder of the project, because a C++ project often has no `pyproject.toml`.
- Whether it can name the exact version of Qt, such as `qt = "6.8.3"`, so that every developer and the CI build with the same one. For now
  each of them gives `--qt-version`.

Such a file stays optional: a project without it works with the tool too.

## More steps of `check`

- `qmllint`, with the settings in `.qmllint.ini`: the only step just for Qt. The same warning ends with 255 in Qt 6.4.2 and with 0 in 6.8.3 and
  6.10.1, so only `--max-warnings 0` or its JSON is certain. It needs the built QML modules. It should come first.
- Coverage, with a limit in the settings of gcovr. It needs a third build, `coverage`, and the `gcov` of the same GCC.
- Spelling with `typos`, switched on by `typos.toml` or its section in another file. It has nothing to do with Qt, and its own hook does the same.
  A finding ends with 2 and wrong settings with 78 (version 1.53.0).

## A hook for the message of a commit

A project can want a form for its messages, such as Conventional Commits. Other hooks do this in any project. Open: which form, and where a project
says so.

## A log beside the screen

For every command. `devflow4qt build --verbose > build.log 2>&1` saves a run, but then the screen stays empty. An option `--log-file FILE` would
write both. Two reviews showed what it has to solve first:

- It may not write into a file of the project by mistake, such as `uv.lock`, nor into a folder that the tool empties.
- The output of the programs goes through the tool, so they no longer write to a terminal: colors and progress change, and a program
  of `run` can behave differently.
- A process that stays in the background keeps the output open, and the command may not wait for it.
- What the exit status is when the log cannot be written any more.

## Packages for users

`install` puts a program into a folder. A `.deb`, an AppImage or a Flatpak would be easier to hand to a user, but each of them is a
task of its own.
