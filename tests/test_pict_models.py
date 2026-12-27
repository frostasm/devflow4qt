"""Every table that PICT has made is as new as its model.

A table in `data/` is made by hand from the model beside it. Without this test a changed
model with its old table would pass, and the new combinations would never run.
"""

import hashlib
from pathlib import Path
from typing import Final

DATA: Final = Path(__file__).parent / "data"
RECORD: Final = DATA / "pict.sha256"


def test_every_table_is_as_new_as_its_model() -> None:
    models = sorted(DATA.glob("*.pict"))
    now = "".join(
        f"{hashlib.sha256(model.read_bytes()).hexdigest()}  {model.name}\n"
        for model in models
    )
    assert models
    assert [model for model in models if not model.with_suffix(".tsv").exists()] == []
    assert RECORD.read_text(encoding="utf-8") == now, (
        "a model has changed: make its table anew as the model says, and then run "
        "sha256sum *.pict > pict.sha256 in tests/data"
    )
