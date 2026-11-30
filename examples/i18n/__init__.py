"""Small, examples-only translation helpers."""

from __future__ import annotations

from .native import format_iface, iface, register, unregister
from .web import effective_locale, message, register_state

__all__ = (
    "effective_locale",
    "format_iface",
    "iface",
    "message",
    "register",
    "register_state",
    "unregister",
)
