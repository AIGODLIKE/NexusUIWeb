from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.identity.runtime import HOME_ENV_NAME


@pytest.fixture(autouse=True)
def isolated_public_runtime_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Downloader tests must never claim or clean the user's component store."""
    monkeypatch.setenv(HOME_ENV_NAME, str(tmp_path / "public-home"))
