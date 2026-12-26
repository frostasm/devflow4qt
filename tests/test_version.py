import tomllib
from pathlib import Path

import devflow4qt as package


def test_version_matches_pyproject() -> None:
    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    assert package.__version__ == config["project"]["version"]
