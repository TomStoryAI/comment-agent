"""Uses the program the way the owner does: open the page, click, see what reached the platform."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from threading import Barrier
from time import monotonic

import pytest

from comment_agent.__main__ import read_persona, start_looking
from comment_agent.desk import Desk
from comment_agent.drafter import Draft, Kind
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.reply_check import CheckedReply
from comment_agent.sample import SAMPLE_COMMENTS, SAMPLE_DRAFTS
from comment_agent.store import Store
from comment_agent.web import create_app

PERSONA = "You are friendly."


class Clock:
    """Shows the time the test sets, so that no test has to wait."""

    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class Visit:
    """One start of the program, with a browser in front and a fake platform behind."""

    def __init__(
        self,
        store: Store,
        draft: str = "Thank you!",
        platform: FakePlatform | None = None,
        clock: Clock | None = None,
        drafter: FakeDrafter | None = None,
    ) -> None:
        self.platform = platform or FakePlatform()
        self.clock = clock or Clock()
        self.drafter = drafter or FakeDrafter(Draft(Kind.REPLY, draft))
        self.desk = Desk(self.platform, self.drafter, PERSONA, store, self.clock)
        self._browser = create_app(self.desk).test_client()
        self.page = ""
        self.open()

    def open(self) -> None:
        self.page = self._browser.get("/").text

    def click_send(self, typed: str | None = None) -> None:
        """Sends the form on the page as it is, or with the text the owner typed instead."""
        [address] = re.findall(r'<form method="post" action="([^"]+)"', self.page)
        text = self.reply_box() if typed is None else typed
        self.post(address, {"text": text})

    def click_dismiss(self) -> None:
        [address] = re.findall(r'formaction="([^"]+)"', self.page)
        self.post(address, {})

    def click_it_is_there(self) -> None:
        [address] = re.findall(r'action="([^"]+/there)"', self.page)
        self.post(address, {})

    def click_it_is_not_there(self) -> None:
        [address] = re.findall(r'formaction="([^"]+/not-there)"', self.page)
        self.post(address, {})

    def after(self, minutes: int) -> None:
        """Lets time pass, gives the program its regular chance to look, and opens the page again."""
        self.clock.now += timedelta(minutes=minutes)
        self.desk.look_where_due()
        self.open()

    def post(self, address: str, form: dict[str, str]) -> None:
        self.page = self._browser.post(
            address, data=form, headers={"Origin": "http://localhost"}, follow_redirects=True
        ).text

    def reply_box(self) -> str:
        [text] = self.reply_boxes()
        return text

    def reply_boxes(self) -> list[str]:
        return [
            unescape(text) for text in re.findall(r"<textarea[^>]*>(.*?)</textarea>", self.page, re.DOTALL)
        ]


def test_page_shows_the_comment_the_video_title_and_the_draft(store: Store) -> None:
    visit = Visit(store, draft="Glad it helped!")

    assert "How long did this take you?" in visit.page
    assert "Building a bookshelf in one day" in visit.page
    assert visit.reply_box() == "Glad it helped!"


def test_one_click_sends_the_draft_once(store: Store) -> None:
    visit = Visit(store, draft="Glad it helped!")

    visit.click_send()

    assert visit.platform.received == [("sample-1", "Glad it helped!")]
    assert "How long did this take you?" not in visit.page


def test_the_text_the_owner_typed_is_sent_instead_of_the_draft(store: Store) -> None:
    visit = Visit(store, draft="Glad it helped!")

    visit.click_send(typed="About nine hours.")

    assert visit.platform.received == [("sample-1", "About nine hours.")]


def test_a_second_click_sends_nothing_more(store: Store) -> None:
    visit = Visit(store)
    page_before_sending = visit.page
    visit.click_send()

    visit.page = page_before_sending
    visit.click_send()

    assert len(visit.platform.received) == 1
    assert "Not sent: this comment already has your reply." in visit.page


def test_a_draft_that_breaks_a_rule_is_not_shown_and_the_owner_can_write_a_reply(store: Store) -> None:
    visit = Visit(store, draft="More on https://example.com")

    assert "example.com" not in visit.page
    assert "The draft broke a rule: no links." in visit.page
    assert visit.reply_box() == ""

    visit.click_send(typed="Plans are coming soon.")
    assert visit.platform.received == [("sample-1", "Plans are coming soon.")]


def test_a_link_from_the_owner_never_reaches_the_platform_and_can_be_corrected(store: Store) -> None:
    visit = Visit(store)

    visit.click_send(typed="Plans are on www.example.com")

    assert visit.platform.received == []
    assert "Not sent: no links" in visit.page
    assert visit.reply_box() == "Plans are on www.example.com"

    visit.click_send(typed="Plans are coming soon.")

    assert visit.platform.received == [("sample-1", "Plans are coming soon.")]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("More on example dot com", "no links"),
        ("Thanks @someone", "no @names"),
        ("Call 555-0100-199", "no phone numbers"),
        ("Thank\N{ZERO WIDTH SPACE} you", "no hidden characters"),
        ("Thank\r\nyou", "only one line"),
        ("a" * 201, "at most 200 characters"),
        ("", "not empty"),
    ],
)
def test_no_broken_rule_reaches_the_platform(store: Store, text: str, reason: str) -> None:
    visit = Visit(store)

    visit.click_send(typed=text)

    assert visit.platform.received == []
    assert f"Not sent: {reason}." in visit.page


def test_a_sent_comment_does_not_come_back_after_a_restart(store: Store) -> None:
    Visit(store).click_send()

    after_restart = Visit(store)

    assert "Nothing is waiting for you" in after_restart.page


def test_a_dismissed_comment_does_not_come_back_and_nothing_is_sent(store: Store) -> None:
    visit = Visit(store)

    visit.click_dismiss()

    assert "Comment dismissed." in visit.page
    assert "Nothing is waiting for you" in visit.page
    assert visit.platform.received == []
    assert "Nothing is waiting for you" in Visit(store).page


def test_an_old_page_cannot_send_to_a_dismissed_comment_or_dismiss_a_sent_one(store: Store) -> None:
    visit = Visit(store)
    old_page = visit.page
    visit.click_dismiss()

    visit.page = old_page
    visit.click_send()
    assert "Not sent: you have dismissed this comment." in visit.page

    visit.page = old_page
    visit.click_dismiss()
    assert "Not dismissed: you have dismissed this comment." in visit.page
    assert visit.platform.received == []


def test_two_sends_at_the_same_moment_lead_to_one_reply(store: Store) -> None:
    both_have_looked = Barrier(2, timeout=5)

    class SlowPlatform(FakePlatform):
        def has_answered(self, comment_id: str) -> bool:
            answered = super().has_answered(comment_id)
            both_have_looked.wait()
            return answered

    # Two running copies of the program with the same database, which is harder than two clicks in one.
    platform = SlowPlatform()
    visits = [Visit(store, platform=platform), Visit(store, platform=platform)]

    with ThreadPoolExecutor() as threads:
        list(threads.map(Visit.click_send, visits))

    assert len(platform.received) == 1
    assert sorted("Reply sent." in visit.page for visit in visits) == [False, True]


def test_a_comment_answered_elsewhere_is_not_answered_again(store: Store) -> None:
    visit = Visit(store)
    visit.platform.answered_elsewhere.add("sample-1")

    visit.click_send()

    assert visit.platform.received == []
    assert "Not sent: the channel has already answered this comment." in visit.page
    assert "Nothing is waiting for you" in Visit(store).page


def test_a_clear_no_from_the_platform_opens_the_comment_again(store: Store) -> None:
    visit = Visit(store)
    visit.platform.refuses_because = "comments are turned off"

    visit.click_send(typed="About nine hours.")

    assert "Not sent: comments are turned off." in visit.page
    assert visit.reply_box() == "About nine hours."

    visit.platform.refuses_because = None
    visit.click_send()

    assert visit.platform.received == [("sample-1", "About nine hours.")]


@pytest.fixture
def unclear(store: Store) -> Visit:
    """The owner has clicked on send. The reply has arrived, but the platform's answer got lost."""
    visit = Visit(store)
    visit.platform.loses_its_answer = True
    visit.click_send()
    return visit


