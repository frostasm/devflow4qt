"""Take both hooks of this repository into a sample project, as its users do.

The sample project gets a bare remote and a .pre-commit-config.yaml that names a checkout
of this repository with its commit. After prek install,

  - a commit with a badly formatted file is refused, the file is formatted, and the next
    commit passes,
  - a push with a finding in a new line is refused, and one with the corrected line
    passes.

A refusal counts only when prek names the hook as failed. Nothing is written outside of
FOLDER but the caches of prek and uv and the programs of the hooks.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Final

# The names by which prek shows the hooks, as .pre-commit-hooks.yaml has them.
FORMAT_HOOK: Final = "devflow4qt format"
PUSH_HOOK: Final = "devflow4qt hook pre-push"
CONFIG: Final = ".pre-commit-config.yaml"
SOURCE: Final = "src/a.cpp"
BASE: Final = "int a() { return 1; }\n"
BADLY_FORMATTED: Final = "int   clean ( ) { return 1 ; }\n"
FORMATTED: Final = "int clean() { return 1; }\n"
WITH_FINDING: Final = "int *added() { return 0; }\n"
CORRECTED: Final = "int *added() { return nullptr; }\n"
CHECK: Final = "modernize-use-nullptr"
PROJECT: Final = {
    ".gitignore": "/build/\n",
    ".clang-format": "BasedOnStyle: LLVM\n",
    ".clang-tidy": f"Checks: '-*,{CHECK}'\nWarningsAsErrors: '*'\n",
    "CMakeLists.txt": (
        "cmake_minimum_required(VERSION 3.21)\n"
        "project(sample LANGUAGES CXX)\n"
        f"add_library(sample STATIC {SOURCE})\n"
    ),
    SOURCE: BASE,
}
TIMEOUT_S: Final = 600  # the first run of a hook installs it and its programs


class Verdict(Enum):
    """What prek says of a hook."""

    PASSED = "Passed"
    FAILED = "Failed"


class NotAsExpectedError(Exception):
    """A step has not ended as it has to."""


class Sample:
    """The sample project, with the variables of all that runs in it."""

    def __init__(self, folder: Path, env: Mapping[str, str]) -> None:
        self.folder = folder
        self._env = env

    def run(self, *command: str) -> subprocess.CompletedProcess[str]:
        """Run a command in the project, and show it with all that it says."""
        print("$", *command, flush=True)
        done = subprocess.run(
            command,
            cwd=self.folder,
            env=self._env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S,
            check=False,
        )
        print(done.stdout, end="", flush=True)
        return done

    def do(self, *command: str) -> str:
        """Run a command that has to succeed, and return what it says."""
        done = self.run(*command)
        if done.returncode != 0:
            raise NotAsExpectedError(f"{' '.join(command)} has failed")
        return done.stdout

    def write(self, name: str, text: str) -> None:
        """Write a file of the project."""
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, text: str, verdict: Verdict) -> None:
        """Stage the source with this content, and commit it."""
        self.write(SOURCE, text)
        self.do("git", "add", SOURCE)
        self.expect(FORMAT_HOOK, verdict, "git", "commit", "--message", "change")

    def expect(self, hook: str, verdict: Verdict, *command: str) -> str:
        """Run a command of git whose hook has to say this, and return the output."""
        done = self.run(*command)
        refused = done.returncode != 0
        line = rf"^{re.escape(hook)}\.+{verdict.value}$"
        if refused != (verdict is Verdict.FAILED):
            raise NotAsExpectedError(
                f"{' '.join(command)} was {'' if refused else 'not '}refused"
            )
        if not re.search(line, done.stdout, re.MULTILINE):
            raise NotAsExpectedError(
                f"{' '.join(command)}: no line says that {hook} has {verdict.value}"
            )
        return done.stdout


def try_hooks(checkout: Path, folder: Path, prek: str) -> None:
    """Make the sample project, and go through a commit and a push with both hooks.

    Args:
        checkout: A repository of the tool, from whose commit prek takes the hooks.
        folder: A folder that is not there yet, for the project and its remote.
        prek: The program that installs the hooks.

    Raises:
        NotAsExpectedError: A step has not ended as it has to.
    """
    folder.mkdir(parents=True)
    sample = Sample(folder / "project", _environment(folder))
    sample.folder.mkdir()
    commit = _commit_of(checkout, sample)
    for name, text in PROJECT.items():
        sample.write(name, text)
    sample.write(
        CONFIG,
        "default_install_hook_types: [pre-commit, pre-push]\n"
        "default_language_version:\n"
        "  python: python3.12\n"
        "repos:\n"
        f"  - repo: {json.dumps(str(checkout))}\n"
        f"    rev: {commit}\n"
        "    hooks:\n"
        "      - id: devflow4qt-format\n"
        "      - id: devflow4qt-pre-push\n",
    )
    remote = str(folder / "remote.git")
    sample.do("git", "init", "--initial-branch", "main")
    sample.do("git", "init", "--bare", "--initial-branch", "main", remote)
    sample.do("git", "add", "--all")
    sample.do("git", "commit", "--message", "base")
    sample.do("git", "remote", "add", "origin", remote)
    sample.do("git", "push", "--set-upstream", "origin", "main")
    sample.do(prek, "install")

    sample.commit(BASE + BADLY_FORMATTED, Verdict.FAILED)
    if (sample.folder / SOURCE).read_text(encoding="utf-8") != BASE + FORMATTED:
        raise NotAsExpectedError(f"the hook has not formatted {SOURCE}")
    sample.commit(BASE + FORMATTED, Verdict.PASSED)

    sample.commit(BASE + FORMATTED + WITH_FINDING, Verdict.PASSED)
    output = sample.expect(PUSH_HOOK, Verdict.FAILED, "git", "push")
    if f"[{CHECK}" not in output:
        raise NotAsExpectedError(f"the push was refused, but not for {CHECK}")
    sample.commit(BASE + FORMATTED + CORRECTED, Verdict.PASSED)
    sample.expect(PUSH_HOOK, Verdict.PASSED, "git", "push")
    pushed = sample.do("git", "ls-remote", "origin", "refs/heads/main").split()[:1]
    if pushed != sample.do("git", "rev-parse", "HEAD").split():
        raise NotAsExpectedError("the remote has not got the corrected commit")


def _environment(folder: Path) -> dict[str, str]:
    """Return the variables of the sample: none of git, of a runner or of this project."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("GIT_", "PRE_COMMIT"))
        and name not in ("VIRTUAL_ENV", "PYTHONPATH", "SKIP")
    }
    # A user of the hooks has no devflow4qt of this environment in PATH.
    own = Path(sys.prefix, "bin")
    paths = env.get("PATH", os.defpath).split(os.pathsep)
    env["PATH"] = os.pathsep.join(path for path in paths if Path(path) != own)
    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = "sample"
        env[f"GIT_{role}_EMAIL"] = "sample@example.com"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CEILING_DIRECTORIES"] = str(folder)
    env["PREK_COLOR"] = "never"
    return env


