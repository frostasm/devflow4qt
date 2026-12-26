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

The requirements of a release are written, reviewed and approved before its code, as [openspec](../openspec/README.md) says. Ideas without a
version are in [todo.md](todo.md).
