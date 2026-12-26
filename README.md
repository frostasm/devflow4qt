# devflow4qt

One command line to set up, build, test, check and install Qt® 6 projects that use CMake.

## Status

In preparation. Nothing is released yet, and the command `devflow4qt` only prints its help and its
version so far. To try it from a checkout:

```sh
uv run --locked devflow4qt --help
```

## Platforms

Supported: Linux x86_64. Other platforms are unsupported: the project is not tested on them.
Problems found on an unsupported platform are recorded in
[docs/known-issues.md](docs/known-issues.md).

## Development

Use uv for the environment, checks and commit hooks. Quality tools: ruff (lint and format), typos
(spelling), ty and `mypy --strict` (types), pytest with branch coverage, and prek (commit hooks).
Run all checks with `uv run --locked scripts/check.py` (or its wrapper `./scripts/check`). See
[DEVELOPMENT.md](DEVELOPMENT.md) for the toolset, the typical workflow, setup, coverage, dependency
updates, builds and releases.

## License

MIT; see [LICENSE](LICENSE).

## Trademarks

Qt is a registered trademark of The Qt Company Ltd. and its subsidiaries. This is an independent
project: The Qt Company neither makes nor endorses it.
