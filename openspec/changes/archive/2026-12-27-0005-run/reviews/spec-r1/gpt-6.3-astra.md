---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 30869bc483386a0fa50efcec3ba7d7e0440de7e3
---

# Requirements review of `devflow4qt run`

**Verdict — revise the requirements before approval.**

The proposed command fits the project well. I would keep the build before execution, the target name, the `--` separator, the caller's working directory and environment, process replacement, and the separation of build output from program output.

The principal problems are in automatic program selection, the guarantees about what was built, and the boundary between the tool and the program.

I found **2 critical, 9 important and 5 minor findings**. None requires reopening an accepted decision record.

The review started at **13:27:11 UTC on 27 December 2026**. I made no changes to files, commits or Git state.

## 1. Critical findings

### C1. An automatically chosen program can be old

**Place:** `specs/run/spec.md:7–29`, D02, D04.

The requirement to build an executable outside the default target applies only when the user names it. Automatic selection has no such guarantee.

CMake lists executables that are excluded from the default target. Their presence in the file API does not establish that the latest build updated them.

**Example**

A library has an example called `player`, excluded from the default target, and several registered test programs.

1. A developer runs `devflow4qt run player`.
2. They change `player.cpp`.
3. They run `devflow4qt run`.

D04 selects `player`. The default build succeeds without recompiling it. The old executable can start and return 0.

In a fresh build folder the same command can fail because the executable does not exist.

This defeats the main reason for the change in `proposal.md:5–6`. It also violates the second priority in `docs/goal.md`.

**Proposed text**

> The tool SHALL build the default target and the chosen program, whether the user has named the program or the tool has chosen it. It SHALL start the program only after both have been built successfully. A file left by an earlier build SHALL NOT suffice.

Add a scenario.

> **Scenario: Example outside the default target**
>
> - **WHEN** a library has one example outside the default target and programs of tests, the example was built earlier, a developer changes it, and `devflow4qt run` runs without a name
> - **THEN** the example is built again and prints the new text

The design can decide how many build commands are necessary. When the choice becomes known only after building the default target, an additional build may be necessary.

### C2. An offered recovery command can remove the program's input

**Place:** `specs/run/spec.md:7–9,67–88`, `build/spec.md:339–341`, `cli/spec.md:176–179`.

The inherited build behavior includes offering commands that remove and recreate a build folder when changing Qt. Program arguments introduce a new class of files on which the offered command can depend.

The existing `suggest.py` checks several paths used by the build. It cannot know which arbitrary arguments of the program name files, or what the program reads from its current folder.

**Example**

A developer keeps an untracked recording in `build/dev/recording.wav` and runs:

```sh
devflow4qt run --qt-path ~/Qt/6.10.1/gcc_64 player -- build/dev/recording.wav
```

The folder already uses another Qt. A recovery command that removes `build/dev` and repeats the invocation destroys the recording before starting the program.

Another case is a caller standing in `build/dev` and passing `recording.wav`. The existing recovery mechanism can change into the project folder before removing the build folder. The repeated invocation then has a different working directory.

**Proposed text**

> When a change of build folder or Qt needs the old build folder to be removed, `run` SHALL NOT offer a command that removes it when the caller stands in it or when arguments of the program are given. It SHALL explain how to keep the old folder and use another one, or ask the user to move what is needed before removing the folder.

I would consider an even simpler rule for the first release, under which `run` never prints a removal command combined with starting the program. It can offer the appropriate `build` command separately when safe.

The first priority in `docs/goal.md` outweighs the convenience of a complete recovery command.

## 2. Important findings

### I1. “The only program that no test starts” has no precise meaning

**Place:** `proposal.md:11`, `specs/run/spec.md:27–45`, D04.

CTest knows the command of a registered test. It does not know which executables exist solely for testing or which executable the developer regards as the application.

Several ordinary arrangements produce surprising results.

