## MODIFIED Requirements

### Requirement: Step clang-tidy
The step `clang-tidy` SHALL look at every C and C++ source that `format` would choose by its place, that has a `.clang-tidy`, that the step `build` has compiled and that neither is nor imports a module of C++, with these settings and as it was compiled. A notice SHALL have the name or the number of the others.
When a unity build hides one, or the build has no commands at all, the step SHALL fail. An option `-f…`, `-g…` or `-m…` that clang refuses SHALL lead to a notice, not to a failure.

#### Scenario: Source that is not built
- **WHEN** `examples/a.cpp` is built only with an option that is off, and `devflow4qt check` runs
- **THEN** a notice names it, and the step passes when nothing is found in the others

#### Scenario: Source that imports a module
- **WHEN** `src/a.cpp` has `import m;`, and `devflow4qt check clang-tidy` runs on a build with clang
- **THEN** a notice names it with the words for a module of C++, and the other sources are looked at

#### Scenario: Options of GCC
- **WHEN** a project compiles with `-Wduplicated-cond` and `-fno-canonical-system-headers`, which clang does not know, and `devflow4qt check` runs
- **THEN** `clang-tidy` passes when nothing is found, and a notice names the second one, which clang refuses

#### Scenario: Precompiled header
- **WHEN** a project uses `target_precompile_headers()`, a source gets `<vector>` only from there, and `devflow4qt check` runs with GCC
- **THEN** `clang-tidy` passes when nothing is found

#### Scenario: Finding in a precompiled header
- **WHEN** `target_precompile_headers()` names `src/common.h`, in which clang-tidy finds something, and `devflow4qt check clang-tidy` runs
- **THEN** the finding is shown as one in any other header of the project

#### Scenario: Unity build
- **WHEN** a project sets `CMAKE_UNITY_BUILD`, and `devflow4qt check clang-tidy` runs
- **THEN** `build` passes, `clang-tidy` has failed, and the output offers `-DCMAKE_UNITY_BUILD=OFF`

#### Scenario: Source that clang does not understand
- **WHEN** GCC accepts `src/a.cpp`, clang reports an error in it or in a header of the system that it includes, and `devflow4qt check` runs
- **THEN** the step fails, also with `WarningsAsErrors: 'bugprone-*'`, and the message of clang is shown
