"""Write the environment as JSON into the file that DEVFLOW4QT_ASK_FILE names.

`ask.cmake` starts this in an isolated Python, so it imports nothing of the package.
"""

import json
import os
from pathlib import Path

environment = dict(os.environ)
# Python has maybe set this one itself; ask.cmake has kept the real value.
environment.pop("LC_CTYPE", None)
if (kept := environment.pop("DEVFLOW4QT_ASK_LC_CTYPE", None)) is not None:
    environment["LC_CTYPE"] = kept
Path(environment["DEVFLOW4QT_ASK_FILE"]).write_text(
    json.dumps(environment), encoding="utf-8"
)