| Registration or project | Consequence |
|---|---|
| `add_test(NAME smoke COMMAND app --version)` | The application itself is excluded. |
| `add_test(NAME unit COMMAND runner --exe $<TARGET_FILE:tst_app>)` | CTest starts `runner`. It may never identify `tst_app` as a test program. |
| A Python script starts the test executable | The executable can remain among the candidates. |
| A test has `DISABLED` set | It is registered but never starts. |
| A test is restricted to Release | Its executable can be classified differently in Debug. |
| The only executable is a registered test | The project has a program, but no automatic choice. |

The proposal promises more knowledge than CTest provides.

**Example**

The project contains `app` and `convert`. Its only test is `app --version`. An unnamed invocation starts `convert`, although the developer may reasonably expect `app`.

**Proposed text for `docs/project-interface.md`**

> For `run`, a program of a test is an executable that CTest names as the command of a registered test of this build type. A disabled test counts too. An executable passed as an argument to another program does not count. A test that starts the application itself counts in the same way as any other test.

**Proposed text for the requirement**

> Without a name the tool SHALL start the only program left after the programs of tests have been left out, as `docs/project-interface.md` describes. It SHALL make no choice from the spelling of a name, the folder of a target or a rule for its installation. A user MAY name a program of a test explicitly.

Change the proposal to say that programs registered directly as test commands are left out of the automatic choice.

I would keep this mechanical rule and explain it in help. A rule that recognizes every possible test launcher would be expensive and unreliable.

### I2. The time at which selection becomes certain is underspecified

**Place:** `specs/run/spec.md:43–65`, D04.

The requirement asks whether the build can change which programs are tests. It needs to distinguish three questions.

- Which executable targets exist?
- Which tests are registered?
- Which executable belongs to each registration?

The first can normally be answered after configuring. The other two may require a build. A test name being known before the build does not establish that its executable can already be identified.

The existing `ctest.Test` and `ctest._tests()` retain names, labels and properties. They discard the command of the test. The certainty rule used by `test` therefore cannot simply be applied to `run`.

**Example**

A fresh clone has `gui`, `cli` and a test program discovered after building.

```sh
devflow4qt run guj
```

The target `guj` does not exist. Building cannot make it an existing target merely by discovering tests. The present exception in lines 48–49 could nevertheless justify building and returning 1.

Conversely, an unnamed invocation must not reject an otherwise valid choice merely because a test executable has not yet been built.

**Proposed text**

> When a name is given, the tool SHALL decide whether the target exists after configuring, without asking which programs are tests. When it does not exist, the tool SHALL end with 2 before building.
>
> Without a name, the tool SHALL decide before building only when the programs and their use by tests are known. Otherwise it SHALL build first and decide from the result of this run. A refusal before building SHALL end with 2, and a refusal after building with 1.

Add a misspelled-name scenario in a project with dynamic test discovery.

This follows ADR-0002. The status is determined by what the tool had to do to establish the failure.

### I3. Old test registrations can select the wrong program

**Place:** `specs/run/spec.md:27–65`, `docs/project-interface.md:103`, neighboring `test/spec.md:117–124`.

The neighboring command already addresses a CMake behavior that directly affects `run`. CMake can leave `CTestTestfile.cmake` behind when testing is switched off.

**Example**

A project initially builds `app` and `helper`. A test starts `helper`.

```sh
devflow4qt test
devflow4qt run -DBUILD_TESTING=OFF
```

Both executables remain targets. The previous test registration remains in the build folder.

If the old registration counts, the tool starts `app`. The current configuration actually has two eligible programs.

The reverse problem occurs with old discovery results after tests are added or removed.

**Proposed text**

> Only the test registrations of the current configuration and build SHALL count. When the tool cannot tell an old registration from a current one, it SHALL start no chosen program, name the affected folder and say how to make a fresh choice. The exit status SHALL be 2 when this is found before building and 1 afterwards. A program named by the user SHALL NOT require this choice.

A project that has deliberately switched off testing at the root should still be able to use `run`. It should not be treated as a project that was required to have tests.

Extend the project-interface description if `run` also marks generated test files.

### I4. Asking CTest can execute project code, fail, or change the previous test log

**Place:** `specs/run/spec.md:27–65,132–141`.

