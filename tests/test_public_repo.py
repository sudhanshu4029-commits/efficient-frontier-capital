"""What the public repository may hold: the disclaimer on every public document, and no secrets or
private files in what git tracks."""

import re
import subprocess

import pytest

from efc import DISCLAIMER
from efc.config import ROOT

PUBLIC_DOCS = [
    "README.md",
    "docs/writeup.md",
    "docs/demo_script.md",
    "docs/decisions.md",
    "backtests/results.md",
    "backtests/audit.md",
]
SECRET = re.compile(
    r"sk-ant-[\w-]{20,}|ghp_\w{30,}|AKIA[0-9A-Z]{16}|\d{8,10}:[\w-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY"
)
PRIVATE = re.compile(
    r"^(\.env|data/|live/snapshots/|research/private/|config/coverage\.yaml|reports/|drafts/|exports/)"
    r"|\.duckdb$|^excel/.*\.xlsx$"
)


def tracked() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return out.splitlines()


@pytest.mark.parametrize("doc", PUBLIC_DOCS)
def test_every_public_document_carries_the_disclaimer(doc):
    assert DISCLAIMER in (ROOT / doc).read_text(encoding="utf-8")


def test_no_private_file_is_tracked():
    assert [f for f in tracked() if PRIVATE.search(f) and f != ".env.example"] == []


def test_no_secret_in_any_tracked_text_file():
    found = []
    for f in tracked():
        p = ROOT / f
        if p.suffix.lower() in {".png", ".pdf", ".xlsx", ".jpg", ".ico"} or not p.is_file():
            continue
        if SECRET.search(p.read_text(encoding="utf-8", errors="ignore")):
            found.append(f)
    assert found == []
