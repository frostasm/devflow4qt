---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 922b07d0b7f3b2bac4be0eac54fabbfea0d39f75
---

# Second review of the requirements of `devflow4qt run`

**Result:** no critical finding, 3 important and 5 minor ones. The new rule of D04 is better than the choice by CTest, and I would keep it. The exception for downloaded sources is worth its place, but it is drawn at the wrong border.

**Tried:** nothing was run, because building and configuring write files.
- **Read:** the change, the first round, `cli`, `build`, `test`, the code, your probes in `run-questions`, and the CMake 3.28 documentation of the file API and `FetchContent`.
- **Thought through:** every example below.

## Important

### I1. A library in the source tree is started as if it were the application
**Place:** "Chosen program", last sentence; D04.

**Problem:** The exception looks at where the sources lie, and only the build folder counts. The same library, brought in another usual way, is not covered:

| How the library comes | Its folder of sources | Without a name |
|---|---|---|
| `FetchContent`, default | `build/dev/_deps/…` | `app` is started |
| git submodule with `add_subdirectory()` | `third_party/…` | **the program of the library is started** |
| `FETCHCONTENT_BASE_DIR`, `FETCHCONTENT_SOURCE_DIR_<NAME>`, or a source cache of CPM | outside of the project | **the program of the library is started** |

**Example:** `app` has no rule for the installation. The submodule `third_party/flatbuffers` has one for its `flatc`. `devflow4qt run` starts `flatc`. Only the printed command shows it. One developer who sets `FETCHCONTENT_SOURCE_DIR_LIB` also gets another program than the rest of the team.

**Is the exception worth it?** Yes. Without it, `app` beside a fetched `flatc` or `protoc` would start the wrong program, or always end with 2. `cli` already treats `.git` as the border of a project, and the same border works here.

**Text:**
> Without a name, only programs of the project itself SHALL count: the folder of their `CMakeLists.txt` is in the folder of the project and not in the build folder, and no folder on the way down to it holds a `.git`.

**Scenario:** add to "Program of a downloaded library": "…also when the library is a git submodule, or `FETCHCONTENT_SOURCE_DIR_LIB` names a folder outside of the project".

- A library that was copied into the project without `.git` stays a gap. The help should say so.
- D04 does not mention the exception at all. The owner has to see it there.

### I2. A project with only programs of others has no answer
**Place:** "No such program", against "Chosen program".

**Problem:** The programs of a project include the downloaded ones, but these count only when they are named. With only such programs, none of the three cases of "No such program" applies: there is a program, and there are not several that could be meant.

**Example:** a library fetches `helper` and has its own example switched off. `devflow4qt run` finds nothing to start. No status is defined, and "the project has no program" would be wrong, because `devflow4qt run helper` works.

**Text:**
> When the project has no program with the given name, or without a name not exactly one that counts, the tool SHALL end with 2 after configuring and before building. The last line SHALL say what helps: at most ten names that can be given, those that count first, or, when there is none, that an option of the project can switch programs on.

### I3. "No other open file" breaks files that the caller hands over
**Place:** "Start of the program", first sentence.

**Problem:** The sentence contradicts itself. A program that is started by its path keeps the open files of the shell.

**Example:** `devflow4qt run app -- <(sort a.txt)`. Bash hands over `/dev/fd/63`. By the requirement the tool has to close it, so `app` cannot open its argument. `build/dev/app <(sort a.txt)` works.

**Text:** replace "and no other open file" with:
> …and the other open files that the caller has handed over, but none that the tool has opened.

**Scenario:** "WHEN `devflow4qt run app -- <(echo text)` runs in bash, THEN the program reads `text` from this file".

## Minor

### M1. Two promises about the process that nobody can always keep
**Place:** "Start of the program", scenario "Crash".

- **"The process that the caller has started":** with `uv run devflow4qt run`, which `docs/project-interface.md` suggests, this process is uv, and the tool is its child. The shell then sees the end of uv.
  **Text:** "The process of the tool SHALL become the program". Add to the scenario "Crash": "…when the shell has started the tool itself".
