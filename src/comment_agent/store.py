"""Remembers on disk what happened to each comment. Only IDs, states and times, never names or texts."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path


class State(StrEnum):
    SENDING = "sending"
    UNCLEAR = "unclear"
    SENT = "sent"
    ANSWERED_ELSEWHERE = "answered elsewhere"
    DISMISSED = "dismissed"


@dataclass(frozen=True)
class Entry:
    state: State
    # When the program looks whether the reply arrived. None means that it will not look.
    look_at: datetime | None = None


class Store:
    """At most one entry per comment. A comment without an entry is open."""

    def __init__(self, file: Path) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        self._file = file
        self._write(
            "CREATE TABLE IF NOT EXISTS comments "
            "(id TEXT PRIMARY KEY, state TEXT NOT NULL, look_at TEXT) STRICT"
        )

    def entries(self) -> dict[str, Entry]:
        with closing(sqlite3.connect(self._file)) as database:
            rows = database.execute("SELECT id, state, look_at FROM comments")
            return {
                comment_id: Entry(State(state), datetime.fromisoformat(look_at) if look_at else None)
                for comment_id, state, look_at in rows
            }

    def add(self, comment_id: str, entry: Entry) -> bool:
        """Returns False if the comment already has an entry. Of two calls at once, one gets True."""
        return self._write("INSERT OR IGNORE INTO comments VALUES (?, ?, ?)", comment_id, *_columns(entry))

    def change(self, comment_id: str, seen: Entry, new: Entry) -> bool:
        """Changes the entry only if it is still the one the caller has seen. Returns whether it was."""
        return self._write(
            "UPDATE comments SET state = ?, look_at = ? WHERE id = ? AND state = ? AND look_at IS ?",
            *_columns(new),
            comment_id,
            *_columns(seen),
        )

    def remove(self, comment_id: str, seen: Entry) -> bool:
        """Like change, but the comment is open again afterwards."""
        return self._write(
            "DELETE FROM comments WHERE id = ? AND state = ? AND look_at IS ?", comment_id, *_columns(seen)
        )

    def mark_sent(self, comment_id: str) -> None:
        """For a reply that has certainly arrived, whatever the entry says."""
        self._write("UPDATE comments SET state = ?, look_at = NULL WHERE id = ?", State.SENT, comment_id)

    def _write(self, sql: str, *values: str | None) -> bool:
        """Returns whether an entry was added, changed or removed."""
        # "closing" closes the connection, the second "database" saves the change.
        with closing(sqlite3.connect(self._file)) as database, database:
            return database.execute(sql, values).rowcount == 1


def _columns(entry: Entry) -> tuple[str, str | None]:
    return entry.state, entry.look_at.isoformat() if entry.look_at else None