UNCLEAR = "nobody knows whether it arrived"
ASKS_ME = "did not find it"


def test_an_unclear_reply_is_explained_and_locked_also_after_a_restart(store: Store) -> None:
    visit = Visit(store)
    old_page = visit.page
    visit.platform.loses_its_answer = True
    visit.platform.shows_replies = False  # A new reply may take a while to show up.
    visit.click_send()

    for page in (visit.page, Visit(store, platform=visit.platform, clock=visit.clock).page):
        assert UNCLEAR in page
        assert "How long did this take you?" in page
        assert "Send this reply" not in page
        assert "Reply sent." not in page
        assert "Nothing is waiting for you" not in page

    visit.page = old_page
    visit.click_send()

    assert "Not sent: a reply was started and may have arrived." in visit.page
    assert len(visit.platform.received) == 1


def test_a_crash_while_sending_leaves_the_comment_locked_and_explained(store: Store) -> None:
    class Crash(BaseException):
        pass

    class CrashingPlatform(FakePlatform):
        def reply(self, comment_id: str, reply: CheckedReply) -> None:
            raise Crash

    with pytest.raises(Crash):
        Visit(store, platform=CrashingPlatform()).click_send()

    after_restart = Visit(store)

    assert UNCLEAR in after_restart.page
    assert "Send this reply" not in after_restart.page
    assert ASKS_ME not in after_restart.page
    after_restart.after(minutes=20)
    assert ASKS_ME in after_restart.page


