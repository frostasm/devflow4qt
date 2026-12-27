## MODIFIED Requirements

### Requirement: Dry run
Every command that changes a file SHALL accept `--dry-run`. It SHALL then print the commands of a real run to standard output, or to standard error when standard output has its result, name what only a real run can find out,
and change neither the project nor the data of the tool nor the system. Caches of uv and Python and temporary folders do not count. It SHALL end with 2 when it sees wrong arguments or settings, otherwise with 0 when its output can be
written, even if a real run would fail.

#### Scenario: Dry run on a new computer
- **WHEN** `devflow4qt build --dry-run` runs in a fresh clone, without Qt, a compiler and the programs of the tool
- **THEN** the commands for installing the programs, for configuring and for building are printed, the output says that only a real run
  can find out whether there is a Qt that fits, and the exit status is 0
- **AND** no file in the project was created or changed, not even one that git ignores, and nothing was installed into the folder of data

#### Scenario: Dry run with a program of the project
- **WHEN** the project or the cache of its build folder names a build program of its own, and `devflow4qt build --dry-run` runs
- **THEN** this program is not started

#### Scenario: Dry run with a wrong setting
- **WHEN** `CMakePresets.json` of the project is not valid JSON, and `devflow4qt build --dry-run` runs
- **THEN** the exit status is 2, and the last line names this file