There is no requirement for failure of the operation that discovers the test programs. There is also no guarantee about the test results that already exist.

CTest can evaluate `TEST_INCLUDE_FILES`. Google Test with `DISCOVERY_MODE PRE_TEST` can start a discovery executable while CTest is only listing tests.

The neighboring specification explicitly recognizes this in `test/spec.md:214–220`. The existing `ctest.py:301–355` has special handling for the previous log.

**Example**

A project has a working `app` and a test discovery script that fails because a resource is unavailable.

```sh
devflow4qt run
devflow4qt run app
devflow4qt run --dry-run
```

The first invocation cannot establish the automatic choice. The second already knows the choice. The third must not execute discovery scripts or erase the previous test log.

**Proposed text**

> When the tool needs the list of tests, it SHALL ask the CTest of this build, for its build type and with its build environment. It SHALL leave the log and the list of failed tests of the last test run available.
>
> When CTest fails, takes too long, or gives an answer from which the choice cannot be made, the tool SHALL start no chosen program, end with 1, name the reason and show how to name a program explicitly.
>
> With a program name the tool SHALL NOT ask CTest for the choice. A dry run SHALL NOT ask CTest to read the tests of the project.

Distinguish this additional discovery from discovery that the project itself performs as part of its normal build.

Also apply the common printed-command rule when the discovery command can execute project code or change files. The exception in `test` is justified by the subsequent visible CTest invocation. `run` has no such invocation.

### I5. The verbose-output guarantee contradicts `cli`

**Place:** `specs/run/spec.md:110–115`, `cli/spec.md:101–105`, `proposal.md:21–23`, D07.

The common requirement says that when a program whose command was printed ends, its status and duration follow.

The proposed requirement says that the tool prints nothing after the application starts, including with `--verbose`.

Both cannot hold.

**Example**

```sh
devflow4qt run --verbose app
```

The program runs for two hours and exits with 42. A successful process replacement leaves no tool process that can measure and print the final duration.

The common requirements about stopping a command and adding an error line already make exceptions for `run`. The verbose requirement needs the same treatment.

**Proposed change to `cli`**

> When a program ends whose command was printed, its status and duration SHALL follow, except for the program of the project that takes the place of `run`.

Retain the rule in `run` that nothing follows the application.

Update the proposal's modified capabilities accordingly, or settle the common amendment separately if the one-capability rule requires it.

The shared `--verbose` help in `cli.py:182–187` will also need to describe this exception.

### I6. The signal guarantee is stronger than process replacement provides

**Place:** `specs/run/spec.md:82–104,117–119`, D07.

Process replacement is the right choice. The reason in D07 that the signals are then right “without any code” is incorrect.

I confirmed that a program started through a plain Python `execve` inherited ignored `SIGPIPE` and `SIGXFSZ`. I also confirmed an observable difference when the reader of a pipe closes.

The existing signal handling in `process.py:143–169` changes the disposition of `SIGCHLD` too. Signal masks and deliberately ignored signals such as `SIGHUP` under `nohup` also matter.

**Example**

```sh
devflow4qt run producer | head -n 1
```

A directly started producer can end from `SIGPIPE`. With Python's ignored signal inherited, it can instead report an error and exit with 1.

Another case is an interrupt received after building but before starting the application. The tool must not proceed with the launch after accepting the request to stop.

**Proposed text**

> Until the program starts, the rules of `cli` for stopping a command SHALL apply. A request to stop that the tool has received SHALL prevent it from starting the program.
>
> The program SHALL take the process number, terminal and process group of the tool. The tool SHALL leave the program with the signal behavior of a direct start from the caller, including the behavior when the reader of a pipe closes. It SHALL preserve a request of the caller to ignore a signal, such as `SIGHUP` with `nohup`.

Add a scenario comparing a direct invocation and `run` with a reader that closes its pipe early.

I would replace “every signal reaches it directly” with the observable guarantees above. A blocked or ignored signal need not reach a handler.

### I7. Build output, dry-run output and progress need one consistent rule

