#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Settings one track's search uses in place of the global ones (C9).

A context variable, not a change to ``SETTINGS``: tracks are matched in
parallel. The query generator and the matcher both read ``settings_view``.
"""

import contextlib
import contextvars
from typing import Any, Dict, Iterator, Optional

from cuepoint.models.config import SETTINGS

_overrides: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "cuepoint_matcher_settings", default=None
)


class _SettingsView:
    """``SETTINGS`` as this search sees it: its own overrides first."""

    def get(self, key: str, default: Any = None) -> Any:
        override = _overrides.get()
        if override is not None and key in override:
            return override[key]
        return SETTINGS.get(key, default)

    def __getitem__(self, key: str) -> Any:
        override = _overrides.get()
        if override is not None and key in override:
            return override[key]
        return SETTINGS[key]


settings_view = _SettingsView()


@contextlib.contextmanager
def settings_override(settings: Optional[Dict[str, Any]]) -> Iterator[None]:
    """Use ``settings`` over the global ones inside the block.

    With none given, whatever an enclosing block set stays in force.
    """
    if not settings:
        yield
        return
    token = _overrides.set(dict(settings))
    try:
        yield
    finally:
        _overrides.reset(token)
