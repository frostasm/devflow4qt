---
id: adr-0015
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# Requirements in OpenSpec come before code

## Context and Problem Statement

The behavior of the tool is a promise to people, scripts and AI agents. It has to be agreed before it is written, and findable
afterwards.

## Considered Options

- **OpenSpec in this repository, one change for one command, with the large parts of `setup` apart**: chosen by the owner.
  Requirements and scenarios have a form that
  a program checks, and they stay with the code.
- Design documents: rejected. They describe a moment and nobody updates them.
- Tests alone: rejected. They do not say what was left out on purpose.

## Decision Outcome

`openspec/README.md` says how a change goes. The requirements are reviewed by at least two models of different families and
approved by the owner before the code is written.
