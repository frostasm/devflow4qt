"""Print a `.gersemirc` as JSON: `python gersemi_settings.py FOLDER/.gersemirc`.

The tool cannot read YAML, so it runs this file with the parser that gersemi has. The file
stands alone. It runs nothing that the settings name, and changes nothing. The paths in
`definitions` are printed from the root. For settings that are wrong it says why, and ends
with `REFUSED`.
"""

import json
import sys
from pathlib import Path

import yaml  # type: ignore[import-untyped, import-not-found, unused-ignore]  # ty: ignore[unresolved-import]

REFUSED = 3  # Python itself ends with 1 or 2, as without the parser


def read_settings(path: Path) -> dict[str, object]:
    """Return settings that JSON can hold and that name lists where these belong.

    Raises:
        Exception: The file cannot be read, or its content is wrong.
    """
    settings = yaml.safe_load(path.read_text(encoding="utf-8"))
    if settings is None:
        return {}  # an empty file
    if not isinstance(settings, dict):
        kind = type(settings).__name__
        raise TypeError(
            f"names with values are expected, such as indent: 2, and not a {kind}"
        )
    for name, value in settings.items():
        if not isinstance(name, str):
            raise TypeError(f"{name} is no name of a setting")
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError):  # such as a date, which no setting can be
            raise ValueError(f"{name} cannot be {value}") from None
    for name in ("definitions", "extensions"):
        value = settings.get(name, [])
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise TypeError(f"{name} has to be a list of strings, and not {value!r}")
    if "definitions" in settings:
        settings["definitions"] = [
            _found(path.parent / name) for name in settings["definitions"]
        ]
    return settings


def _found(path: Path) -> str:
    """Return the path of a definition, which has to be there."""
    try:
        path.stat()
    except OSError as error:
        raise ValueError(f"definitions: {error}") from None
    return str(path)


def main() -> int:
    """Return 0 when the settings are printed, and `REFUSED` when they are wrong."""
    try:
        settings = read_settings(Path(sys.argv[1]))
    except Exception as error:  # noqa: BLE001 - gersemi itself does it so
        sys.stderr.write(f"{error}\n")
        return REFUSED
    sys.stdout.write(f"{json.dumps(settings)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
