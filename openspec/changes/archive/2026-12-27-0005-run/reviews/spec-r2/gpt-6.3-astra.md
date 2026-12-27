---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 922b07d0b7f3b2bac4be0eac54fabbfea0d39f75
---

# Second review of `devflow4qt run`

**Verdict — revise before approval.** I found one critical, four important and three minor issues. The removal of CTest simplifies the requirements considerably. D04 still makes an unsafe choice.

## Critical

### C1. An installation rule can select the wrong program

**Place** — D04, `run/spec.md:23–37`, `proposal.md:11`.

A Qt desktop application has no installation rules yet. It includes a third-party library with `add_subdirectory(third_party/lib)`. The library installs its command-line converter. `devflow4qt run` starts the converter without asking. Moving the same dependency from `FetchContent` to a git submodule changes which program runs.

Installation describes packaging. It cannot establish which program the developer intends to start. Goal 2 takes precedence over convenience.

**Proposed text**

> Without a name, the tool SHALL start a program only when the configured project has exactly one executable target. With several, it SHALL end with 2 before building and name the choices.

Installation rules could put the most likely choices first in the message. I would accept having to write `run app` in projects with tests.

## Important

### I1. The downloaded-source exception cannot be established reliably

**Place** — `run/spec.md:25,35–37,43–45`.

CMake reports the target's source directory. It does not establish that CMake downloaded it. `FETCHCONTENT_BASE_DIR` can move downloaded sources outside the build folder. `FETCHCONTENT_SOURCE_DIR_LIB` can substitute a local checkout.

A project fetching its actual application and defining a local smoke-test executable would start the smoke test. A project containing only fetched executables has no specified outcome.

**Proposed text** — Remove the exception together with the scenario that depends on it. If a safeguard is wanted for a sole dependency, use an observable rule.

> When the only executable target has its source directory inside the build folder, the tool SHALL require its name and otherwise end with 2, naming it.

### I2. The signal promise is stronger than Python can deliver

**Place** — D07, `run/spec.md:80–81,99–105`.

I confirmed that Python 3.12 starts with `SIGPIPE` ignored whether its caller set the default or deliberately ignored it. Restoring the default breaks the second case. A program can also ignore `SIGPIPE` itself.

A stop request arriving between the final check and process replacement presents another absolute guarantee that is difficult to keep.

**Proposed text**

> The tool SHALL restore the usual system defaults for signals that Python ignores at startup. It SHALL preserve the caller's other observable signal settings. A stop request already recorded by the tool SHALL prevent the start.

Specify a writer with default signal handling in the pipe scenario.

### I3. A dry run can omit a necessary build command

**Place** — `run/spec.md:139–148`, D02, `cli/spec.md:129–133`.

`devflow4qt build` succeeds with `example` excluded from the default target. `devflow4qt run --dry-run example` knows its path. Pasting the commands of `build` and then the executable command fails because the executable was never built.

**Proposed text**

> When the chosen program is known, a dry run SHALL also show how to build its target before showing how to start it.

The known-program scenario should replay all printed commands.

### I4. The CLI exception covers too many programs

**Place** — modified `cli/spec.md:5–6`.

CMake and Ninja are also programs that `run` starts. The new wording allows `devflow4qt run --verbose` to omit their status and duration.

**Proposed text**

> When a program ends whose command was printed, its status and duration SHALL follow, except for the program of the project that takes the place of `run`.

## Minor

| Place | Problem and example | Proposed text |
|---|---|---|
| M1. `run/spec.md:44–45,59–61` | `run` in a header-only library cannot know that an option enables programs. | “Say that this configuration has no executable target. Suggest checking whether the project offers an option to enable applications or examples.” |
| M2. `run/spec.md:55–57,75–77` | `run notes.txt` gives no required separator hint. The ten-name limit accepted in round one is absent. | “For an unknown name, suggest similar target names and explain `--`. Show at most ten names and say how many were omitted.” |
| M3. `run/spec.md:107–109` | A running application can exit when a rebuild replaces resources it uses. | “The running program SHALL hold no build lock. A second otherwise successful build SHALL be allowed.” |

## First-round corrections

The stale excluded executable, CTest discovery, output streams, build summary, working directory, failed start, application status and removal-command findings are substantially corrected. The remaining gaps are above.

I found no conflict with ADR-0002. The changes to build output and recovery commands fit the existing `build` requirements.

The help commitments in D06, D09 and D10 should become explicit acceptance criteria, particularly the sanitizer warning and the meaning of application exit statuses.

## What can go

- The downloaded-source exception and its scenario, with C1 adopted.
- D10 as a separate decision. Its reason fits D06.
- The unconditional suggestion that a project option enables programs.

Keep the plugin, excluded-target, pipe and silent-exit scenarios.

## Verification

I read the requested documents, both previous reviews and their verdicts. I compared the CLI delta, inspected saved CMake 3.21.4 and 4.4.5 replies and the CMake 3.28 documentation.

I tested direct execution and Python process replacement with a closed pipe. Default `SIGPIPE` produced signal 13 directly and status 1 through Python. Resetting it restored signal 13 but lost deliberately ignored signals.

The project examples and future command behavior were reasoned through. I ran no builds, repository tests or validation that could write files.

Started at 13:36:18 UTC. No files, commits or Git state were changed.
