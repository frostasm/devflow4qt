# Decision records

A decision that is expensive to reverse gets a record here, in the form of [MADR 4.0.0](https://adr.github.io/madr/): a
public contract of all commands, such as the exit statuses; a dependency or a program; a rule that binds later changes. One
record holds one decision. [index.md](index.md) lists them.

A record is about the tool itself, and somebody who knows only this repository understands it. Other things have a place of
their own:

- what one command does: its requirements in [openspec](../../openspec/README.md);
- what the tool uses of a project: [project-interface.md](../project-interface.md);
- the goal and the platforms: the [README](../../README.md);
- how this project is developed: [DEVELOPMENT.md](../../DEVELOPMENT.md) and [openspec](../../openspec/README.md);
- a smaller choice: the `design.md` of an OpenSpec change, or the commit message.

The form of a record:

- A record is `NNNN-<slug>.md`, numbered in order, with the ID `adr-NNNN`.
- `decision_makers` is `owner` or `AI`. Decisions of the owner are binding: do not reopen them unless the owner asks.
- `status` is `accepted`, `rejected`, `superseded by adr-NNNN`, or `proposed` for a decision of an AI agent that the owner has
  not looked at yet. Such a decision is in force too.
- The fields differ from the template of MADR on purpose: `id` and `recorded_by` are added, and `decision_makers` has an
  underscore.
- `recorded_by` names the AI agent that wrote the record. A value that it does not know is `null`. A record that a person
  writes has no such field.
- A record may change until it is merged into `main`. After that a changed decision is not rewritten: a new record replaces it,
  and only the status of the old one changes.
