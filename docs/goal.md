# Goal

This page is for whoever decides something about the tool that no requirement and no [decision record](decisions/index.md) settles, above all an AI
agent that works alone.

## What the tool is for

One command line for the daily work on a Qt 6 project that uses CMake: from a fresh clone to a checked and installed program or
library. It serves, with the same commands and the same results:

- a developer at the computer;
- the CI of a project;
- an AI agent that knows nothing but `--help` and the output.

It is made first for the projects of its owner, but is bound to none of them: any developer can use it in an ordinary project with Qt 6
and CMake. A rare case gets a clear message, not a solution.

## What it is not

- It does not replace CMake, CTest or an editor. They stay a full way to work, in the same folders.
- It is no package manager for C++ libraries, no generator of projects and no build system of its own.
- It is not for Qt 5, qmake or projects without Qt.
- It sends nothing about a user or a project anywhere.

## What wins when two things conflict

The upper one wins.

1. **Nothing of the user is lost or changed unasked.** The tool empties only folders that it can prove to be its own.
2. **An honest answer.** The tool never reports success for something that it did not do or could not check. It names what it left out,
   and guesses nothing.
3. **A project works as it is.** The tool adapts to the project, not the project to the tool. An addition to a project, such as a small
   file or a variable in `CMakeLists.txt`, can be considered when it is small and makes the work of the tool much simpler or a useful
   feature possible. It stays the exception, and it is always optional: a project without it works with the tool too.
4. **Plain CMake stays possible.** What the tool does can be repeated by hand from what it prints.
5. **Simple to use and to maintain.** One obvious way, few options, a good default instead of a question. What nobody has needed yet
   is not built.
6. **Fast.** The daily commands add little to the time of CMake and the compiler.
7. **Complete.**

## What would be a failure, although the commands work

A solution that leads to one of these is wrong, even when it fulfils every requirement.

- A developer goes back to plain CMake, because the tool is much slower or stands in the way.
- An error can only be understood by reading the code of the tool.
- An AI agent goes around the tool, because its output is too long or not clear.
- Keeping the tool alive takes more time than it saves, for example when every new version of Qt breaks something.
- There are so many options that nobody gets along without the documentation. `--help` of the tool and of every command has to be
  enough.

## How to decide when nothing here helps

1. Look at how CMake, CTest, uv and git do it, and take what a user already knows.
2. Take the way that is easier to undo. A message can change later; the name of an option and an exit status are promises.
3. When both are easy to undo, take the simpler one.
4. Before writing a program, look for one that exists and can be started without importing it.

An important question goes to AI models of two different families, together with this page. When they disagree, points 2 and 3 decide. The
decision goes into `decisions.md` of the [change](../openspec/README.md), with its reason and the status `proposed`; the owner reads the list at the end.

Only the owner decides about a change of a decision record, a new dependency, a push, a release, a publication, and what cannot be
undone.

## When a release is good enough

The commands of a release are tried on small samples in the tests of this repository (a program, a library, a project without presets,
projects with errors), and on a copy of at least one real project that was not made for the tool.
