# SPDX-FileCopyrightText: 2026 ACGGIT
# SPDX-License-Identifier: Apache-2.0

"""Nexus UI Web development workspace.

This package owns local demos, calibration, and diagnostic panel code. It is
not the public Nexus Web API. Importing this package must not import
``nexus_web``; optional Web runtime checks stay lazy behind panel state and
action helpers.
"""

from __future__ import annotations

from .panel import WebUIPanelState, get_panel_state, is_registered, register, unregister

__all__ = ["WebUIPanelState", "get_panel_state", "is_registered", "register", "unregister"]
