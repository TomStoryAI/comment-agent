"""After 30 days without a sign from the platform, the program forgets a comment."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from comment_agent.desk import Desk, MayHaveArrived
from comment_agent.drafter import Draft, Kind
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.store import Store
from comment_agent.video_platform import Comment


class Copy:
    """One running copy, with a clock the test sets."""

    def __init__(self, store: Store) -> None:
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
        self.platform = FakePlatform()
        drafter = FakeDrafter(Draft(Kind.REPLY, "Thank you!"), cost=90_000)
        self.desk = Desk(self.platform, drafter, "", store, lambda: self.now)
        self.desk.refresh()

    def after(self, days: int) -> None:
        self.now += timedelta(days=days)
        self.desk.do_what_is_due()
        self.desk.refresh()

    def open_ids(self) -> list[str]:
        return [item.comment.id for item in self.desk.waiting()]


def test_an_answered_comment_is_forgotten_after_30_days(store: Store, tmp_path: Path) -> None:
    copy = Copy(store)
    copy.desk.send("sample-1", "Thank you!")
    # A real platform does not list an answered comment.
    copy.platform.comments = ()

    copy.after(days=29)
    assert b"sample-1" in (tmp_path / "comments.sqlite3").read_bytes()
    copy.after(days=1)
    assert b"sample-1" not in (tmp_path / "comments.sqlite3").read_bytes()


def test_the_total_cost_stays(store: Store) -> None:
    copy = Copy(store)
    before = copy.desk.total_cost()
    copy.desk.dismiss("sample-1")
    copy.platform.comments = (Comment("sample-2", "Another Viewer", "First!", "A video"),)
    copy.after(days=30)
    assert copy.desk.total_cost() == "$0.00018"

    copy.platform.comments = ()
    copy.after(days=30)

    assert before == "$0.00009"
    assert copy.desk.total_cost() == "$0.00018"


def test_a_dismissed_comment_that_still_exists_does_not_come_back(store: Store) -> None:
    copy = Copy(store)
    copy.desk.dismiss("sample-1")

    for _ in range(5):
        copy.after(days=20)
        assert copy.open_ids() == []
    # Also after a long break: the comment is delivered again before anything is forgotten.
    copy.after(days=100)
    assert copy.open_ids() == []


def test_nothing_is_forgotten_while_the_platform_cannot_be_reached(store: Store) -> None:
    copy = Copy(store)
    copy.desk.dismiss("sample-1")
    copy.platform.is_unreachable = True

    copy.after(days=40)

    assert copy.open_ids() == []


def test_a_locked_comment_stays_locked(store: Store) -> None:
    copy = Copy(store)
    copy.platform.loses_its_answer = True
    copy.platform.shows_replies = False
    with pytest.raises(MayHaveArrived):
        copy.desk.send("sample-1", "Thank you!")
    copy.platform.comments = ()

    copy.after(days=40)

    assert [item.comment_id for item in copy.desk.locked()] == ["sample-1"]


def test_a_forgotten_answer_still_does_not_lead_to_a_second_one(store: Store) -> None:
    copy = Copy(store)
    listed = copy.platform.comments
    copy.desk.send("sample-1", "Thank you!")
    copy.platform.comments = ()
    copy.after(days=30)
    copy.platform.comments = listed
    copy.desk.refresh()

    assert copy.desk.send("sample-1", "Again!") == "the channel has already answered this comment"

    assert len(copy.platform.received) == 1
