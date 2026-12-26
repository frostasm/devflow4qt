# Proposal

## Why

Agents work on this repository alone, so the result of a change has to be checked where nothing of their computer helps. The workflow did
its steps one after the other, and with builds of sample projects it would become slow.

## What Changes

- The CI on GitHub runs independent groups of checks at the same time, each in a job of its own.
- The built package is started outside of the repository.

No requirement of the tool changes.

## Not part of this change

- Groups that build sample projects with Qt. They come with the command `build`, which they test.
- Other systems than Ubuntu 24.04, and newer versions of Python.
