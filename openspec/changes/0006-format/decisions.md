# Decisions

What the decisions of the owner left open, decided with [docs/goal.md](../../../docs/goal.md). "Tried" means with clang-format 23.1.8, gersemi 0.30.0, qmlformat of Qt 6.4.2, 6.8.3 and 6.10.1, and git 2.43.0 on Linux. The status of all is `proposed` until the owner has read them.

| ID | Decision | Reason | Who | Undo |
|---|---|---|---|---|
| D01 | C, C++ and CMake. Not YAML, JSON and TOML | the tool is for projects with Qt and CMake; other hooks format the rest in any project | agent | easy to extend |
| D02 | Not QML for now | the result depends on the Qt of each developer, so two of them would change the same lines back and forth. qmlformat 6.4.2 writes `pragma ComponentBehavior: Bound` without its value, all three drop a byte order mark and replace wrong UTF-8 without a word (tried). The help says that QML is left out | agent | easy to extend |
| D03 | The files are those that git tracks or would add, below the folder of the project | git knows what is generated and what belongs to somebody else, so the tool needs no list of folders and no option for one | agent | hard |
| D04 | A file is formatted only when its formatter has settings between its folder and the root of the work tree. Both formatters would go on to `/` and otherwise use a style of their own (tried) | nobody asked for the style of LLVM. A `.clang-format` in the home folder of one developer would give another result than the CI | owner (settings switch a step on), agent (the limit) | easy |
| D05 | A project without any settings ends with 2, one that lacks only those of one formatter with 0 and a notice | with 0 the command would report success for nothing. But a hook must not stop a commit because one of two formatters is not in use | agent | hard: scripts rely on it |
| D06 | The formatters only give their result, and the tool writes it | gersemi writes into the file and can leave it empty when it is stopped; clang-format replaces a link by a file, writes over a file that nobody may write, and resets its permissions (tried). "Nothing of the user is lost" is the first rule of the goal | agent | easy |
| D07 | No command is printed for a formatter that has done its work: it changes nothing itself. `--verbose` names its path and version. For a file that it refuses, the command is printed that shows the message again | a line with hundreds of files helps nobody. Who wants to format by hand has the path of the program from `--verbose` | agent | easy |
| D08 | Changed files are named on standard output, one in each line, and the numbers on standard error | `devflow4qt format \| xargs git add` works, and an agent sees what it has to look at again | agent | hard |
| D09 | A missing path ends with 2. A named file of another kind, a link and an ignored file are left out with a notice | the first one is most likely a mistake. The others come from `git diff --name-only`, which names all files | agent | hard |
| D10 | A changed file is no failure: the status is 0. There is no option that only checks; `--dry-run` names the files, and `check` gives a status | one way for one thing | agent | easy to extend |
| D11 | The tool brings definitions for the commands of Qt | without them gersemi leaves these calls as they are, and with the files of Qt itself every argument stands on a line of its own (tried). A `.gersemirc` with `definitions` wins, because the project has decided then | agent | easy |
| D12 | An unknown CMake command is a notice, not a failure | the rest of the file is formatted, and the call is as its author wrote it. | agent | hard |
| D13 | There is no option for the number of jobs | formatting takes seconds. The tool starts as many at the same time as it has processors, at most eight | agent | easy to extend |
| D14 | The notice about another version of the tool than the project names comes with `check` | there somebody compares two results. `docs/todo.md` keeps the idea | agent | easy |