def test_after_20_minutes_a_reply_that_is_there_counts_as_sent(unclear: Visit, store: Store) -> None:
    unclear.after(minutes=19)
    assert UNCLEAR in unclear.page

    unclear.after(minutes=1)

    assert "Nothing is waiting for you" in unclear.page
    assert "Nothing is waiting for you" in Visit(store).page
    assert len(unclear.platform.received) == 1


def test_a_reply_that_is_not_there_after_20_minutes_stays_locked_and_the_page_asks(unclear: Visit) -> None:
    unclear.platform.shows_replies = False

    unclear.after(minutes=20)
    assert ASKS_ME in unclear.page
    assert "Send this reply" not in unclear.page

    unclear.after(minutes=60)
    assert ASKS_ME in unclear.page
    assert len(unclear.platform.received) == 1


def test_a_look_that_fails_is_repeated_20_minutes_later(unclear: Visit) -> None:
    unclear.platform.is_unreachable = True
    unclear.after(minutes=20)
    unclear.platform.is_unreachable = False

    unclear.after(minutes=19)
    assert UNCLEAR in unclear.page
    assert ASKS_ME not in unclear.page

    unclear.after(minutes=1)
    assert "Nothing is waiting for you" in unclear.page


def test_an_overdue_look_happens_at_the_first_chance_after_a_restart(unclear: Visit, store: Store) -> None:
    unclear.clock.now += timedelta(hours=8)
    after_restart = Visit(store, platform=unclear.platform, clock=unclear.clock)

    after_restart.after(minutes=0)

    assert "Nothing is waiting for you" in after_restart.page


@pytest.mark.parametrize("minutes", [0, 20])
def test_it_is_there_closes_the_comment(unclear: Visit, store: Store, minutes: int) -> None:
    unclear.platform.shows_replies = False
    unclear.after(minutes)

    unclear.click_it_is_there()

    assert "Nothing is waiting for you" in unclear.page
    assert "Nothing is waiting for you" in Visit(store).page
    assert len(unclear.platform.received) == 1


@pytest.mark.parametrize("minutes", [0, 20])
def test_it_is_not_there_opens_the_comment_again_and_sends_nothing(
    unclear: Visit, store: Store, minutes: int
) -> None:
    unclear.platform.shows_replies = False
    unclear.after(minutes)

    unclear.click_it_is_not_there()

    assert UNCLEAR not in unclear.page
    assert unclear.reply_box() == "Thank you!"
    assert len(unclear.platform.received) == 1

    unclear.platform.loses_its_answer = False
    unclear.click_send(typed="About nine hours.")
    assert unclear.platform.received[1:] == [("sample-1", "About nine hours.")]


def test_a_wrong_it_is_not_there_does_not_lead_to_a_second_reply(unclear: Visit) -> None:
    unclear.click_it_is_not_there()
    unclear.click_send()

    assert "Not sent: the channel has already answered this comment." in unclear.page
    assert len(unclear.platform.received) == 1


def test_an_old_page_cannot_open_a_comment_that_is_already_settled(unclear: Visit) -> None:
    old_page = unclear.page
    unclear.click_it_is_there()

    unclear.page = old_page
    unclear.click_it_is_not_there()

    assert "Nothing changed: this reply is not waiting for your answer." in unclear.page
    assert "Send this reply" not in unclear.page


