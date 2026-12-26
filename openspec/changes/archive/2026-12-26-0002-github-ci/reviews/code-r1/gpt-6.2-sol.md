---
reviewer: codex:gpt-6.2-sol:high
date: '2026-12-26'
commits: 089d673fc16d1175626a742abe4474298a7b788b..81f2242bc5eb96ac061f6f6619d6259e1513c437
---

## Findings

1. **Important — Parallel jobs can print a secret even when the history scan catches it.** The previous workflow stopped before running the full check and hooks when Betterleaks failed. The matrix now runs them independently. I verified with synthetic input that the configured Ruff and typos diagnostics can print a source line containing a credential verbatim. Omitting `--show-diff-on-failure` only suppresses fixer diffs. The smallest fix that restores the previous behavior is to make the history scan a prerequisite for jobs that can print source. The remaining groups can still run in parallel. `.github/workflows/ci.yml:23` · `scripts/check.py:69`

2. **Important — A pending `main` run can be canceled.** With GitHub’s default concurrency queue, `cancel-in-progress: false` protects the running workflow. If three `main` pushes arrive while the first run is active, the third replaces the pending second run. This contradicts the workflow comment and design. Include `github.run_id` in the concurrency key for `main` and keep the ref-based key elsewhere. Describe the guarantee as keeping each `main` push run, since a push can contain several commits. `.github/workflows/ci.yml:10` · `openspec/changes/0002-github-ci/design.md:8` · [GitHub concurrency rules](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)

3. **Minor — The staged-secret hook passes on an empty patch in CI.** `prek --all-files` selects tracked filenames, but this hook receives none and scans `git diff --cached`. I ran it against the clean checkout and confirmed exit zero on zero bytes of staged changes. Skip `secrets` in the CI hook invocation and name the history job as the CI secret check. The `private-text` hook can also be skipped on fresh runners, where its private lists are absent. `.github/workflows/ci.yml:34` · `.pre-commit-config.yaml:32` · `DEVELOPMENT.md:118`

4. **Minor — The history scan publishes text adjacent to a redacted match.** I used a temporary configuration passed through the environment to match harmless prose already in Git history. Betterleaks hid the match and printed neighboring text. That text can itself be sensitive. Adding `--silent` suppressed the finding output and preserved the failing exit status in the same test. `.github/workflows/ci.yml:28`

5. **Minor — Three jobs fetch history they do not use.** The full check, file hooks and package smoke test use the checked-out tree. Limit `fetch-depth: 0` to the history job to avoid three redundant full fetches per run. `.github/workflows/ci.yml:43`

## Hosted behavior to verify

- **Minor — A cold shared cache can favor the package job.** If the pinned `setup-uv` uses the same default key for all four jobs, the first successful save wins. The package job can finish first and save a cache without the locked development tools, leaving later jobs to download them even on a cache hit. This affects speed. The smallest fix is to disable caching for the package job or give it a separate suffix. I could not inspect the pinned `setup-uv` source or observe a hosted cache save. `.github/workflows/ci.yml:47`

## Checked without further remarks

- The pinned checkout action fetches the current PR merge ref, including for forks. Betterleaks defaults to scanning `HEAD` and all local non-note refs. The scan read roughly 576 KB in this checkout, and a separate test detected a commit message reachable through the second parent of an existing merge. I found no empty-scan path caused by detached HEAD.
- The package step works with GitHub’s default `bash -e`. There are no pipelines that need `pipefail`, and quoting the workspace prefix preserves spaces while allowing the wheel glob to expand. The current tree has no tracked wheels and defines one wheel and one CLI entry point.
- Same-repository pushes to an open PR can produce both a branch run and a PR run. Their concurrency keys are separate, and successive updates to the same PR share a key. Fork PRs use `pull_request`, with read-only repository access and checkout credential persistence disabled. PR authors can change the code and checks their run executes. The `${{ matrix.run }}` values are literal workflow entries, so PR metadata supplies no shell text. Zizmor’s auditor-mode warning on that expression did not identify a current injection path.

## Scope and limits

Review began at **19:56:57 UTC on 26 December 2026**. I ran read-only Bash probes, the staged-hook check, Betterleaks scans, synthetic linter diagnostics, actionlint, offline zizmor and strict OpenSpec validation. I inspected the pinned checkout source locally. I did not rerun the four full groups or run the workflow on GitHub. Fork approval behavior, hosted scheduling, cache saves and the wheel smoke test on the runner remain unverified. The GitHub run is still open in the task list. No files, commits or Git state were changed. `openspec/changes/0002-github-ci/tasks.md:8`
