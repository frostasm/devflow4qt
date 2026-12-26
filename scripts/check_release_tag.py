"""Validate a stable release tag against committed project metadata."""

import argparse
import re
import subprocess
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Final

VERSION_PATTERN: Final = "(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)"
GIT_TIMEOUT_S: Final = 15


class CheckFailedError(Exception):
    """A release requirement was not met."""


class TagEnvironmentError(Exception):
    """The project does not have a usable git repository."""


def _git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=GIT_TIMEOUT_S,
    )


def _require(*, condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailedError(message)


def _require_repository(root: Path) -> None:
    result = _git(root, ["rev-parse", "--show-toplevel"])
    if result.returncode or Path(result.stdout.strip()).resolve() != root:
        raise TagEnvironmentError(
            "this project must be the root of its own git repository"
        )


def _require_stable_tag(tag: str) -> str:
    _require(
        condition=re.fullmatch("v" + VERSION_PATTERN, tag) is not None,
        message="tag must be stable vX.Y.Z without leading zeros",
    )
    return tag


def _head_tag(root: Path) -> str:
    result = _git(root, ["tag", "--points-at", "HEAD", "--list", "v*"])
    tags = result.stdout.splitlines()
    _require(
        condition=result.returncode == 0 and len(tags) == 1,
        message="expected exactly one v* tag at HEAD",
    )
    return _require_stable_tag(tags[0])


def _require_committed_metadata(root: Path) -> bytes:
    _require(
        condition=_git(root, ["cat-file", "-e", "HEAD:pyproject.toml"]).returncode == 0,
        message="pyproject.toml must exist in HEAD",
    )
    _require(
        condition=_git(
            root, ["diff", "--quiet", "HEAD", "--", "pyproject.toml"]
        ).returncode
        == 0,
        message="pyproject.toml working tree must match HEAD",
    )
    _require(
        condition=_git(
            root, ["diff", "--cached", "--quiet", "HEAD", "--", "pyproject.toml"]
        ).returncode
        == 0,
        message="pyproject.toml index must match HEAD",
    )

    # Index flags can hide working-tree edits from git diff; compare actual blobs.
    committed = _metadata_blob(root, "HEAD:pyproject.toml")
    indexed = _metadata_blob(root, ":pyproject.toml")
    try:
        working = (root / "pyproject.toml").read_bytes()
    except OSError as error:
        raise CheckFailedError("cannot read pyproject.toml") from error
    _require(
        condition=working == committed,
        message="pyproject.toml working tree must match HEAD",
    )
    _require(
        condition=indexed == committed,
        message="pyproject.toml index must match HEAD",
    )
    return committed


def _metadata_blob(root: Path, revision: str) -> bytes:
    result = subprocess.run(
        ["git", "show", revision],
        cwd=root,
        check=False,
        capture_output=True,
        timeout=GIT_TIMEOUT_S,
    )
    _require(
        condition=result.returncode == 0,
        message="cannot read committed pyproject.toml metadata",
    )
    return result.stdout


def _project_version(metadata: bytes) -> str:
    try:
        config = tomllib.loads(metadata.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise CheckFailedError("cannot read valid pyproject.toml metadata") from error
    project = config.get("project")
    if not isinstance(project, dict):
        raise CheckFailedError("pyproject.toml must have static project.version")
    dynamic = project.get("dynamic", [])
    version = project.get("version")
    _require(
        condition=isinstance(dynamic, list) and "version" not in dynamic,
        message="project.version must not be dynamic",
    )
    if not isinstance(version, str) or re.fullmatch(VERSION_PATTERN, version) is None:
        raise CheckFailedError("project.version must be static X.Y.Z")
    return version


def _check(root: Path, supplied: str | None) -> str:
    # A supplied tag is checked before git runs, so its answer does not depend on git.
    tag = None if supplied is None else _require_stable_tag(supplied)
    _require_repository(root)
    if tag is None:
        tag = _head_tag(root)
    tagged = _git(
        root, ["rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"]
    )
    _require(condition=tagged.returncode == 0, message=f"tag {tag} does not exist")
    head = _git(root, ["rev-parse", "--verify", "HEAD"])
    _require(
        condition=head.returncode == 0 and head.stdout == tagged.stdout,
        message=f"tag {tag} must point at HEAD",
    )
    metadata = _require_committed_metadata(root)
    version = _project_version(metadata)
    _require(
        condition=tag[1:] == version,
        message=f"tag {tag} does not match version {version} in pyproject.toml",
    )
    short = _git(root, ["rev-parse", "--short", "HEAD"])
    _require(condition=short.returncode == 0, message="cannot resolve HEAD")
    return (
        f"{tag} matches version {version} in pyproject.toml at {short.stdout.strip()}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for a match, 1 for a failed check, or 2 for usage/environment errors."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", nargs="?", metavar="TAG")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent.parent
    try:
        message = _check(root, args.tag)
    except CheckFailedError as error:
        print(f"Failed check: {error}")
        return 1
    except TagEnvironmentError as error:
        print(f"Environment error: {error}")
        return 2
    except (OSError, subprocess.TimeoutExpired):
        print("Environment error: git is unavailable or could not complete.")
        return 2
    print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
