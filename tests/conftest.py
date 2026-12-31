from pathlib import Path

import pytest

from comment_agent.store import Store


@pytest.fixture
def store(tmp_path: Path) -> Store:
    """A real database in a temporary folder."""
    return Store(tmp_path / "comments.sqlite3")
