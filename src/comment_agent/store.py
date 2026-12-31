"""Remembers on disk which comments are done. Only IDs and states, never names or texts."""

import sqlite3
from contextlib import closing
from enum import StrEnum
from pathlib import Path


class State(StrEnum):
    SENDING = "sending"
    SENT = "sent"
    ANSWERED_ELSEWHERE = "answered elsewhere"
    DISMISSED = "dismissed"


class Store:
    """At most one entry per comment. A comment without an entry is open."""

    def __init__(self, file: Path) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        self._file = file
        self._change("CREATE TABLE IF NOT EXISTS comments (id TEXT PRIMARY KEY, state TEXT NOT NULL) STRICT")

    def states(self) -> dict[str, State]:
        with closing(sqlite3.connect(self._file)) as database:
            rows = database.execute("SELECT id, state FROM comments")
            return {comment_id: State(state) for comment_id, state in rows}

    def add(self, comment_id: str, state: State) -> bool:
        """Returns False if the comment already has an entry. Of two calls at once, one gets True."""
        return self._change("INSERT OR IGNORE INTO comments VALUES (?, ?)", comment_id, state) == 1

    def mark_sent(self, comment_id: str) -> None:
        self._change("UPDATE comments SET state = ? WHERE id = ?", State.SENT, comment_id)

    def remove(self, comment_id: str) -> None:
        self._change("DELETE FROM comments WHERE id = ?", comment_id)

    def _change(self, sql: str, *values: str) -> int:
        """Returns how many entries were added, changed or removed."""
        # "closing" closes the connection, the second "database" saves the change.
        with closing(sqlite3.connect(self._file)) as database, database:
            return database.execute(sql, values).rowcount
