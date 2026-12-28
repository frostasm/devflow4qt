"""The hooks as a project takes them: with prek and with pre-commit, started by git.

The hooks come from a repository that holds what the runners install, in one commit. Each
runner installs the tool from it once for all tests, into a folder below that of pytest.
Git and the runners work only in repositories below that folder.
"""

import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, NamedTuple

import pytest
from pre_commit.clientlib import load_manifest  # type: ignore[import-untyped]

from devflow4qt import sources
from devflow4qt.hook_look import whose
from devflow4qt.output import COMMAND
from devflow4qt.pushed import Push
from tests.samples_check import TIDY_SETTINGS
from tests.samples_format import HEAD, Tool, write
from tests.samples_push import (
    MAIN,
    ONLY_FEAT,
    ORIGIN,
    Repository,
    clone,
    repository,
)

ROOT: Final = Path(__file__).parents[1]
MANIFEST: Final = ".pre-commit-hooks.yaml"
# What a runner needs of this repository: the list of the hooks, and what it installs.
INSTALLED: Final = (MANIFEST, "LICENSE", "README.md", "pyproject.toml", "src")
PREK: Final = "prek"
PRE_COMMIT: Final = "pre-commit"
RUNNERS: Final = (PREK, PRE_COMMIT)
CONFIG: Final = ".pre-commit-config.yaml"
FORMAT_HOOK: Final = "devflow4qt-format"
PUSH_HOOK: Final = "devflow4qt-pre-push"
# How a runner names a hook that it starts, as the manifest names it.
FORMAT_STARTED: Final = "devflow4qt format."
PUSH_STARTED: Final = "devflow4qt hook pre-push."
# The hooks of a project at the top of its repository.
BOTH: Final = f"""\
      - id: {FORMAT_HOOK}
      - id: {PUSH_HOOK}
"""
# Variables of the caller that change what git, a runner, uv or the tool does.
_OF_THE_CALLER: Final = re.compile(
    r"GIT_.*|PRE_COMMIT.*|PREK_.*|PYTHON.*|XDG_.*|VIRTUAL_ENV|UV|SKIP"
)
_INSTALL_LIMIT_S: Final = 300
_RUN_LIMIT_S: Final = 180
# What stands in the example of the help, and the Python that it names.
ADDRESS: Final = "https://github.com/frostasm/devflow4qt"
REVISION: Final = "TAG-OR-COMMIT"
PYTHON: Final = "python3.12"

A: Final = "src/a.cpp"
FORMAT_SETTINGS: Final = ".clang-format"
LLVM: Final = "BasedOnStyle: LLVM\n"
CLEAN: Final = "int a() { return 0; }\n"
CHANGED: Final = "int a() { return 1; }\n"
UGLY: Final = "int  a( ){return 1;}\n"
NO_CHECKS: Final = "Checks: '-*'\n"
BUGPRONE: Final = "Checks: '-*,bugprone-*'\n"
README: Final = "README.md"
PROJECT: Final = {"CMakeLists.txt": HEAD, FORMAT_SETTINGS: LLVM, A: CLEAN}

# A project with a library of C++ and a check, for the tests that look at sources.
CXX_HEAD: Final = HEAD.replace("NONE", "CXX")
CHECKED: Final = {
    **PROJECT,
    "CMakeLists.txt": CXX_HEAD + f"add_library(one {A})\n",
    TIDY_SETTINGS: BUGPRONE,
}

NO_SETTINGS: Final = (
    "devflow4qt: nothing was looked at: no C or C++ source in {} has settings for "
    "clang-tidy; put a .clang-tidy, such as one with the line Checks: 'bugprone-*', "
    "into this folder"
)
NO_LINE: Final = (
    "devflow4qt: nothing was looked at: {} has no new or changed line of C or C++"
)
NONE: Final = "devflow4qt: no finding in the changed lines of {}"
NOT_AS_PUSHED: Final = (
    "devflow4qt: {} is not as in the pushed commit, and the hook looks at the files on "
    "the disk; put your changes away with git stash, push again, and get them back with "
    "git stash pop --index"
)


def only(name: str, commit: str = "0" * 40) -> str:
    """Return the end of a last line about a push that a runner has named so."""
    push = Push(commit, name, (), has_news=True, is_shallow_end=False)
    return f"; {whose(push)}"


