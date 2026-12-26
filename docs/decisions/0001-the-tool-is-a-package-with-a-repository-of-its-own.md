---
id: adr-0001
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# The tool is a package with a repository of its own

## Context and Problem Statement

The tool started as a part of a project template, which would copy its code into every project. It will be changed mostly
while somebody works in such a project, and there the source of the template is out of reach. Where does the code live?

## Considered Options

- **A repository and a package for PyPI, from the start**: chosen by the owner. The tool has one source, and a project gets a
  new version by a change of one number.
- A copy in every project, moved to a package once the interface is stable: rejected. Copies go stale, and corrections have
  to find their way back.

## Decision Outcome

The repository is `frostasm/devflow4qt`, the package and its command have the same name. The repository is public, so that
GitHub runs its CI. Until the package is on PyPI, a project takes it from
a release of the repository. What only a template can decide, such as whether a project gets the tool at all, stays with the
template.
