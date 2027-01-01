"""Remembers on disk what happened to each comment, its draft until it is sent, and what it cost.

Never the names or texts of commenters.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from comment_agent.drafter import Draft, Kind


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


TABLES = """
    CREATE TABLE IF NOT EXISTS comments (
        id TEXT PRIMARY KEY, state TEXT NOT NULL, look_at TEXT
    ) STRICT;
    CREATE TABLE IF NOT EXISTS drafts (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS costs (
        id TEXT PRIMARY KEY, cost INTEGER NOT NULL
    ) STRICT;
"""


class Store:
    """At most one entry per comment. A comment without an entry is open."""

    def __init__(self, file: Path) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        self._file = file
        with closing(sqlite3.connect(file)) as database:
            database.executescript(TABLES)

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
        self._write("INSERT OR REPLACE INTO comments VALUES (?, ?, NULL)", comment_id, State.SENT)

    def drafts(self) -> dict[str, Draft]:
        with closing(sqlite3.connect(self._file)) as database:
            rows = database.execute("SELECT id, kind, text FROM drafts")
            return {comment_id: Draft(Kind(kind), text) for comment_id, kind, text in rows}

    def keep_draft(self, comment_id: str, draft: Draft, now: datetime) -> None:
        self._write(
            "INSERT OR REPLACE INTO drafts VALUES (?, ?, ?, ?)",
            comment_id,
            draft.kind,
            draft.text,
            now.isoformat(),
        )

    def delete_drafts_until(self, time: datetime) -> None:
        self._write("DELETE FROM drafts WHERE created_at <= ?", time.isoformat())

    def costs(self) -> dict[str, int]:
        """What each comment has cost so far, also after its draft is gone."""
        with closing(sqlite3.connect(self._file)) as database:
            return dict(database.execute("SELECT id, cost FROM costs"))

    def add_cost(self, comment_id: str, cost: int) -> None:
        self._write(
            "INSERT INTO costs VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET cost = cost + excluded.cost",
            comment_id,
            cost,
        )

    def _write(self, sql: str, *values: str | int | None) -> bool:
        """Returns whether exactly one row was added, changed or removed."""
        # "closing" closes the connection, the second "database" saves all changes together or none.
        with closing(sqlite3.connect(self._file)) as database, database:
            # Without this, a deleted draft could still be read in the file.
            database.execute("PRAGMA secure_delete = ON")
            changed = database.execute(sql, values).rowcount == 1
            # A finished comment has no draft, also when the draft arrives after the comment was finished.
            database.execute(
                "DELETE FROM drafts WHERE id IN (SELECT id FROM comments WHERE state IN (?, ?, ?))",
                (State.SENT, State.ANSWERED_ELSEWHERE, State.DISMISSED),
            )
            return changed


def _columns(entry: Entry) -> tuple[str, str | None]:
    return entry.state, entry.look_at.isoformat() if entry.look_at else None
