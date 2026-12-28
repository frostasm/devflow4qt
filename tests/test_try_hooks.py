"""`scripts/try_hooks.py`, with stand-ins for prek: it fails when a refusal does not come.

With the real prek the script runs in the CI, which installs the hooks for it.
"""

import runpy
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from tests.samples_push import repository

SCRIPT: Final = runpy.run_path(str(Path(__file__).parents[1] / "scripts/try_hooks.py"))
MAIN: Final[Callable[[list[str]], int]] = SCRIPT["main"]
# A hook for a commit that refuses without a word about a hook of prek, as a missing
# program would.
MUTE: Final = """\
#!/bin/sh
printf '#!/bin/sh\\nexit 1\\n' >.git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
"""


@pytest.mark.parametrize(
    ("prek", "message"),
    [
        ("#!/bin/sh\n", "git commit --message change was not refused"),
        (
            MUTE,
            "git commit --message change: no line says that devflow4qt format has "
            "Failed",
        ),
    ],
    ids=["installs no hook", "refuses without the hook"],
)
def test_a_step_that_does_not_end_as_it_has_to(
    prek: str, message: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    program = tmp_path / "prek"
    program.write_text(prek, encoding="utf-8")
    program.chmod(0o755)
    checkout = repository(tmp_path / "checkout").folder
    arguments = [str(tmp_path / "sample"), "--checkout", str(checkout)]
    assert MAIN([*arguments, "--prek", str(program)]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == f"Failed: {message}"


def test_a_folder_that_is_there(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "mine").write_text("mine\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        MAIN([str(tmp_path), "--prek", "prek"])
    assert stopped.value.code == 2
    assert (
        capsys.readouterr()
        .err.splitlines()[-1]
        .endswith(f"error: {tmp_path} is there already; name a folder that is not")
    )
    assert [path.name for path in tmp_path.iterdir()] == ["mine"]