**Place:** `specs/run/spec.md:125–141`, `build/spec.md:377–400`, `cli/spec.md:129–133`, D08.

The unconditional requirement that everything the tool prints goes to standard error contradicts the dry-run scenario, which requires commands on standard output.

It also leaves unclear which terminal determines whether the build prints progress. The existing `Output.short` uses `sys.stdout.isatty()`. For `run`, the build's visible output goes elsewhere.

**Examples**

```sh
devflow4qt run > data.json
devflow4qt run 2> build.log
devflow4qt run --dry-run > commands.sh
```

In the first case the developer may be watching the build on the terminal. In the second case the build output is being recorded even though the application has a terminal.

The success summary of `build` also needs a defined place before the application starts.

**Proposed text**

> In a real run, all output of the tool and of the steps before starting the chosen program SHALL go to standard error. Standard output SHALL stay empty until the program starts, also when a step fails.
>
> The rule of `build` about progress and status messages SHALL apply to standard error. After a successful build the tool SHALL name the build folder, build type and Qt before it prints the command of the chosen program.
>
> In a dry run the rule of `cli` about standard output SHALL apply.

This covers installation of tools, configuration, compilation, custom build steps and test discovery.

The existing output-error fallback in `output.py:254–262` can redirect diagnostics to standard output when standard error cannot be written. The implementation will need to respect the stronger promise for `run`, including failure paths.

### I8. A dry run can print an obsolete application command

**Place:** `specs/run/spec.md:132–141`, D02, D04.

The previous configuration is evidence about a past build. The requirement presents its answer as the line of the next real run.

**Example**

```sh
devflow4qt build -DWITH_GUI=ON
devflow4qt run --dry-run -DWITH_GUI=OFF gui
```

The previous file API reply names `gui`. The real configuration removes it. The previous file may still be executable.

An agent pasting the last line starts exactly the obsolete program that `run` is meant to avoid.

There is another case in a build folder made by plain CMake, where no file API reply was requested. The project has been built, but the requested information may be absent.

**Proposed text**

> A dry run SHALL use no program of the project to find out which program would start. When the last configuration gives the path of the chosen program, the tool MAY print its command and SHALL say that the path and choice come from this configuration and can change.
>
> When the choice or path is unknown, it SHALL print no guessed command and SHALL say what only a real run can find out. The exit status SHALL follow the rule of `cli` for a dry run.

When the requested options are known to invalidate the previous choice, I would omit the application command.

Cover the case of changed options, the absence of a file API reply, and an unnamed invocation that needs test discovery.

The dry run must also show the additional build of the chosen target when this is known.

### I9. The distinction between a failed start and a failed program needs to be explicit

**Place:** `specs/run/spec.md:110–123`, D07, ADR-0002.

The phrase “cannot be started” is ambiguous when the operating system accepts the executable but its runtime loader or Qt initialization fails.

**Examples**

- The executable is missing or has no execute permission. Starting it fails.
- A required shared library is missing. The operating system can successfully start the loader, which then ends with 127.
- A Qt application cannot connect to the display and aborts.
- The application itself returns 2 or 3.

Only the first case is necessarily an error reported by the tool.

**Proposed text**

> When the operating system refuses to start the chosen file, the tool SHALL end with 1. The last line SHALL name the file, the reason and what to check.
>
> Once the operating system has accepted the start, the result SHALL be that of the program, also when loading a library or initializing Qt fails, and also when the program ends with 1, 2 or 3. The tool SHALL add no message about this result.

Add a scenario with a silent program that exits with 3 and another with an executable whose start the operating system refuses.

The exception in ADR-0002 already permits this. The help must make clear that scripts cannot interpret a returned 3 alone as proof that Qt is missing.

## 3. Minor findings

### M1. The list of programs in an error contradicts one scenario

**Place:** `specs/run/spec.md:47–65`.

The requirement says to name the programs that exist. The last scenario explicitly excludes `tst_app`, even though it exists and can be named.

**Example**

A project contains two applications and 100 test executables. An unnamed invocation should not print 102 names. A misspelled test target should nevertheless be discoverable.

**Proposed text**

