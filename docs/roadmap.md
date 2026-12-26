# Plan of releases

| Version | Commands | What it is good for |
|---|---|---|
| 0.1.0 | `build`, `test`, `run`, `check`, `format`, `hook` | the daily work on a computer that has a compiler and Qt |
| 0.2.0 | `doctor`, `setup tools`, `setup hooks` | see what is missing, and prepare a fresh clone |
| 0.3.0 | `setup qt` | install Qt, or change to another one |
| 0.4.0 | `setup system` | start on a fresh Ubuntu that has only git and uv |
| 0.5.0 | `install`, `setup vscode` | the whole way; the first version for the use in real projects |
| 0.X.Y after it | no new command is planned | corrections and improvements from this use |
| 1.0.0 | the same commands | a stable interface, once the tool has proved itself in real projects |

The order of the work. A change gets its number when it begins, because smaller ones can come in between:

- 0.1.0: `add-cli`, `build`, then the CI on GitHub, `test`, `run`, `format`, and `check` with `hook`. The CI builds sample projects on Linux and
  runs independent groups of checks and tests at the same time, so that a result comes sooner.
- 0.2.0: `doctor`, then `setup` with the parts `tools` and `hooks`.
- 0.3.0 to 0.5.0: `setup qt`, `setup system`, `install`, `setup vscode`.

The requirements of a command are written, reviewed and approved before its code, as [openspec](../openspec/README.md) says. Ideas without a
version are in [todo.md](todo.md).