def environment(stores: Path, home: Path, data: Path) -> dict[str, str]:
    """Return the variables of a user who has git, uv and a runner, but not the tool.

    Args:
        stores: Where the runners keep what they install.
        home: An empty HOME.
        data: The XDG_DATA_HOME, where the tool installs its programs.
    """
    env = {
        name: value
        for name, value in os.environ.items()
        if not _OF_THE_CALLER.fullmatch(name)
    }
    # A hook has to start the tool of its runner, so no folder of PATH keeps one. Git
    # and uv stay, also when they are beside one.
    programs = home / "bin"
    programs.mkdir(parents=True, exist_ok=True)
    for name in ("git", "uv"):
        found = shutil.which(name)
        assert found
        if not (programs / name).exists():
            (programs / name).symlink_to(found)
    # The example of the help names this Python, which uv may have put where no PATH leads.
    python = Path(sys.base_prefix) / "bin" / PYTHON
    if python.exists() and not (programs / PYTHON).exists():
        (programs / PYTHON).symlink_to(python)
    folders = [
        folder
        for folder in env["PATH"].split(os.pathsep)
        if not (Path(folder) / COMMAND).exists()
    ]
    env["PATH"] = os.pathsep.join((str(programs), *folders))
    return env | {
        "HOME": str(home),
        "XDG_DATA_HOME": str(data),
        "PREK_HOME": str(stores / PREK),
        "PRE_COMMIT_HOME": str(stores / PRE_COMMIT),
        "PREK_COLOR": "never",
        "PRE_COMMIT_COLOR": "never",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }


class Ran(NamedTuple):
    """How a command has ended, and all that it has printed."""

    status: int
    output: str

    @property
    def lines(self) -> list[str]:
        """The lines of the output, without the spaces around them."""
        return [line.strip() for line in self.output.splitlines()]


def run(
    command: list[str], folder: Path, env: Mapping[str, str], limit_s: float
) -> Ran:
    done = subprocess.run(
        command,
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
        timeout=limit_s,
    )
    return Ran(done.returncode, done.stdout)


def program(runner: str) -> str:
    return str(Path(sys.executable).parent / runner)


class Source(NamedTuple):
    """The repository from which a project takes the hooks.

    Attributes:
        folder: The repository.
        commit: The one commit in it.
        stores: Where both runners keep what they have installed from it.
    """

    folder: Path
    commit: str
    stores: Path

    def config(self, hooks: str) -> str:
        """Return the `.pre-commit-config.yaml` of a project with these hooks."""
        return (
            "default_install_hook_types: [pre-commit, pre-push]\n"
            # As in the help, so that one installation serves its example too.
            f"default_language_version:\n  python: {PYTHON}\n"
            "repos:\n"
            f"  - repo: {json.dumps(str(self.folder))}\n"
            f"    rev: {self.commit}\n"
            f"    hooks:\n{hooks}"
        )


def _make_source(folder: Path) -> str:
    """Commit what the runners need of this repository, and return the commit."""
    for name in INSTALLED:
        if (ROOT / name).is_dir():
            ignored = shutil.ignore_patterns("__pycache__")
            shutil.copytree(ROOT / name, folder / name, ignore=ignored)
        else:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, folder / name)
    made = Repository(folder)
    made.git("init", "--quiet", "--initial-branch", MAIN)
    return made.commit()


def _install(source: Source, runner: str, folder: Path, data: Path) -> None:
    """Let a runner install the tool from the repository of the hooks."""
    seed = repository(folder / "seed", {CONFIG: source.config(BOTH)})
    env = environment(source.stores, folder, data)
    command = [program(runner), "install-hooks"]
    # Without the network when the cache of uv is enough; pip of pre-commit needs it.
    if runner == PREK:
        offline = {**env, "UV_OFFLINE": "1"}
        if run(command, seed.folder, offline, _INSTALL_LIMIT_S).status == 0:
            return
    done = run(command, seed.folder, env, _INSTALL_LIMIT_S)
    assert done.status == 0, done.output


