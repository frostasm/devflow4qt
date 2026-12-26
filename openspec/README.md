# Requirements

[OpenSpec](https://github.com/Fission-AI/OpenSpec) holds the requirements of the tool. A requirement describes what a user or
an agent can observe, not how the code does it.

They come before the code, because the behavior of the tool is a promise to people, scripts and AI agents. OpenSpec gives
requirements and scenarios a form that a program checks, and they stay with the code. A design document describes one moment and
nobody updates it; tests alone do not say what was left out on purpose.

- `specs/` holds what is in force: requirements that are implemented.
- `changes/<name>/` holds one planned change: `proposal.md` says why, `specs/` what, `design.md` how, and `tasks.md` in which
  steps.
- `changes/archive/` holds finished changes.

There are no requirements yet. The first change is `add-cli`, with what is the same for all commands.

## Where to write what

| What | Where | Example |
|---|---|---|
| Behavior that a user or an agent can observe | `spec.md` of the command | which tests `test io` runs |
| What the tool uses of a project | [docs/project-interface.md](../docs/project-interface.md) | the names of the presets |
| A decision that is expensive to reverse | [docs/decisions/](../docs/decisions/README.md) | only the standard library of Python |
| Another technical decision, with what else was considered | `design.md` of the change | how a stopped build ends its compilers |
| A rule for every change | `context` in `config.yaml`, in one line | the tool names no template |

`design.md` goes to the archive with its change. A rule that has to hold afterwards belongs into `config.yaml` too, and where
possible into a test.

## How a change goes

One command is one change, and `hook` belongs to `check`. `setup` has a change for the command itself, with its plan, its
question and the parts `tools` and `hooks`, and one for each of the parts `qt`, `system` and `vscode`.

1. Write `proposal.md` and `specs/`, then validate the change. The program checks the requirements, but not whether the
   proposal fits them; that is a matter of the review.
2. Review by at least two AI models of different families, corrections, and the approval of the owner. What follows is technical
   work, which an AI agent does alone. It comes back to the owner when the approved behavior would have to change.
3. Write `design.md` and have it reviewed in the same way. OpenSpec asks for a design before the tasks, so when there is nothing to
   decide, `design.md` says this in one sentence.
4. Write `tasks.md`, with a task for every scenario, and have it reviewed too.
5. Implement it. The tests for the scenarios come first, and each has to fail before its code is there.
6. Where several parameters act on each other, let PICT choose combinations, and keep the useful ones as tests.
7. Break the new code on purpose and see whether a test notices: first by a program, Cosmic Ray, then by an agent that adds what no
   program changes, such as a wrong message. What no test notices gets a test.
8. Review the code. The full check has to pass, with more than 95 % of lines and branches covered.
9. Try the command with agents that know nothing but `--help`, and improve the help until they no longer guess.
10. `openspec archive <name>` moves the requirements to `specs/`. The agent merges the branch into `main` and reports to the owner, who
    allows every release.

## The program

OpenSpec is not needed to build or to test the tool, only to change requirements. It needs Node.js:

```sh
npm install --global @fission-ai/openspec@2.4.2
export OPENSPEC_TELEMETRY=0
openspec list
openspec validate --all --strict
```

Do not run `openspec init` or `openspec update` here: they write instructions for AI agents into the repository, and this file
takes their place.
