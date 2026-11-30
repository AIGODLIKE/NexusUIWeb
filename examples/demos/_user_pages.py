"""User-configurable resource roots for the N-panel demo page overrides.

The N-panel ships stable built-in demo pages under ``examples/demos`` so
buttons never disappear on a clean checkout. This module only owns the
optional override path for developers who want a demo button to point at
their own local Web scratch pages.

This module owns the indirection. Each "user page" entry declares a
**relative** path under a **page root** that the developer pins to a
directory of their choice. The catalog then builds a
:class:`web.WebLocalApp` whose ``path`` is the relative form, and the
resource-root registration step uses the page root as
``root_path``. The runtime resolves the final URL with the standard
``resource_root + relative_path`` rule, which is the same contract
real plugin authors use with :func:`web.local_app`.

Two ways to point a page at a directory:

1. Edit :data:`WEBUI_USER_PAGES` in a local development patch. The
   default is empty, so no machine-specific path ships with the
   framework.
2. Set the environment variable ``NEXUS_WEB_UI_<KEY>_PAGE_ROOT`` (uppercase
   key) to an absolute directory. The relative path defaults to
   ``index.html`` inside that directory.

If an override is configured but its resolved HTML file does not
exist, the catalog falls back to the built-in page. If no usable page
is found at all -- no override and the built-in HTML is also missing --
the catalog drops the whole entry so no button is shown for it, rather
than surfacing a broken button.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

#: Optional page roots for the N-panel "user page" demos.
#:
#: Each value is ``(page_root, relative_path)`` — ``page_root`` is the
#: absolute directory the page lives in (the ``LOCAL_PLUGIN`` resource
#: root the runtime registers), and ``relative_path`` is the path
#: within that directory (the ``WebSourceInfo.value`` field).
#:
#: The default is intentionally empty. It means "use built-in demo
#: pages", not "hide the demo buttons".
WEBUI_USER_PAGES: Final[dict[str, tuple[Path, str]]] = {}

#: Environment-variable prefix for runtime page-root overrides.
#: Setting ``NEXUS_WEB_UI_INTERACTION_LAB_PAGE_ROOT=/abs/dir`` makes the catalog
#: build the ``interaction_lab`` entry against that directory. The relative
#: path within the directory defaults to ``"index.html"``.
_ENV_PREFIX: Final[str] = "NEXUS_WEB_UI_"
_ENV_SUFFIX: Final[str] = "_PAGE_ROOT"
_DEFAULT_RELATIVE_PATH: Final[str] = "index.html"


def get_user_page_config(key: str) -> tuple[Path, str] | None:
    """Return the ``(page_root, relative_path)`` for ``key``, or ``None``.

    Resolution order:

    1. ``NEXUS_WEB_UI_<KEY>_PAGE_ROOT`` env var → ``(env_value, "index.html")``
    2. Entry in :data:`WEBUI_USER_PAGES`
    3. ``None``
    """

    env_name = f"{_ENV_PREFIX}{key.upper()}{_ENV_SUFFIX}"
    env_root = os.environ.get(env_name)
    if env_root:
        return (Path(env_root).expanduser(), _DEFAULT_RELATIVE_PATH)
    return WEBUI_USER_PAGES.get(key)


def get_user_page_full_path(key: str) -> Path | None:
    """Return the resolved absolute HTML file for ``key``, or ``None``."""

    config = get_user_page_config(key)
    if config is None:
        return None
    page_root, relative_path = config
    return page_root / relative_path