> For an ambiguous choice the last line SHALL name the remaining candidates and show how to choose one. For a name that does not exist it SHALL name the wrong name and similar target names, including programs of tests. When every program is a program of a test, it SHALL say so and show how to name one explicitly. When there is no executable target, it SHALL say so.

For large lists, permit a limited number of names and a count of those left out, following the neighboring command.

### M2. The grammar before `--` needs two small clarifications

**Place:** `specs/run/spec.md:67–80`, D05.

The intended syntax is good. It should explicitly allow build options on both sides of the target name, before the first separator.

There is also no spelling for an executable target whose name begins with a dash. The neighboring `test` command uses `--` for such names, but that spelling has another meaning here.

**Examples**

```sh
devflow4qt run app --preset release -- --preset debug
devflow4qt run app -- --help
devflow4qt run -- -x
```

The last command passes `-x` to the automatically chosen program. It cannot mean a target named `-x`.

**Proposed text**

> Before the first `--`, the options of `build` MAY stand before or after the single target name. The first `--` separates the arguments of the program, also when no name is given. A later `--` is an argument of the program. A target name beginning with a dash cannot be given in this form.

For the rare last case, I would document the limitation and give a clear diagnostic. I would not add another option until there is evidence that somebody needs one.

### M3. The working-directory and environment scenarios leave room for false positives

**Place:** `specs/run/spec.md:86–96,135–137`, D06.

`devflow4qt run --preset` lacks the required preset name. The environment scenario also needs to establish the caller's values. The phrase “in this folder” in the dry-run scenario has two possible antecedents.

**Example**

From a folder containing the project in `demo/`:

```sh
CHANNEL=stable devflow4qt run --project demo --preset nightly app -- notes.txt
```

The preset sets `CHANNEL=nightly`. Two files called `notes.txt` exist, one in each folder.

**Proposed text**

> **WHEN** a user stands in the parent folder of `demo/`, `CHANNEL=stable` is set, the preset `nightly` sets `CHANNEL=nightly`, and `devflow4qt run --project demo --preset nightly app -- notes.txt` runs
> **THEN** the build gets `nightly`, the program gets `stable`, and it reads `notes.txt` in the folder from which the user started the command

For the dry-run scenario:

> Pasted into a POSIX shell in the project folder, the printed command SHALL start the program in the original folder of the caller, with the same arguments.

This also tests the distinction between the printed application command and an offered `devflow4qt` command. The common CLI specifies different starting folders for those two kinds of command.

### M4. The sanitizer decision relies on the user seeing the output

**Place:** D09, `specs/run/spec.md:82–84,110–111`.

I agree with the behavior. The reason given is unreliable for CI, scripts, redirected output and agents.

**Example**

```sh
devflow4qt run --preset asan app 2> diagnostics.log
```

The program encounters undefined behavior, reports it and continues to a normal exit with 0. The caller may never read the log.

Changing the returned status would conflict with the program-status requirement. The useful fix is to explain the behavior.

**Proposed text for D09 and help**

> `run` leaves sanitizer options as the caller set them. A sanitizer can report an error and let the program end with 0. To stop at the first finding of undefined behavior, set `UBSAN_OPTIONS=halt_on_error=1`.

A separate requirement is unnecessary if the unchanged-environment rule remains.

### M5. Several scenarios promise results outside the tool's control

**Place:** `specs/run/spec.md:19–21,48–49,106–108,113–115`.

Four small changes would make the scenarios more precise.

| Current promise | Example of the problem | Proposed text |
|---|---|---|
| The program loads the new plugin | The plugin is excluded from the default build, or the application loads an installed copy. | Specify that the plugin belongs to the default target and the application loads that build's copy. |
| Nothing is started | CMake has already configured the project and may have compiled a probe or started a generator. | “The tool starts no chosen program and does not start the build step.” |
| A second invocation builds the project | An unrelated source error can still prevent the build. | “The running application does not keep the build folder in use. A second build of an otherwise working project succeeds.” |
| The last output line comes from the program | A program returning 42 can print nothing. | Give the program a known final line, or assert that the tool prints nothing after the application command. |

