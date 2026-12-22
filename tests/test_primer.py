"""Marks of the primer (step spec #129, P3): what is still pending or to be verified."""

import re
from pathlib import Path

PRIMER_DIR = Path(__file__).resolve().parents[1] / "docs" / "primer"
N_REV_MARKS = 13  # definition, explanation, passages not edited in #129 and the final list


def _count(pattern, text):
    return len(re.findall(pattern, text))


def test_marks():
    """No pending mark, the counted marks to verify, the thrust-lapse equation and the version."""
    text = (PRIMER_DIR / "primer.tex").read_text(encoding="utf-8")
    assert _count(r"\\pend\b", text) == 0
    assert _count(r"\\rev\b", text) == N_REV_MARKS
    assert text.count(r"\label{eq:lapse}") == 1
    assert r"\cref{eq:lapse}" in text
    assert "Versión 0.9 " in text
    assert [path.name for path in PRIMER_DIR.glob("*.pdf")] == [
        "Conocimientos MDO aircraft v0.9.pdf"
    ]
