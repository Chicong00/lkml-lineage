from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def own_cache(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep tests away from the real cache of the user."""
    folder = tmp_path_factory.mktemp("cache")
    monkeypatch.setenv("LKML_LINEAGE_CACHE_DIR", str(folder))
    return folder