def _commit_of(checkout: Path, sample: Sample) -> str:
    return sample.do("git", "-C", str(checkout), "rev-parse", "HEAD").strip()


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when the hooks have done their work, and 1 when a step has not."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="example:\n  uv run --locked scripts/try_hooks.py /tmp/try-hooks",
    )
    parser.add_argument(
        "folder",
        metavar="FOLDER",
        type=Path,
        help="a folder that is not there yet, for the sample project and its remote; it "
        "stays afterwards",
    )
    parser.add_argument(
        "--checkout",
        metavar="FOLDER",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="the repository of the tool from whose commit prek takes the hooks "
        "(default: that of this script)",
    )
    parser.add_argument(
        "--prek",
        metavar="PROGRAM",
        default=shutil.which("prek"),
        help="the prek that installs the hooks (default: the one in PATH, which is that "
        "of uv.lock under uv run)",
    )
    args = parser.parse_args(argv)
    if args.prek is None:
        parser.error("prek is not in PATH; start this with uv run --locked")
    if args.folder.exists():
        parser.error(f"{args.folder} is there already; name a folder that is not")
    try:
        try_hooks(args.checkout.resolve(), args.folder.resolve(), args.prek)
    except NotAsExpectedError as error:
        print(f"Failed: {error}")
        return 1
    print("Both hooks have done their work.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
