---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: 089d673fc16d1175626a742abe4474298a7b788b..81f2242bc5eb96ac061f6f6619d6259e1513c437
---

I've finished reading the workflow, the scripts it calls and the documents. Here is the report.

# Review of `0002-github-ci` (089d673..81f2242)

No critical findings: I found nothing that must fail on GitHub. One finding is important, and removing the `concurrency` block fixes it and finding 2.

This was a read-only review. I ran no group, and I had no access to GitHub or its documentation. "Confirmed" means the repository or the semantics of Git show it. Where a finding rests on my knowledge of GitHub, uv or an action, it says so.

## Confirmed findings

### 1. Important: a cancelled run can lose the only scan that would see a secret
**Where:** `.github/workflows/ci.yml:10-13`; the same claim is in `design.md:8`.

**Problem:** The comment says that a newer push makes the older run useless. That holds for an ordinary push, because the old commits stay in the history. It does not hold after a force push: the replaced commits are no longer reachable, so the new run cannot scan them.

**How it shows:**
1. An agent without hooks pushes a commit with a secret.
2. It then amends or rebases and force-pushes before the scan is done.
3. The first run is cancelled and the second is green. Nobody learns that a published secret has to be replaced, which `DEVELOPMENT.md:164` requires.

Force pushes will be routine: the branch `feat/0001-add-cli` prescribes a rebase and `git push --force-with-lease` before a merge (its `DEVELOPMENT.md:136`).

**Smallest fix:** Delete the `concurrency` block and the last sentence of `design.md`. By the design's own figures a run is short, so cancelling saves little.

### 2. Minor: "every commit of main keeps its result" is not true
**Where:** `.github/workflows/ci.yml:10`; `design.md:8` says only that runs of `main` are not cancelled.

**Problem:**
- `cancel-in-progress: false` protects only the run in progress. By default GitHub keeps one waiting run per group, and a newer one cancels it (from my knowledge of GitHub).
- A push with several commits starts one run, for the last commit only.

**How it shows:** With three quick pushes to `main`, the second run is cancelled while it waits.

**Smallest fix:** The same as for finding 1. If cancelling on branches has to stay, give each run of `main` a group of its own: `ci-${{ github.ref == 'refs/heads/main' && github.run_id || github.ref }}`. That does not fix finding 1. In both cases, do not promise a result for every commit.

### 3. Minor: the hook "no secrets (betterleaks)" passes in CI without checking anything
**Where:** `.github/workflows/ci.yml:33-34`, `.pre-commit-config.yaml:32-37`, `scripts/check_commit.py:228-231`, `DEVELOPMENT.md:118`.

**Problem:** The hook reads `git diff --cached` and ignores `--all-files`. In a fresh checkout nothing is staged, so it searches an empty text. `private-text` passes too, because the lists are not on the runner. That is intended, but the CI section does not say it.

**How it shows:** The log reports both hooks as passed. The history group covers committed secrets, so this is a misleading result and not an open gap. Nothing in CI covers private text.

**Smallest fix:** Skip both hooks in this group: `SKIP=secrets,private-text uv run --locked prek run --all-files`. Add to `DEVELOPMENT.md:121` that private text is checked only on the computer.

### 4. Minor: the project structure still speaks of one job
**Where:** `DEVELOPMENT.md:53`, "the CI job on GitHub Actions".

**Smallest fix:** "the CI jobs on GitHub Actions".

## Assumptions to check

### 5. Minor: the history scan may print the text around a secret in the public log
**Where:** `.github/workflows/ci.yml:26-29`. The command is older than this change.

**Problem:** `scripts/check_commit.py:177` says that what betterleaks prints for people repeats the text around a secret. The hook therefore hides that output, although it uses `--redact` too. CI shows the same kind of output directly. The evidence is for `betterleaks stdin`; I did not see the output of `betterleaks git`.

**How it would show:** A second password on the same line that no rule recognizes would stand in the log, also after the branch was rewritten.

**Check and fix:** Run the scan on a throwaway repository with a synthetic token and a marker word beside it. If the marker appears, write the report to a file, hide the output, and print only rule, commit, file and line.

### 6. Minor: `.gitattributes` may hide a file from the history scan
**Where:** `.github/workflows/ci.yml:26-29`, `DEVELOPMENT.md:116`.

**Problem:** The staged hook passes `--text` and `--no-textconv` to Git because attributes can hide a change. The history scan leaves the call of Git to betterleaks, and I could not see whether it does the same.

**How it would show:** A pull request with `*.py -diff` in `.gitattributes` and a secret in a Python file gets a green scan.

**Check and fix:** Repeat the case of `test_attributes_do_not_hide_a_secret` with `betterleaks git`. If it passes wrongly, write `* diff` to `.git/info/attributes` before the scan, because that file takes precedence.

### 7. Minor: the cache probably brings almost nothing
**Where:** `.github/workflows/ci.yml:51`. The setting is older than this change.

**Problem:** As I know `setup-uv`, it removes downloaded wheels before it saves the cache on GitHub's runners. The development tools come as wheels, so they would be downloaded each time anyway. All four jobs also use the same key: one saves, and the others only report that the key is taken. If pruning is off in this version, the job that finishes first decides the content. That could be `package`, which has no development tools.

**How it would show:** The second run still downloads the tools. No job fails.

**Smallest fix:** Look at the log of the second run. If this is so, set `enable-cache: false`.

## What could be left out

- The `concurrency` block (findings 1 and 2).
- The cache, if finding 7 is confirmed.
- One of two runs for a branch of this repository with an open pull request: `push` and `pull_request` start four jobs each. They test different commits, so this costs only time.

## Checked by reading, without remarks

- **Shell:** the default Bash on GitHub stops at the first failing command, and there are no pipes. The quoting is right, and `$RUNNER_TEMP` and `$GITHUB_WORKSPACE` are expanded by the shell.
- **Wheel:** `dist/` is ignored by Git, so a fresh checkout has exactly one wheel for the glob. The command starts from that wheel, outside of the repository.
- **Checkout:** `fetch-depth: 0` gives the full history, and a detached checkout does not disturb the scripts. In a pull request, also from a fork, the merge commit has the commits of the pull request as ancestors.
- **Groups for `concurrency`:** a fork's branch named `main` does not collide with `main`, because a pull request has its own ref.
- **Security:** `contents: read`, no stored credentials, no secrets, no `pull_request_target`. `matrix.run` contains only fixed text from the workflow.
- **Pull requests from strangers:** they can change the workflow and the checks themselves, so a green result does not replace reading the diff. That is inherent in `pull_request`.
- **Documents:** the groups in `DEVELOPMENT.md` match the workflow. Task 1.4 is rightly open. The commit carries `Generated-by`.

## Limits of the check

- I did not repeat the runs in fresh clones, actionlint or zizmor.
- I did not check that the pinned SHAs belong to the versions in their comments.
- I did not run `openspec validate`, so `skip_specs: true` is unchecked.
- The behavior on GitHub stays unproven until the first run.
