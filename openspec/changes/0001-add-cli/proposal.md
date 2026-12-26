# Proposal

## Why

People, scripts and AI agents use the same commands. They can do so without reading the code only when every command finds the
project, explains itself, prints what it starts and ends in the same way. This change lays down what all commands have in common. The
commands follow in changes of their own, as `openspec/config.yaml` divides them, and say only what is special about them.

## What Changes

- New: a command finds its project from a subfolder, or takes it from `--project FOLDER`.
- New: the same help, printed commands, dry run, exit statuses, errors, number of jobs and way to stop in every command.
- New: `--verbose` shows what a command has found out and why it decided so, for the case that something does not work.
- New: the tool brings CMake, Ninja and its other programs itself.

## Capabilities

### New Capabilities

- `cli`: What people, scripts and AI agents can rely on in every command: how to start it, how to learn it, what it prints, and how it
  ends.

### Modified Capabilities

None.

## Impact

- `docs/project-interface.md`: how the tool finds the root of a project is decided and leaves the section "Open".
- The scenarios name `build`, because it is the first command. What can be seen only in a command is implemented and tested together with
  `build`, so that no code is written without a use. The two changes are approved one after the other and archived together.

## Not part of this change

- What a single command does, such as what `build` says when Qt or a compiler is missing.
- A setting for the options, in a file or in a variable of the environment. Nobody has needed one yet (`docs/todo.md`).
- Colors and progress of its own: the programs behind the tool print theirs.
- An option that writes a log. The shell can write everything into a file (`docs/todo.md`).