@pytest.fixture(scope="session", params=RUNNERS)
def runner(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture(scope="session")
def source(
    runner: str,
    tmp_path_factory: pytest.TempPathFactory,
    programs_home: Path,
    folders_of_uv: dict[str, str],
) -> Source:
    """The repository of the hooks, from which this runner has installed the tool."""
    root = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        root = root.parent  # shared by the workers, as for `programs_home`
    shared = root / "runners"
    shared.mkdir(exist_ok=True)
    with (
        (root / "runners.lock").open("w") as lock,
        pytest.MonkeyPatch.context() as patch,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name, value in folders_of_uv.items():
            patch.setenv(name, value)
        hooks, commit = shared / "hooks", shared / "commit"
        if not commit.exists():
            commit.write_text(_make_source(hooks), encoding="utf-8")
        source = Source(hooks, commit.read_text(encoding="utf-8"), shared / "stores")
        installed = shared / f"{runner} installed"
        if not installed.exists():
            _install(source, runner, shared / runner, programs_home)
            installed.touch()
    return source


@dataclass(frozen=True)
class Project:
    """A repository whose `main` was pushed, into which a runner installs the hooks.

    What a test prepares with `repo` comes before `install()`: afterwards a commit or a
    push of `repo` would start the hooks without the variables of the user.
    """

    repo: Repository
    runner: str
    env: Mapping[str, str]

    @property
    def folder(self) -> Path:
        return self.repo.folder

    def install(self) -> None:
        done = self.run(program(self.runner), "install")
        assert done.status == 0, done.output

    def run(self, *command: str) -> Ran:
        return run(list(command), self.folder, self.env, _RUN_LIMIT_S)

    def git(self, *arguments: str) -> Ran:
        identity = ("-c", "user.name=test", "-c", "user.email=test@example.com")
        quiet = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")
        return self.run("git", *identity, *quiet, *arguments)

    def commit(self) -> Ran:
        """Commit what is staged, with the hooks."""
        return self.git("commit", "--message", "change")

    def push(self, *words: str) -> Ran:
        return self.git("push", *words)

    def read(self, name: str) -> str:
        return (self.folder / name).read_text(encoding="utf-8")


class Make:
    """Makes the projects of a test."""

    def __init__(
        self, source: Source, runner: str, folder: Path, home: Path, data: Path
    ) -> None:
        self.source, self.runner, self.folder = source, runner, folder
        self.env = environment(source.stores, home, data)

    def __call__(
        self, files: Mapping[str, str | bytes] = PROJECT, config: str = ""
    ) -> Project:
        """Make the project; without a `config` it has both hooks at its top."""
        with_config = {**files, CONFIG: config or self.source.config(BOTH)}
        repo = clone(self.folder / "demo", with_config)
        return Project(repo, self.runner, self.env)


@pytest.fixture
def make(
    source: Source, runner: str, tmp_path: Path, home: Path, programs_home: Path
) -> Make:
    return Make(source, runner, tmp_path, home, programs_home)


class Examples(NamedTuple):
    """The `.pre-commit-config.yaml` of the help, with the hooks of this work tree.

    Attributes:
        top: For a project at the top of its repository.
        folders: For two projects, in the folders `app` and `tool`.
    """

    top: str
    folders: str


@pytest.fixture
def examples(tool: Tool, source: Source, tmp_path: Path) -> Examples:
    text = tool("hook", "--help", cwd=tmp_path).out
    # The lines that belong to an example are indented, and no line in it is empty.
    whole = re.search(
        r"^  default_install_hook_types:.*\n(?:  .*\n)*", text, re.MULTILINE
    )
    assert whole
    lines = re.compile(r"^(?P<hooks> +hooks:\n)(?: +.*\n)*", re.MULTILINE)
    folder = lines.search(text, whole.end())
    assert folder
    top = whole[0]
    for placeholder, value in (
        (ADDRESS, json.dumps(str(source.folder))),
        (REVISION, source.commit),
    ):
        assert top.count(placeholder) == 1
        top = top.replace(placeholder, value)
    # The part for a project in a folder takes the place of the same lines, and the help
    # says to add both hooks once more for a second project.
    second = folder[0].removeprefix(folder["hooks"])
    second = second.replace("--project, app", "--project, tool")
    before = top.partition(folder["hooks"])[0]
    return Examples(top, before + folder[0] + second)


@pytest.mark.parametrize(
    "name",
    [
        *(f"src/a{ending}" for ending in sources._LANGUAGES),
        sources._CMAKE_LISTS,
        f"app/{sources._CMAKE_LISTS}",
        "--project=other.cpp",
        "OldCMakeLists.txt",
        "CMakeLists.txt.in",
        "a.cpp.in",
        "a.txt",
        "a.py",
        "a.cs",
        "acpp",
    ],
)
def test_the_files_of_the_hook_for_a_commit(name: str) -> None:
    hooks = {hook["id"]: hook for hook in load_manifest(ROOT / MANIFEST)}
    counts = sources._language(Path(name), sources.Kind.FORMAT) is not None
    assert bool(re.search(hooks[FORMAT_HOOK]["files"], name)) == counts


@pytest.mark.scenario("hook", "Project with both hooks")
def test_each_hook_runs_for_its_kind(make: Make, examples: Examples) -> None:
    project = make(config=examples.top)
    project.repo.git("switch", "--quiet", "--create", "feat")
    project.install()
    write(project.folder, {A: CHANGED})
    project.repo.git("add", A)
    committed = project.commit()
    assert committed.status == 0, committed.output
    assert FORMAT_STARTED in committed.output
    assert PUSH_STARTED not in committed.output
    pushed = project.push(ORIGIN, "feat")
    assert pushed.status == 0, pushed.output
    assert PUSH_STARTED in pushed.output
    assert FORMAT_STARTED not in pushed.output
    # A hook that has not refused shows what it has said.
    assert NO_SETTINGS.format(project.folder) + ONLY_FEAT in pushed.lines
    assert not (project.folder / "build").exists()


@pytest.mark.scenario("hook", "File without the right form")
def test_a_file_without_the_right_form(make: Make) -> None:
    project = make()
    project.install()
    write(project.folder, {A: UGLY})
    project.repo.git("add", A)
    refused = project.commit()
    assert refused.status != 0
    assert project.read(A) == CHANGED
    assert project.repo.git("show", f":{A}") == UGLY.strip()  # nothing is staged
    project.repo.git("add", A)
    accepted = project.commit()
    assert accepted.status == 0, accepted.output
    assert project.repo.git("show", f"HEAD:{A}") == CHANGED.strip()


def test_the_files_of_a_commit_are_formatted_in_one_run(make: Make) -> None:
    # Without `require_serial` a runner starts the hook once for each few files.
    project = make()
    project.install()
    write(project.folder, {f"src/{number}.cpp": UGLY for number in range(12)})
    project.repo.git("add", "src")
    refused = project.commit()
    assert refused.status != 0
    runs = [line for line in refused.lines if line.startswith("devflow4qt: formatted")]
    assert len(runs) == 1, refused.output
    assert runs[0].startswith(
        "devflow4qt: formatted 12 of 12 files; look at the change, "
    )


@pytest.mark.scenario("hook", "File with the name of an option")
def test_a_file_with_the_name_of_an_option(make: Make) -> None:
    other = {
        f"other.cpp/{name}": content for name, content in {**PROJECT, A: UGLY}.items()
    }
    project = make({**PROJECT, **other})
    project.install()
    name = "--project=other.cpp"
    write(project.folder, {name: UGLY})
    project.repo.git("add", "--", name)
    refused = project.commit()
    assert refused.status != 0
    assert project.read(name) == CHANGED
    assert project.read(f"other.cpp/{A}") == UGLY
    assert project.repo.git("status", "--porcelain", "other.cpp") == ""


@pytest.mark.scenario("hook", "Project in a folder of its repository")
def test_two_projects_in_folders(make: Make, examples: Examples) -> None:
    files = {
        f"{folder}/{name}": content
        for folder in ("app", "tool")
        for name, content in CHECKED.items()
    }
    project = make(files, examples.folders)
    project.repo.git("switch", "--quiet", "--create", "feat")
    project.install()
    name = f"tool/{A}"
    write(project.folder, {name: UGLY})
    project.repo.git("add", name)
    refused = project.commit()
    assert refused.status != 0, refused.output
    assert project.read(name) == CHANGED
    project.repo.git("add", name)
    accepted = project.commit()
    assert accepted.status == 0, accepted.output
    pushed = project.push(ORIGIN, "feat")
    assert pushed.status == 0, pushed.output
    assert NO_LINE.format("feat") + " in app" + ONLY_FEAT in pushed.lines
    assert NONE.format("1 file") + ONLY_FEAT in pushed.lines
    assert (project.folder / "tool/build/pre-push").is_dir()
    assert not (project.folder / "app/build").exists()


@pytest.mark.scenario("hook", "Only documents")
def test_documents_of_a_branch_that_is_not_checked_out(make: Make) -> None:
    project = make()
    project.repo.git("switch", "--quiet", "--create", "docs")
    project.repo.commit({README: "more\n"})
    project.repo.git("switch", "--quiet", MAIN)
    write(project.folder, {A: CHANGED})
    project.repo.git("add", A)
    project.install()
    pushed = project.push(ORIGIN, "docs")
    assert pushed.status == 0, pushed.output
    assert NO_LINE.format("docs") + only("docs") in pushed.lines


def test_a_branch_that_is_not_checked_out_is_refused(make: Make) -> None:
    project = make()
    project.repo.git("switch", "--quiet", "--create", "topic")
    project.repo.commit({A: CHANGED})
    project.repo.git("switch", "--quiet", MAIN)
    project.install()
    pushed = project.push(ORIGIN, "topic")
    assert pushed.status != 0
    assert (
        "devflow4qt: this push is for topic, but another commit is checked out, and the hook "
        "looks at the files on the disk; switch to it first with git switch topic, and "
        "push again, or push from the worktree that has it"
    ) in pushed.lines


def test_a_staged_change_refuses_the_push(make: Make) -> None:
    project = make()
    project.repo.git("switch", "--quiet", "--create", "feat")
    project.repo.commit({A: CHANGED})
    write(project.folder, {A: CLEAN})
    project.repo.git("add", A)
    project.install()
    pushed = project.push(ORIGIN, "feat")
    assert pushed.status != 0
    assert NOT_AS_PUSHED.format(A) in pushed.lines
    assert project.repo.git("show", f":{A}") == CLEAN.strip()


@pytest.mark.scenario("hook", "Two branches at once")
def test_two_branches_at_once(make: Make) -> None:
    project = make()
    for branch in ("a", "b"):
        project.repo.git("switch", "--quiet", "--create", branch, MAIN)
        project.repo.commit({f"{branch}.md": "new\n"})
    project.install()
    pushed = project.push(ORIGIN, "a", "b")
    assert pushed.status == 0, pushed.output
    lasts = [line for line in pushed.lines if line.startswith("devflow4qt: ")]
    assert lasts == [NO_LINE.format("a") + only("a")]


@pytest.mark.scenario("hook", "Two branches at once")
def test_two_branches_of_which_one_is_looked_at(make: Make) -> None:
    project = make(CHECKED)
    for branch, content in (("b", UGLY), ("a", CHANGED)):
        project.repo.git("switch", "--quiet", "--create", branch, MAIN)
        project.repo.commit({A: content})
    project.install()
    pushed = project.push(ORIGIN, "a", "b")
    assert pushed.status == 0, pushed.output
    assert NONE.format("1 file") + only("a") in pushed.lines


def test_a_tag(make: Make) -> None:
    project = make()
    project.repo.git("switch", "--quiet", "--create", "feat")
    commit = project.repo.commit({A: CHANGED})
    project.repo.git("tag", "--annotate", "--message", "one", "v1")
    project.install()
    pushed = project.push(ORIGIN, "v1")
    assert pushed.status == 0, pushed.output
    # The runners name the object of the tag, and the tool takes its commit.
    last = NO_SETTINGS.format(project.folder) + only(commit[:10], commit)
    assert last in pushed.lines


def test_the_first_push_of_a_project(make: Make) -> None:
    project = make()
    project.repo.git("remote", "remove", ORIGIN)
    project.repo.add_remote("new")
    project.install()
    pushed = project.push("new", MAIN)
    assert pushed.status == 0, pushed.output
    assert NO_SETTINGS.format(project.folder) + only(MAIN) in pushed.lines


def test_the_first_push_with_a_change_that_is_not_staged(make: Make) -> None:
    # In a first push both runners start the hooks for all files, and then they put no
    # change away.
    project = make()
    project.repo.git("remote", "remove", ORIGIN)
    project.repo.add_remote("new")
    project.install()
    write(project.folder, {A: CHANGED})
    refused = project.push("new", MAIN)
    assert refused.status != 0, refused.output
    assert NOT_AS_PUSHED.format(A) in refused.lines
    assert project.read(A) == CHANGED
    # What the message says helps.
    project.repo.git("stash")
    pushed = project.push("new", MAIN)
    assert pushed.status == 0, pushed.output
    project.repo.git("stash", "pop", "--index")
    assert project.read(A) == CHANGED


def test_a_later_push_with_a_change_that_is_not_staged(make: Make) -> None:
    project = make()
    project.repo.git("switch", "--quiet", "--create", "feat")
    project.repo.commit({A: CHANGED})
    project.install()
    write(project.folder, {A: UGLY})
    pushed = project.push(ORIGIN, "feat")
    assert pushed.status == 0, pushed.output  # the runner had put the change away
    assert NO_SETTINGS.format(project.folder) + ONLY_FEAT in pushed.lines
    assert project.read(A) == UGLY


@pytest.mark.scenario("hook", "By hand through the runner")
def test_by_hand_through_the_runner(make: Make) -> None:
    project = make({**PROJECT, TIDY_SETTINGS: NO_CHECKS})
    project.install()
    write(project.folder, {A: CHANGED})
    project.repo.git("add", A)  # a runner can put away what is not staged
    done = project.run(
        program(project.runner), "run", "--hook-stage", "pre-push", PUSH_HOOK
    )
    assert done.status == 0, done.output
    # The work tree was looked at: the line is in no commit, and no branch is named.
    assert (
        f"devflow4qt: nothing was looked at in {A}: no changed source has a "
        ".clang-tidy in its folder or above it that switches a check on; the line "
        "Checks: 'bugprone-*' does that"
    ) in done.lines


@pytest.mark.scenario("hook", "Push without findings")
def test_a_push_without_findings(make: Make) -> None:
    b = "src/b.cpp"
    lists = CXX_HEAD + f"add_library(two {A} {b})\n"
    files = {**CHECKED, "CMakeLists.txt": lists, b: CLEAN.replace("a()", "b()")}
    project = make(files)
    project.repo.git("switch", "--quiet", "--create", "feat")
    project.repo.commit({A: CHANGED, b: CHANGED.replace("a()", "b()")})
    project.install()
    pushed = project.push(ORIGIN, "feat")
    assert pushed.status == 0, pushed.output
    assert NONE.format("2 files") + ONLY_FEAT in pushed.lines


@pytest.mark.scenario("hook", "Tool that only the runner has")
def test_the_offered_command_of_a_tool_that_only_the_runner_has(make: Make) -> None:
    finding = "int a(int n) {\n  if (n = 1) {\n    return 1;\n  }\n  return n;\n}\n"
    # One check, because two of bugprone find something in this line.
    one_check = "Checks: '-*,bugprone-assignment-in-if-condition'\n"
    project = make({**CHECKED, TIDY_SETTINGS: one_check})
    project.repo.git("switch", "--quiet", "--create", "feat")
    project.repo.commit({A: finding})
    project.install()
    assert shutil.which(COMMAND, path=project.env["PATH"]) is None
    pushed = project.push(ORIGIN, "feat")
    assert pushed.status != 0
    refusal = (
        "devflow4qt: 1 finding in the changed lines of 1 file; correct what is shown "
        f"above, or switch a check off in .clang-tidy{ONLY_FEAT}; to look again before "
        "the next commit: "
    )
    [line] = [line for line in pushed.lines if line.startswith(refusal)]
    command = line.removeprefix(refusal)
    # It starts what the runner has installed, as the hook did.
    stores = Path(project.env["PRE_COMMIT_HOME"]).parent
    assert Path(shlex.split(command)[0]).is_relative_to(stores)
    again = project.run("sh", "-c", command)
    assert again.status == 1, again.output
    assert "bugprone-assignment-in-if-condition" in again.output
