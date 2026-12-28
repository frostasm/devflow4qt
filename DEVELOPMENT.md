# Development

## Prerequisites

Linux x86_64, git and uv 0.11.16 or newer are required. uv installs Python 3.12 when missing.
Every other development tool, including prek 0.5.7, comes from the pinned dev dependency group.
Some tests compile C and C++ with GCC. Most need no Qt, because they use small stand-ins for one; see
[Tests and coverage](#tests-and-coverage) for those that need it.

## Toolset

All tools are pinned in the `dev` dependency group of `pyproject.toml` and run through
`uv run --locked <tool>`; nothing is installed globally except uv and git.

| Tool | Purpose | Configuration |
|------|---------|---------------|
| uv | environment, `uv.lock`, builds (`uv build`, backend `uv_build`) | `pyproject.toml`, `.python-version` |
| ruff | linting and formatting | `[tool.ruff]` |
| typos | spelling in code, comments, docstrings and documentation | `[tool.typos]` |
| ty | type checking | `[tool.ty]` |
| mypy (`--strict`) | second, strict type checker | `[tool.mypy]` |
| pytest, pytest-cov, coverage | tests and branch coverage (threshold 95%) | `[tool.pytest]`, `[tool.coverage.*]` |
| pytest-xdist | tests at the same time: `uv run --locked pytest -n 4` | |
| Hypothesis | the search for mutations that no test notices expects it; no test uses it yet | |
| prek | hooks for commits, their messages and pushes | `.pre-commit-config.yaml` |
| betterleaks | scan for secrets, as a commit hook and in CI | |
| `scripts/check.py` | the one full check used by people, agents and CI, and by the hook for pushes | [Check everything](#check-everything) |
| `scripts/check` | executable wrapper that runs `scripts/check.py` | |
| `scripts/check_commit.py` | texts, messages and secrets, for the commit hooks | |
| `scripts/private_text.py` | text from private lists, for the commit hooks | [Private text](#private-text) |
| `scripts/check_scenarios.py` | every scenario of the requirements has a test, a step of the full check | [Tests and coverage](#tests-and-coverage) |
| `scripts/check_release_tag.py` | validates a release tag against the version | |
| `scripts/qt_commands.py` | writes the keywords of the CMake commands of Qt for `format` | [Commands of Qt](#commands-of-qt) |
| `scripts/try_hooks.py` | takes both hooks into a sample project with prek, and tries a commit and a push, for the CI | |

## Typical workflow

1. `uv sync --locked`, then `uv run --locked prek install` once per checkout (see
   [Set up a fresh checkout](#set-up-a-fresh-checkout) for when to skip it).
2. Agree on the requirements first when a command changes, as [openspec/README.md](openspec/README.md)
   says. Change behavior together with its tests; a bug fix comes with a test that reproduces the
   bug.
3. Run `uv run --locked pytest -k <name>` while working.
4. Stage the change and run `uv run --locked prek run`; review and stage what the hooks fixed.
5. Run `uv run --locked scripts/check.py`; it must pass before a change is done.
6. Commit (see [Commits](#commits)).
7. To release, follow [Releasing](#releasing).

## Project structure

- `src/devflow4qt/`: the typed package, its `__version__` and `py.typed`.
- `src/devflow4qt/cli.py` and `__main__.py`: argparse command `devflow4qt`. `build.py` is the command
  `build`; `testing.py` is `test` and `running.py` is `run`, which add their steps to those of `build.py`;
  `formatting.py` is `format`. The first line of every other module says what it is for.
- `src/devflow4qt/data/`: the versions of the programs that the tool installs, the keywords of the commands of Qt, and the files
  that CMake and the Python of gersemi run.
- `tests/`: `test_build*.py`, `test_test*.py`, `test_run*.py`, `test_format.py`, `test_format_*.py` and
  `test_formatting.py` start a command and look at what it prints and
  leaves; the others test one module, a script or the commit hooks. Helpers for more than one file are in `support.py` and
  `processes.py`, and the samples of `format` with their helpers in `samples_format.py`.
- `tests/data/*.pict` and `*.tsv`: combinations that [PICT](https://github.com/microsoft/pict) has chosen. Each
  model says how to make its table anew. There are two kinds. `build.tsv`, `test.tsv` and `run.tsv` have the
  options of a command and the states of a project, and no result: every row has to keep the general rules of
  `tests/rules.py`, which hold for any command; a program that `run` starts is compared with the same program started
  alone. `format.tsv` has the arguments of `format` and the states of its files and settings, with the rules of
  `tests/format_rules.py`; what a formatter makes of a file is compared with this formatter started alone. `qt.tsv`
  has parameters that act on each other, here build folder, named Qt and project, and the expected results in it are
  written by hand.
- `scripts/check.py`: the full check, also run by the executable wrapper `scripts/check`;
  `scripts/check_commit.py`: the checks of the commit hooks for texts, messages and secrets;
  `scripts/private_text.py`: the check of the commit hooks for text from private lists;
  `scripts/check_scenarios.py`: the comparison of the scenarios with the tests;
  `scripts/check_release_tag.py`: release-tag validation;
  `scripts/qt_commands.py`: [the keywords of the commands of Qt](#commands-of-qt);
  `scripts/try_hooks.py`: a sample project that takes both hooks from a checkout.
- `pyproject.toml` and `uv.lock`: metadata, dependency pins and reproducible resolution.
- `.pre-commit-config.yaml`: the hooks for commits and pushes.
- `.github/workflows/ci.yml`: the CI on GitHub Actions.
- `AGENTS.md` and `CLAUDE.md`: short notes for coding agents that point to this guide.
- `docs/decisions/`: the decisions behind the tool, one file each, with an index.
- `docs/project-interface.md`: what the tool uses of a project.
- `openspec/`: the requirements of the commands and how a change goes.
- `docs/roadmap.md`: the plan of releases.
- `docs/todo.md`: ideas for later that nobody has decided.
- `docs/known-issues.md`: known problems, including those found on unsupported platforms;
  record each one there.

## Set up a fresh checkout

```sh
git clone https://github.com/frostasm/devflow4qt devflow4qt
cd devflow4qt
uv sync --locked
uv run --locked prek install
```

Skip `prek install` when the project is a subdirectory of another repository (use that
repository's hooks) or when git has a global `core.hooksPath`, which prek refuses.
The hook records the absolute path of `.venv/bin/prek`. After moving the project or deleting
`.venv`, run `uv sync --locked` and `uv run --locked prek install` again. All worktrees of a
repository share the hooks, so install them from the main one, which stays.

## Check everything

```sh
uv run --locked scripts/check.py
```

People, agents and CI use this command. `./scripts/check` is an equivalent wrapper for
tools that expect an executable at that path; it runs the same command from the project root
with the same arguments and exit code. The check runs locked sync, Ruff lint without fixes,
Ruff format verification, typos, the comparison of the scenarios with the tests, ty, strict mypy, tests with coverage collection, then coverage reporting.
It changes neither source nor configuration nor `uv.lock`; ignored caches are allowed.
Sync failure stops immediately; other independent checks continue and are summarized.
Coverage reporting is skipped after failed tests.

Each step prints `==> <label>: <command>` before it runs; the labels are `sync`, `lint`,
`format`, `typos`, `scenarios`, `ty`, `mypy`, `tests` and `coverage`. The last line on standard output
is `All checks passed.` or `Failed steps: <labels>`, with the failed steps in run order. Exit codes are
0 for success, 1 for failed checks and 2 for invalid command-line usage. uv may reject a stale lock
before the script starts, using its own exit status. `--help` lists the accepted options. Ctrl-C stops
the running step and every process of its process group before the check exits, within
about 30 s; an interrupted check prints no summary line. SIGTERM and SIGHUP do so too, with exit
codes 143 and 129; a signal that was ignored, such as SIGHUP under `nohup`, stays ignored. The step
gets SIGINT, SIGTERM and SIGKILL in turn, each with about 10 s to end; a further request ends this
wait, unless it comes together with the first one, which decides how the check ends. Keep these
lines, labels and exit codes stable: CI logs and tools that run `./scripts/check` rely on them.

A check without an option always runs everything. After all steps have passed, it saves a fingerprint
of what it has checked and the time in `full-check.json` in the common folder of Git, which all
worktrees share; it keeps the last 20. The fingerprint covers every file that Git tracks or would add,
the version of Python, the platform and the variables whose names begin with `DEVFLOW4QT_`; the other
tools are named in `uv.lock`, one of those files. It does not depend on the commit, the branch, the
index or the folder of the checkout. There is none with a symbolic link that leads out of the checkout
or a repository inside of it. A failed check also takes the earlier passes of the same files off the
record; an interrupted one saves and removes nothing. Nothing is saved when the files changed during
the check: it compares their content, size and times of change before and after, so a file that comes
and goes again between these two looks stays unseen.

With `--unless-passed`, which only the hook for pushes uses, the check runs nothing and ends with 0
when the same fingerprint has passed within the last 12 hours, and says so in one line. Otherwise it
runs everything. The fingerprint does not see ignored files, other programs of the computer, such as
compilers, or other variables, such as `PATH`: after such a change run the check without the option.
When the record cannot be changed or a result is not saved, one line on standard error says why, and
the exit status stays.

Ruff formats the Python code blocks of Markdown files too (```` ```python ```` fences), so the
check reports an unformatted block in `README.md` or another document; the Ruff hooks format
only `.py` and `.pyi` files, not Markdown. `uv run --locked ruff format <file>` fixes
a flagged document. To keep the project's Markdown as written, add `exclude = ["*.md"]` under
`[tool.ruff.format]` (Ruff's linter does not read Markdown); whether to do so is decided per
project.

## Continuous integration

GitHub Actions runs `.github/workflows/ci.yml` on every push and pull request, with read-only
permissions and no secrets. Independent groups run at the same time, each in a job of its own on
Ubuntu 24.04 with Python 3.12, so a result comes as soon as the slowest group is done:

| Group | What it does |
|---|---|
| secrets in the history | betterleaks reads all commits, with merges and messages |
| full check | `./scripts/check` |
| hooks on all files | `prek run --all-files`, because a hook on a computer can be missing or skipped |
| package | builds the package and starts the command from it, outside of the repository, also to format and check a small project, and takes both hooks into another one |
| real Qt | the tests with the mark `qt`, with the Qt 6.4 of Ubuntu 24.04 and Qt 6.8.3 of the official installer |

The rules for commit messages and the private lists are checked only on the computer. A new group is one more entry in
the matrix of the workflow; it may not need the result of another one.

The check syncs the locked environment itself and fails on a stale `uv.lock`. The actions are
pinned to full commit SHAs, each with its version in a comment: when updating one, change both.
To test newer Python versions as well, add the commands of [Python versions](#python-versions).

## Branches

`main` is the only branch that stays, and the full check passes on each of its merges. Its history is never rewritten.

1. A task gets a branch from `main`, named after its type and its [change](openspec/README.md): `feat/0001-add-cli`. A small correction has no
   number: `fix/<name>`. A branch starts from another one only when the task cannot do without it.
2. The history of a branch is linear, without merges in it. Before the merge, rebase the branch onto `main`, run the full check, and have it reviewed. A branch that was pushed already is
   replaced with `git push --force-with-lease`.
3. Merge with `git merge --no-ff` and without squashing: the commits say who wrote and who reviewed a change. Then remove the branch with
   `git branch -d`.
4. A release is a tag on `main` (see [Releasing](#releasing)). There are no branches for releases.

The maintainers need no pull request for this. Everybody else is welcome to open one.

## Commits

Commit messages follow Conventional Commits in English (`feat: …`, `fix: …`, `docs: …`);
commit trailers are allowed, and those that name AI agents and reviewers are defined in
[AGENTS.md](AGENTS.md#commit-trailers). Update `CHANGELOG.md` for user-visible changes in the same
commit.

## Commit hooks

Git hooks are managed by [prek](https://github.com/j178/prek), a pre-commit compatible hook
runner, and configured in `.pre-commit-config.yaml`. `prek install` registers the hooks for
commits, merges, commit messages and pushes in `.git/hooks`; `uv run --locked prek run` runs those of a
commit on the staged files by hand. The hooks call the project's own pinned tools through uv, so they
use the same tool versions as the full check. If this project is a subdirectory of another
repository, skip `prek install` and rely on that repository's hooks. The hooks:

- nothing private in files and messages: working files of agents, paths of a home folder, private
  keys and secrets are refused. In an example write `/home/user/`. The hook names the file, the line
  and the kind of a secret, never its text, and a comment such as `gitleaks:allow` does not switch it
  off;
- text from your own [private lists](#private-text) is refused in files, file names and messages;
- English only: Cyrillic letters in files, file names and messages are refused;
- the message of a commit follows Conventional Commits, and its trailers have the form that
  [AGENTS.md](AGENTS.md#commit-trailers) describes (see [Commits](#commits)). Beside those of
  `AGENTS.md` it knows `Co-authored-by` and `Signed-off-by`. Any other trailer that ends in `-by` is
  refused, because it is most often a typing error;
- the syntax of YAML, TOML and JSON, conflict markers and files above 500 KiB are reported,
  spaces at the end of lines and the end of files are corrected. Two spaces at the end of a line
  of Markdown stay, because they are a line break;
- `ruff check --fix` and `ruff format` on staged Python and stub files (lint fixes before
  formatting) rewrite the files they fix;
- `typos` on staged text files only reports misspellings and never rewrites a file, so fix them
  yourself or add the word to the exceptions described in [Spell checking](#spell-checking);
- the full check runs before a push, unless it has just passed for the same files (see
  [Check everything](#check-everything)). It checks the files of the working tree, so commit or stash
  other changes first.

A secret that was committed or pushed counts as known to others: replace it first, then clean up.

1. Before committing, stage the intended files and run `uv run --locked prek run`.
   Review fixes with `git diff`, stage them with `git add` (`git add -p` for part of a file),
   check what will be committed with `git diff --cached`, then commit.
2. If a commit fails because hooks changed files, review and stage the fixes, then commit again.
3. If hooks report errors they cannot fix (including typos), fix the file yourself and stage it
   before retrying; do not retry an unchanged commit.
4. If autofixes conflict with unstaged changes in the same files, prek restores the original
   index and working tree and rejects the commit. Reconcile this case manually: set the
   unstaged changes aside with `git stash push --keep-index -- <files>`, run
   `uv run --locked prek run`, review and stage fixes, commit, then `git stash pop` and resolve
   conflicts. Review the resulting diff before continuing.

Never bypass hooks with `--no-verify`.

### Private text

The repository is public. Names that must not get into it, such as those of customers or of internal
hosts, stand in lists that stay on your computer. Both lists are optional, and without them the hooks
pass:

| List | File |
|------|------|
| yours, for all repositories | `~/.config/block-private-text/denylist.txt` (`$XDG_CONFIG_HOME` instead of `~/.config` when it is set) |
| for this repository and its worktrees | `.git/info/private-denylist` of the main worktree |

```text
# customers
acme
Big Customer

# internal hosts
re:\w+\.corp\.example\.com
```

- A line is a word or a phrase, and only whole words match: `acme` finds `Acme-API`, but not `acmes`.
- `re:` begins a [regular expression of Python](https://docs.python.org/3/library/re.html#regular-expression-syntax).
- Upper and lower case are the same. When the case matters, write `re:\b(?-i:Acme)\b`.
- `!acme` in the list of the repository switches the line `acme` of your own list off there. It
  repeats that line exactly.
- A line that begins with `#` is a comment.

The hooks name the place and the line of the list, and not the text:
`notes.md:12: private text (user list, line 2)`. They read one line at a time, so they miss a phrase that
is wrapped: prefer one distinctive word. Of a binary or UTF-16 file they check only the name. In
messages they expect Git's usual comments, which begin with `#`.

Not every commit starts the hooks: a rebase and a cherry-pick do not, and a merge with conflicts
checks only the files that you resolved. So check all files before a push, and after a change of a list:

```sh
uv run --locked prek run private-text --all-files
```

## Tests and coverage

```sh
uv run --locked pytest
uv run --locked pytest -k version
uv run --locked pytest --cov
```

The tests with the mark `qt` use two real Qts and are skipped without them. Name their folders in
`DEVFLOW4QT_TEST_QT`, the older one first:
`DEVFLOW4QT_TEST_QT=/usr:~/Qt/6.8.3/gcc_64 uv run --locked pytest -n 4 -m qt`. The group `real Qt` of
`.github/workflows/ci.yml` names the packages of Ubuntu 24.04 that they need; it sets
`DEVFLOW4QT_NEEDS_QT=1`, with which a missing Qt fails these tests instead of skipping them.

Plain pytest runs no coverage measurement or threshold check. `pytest --cov` collects and
reports coverage and fails below the configured threshold. The full check separates collection
(`pytest -n auto --maxprocesses 8 --cov --cov-report= --cov-fail-under=0`) from `coverage report`.

`[tool.coverage.run]` enables branch measurement and `source_pkgs = ["devflow4qt"]`, also in the processes that a test
starts. Code that only the keeper itself runs is not seen, because it runs in an isolated Python.
Only package code counts; tests and scripts do not. Modules that no test imports show as 0%.
When renaming the package, update `source_pkgs`. `[tool.coverage.report] fail_under = 95`
is the threshold that the owner has chosen: change it deliberately, record why, and obtain the
owner's consent before lowering it.

A test that shows a scenario of the [requirements](openspec/README.md) names it. The full check fails when a scenario in
force has no test, or when a mark names none:

```python
@pytest.mark.scenario("build", "First build")
def test_first_build() -> None: ...
```

## Spell checking

```sh
uv run --locked typos
```

typos reports misspellings in identifiers, comments, docstrings and documentation, and is part of
the full check. It only reports; do not run it with `--write-changes` unless you review the diff.
It also runs as a commit hook on staged text files (see [Commit hooks](#commit-hooks)), with
`--force-exclude`, so the exclusions below apply to staged files as well.

Manage exceptions in `[tool.typos]` of `pyproject.toml`; the hook and the full check read the
same configuration:

- A correct word that is flagged (a name, a domain term, an abbreviation): add it under
  `[tool.typos.default.extend-words]` as `word = "word"`, with a comment saying what it means.
  This accepts the word everywhere in the project.
- A pattern to skip (for example a token format or an identifier prefix): add a regular
  expression to `extend-ignore-re` under `[tool.typos.default]`, with a comment saying what it
  matches. The default entry there skips short git SHAs such as `7f2ba1e`.
- A file or directory to skip: add it to `extend-exclude` under `[tool.typos.files]`; `uv.lock`
  is excluded already.

After changing an exception, run `uv run --locked typos` to confirm it takes effect. Prefer the
narrowest exception: a single word or a specific pattern rather than a whole file.
Never accept a misspelling to silence typos: fix the text. Add an exception in the same commit
as the word that needs it.

## Code style

- Typed code that passes ty and `mypy --strict`; Google-style docstrings on public API.
- Absolute imports; `pathlib` for paths; `logging` for diagnostics, `print` only for CLI output.
- Suppress a checker finding only on one line, with the rule code and a reason (see
  [Type checking](#type-checking)).

## Type checking

```sh
uv run --locked ty check
uv run --locked mypy --strict
```

Use `@override` when overriding a base method; mypy enables `explicit-override`.
Each checker uses its own suppression syntax, with a rule code and a reason on the same line:
`# ty: ignore[invalid-assignment]  # reason` or `# type: ignore[assignment]  # reason`.
ty does not honor mypy's comments. Fix the code before suppressing a finding.

## Dependencies and the lock file

Use `uv add <dependency>` or `uv add --dev <tool>`. Commit `pyproject.toml` and `uv.lock`
together. The check uses `--locked` and never repairs a stale lock; run `uv lock` intentionally
when editing dependency configuration. To update a selected resolution, use
`uv lock --upgrade-package <dependency>`.

Quality tools have exact pins: `uv lock --upgrade` leaves those versions unchanged.
Upgrade a tool with `uv add --dev <tool>==<version>`, then run the full check.

## Commands of Qt

`format` gives gersemi the keywords of common CMake commands of Qt, which `src/devflow4qt/data/qt_commands.json` holds.
`scripts/qt_commands.py` writes this file from installed Qts: CMake includes their files and calls each command, without a compiler. Run it
when a command is added to the list in the script, or for the keywords of a newer Qt. Name all the Qts whose keywords have to count, the oldest
first; the file says their versions:

```sh
uv run --locked scripts/qt_commands.py /usr ~/Qt/6.8.3/gcc_64 ~/Qt/6.10.1/gcc_64
```

What a command hands on to another function is not found this way: the script adds it by hand, with the reason. One of the tests with the mark
`qt` compares the file with the Qts of `DEVFLOW4QT_TEST_QT`. `--help` names the other options, such as `--cmake`.

## Building

```sh
uv build
```

Artifacts go in `dist/`. uv builds the sdist and then its wheel from that sdist, without
relying on `.git` metadata. Wheels have no development-tool dependencies.
Publishing to PyPI is outside this project's current scope.

## Versioning

The project follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html).

## Releasing

For the first release, replace `Unreleased` in the sole `## [0.1.0] - Unreleased` changelog
heading with the release date; keep version `0.1.0`. After that release, add a new
`## [Unreleased]` section above it for subsequent changes.

For later releases, run `uv version --bump patch` (or `minor` or `major`), which updates both
`pyproject.toml` and `uv.lock`, and rename the open changelog section to `## [X.Y.Z] - date`.
Then run the full check and commit the release changes. Tag that commit, validate the tag,
build, and push the branch with that one tag:

```sh
tag=vX.Y.Z
git tag -a "$tag" -m "Release $tag" &&
  uv run --locked scripts/check_release_tag.py "$tag" &&
  uv build &&
  git push --no-follow-tags origin main "refs/tags/$tag"
```

Each command runs only if the previous one succeeded. Naming the tag with `--no-follow-tags`
pushes no other tag, such as one left by an earlier failed attempt, even with `push.followTags`
set. The push needs the remote `origin`; add it once with `git remote add origin <repository-url>`.

Tag validation requires exactly one `v*` tag at HEAD when no argument is supplied; alternatively
pass the explicit tag. The tag must be stable `vX.Y.Z`, point at HEAD and match the static
version in committed `pyproject.toml`; both its index and working-tree copies must match HEAD.
Exit codes are 0 for a match, 1 for a failed check and 2 for usage or unavailable git/repository.
The script needs the project to be the root of its own git repository.
Build from that same commit. Publishing remains a separate future workflow.

## Python versions

The package supports Python >=3.12; `.python-version` pins development to 3.12 so tests exercise
the minimum version. Optional manual runs on newer versions can use
`uv run --locked --isolated --python 3.13 pytest`, which leaves `.venv` on 3.12.
