"""Texts that the commit hooks refuse, built from parts so that they accept this file."""

import hashlib

CYRILLIC = "\u0442\u0430\u043a"
HOME = "/ho" + "me"
KEY = "-----BEGIN RSA " + "PRIVATE KEY-----\n"
TOKEN = (
    "gh" + "p_" + hashlib.sha256(b"local synthetic scanner fixture").hexdigest()[:36]
)
CONFLICT = "<" * 7 + " HEAD\na\n" + "=" * 7 + "\nb\n" + ">" * 7 + " other\n"
LARGE = "word\n" * 120_000