def test_a_send_that_hangs_for_longer_than_20_minutes_cannot_lead_to_a_second_reply(store: Store) -> None:
    class HangingPlatform(FakePlatform):
        def reply(self, comment_id: str, reply: CheckedReply) -> None:
            visit.after(minutes=21)
            assert "being sent right now" in visit.page
            assert "Nothing is waiting for you" not in visit.page
            visit.post(f"/comments/{comment_id}/not-there", {})
            assert "Nothing changed" in visit.page
            visit.page = old_page
            visit.click_send()
            super().reply(comment_id, reply)

    visit = Visit(store, platform=HangingPlatform())
    old_page = visit.page

    visit.click_send()

    assert "Reply sent." in visit.page
    assert "Nothing is waiting for you" in visit.page
    assert len(visit.platform.received) == 1


def test_an_unclear_reply_is_shown_even_if_the_platform_does_not_list_its_comment(
    unclear: Visit, store: Store
) -> None:
    visit = Visit(store, platform=FakePlatform([]), clock=unclear.clock)
    assert "Comment sample-1" in visit.page

    visit.click_it_is_not_there()

    assert "The comment is no longer locked." in visit.page


def test_the_program_looks_by_itself_in_the_background(unclear: Visit) -> None:
    unclear.clock.now += timedelta(hours=8)

    start_looking(unclear.desk)

    end = monotonic() + 5
    while UNCLEAR in unclear.page and monotonic() < end:
        unclear.open()
    assert "Nothing is waiting for you" in unclear.page


def test_the_owner_has_the_last_word_when_the_program_looks_at_the_same_moment(store: Store) -> None:
    class OwnerClicksMeanwhile(FakePlatform):
        def has_answered(self, comment_id: str) -> bool:
            if self.received:
                visit.click_it_is_there()
            return False

    visit = Visit(store, platform=OwnerClicksMeanwhile())
    visit.platform.loses_its_answer = True
    visit.click_send()

    visit.after(minutes=20)

    assert "Nothing is waiting for you" in visit.page


def test_nothing_is_sent_when_the_platform_cannot_be_reached_before_sending(store: Store) -> None:
    visit = Visit(store)
    visit.platform.is_unreachable = True

    visit.click_send(typed="About nine hours.")

    assert "Not sent: the platform cannot be reached" in visit.page
    assert visit.reply_box() == "About nine hours."
    assert visit.platform.received == []


def test_the_model_gets_the_persona_the_title_and_the_comment_but_no_name(store: Store) -> None:
    visit = Visit(store)

    assert visit.drafter.asked == [
        (PERSONA, "Building a bookshelf in one day", "How long did this take you?"),
    ]


@pytest.mark.parametrize(
    ("kind", "note"),
    [
        (Kind.SKIP, "The model suggests to skip this one."),
        (Kind.FOR_OWNER, "The model says: this one is for you."),
    ],
)
def test_the_page_shows_when_the_model_has_no_reply(store: Store, kind: Kind, note: str) -> None:
    visit = Visit(store, drafter=FakeDrafter(Draft(kind)))

    assert note in visit.page
    assert visit.reply_box() == ""


def test_the_own_persona_wins_over_the_example(tmp_path: Path) -> None:
    (tmp_path / "persona.example.md").write_text("example", encoding="utf8")
    assert read_persona(tmp_path) == "example"

    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "persona.md").write_text("Grüße", encoding="utf8")
    assert read_persona(tmp_path) == "Grüße"


def test_the_sample_shows_every_kind_of_draft(store: Store) -> None:
    visit = Visit(
        store, platform=FakePlatform(SAMPLE_COMMENTS), drafter=FakeDrafter(Draft(Kind.SKIP), SAMPLE_DRAFTS)
    )

    for note in ("suggests to skip", "this one is for you", "The draft broke a rule"):
        assert note in visit.page
    assert any(visit.reply_boxes())


def test_the_database_contains_no_names_and_no_texts(store: Store, tmp_path: Path) -> None:
    Visit(store, draft="Glad it helped!").click_send()

    [file] = tmp_path.iterdir()
    content = file.read_bytes()

    assert b"sample-1" in content
    for private in (b"Sample Viewer", b"How long", b"bookshelf", b"Glad it helped"):
        assert private not in content