These are wording changes, without additional features.

## 4. Daily use and what `--help` must explain

The following are the cases I would use when trying the help with a developer or an agent unfamiliar with the project.

| Daily case | Expected behavior and likely surprise |
|---|---|
| One application with ordinary tests | `devflow4qt run` starts the application. Explain the direct CTest registration rule. |
| A library with one example | The example can be selected automatically, including when excluded from the default build. A library containing only tests needs an explicit name. |
| Several applications | Give the available names and a complete example of a command that selects one. Do not prompt. |
| Application with arguments | `run app -- --help` shows the application's help. `run app --help` shows the tool's help. Empty arguments and subsequent separators survive. |
| Interactive application | Build steps must not consume the answers intended for the application. The application inherits the caller's terminal or pipe. |
| Window application | The caller's display variables apply. There is no automatic `offscreen` setting for the application. Without a display it can fail as a direct invocation would. |
| Server running for hours | The build lock is free while the server runs. The tool has no execution timeout and prints no final timing. Rebuilding can replace resources that the server later reads. |
| Output redirected to a file | Only application stdout enters the file. Build diagnostics and application stderr share stderr. |
| Output piped to another command | The application sees a real pipe and ordinary signal behavior. The shell's rules for the status of a pipeline still apply. |
| `--preset asan` | Instrumentation comes from the build. The program's sanitizer policy and exit status remain its own. |
| Project below the current folder | Automatic search only goes upward. Use `--project demo`. Relative program arguments still refer to the caller's folder. |

One additional surprise deserves a short warning in help. The common CLI requirement prints the command before starting the application. This includes its arguments.

```sh
devflow4qt run client -- --token "$TOKEN"
```

The shell expands the variable before starting the tool. Its value can consequently appear in the printed command and CI logs. The protection for environment variables in verbose details does not hide values supplied as arguments.

I would include a sentence such as:

> The command of the program is printed with its arguments. Do not pass secrets this way.

### Suggested core of `run --help`

The shared option descriptions and common help can surround the following text.

```text
usage: devflow4qt run [OPTIONS] [NAME] [-- ARG...]

Configure and build the project, then start one of its programs.
The default target is built too, so a failure elsewhere in the
project can prevent the program from starting.

NAME is the exact CMake target name. Without it, run chooses the
only executable left after excluding executable commands registered
as tests with CTest. Name a test program explicitly to start it.

Options before -- belong to devflow4qt. Everything after the first
-- goes to the program unchanged. The program starts in your current
folder with your environment, including when you use --project or
--preset.

Build output and the printed commands go to standard error.
Standard output belongs to the program. A dry run prints commands
to standard output and starts no application.

Before the program starts, the usual exit statuses apply.
After it starts, its exit status or termination by a signal is the
result of run. There is no final message or timing of the program.

examples:
  devflow4qt run
  devflow4qt run gui --preset release
  devflow4qt run player -- --file 'my notes.txt'
  devflow4qt run -- --help
  devflow4qt run --project demo app -- notes.txt
  devflow4qt run --preset asan app
  devflow4qt run exporter > data.json
```

I would also mention the absence of automatic headless and sanitizer runtime settings beside the corresponding examples.

## 5. Review of every decision

