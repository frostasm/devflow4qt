# Proposal

## Why

Testing after a change takes three commands: configure, build, and `ctest` with the right folder and options. Without the second one the old programs are
tested, and nobody notices. CTest also ends with success when there is no test at all or none with the given name, and a test with a window fails on a computer
without a display with an advice that does not help.

## What Changes

- New: `devflow4qt test` builds the project like `devflow4qt build` and then runs its tests with CTest.
- New: names of tests, and `--label`, choose some of them. A name that no test has is an error.
- New: a finding of the sanitizer for undefined behavior makes the test fail, unless the test itself says otherwise.
- New: without a display, Qt draws the windows of the tests nowhere instead of failing.

## Capabilities

### New Capabilities

- `test`: One command that builds a project and runs its tests, all of them or some.

### Modified Capabilities

None.

## Impact

- `docs/project-interface.md`: what the tool uses of the tests of a project. One point leaves the section "Open": a name that CTest knows only after the build, or not at all.
- The CI tests the sample projects that it builds, one of them with Qt.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- Test presets. `--preset` means a preset for configuring, as for `build`.
- An option for other arguments of CTest, such as `--repeat` or `--output-junit`. The printed command can be pasted and extended.
- Expressions for names, as `ctest -R` has them.
- Coverage, which belongs to `check`.
