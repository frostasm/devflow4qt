---
id: adr-0014
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# `install` copies Qt only on request

## Context and Problem Statement

An installed program finds a Qt outside of the system through a path of this computer. On another computer it does not start.

## Considered Options

- **`install --with-qt` copies what the program needs of Qt; without the option nothing of Qt is copied**: chosen by the owner.
- Always copy: rejected. A program for this computer does not need 50 MB more.
- Packages such as `.deb`, AppImage or Flatpak: rejected for now. They are a task of their own.

## Decision Outcome

The deploy script of Qt itself decides what is copied. It is an installation component of the project that an ordinary
installation leaves out. Nothing is copied from a Qt in a folder of the system. A library never brings Qt, because the
project that uses it has its own.