| ID | Recommendation | Reason by the order in `docs/goal.md` |
|---|---|---|
| **D01** | Keep | Building on every invocation prevents accidental use of an old executable. Reusing the options and behavior of `build` keeps the interface simple. A `--no-build` option can wait for demonstrated demand. |
| **D02** | Keep and extend to automatic choices | Building only the executable misses plugins, QML modules and generated resources without dependency edges. Building the default target and the chosen executable gives the strongest useful guarantee without understanding every project. The cost includes unrelated build failures as well as time. |
| **D03** | Keep | A target name identifies what CMake builds and works with ordinary CMake commands. File names can differ from target names and coincide across folders. Specify the candidate set in the project interface. |
| **D04** | Keep with a precise, conservative definition | Automatic selection is valuable for the ordinary application-with-tests case. Use direct test registrations for the current configuration. Do not infer intent from names, installation rules or paths. Refuse uncertainty and retain the explicit override. |
| **D05** | Keep | The delimiter protects both build options and application arguments. It prevents a misplaced build option from silently running the wrong configuration. Make the first separator and the treatment of help explicit. |
| **D06** | Keep | The caller knows what a relative file argument means. The application should see the caller's environment. Preset settings can still govern configuration, building and required discovery. A developer needing runtime variables can supply them in the shell. |
| **D07** | Keep and correct the reason | Process replacement provides the strongest terminal, job-control, PID and exit-status behavior. It also avoids a supervising process for a long-running server. Signal dispositions, output flushing and the handover of the lock still need deliberate handling. |
| **D08** | Keep and clarify | The separate output streams make the command useful in scripts and pipelines. Use the destination of build output to decide progress verbosity. State the dry-run exception and keep stdout clean on failures. |
| **D09** | Keep and rewrite the reason | Changing sanitizer runtime options would make the same executable behave differently from a direct start. A sanitizer report can coexist with status 0. Explain that limitation instead of assuming somebody reads the report. |

I would also revise the **Undo** column. D04, D06, D07 and D08 are marked easy to undo. Once released, they affect which program runs, the meaning of relative paths, process supervision and the format of piped data. Scripts will depend on all four. They are expensive public behavior changes.

### Alternatives considered for D04

| Approach | Assessment |
|---|---|
| Always require a name when there are several executable targets | Very simple and predictable, but needlessly inconvenient for the ordinary Qt application with many tests. |
| Prefer the only executable with an installation rule | Installation is optional. Some projects also install helpers, examples and tests. A rule for installation does not identify the intended application. |
| Prefer names matching `project()` or exclude names beginning with `tst_` | Guesses from conventions that the project does not require. |
| Ask the user interactively | Makes automation harder and can consume input intended for the application. |
| Use direct CTest registrations, with an explicit override | Best balance of existing project information, daily convenience and honest behavior when the choice is uncertain. |

I would choose the last approach.

## 6. What can go

The specification is already fairly short. I would remove repetition selectively.

| Place | Recommendation |
|---|---|
| `Run`, lines 8–9 | Shorten the inherited build behavior to a reference. Retain the additional target and the prohibition on launching after failure. |
| `Error in the code`, lines 15–17 | Keep the scenario because the old executable is an important regression case. Remove the repeated assertions about compiler messages and the `devflow4qt:` prefix. |
| `Only program` and `Program of a test`, lines 31–37 | Keep both. They establish the difference between automatic and explicit selection. |
| `Plugin of the project`, lines 19–21 | Keep. It is the main observable justification for D02. |
| `Program after a change`, lines 11–13 | Can be combined with the stronger stale, excluded-example scenario in C1. The ordinary incremental rebuild is already covered by `build`. |
| `Ctrl-C`, `Request to terminate` and `Crash`, lines 98–104, 117–119 | Keep. They test different observable consequences of D07 that the general stopping requirements do not cover. |
| `Program for another computer`, lines 121–123 | Rename to “Operating system refuses the program”. An unsupported cross-compiled project is unnecessary for this test. |
| `Variables`, lines 90–92 | Combine caller variables, preset variables and the absence of a display into one stronger scenario. |
| `New clone`, lines 139–141 | Keep the unknown-program notice and absence of an invented command. The general prohibition on dry-run changes is already in `cli`. |
| D09 | Keep the decision and explain it in help. No separate sanitizer requirement is needed. |

I would avoid adding options for a working directory, environment assignments, executable paths, automatic selection by installation rules, skipping the build, or a runtime timeout. The present use cases do not justify them.

## 7. Project interface and testability

The proposal correctly names `docs/project-interface.md` as affected. I would make the intended amendment explicit before approval.

### Suggested project-interface text