- **"The signals as the caller has set them":** Python ignores `SIGPIPE` and `SIGXFSZ` before the first line of the tool runs. The tool cannot tell afterwards whether the caller had ignored them too, for example with `trap '' PIPE`.
  **Text:** "…with the signals as the caller has set them; `SIGPIPE` and `SIGXFSZ`, which Python changes, get their default".

### M2. The exception in `cli` is too wide
**Place:** `specs/cli/spec.md`, "Details of a run".

**Problem:** "Not for a program that `run` starts" also covers CMake and Ninja, which `run` starts too.

**Example:** `devflow4qt run --verbose` could leave out how long the build took, and still fulfil the text.

**Text:** "…its status and duration SHALL follow, except for the program of the project that `run` starts."

### M3. Corrections that `verdicts.yaml` calls taken over, but that are not in the text
| First round | Missing | Example |
|---|---|---|
| Sonnet M1: at most ten names | no limit in "No such program" | a misspelled name in a project with 100 tests prints 100 names (text in I2) |
| Sonnet M1: `run notes.txt` | the last line names programs, but not `--` | the user does not learn how to hand over a file |
| Sonnet M1: offered commands | `cli` keeps only "the options of the run" | `run player -- a.wav` ends with 3 for want of a Qt, and the offered command may lack `player` and `a.wav` |
| Sonnet I8: locale | no scenario | Python sets `LC_CTYPE` itself in a container without `LANG`, and no test would notice |

**Text:**
- "No such program": "For a name that does not exist, the last line SHALL also say that arguments of the program stand after `--`."
- "Folder that has to be removed": "Every other command that `run` offers SHALL keep the name and the arguments of the program."
- Scenario "Folder and variables": add "no variable of the locale is set" and "the program gets none".

### M4. "Rule for the installation" is narrower than it sounds
**Place:** "Chosen program", D04.

**Problem:** By the documentation, the file API gives a target its installation from `install(TARGETS)`. A program that is copied with `install(PROGRAMS $<TARGET_FILE:app> …)` appears only as a path in the rules of a folder.

**Example:** `app` is installed this way and `helper` with `install(TARGETS)`. `devflow4qt run` starts `helper`. This is rare, so a clear sentence is enough.

**Text:** for `docs/project-interface.md` and the help: "A program counts as installed when the project names it in `install(TARGETS)`."

### M5. The help is promised only in `decisions.md`
**Place:** D06, D09, D10.

**Problem:** Three decisions rest on "the help says so", and two notices were rejected for this reason. No requirement asks for it, so it can get lost without a failing test.

**Text:** one scenario:
> **Help:** WHEN a user reads `devflow4qt run --help`, THEN it says which program starts without a name, that options before `--` belong to the tool, that the program gets neither the variables of a preset nor a platform for windows, and names `UBSAN_OPTIONS=halt_on_error=1`.

## Your questions

1. **Wrong program without a word:** I1 is the ordinary case, and M4 a rare one. Two more follow from the rule, and I would accept both:
   - An installed `viewer` hides a new `server` that has no rule yet.
   - A library whose only program is a test starts this test.

   The printed command shows the program in both cases, and `--verbose` has to say where the choice comes from, by `cli`.
2. **First round:** both critical findings are corrected. The program is always built, and the offered command that removes a folder starts nothing. Output, dry run, stopping and the refused start are settled too. M3 lists what is missing. The corrections brought in I2 and M2. I found no contradiction to `build`.
3. **Promises and gaps:** I3 and M1 are the promises that cannot be kept as written, and I2 is the case without an answer. The promise not to start after a request to stop can be kept, but the scenario "Stopped before the start" tests only a signal during the build. The short time after the last build step needs a test of its own.
4. **What can go:**
   - The scenario "Example of a library": a single program without a rule is already in "Program of a downloaded library".
   - "Several programs without an installation" can be one more `AND` in "Several programs".
   - Everything else earns its place.
