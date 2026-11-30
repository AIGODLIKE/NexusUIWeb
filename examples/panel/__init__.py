"""Development N-panel entrypoint for Nexus UI Web.

This package owns the local Web tab used for demos, calibration, and
diagnostics. It is not a public framework entrypoint. Importing it must not
import ``nexus_web``; optional Web runtime checks stay behind lazy adapter
calls.
"""

from __future__ import annotations

from ..shared._panel_state import WebUIPanelState
from ._registration import has_registration_residual, is_registered, register, unregister


def get_panel_state() -> WebUIPanelState:
    from ..maintenance.status._state import get_panel_state as _get_panel_state

    return _get_panel_state()


__all__ = [
    "WebUIPanelState",
    "get_panel_state",
    "has_registration_residual",
    "is_registered",
    "register",
    "unregister",
]
