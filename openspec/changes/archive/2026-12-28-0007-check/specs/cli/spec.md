## MODIFIED Requirements

### Requirement: Number of jobs
Every command that builds or tests SHALL accept `--jobs N` and `-j N` with N of 1 or more: how many jobs Ninja, CTest and clang-tidy run at the same
time at most. It SHALL win over the environment variables of CMake and CTest. Without it these variables and the defaults of
CMake and CTest SHALL apply unchanged, and clang-tidy SHALL run as many as `CMAKE_BUILD_PARALLEL_LEVEL` says when it is a number of 1 or more, otherwise as many as the tool may use processors.

#### Scenario: Option and variable
- **WHEN** `CMAKE_BUILD_PARALLEL_LEVEL=8` is set, and `devflow4qt build -j 2` runs
- **THEN** Ninja runs at most two jobs at the same time, and without `-j 2` at most eight

#### Scenario: Wrong number
- **WHEN** `--jobs 0` is given
- **THEN** the exit status is 2, and nothing is started

#### Scenario: Jobs of an analyzer
- **WHEN** `devflow4qt check clang-tidy -j 1` runs in a project with three sources, or without `-j 1` where the tool may use only one processor
- **THEN** clang-tidy never looks at two of them at the same time