> The programs of `run` are the executable targets that CMake generates build rules for in the chosen configuration. Their names and the paths of their executable files come from the file API of CMake. Imported programs, aliases and custom targets do not count. A program may be outside the default target and need no rule for installation.
>
> For an automatic choice, `run` leaves out programs registered directly as commands of tests in CTest for this build type. Programs started indirectly by a script or another executable cannot in general be recognized. The user can always name an executable target explicitly.

This distinction matters with newer CMake versions. In a saved CMake 4.4.5 reply I inspected, the ordinary target list contained the project's executable, while `abstractTargets` also contained imported Qt executables such as `moc`, `rcc` and `uic`. Looking for `EXECUTABLE` indiscriminately across the reply would produce an incorrect candidate list.

### Consequences for the later design and tests

These are observations about existing infrastructure, without prescribing a design.

- `build.py:186–237,289–375` already provides useful places for selection before and after building. The existing `Steps` interface does not directly express changing the targets of the build command.
- `ctest.py:86–100,358–369` does not retain test commands. Its existing list of test names is insufficient evidence for executable selection.
- `process.py:234–264` deliberately gives managed build processes empty input and their own session. Those are unsuitable properties for the final application.
- `cli.py:250–295` currently treats words after `--` as names for commands that accept names. `run` requires a different interpretation.
- `suggest.py:62–85` currently represents names and labels. Offered `run` commands must preserve the application arguments and their separator.
- `tests/rules.py` assumes the four tool statuses, a final tool message, and timing for completed commands. Those checks remain appropriate before successful process replacement. Applying them to arbitrary program output and statuses would reject correct behavior.

I would prioritize scenarios for stale excluded executables, stale test registrations, failed discovery, a closed output pipe, a silent application returning 3, and safe recovery advice before adding further ordinary success cases.

## 8. What I tried and what I reasoned through

### Checked directly

I read the requested requirements, decision records, project rules, development guide and implementation context. I also inspected the relevant local CMake documentation, Google Test discovery module, existing test cases and saved project experiments.

I performed small, isolated, read-only process experiments with Python 3.12.3.

| Experiment | Observed result |
|---|---|
| Signal dispositions after starting a program directly | Neither `SIGPIPE` nor `SIGXFSZ` was ignored. |
| Signal dispositions after ordinary Python `execve` | Both were ignored. |
| Signal dispositions after restoring their defaults | Matched the direct invocation. |
| Writer with a reader that closes early | Direct execution ended from signal 13. Plain Python replacement returned 1 and printed a broken-pipe diagnostic. Restoring `SIGPIPE` restored termination by signal 13. |
| Process replacement and termination | The process number stayed the same. Termination by `SIGTERM` was observed by the parent as signal 15. |
| Application exit statuses | Ordinary exits with 2, 3, 42 and 139 survived process replacement unchanged. |
| POSIX shell argument replay | Spaces, empty arguments, a second separator, option-looking arguments, literal shell characters and a newline survived quoting and replay. A newline in an argument needed more than one physical output line. |
| Saved CMake 4.4.5 file API reply | Confirmed the distinction between ordinary executable targets and imported executable entries under `abstractTargets`. |

The newline experiment gives one further reason to speak of a *printed command* rather than insist that every possible invocation occupies one physical line.

### Reasoned through without running

I did not configure or build projects, invoke CTest against a project, run the repository test suite, or run OpenSpec validation. Those operations can create or modify files and caches.

The following conclusions therefore come from the specifications, existing code, documentation, saved evidence and the experiments described in the request.

- Target selection on fresh and previously built projects.
- Excluded executables, plugins and QML modules.
- Stale and dynamically discovered tests.
- Recovery commands that remove build folders.
- Real Qt windows and sanitizer behavior.
- Interactive terminal job control and concurrent builds during a long-running application.
- The behavior of the future `run --help`, which does not yet exist.

I found no reason to change the accepted exit-status decision, introduce a runtime dependency, or require project-specific configuration.

**The most important change before approval is to guarantee that the executable actually selected is up to date, including when the user gives no name.** The next is to define exactly what the tool can establish from CTest and what it does when that information is uncertain. Those two changes preserve the useful simplicity of `devflow4qt run` without promising knowledge that CMake and CTest cannot provide.
