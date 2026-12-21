"""Keep text that came from a file or a web page from running as a spreadsheet formula (K2)."""

from __future__ import annotations

from typing import Any

#: What a spreadsheet reads as the start of a formula (OWASP's list).
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def is_formula_text(value: Any) -> bool:
    """True for text a spreadsheet would run as a formula. Numbers are not text."""
    return isinstance(value, str) and value.startswith(FORMULA_STARTS)


def csv_safe(value: Any) -> Any:
    """A CSV cell: text that starts like a formula gets a leading apostrophe."""
    return f"'{value}" if is_formula_text(value) else value
