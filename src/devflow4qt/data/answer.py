"""Write what a preset sets as JSON into a file: `answer.py FILE FOLDER COUNT`.

`ask.cmake` starts this in an isolated Python, so it imports nothing of the package. FOLDER
is the build folder, and COUNT tells how many variables of CMake are in the environment.
"""

import json
import os
import sys
from pathlib import Path

OWN = "DEVFLOW4QT_ASK_"

file, folder, count = sys.argv[1:]
environment = dict(os.environ)
values = {
    environment[f"{OWN}NAME_{number}"]: environment.get(f"{OWN}VALUE_{number}", "")
    for number in range(int(count))
}
# Python has maybe set this one itself; ask.cmake has kept the real value.
environment.pop("LC_CTYPE", None)
if kept := environment.get(f"{OWN}LC_CTYPE"):
    environment["LC_CTYPE"] = kept
answer = {
    "folder": folder,
    "values": {n: v for n, v in values.items() if not n.startswith(OWN)},
    "environment": {n: v for n, v in environment.items() if not n.startswith(OWN)},
}
try:
    Path(file).write_text(json.dumps(answer), encoding="utf-8")
except OSError as error:
    sys.exit(f"{OWN}FILE: {error.strerror}")  # `presets.py` looks for this line
